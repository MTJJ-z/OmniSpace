"""Local session storage. The simulated command ledger commits with the task."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import lab, predict, rare_panel, simulation, watching

KEEP_SECONDS = 2 * 86400


class StaleRequest(Exception):
    """A different tab or a prior request has changed this simulation."""


class Gone(Exception):
    """The session was purged or the browser supplied an invalid id."""


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def fresh():
    return {"bedroom": simulation.new_state()}


def render(state, screen, revision):
    if screen == "bedroom":
        return simulation.view(state["bedroom"]) | {"revision": revision}
    if screen == "replay":
        return watching.view(state.get("replay") or watching.new_state()) | {"revision": revision}
    if screen == "lab":
        return lab.overview() | {"revision": revision}
    if screen == "study":
        try:
            return predict.study() | {"revision": revision, "rare": rare_panel.view(state)}
        except predict.FAULTS as err:
            raise ValueError("本地模型证据缺失或校验失败") from err
    raise ValueError("未知页面")


def reduce_action(state, screen, action, payload):
    if screen == "bedroom":
        simulation.act(state["bedroom"], action, payload)
    elif screen == "replay":
        watching.act(state.setdefault("replay", watching.new_state()), action, payload)
    else:
        raise ValueError("未知页面")


class Store:
    """One process owns the virtual clock. Restart never resumes an old command."""

    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.next_cleanup = 0
        with self.transaction() as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS sessions(
                key TEXT PRIMARY KEY, revision INTEGER NOT NULL, touched REAL NOT NULL,
                updated REAL NOT NULL, playing INTEGER NOT NULL, data TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS active ON sessions (playing)")
            self._cleanup(db, self.clock())
            for row in db.execute("SELECT * FROM sessions").fetchall():
                obj = json.loads(row["data"])
                if simulation.interrupt(obj["bedroom"]):
                    self._put(db, row["key"], row["revision"] + 1, obj, self.clock(), row["touched"])

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=8)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def _cleanup(self, db, now):
        db.execute("DELETE FROM sessions WHERE touched < ?", (now - KEEP_SECONDS,))
        self.next_cleanup = now + 3600

    def _put(self, db, key, revision, obj, at, touched):
        playing = int(bool(obj["bedroom"]["speed"]))
        db.execute(
            "UPDATE sessions SET revision=?, touched=?, updated=?, playing=?, data=? WHERE key=?",
            (revision, touched, at, playing, encode(obj), key),
        )

    def create(self):
        now = self.clock()
        key = secrets.token_urlsafe(32)
        with self.transaction() as db:
            self._cleanup(db, now)
            if db.execute("SELECT count(*) FROM sessions").fetchone()[0] >= 256:
                raise ValueError("本机演示会话已满，请先清除旧会话")
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?,?)", (key, 0, now, now, 0, encode(fresh()))
            )
        return key

    def _get(self, db, key):
        row = db.execute("SELECT * FROM sessions WHERE key=?", (key,)).fetchone()
        if row is None:
            raise Gone
        return row

    def _tick(self, db, row, now):
        state = json.loads(row["data"])
        room = state["bedroom"]
        speed = room["speed"]
        elapsed = max(0, now - row["updated"])
        amount = min(7200, int(speed * elapsed))
        if amount:
            simulation.advance(room, amount)
            self._put(
                db, row["key"], row["revision"], state, row["updated"] + amount / speed, row["touched"]
            )
        return state

    def tick(self):
        now = self.clock()
        with self.transaction() as db:
            if now >= self.next_cleanup:
                self._cleanup(db, now)
            for row in db.execute("SELECT * FROM sessions WHERE playing=1").fetchall():
                self._tick(db, row, now)

    def read(self, key, screen="bedroom"):
        with self.transaction() as db:
            row = self._get(db, key)
            state = self._tick(db, row, self.clock())
        return render(state, screen, row["revision"])

    def perform(self, key, screen, revision, action, payload):
        with self.transaction() as db:
            row = self._get(db, key)
            if type(revision) is not int or row["revision"] != revision:
                raise StaleRequest
            now = self.clock()
            state = self._tick(db, row, now)
            if action == "wipe":
                db.execute("DELETE FROM sessions WHERE key=?", (key,))
                return {"removed": True}
            reduce_action(state, screen, action, payload)
            result = render(state, screen, revision + 1)
            self._put(db, key, revision + 1, state, now, now)
        return result

    def export(self, key):
        with self.transaction() as db:
            row = self._get(db, key)
            state = self._tick(db, row, self.clock())
        return {
            "format": "omnispace-local/v1",
            "revision": row["revision"],
            "simulated": True,
            "state": state,
        }
