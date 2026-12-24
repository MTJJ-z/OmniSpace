"""Local session storage. The simulated command ledger commits with the task."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import lab, object_view, predict, rare_panel, replay_record, simulation, watching

KEEP_SECONDS = 2 * 86400
MICROS = 1_000_000


class StaleRequest(Exception):
    """A different tab or a prior request has changed this simulation."""


class Gone(Exception):
    """The session was purged or the browser supplied an invalid id."""


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def fresh():
    return {"bedroom": simulation.new_state()}


def render(state, screen, revision):
    if screen == "graph":
        return object_view.bedroom(state["bedroom"], revision)
    if screen == "watch-graph":
        return object_view.replay(state.get("replay") or watching.new_state(), revision)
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

    def __init__(self, path, clock=None, *, timer=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Retention must survive restarts. Time within a playing task must
        # survive civil clock corrections. Restart cancels every active task.
        self.clock = clock if clock is not None else time.time
        self.timer = timer if timer is not None else (clock if clock is not None else time.monotonic)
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
                    obj.pop("_micros", None)
                    self._put(db, row["key"], row["revision"] + 1, obj, self.timer(), row["touched"])

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=8)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def _cleanup(self, db, now):
        db.execute("DELETE FROM sessions WHERE touched <= ?", (now - KEEP_SECONDS,))
        oldest = db.execute("SELECT min(touched) FROM sessions").fetchone()[0]
        self.next_cleanup = now + 3600 if oldest is None else min(now + 3600, oldest + KEEP_SECONDS)

    def _put(self, db, key, revision, obj, at, touched, remainder=0):
        room = obj["bedroom"]
        playing = int(bool(room["speed"]))
        # Preserve fractional simulated seconds across writes, speed changes
        # and deliberate clock pauses, but never across task boundaries.
        task = room["task"]
        if remainder and task and task["ended_at"] is None:
            obj = obj | {"_micros": remainder}
        db.execute(
            "UPDATE sessions SET revision=?, touched=?, updated=?, playing=?, data=? WHERE key=?",
            (revision, touched, at, playing, encode(obj), key),
        )

    def create(self):
        key = secrets.token_urlsafe(32)
        with self.transaction() as db:
            now = self.clock()
            self._cleanup(db, now)
            if db.execute("SELECT count(*) FROM sessions").fetchone()[0] >= 256:
                raise ValueError("本机演示会话已满，请先清除旧会话")
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?,?)",
                (key, 0, now, self.timer(), 0, encode(fresh())),
            )
        return key

    def _get(self, db, key, now, *, replay=False):
        query = (
            "SELECT revision,touched,json_extract(data,'$.replay') AS replay FROM sessions WHERE key=?"
            if replay
            else "SELECT * FROM sessions WHERE key=?"
        )
        row = db.execute(query, (key,)).fetchone()
        if row is None:
            raise Gone
        if row["touched"] <= now - KEEP_SECONDS:
            db.execute("DELETE FROM sessions WHERE key=?", (key,))
            db.commit()
            raise Gone
        return row

    def _tick(self, db, row, at):
        state = json.loads(row["data"])
        room = state["bedroom"]
        elapsed = max(0, round(at * MICROS) - round(row["updated"] * MICROS))
        total = state.pop("_micros", 0) + room["speed"] * elapsed
        amount, remainder = divmod(total, MICROS)
        if amount:
            # All scenarios finish within one simulated hour.
            simulation.advance(room, min(7200, amount))
            self._put(db, row["key"], row["revision"], state, at, row["touched"], remainder)
        return state, remainder

    def tick(self):
        with self.transaction() as db:
            now = self.clock()
            if now >= self.next_cleanup:
                self._cleanup(db, now)
            at = self.timer()
            for row in db.execute("SELECT * FROM sessions WHERE playing=1").fetchall():
                self._tick(db, row, at)

    def research(self, key, *, replay=False):
        # A demo must not deserialise the bedroom or advance its clock. The
        # background service_actions loop owns the timer when that view is closed.
        query = "SELECT revision, json_extract(data,'$.replay')" if replay else "SELECT revision, NULL"
        url = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(url, timeout=8, uri=True)) as db:
            row = db.execute(
                query + " FROM sessions WHERE key=? AND touched>?",
                (key, self.clock() - KEEP_SECONDS),
            ).fetchone()
        if row is None:
            raise Gone
        return ({"replay": json.loads(row[1])} if row[1] else {}), row[0]

    def read(self, key, screen="bedroom"):
        if screen not in ("bedroom", "graph"):
            state, revision = self.research(key, replay=screen in ("study", "replay", "watch-graph"))
            return render(state, screen, revision)
        with self.transaction() as db:
            row = self._get(db, key, self.clock())
            state, _ = self._tick(db, row, self.timer())
        return render(state, screen, row["revision"])

    def perform(self, key, screen, revision, action, payload):
        with self.transaction() as db:
            now = self.clock()
            row = self._get(db, key, now, replay=screen != "bedroom")
            if type(revision) is not int or row["revision"] != revision:
                raise StaleRequest
            if action == "wipe":
                db.execute("DELETE FROM sessions WHERE key=?", (key,))
                return {"removed": True}
            if screen != "bedroom":
                state = {"replay": json.loads(row["replay"])} if row["replay"] else {}
                reduce_action(state, screen, action, payload)
                result = render(state, screen, revision + 1)
                db.execute(
                    "UPDATE sessions SET revision=?, touched=?, data=json_set(data,'$.replay',json(?)) WHERE key=?",
                    (revision + 1, now, encode(state["replay"]), key),
                )
                return result
            at = self.timer()
            state, remainder = self._tick(db, row, at)
            try:
                reduce_action(state, screen, action, payload)
                result = render(state, screen, revision + 1)
            except ValueError:
                # Only the tick has reached SQLite. A rejected user action
                # must not roll back expiry or persist its own partial changes.
                db.commit()
                raise
            self._put(db, key, revision + 1, state, at, now, remainder)
        return result

    def export(self, key, *, screen=None, revision=None):
        """A read-only snapshot. A replay download must never run a bedroom tick."""
        if screen not in (None, "bedroom", "replay"):
            raise ValueError("请选择受支持的记录范围")
        if revision is not None and type(revision) is not int:
            raise ValueError("场景版本无效")
        # Read the cursor and its revision atomically. A focused export
        # cannot even deserialize the other simulation.
        source = {
            None: "data",
            "bedroom": "json_extract(data,'$.bedroom')",
            "replay": "json_extract(data,'$.replay')",
        }[screen]
        url = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(url, timeout=8, uri=True)) as db:
            row = db.execute(
                f"SELECT revision, {source} FROM sessions WHERE key=? AND touched>?",
                (key, self.clock() - KEEP_SECONDS),
            ).fetchone()
        if row is None:
            raise Gone
        if revision is not None and revision != row[0]:
            raise StaleRequest
        raw = json.loads(row[1]) if row[1] else None
        data = raw if screen is None else {screen: raw}
        result = {}
        if "bedroom" in data:
            result["bedroom"] = data["bedroom"]
        if "replay" in data:
            result["replay"] = replay_record.project(data["replay"] or watching.new_state())
        return {
            "format": "omnispace-local/v2",
            "revision": row[0],
            "simulated": True,
            "purpose": "local_review",
            "state": result,
        }
