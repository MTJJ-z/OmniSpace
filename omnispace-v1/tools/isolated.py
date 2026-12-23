"""Test-only launcher for a new loopback HA Core and fresh anonymous MQTT broker."""

from __future__ import annotations

import os
import secrets
import shutil
import sys
import tempfile
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT.parent / "ha-dev/examples/first_room"
GUARD = ROOT / "tools/offline"


def require_lab():
    if not __debug__ or sys.platform != "linux":
        raise RuntimeError("需要启用断言的 Linux Python")
    module = sys.modules.get("sitecustomize")
    if (
        not getattr(module, "OMNI_LOOPBACK", False)
        or Path(module.__file__).resolve() != GUARD / "sitecustomize.py"
        or Path(os.environ.get("PYTHONPATH", "")).resolve() != GUARD
    ):
        raise RuntimeError('先启用仅回环的实验保护，PYTHONPATH="$PWD/tools/offline"')
    if not shutil.which("mosquitto"):
        raise RuntimeError("缺少 Mosquitto")
    if not (HERE / "verify_core.py").is_file():
        raise RuntimeError("请从包括 ha-dev 的完整工作树运行隔离实验")


@contextmanager
def local_broker(lab, port, folder):
    with ExitStack() as child:

        def start():
            child.enter_context(lab.process(["mosquitto", "-c", "mosquitto.conf"], port, folder))

        @contextmanager
        def outage():
            # This stack contains only the child process created in this lab.
            child.close()
            try:
                yield
            finally:
                start()

        start()
        yield outage


@contextmanager
def disposable(rule=None):
    require_lab()
    sys.path.insert(0, str(HERE))
    import verify_core as lab

    assert lab.HOST == "127.0.0.1" and Path(lab.__file__).resolve() == HERE / "verify_core.py"
    with tempfile.TemporaryDirectory(prefix="omnispace-lab-") as name:
        folder = Path(name)
        # Drop inherited account variables. The lab never reads an existing HA profile.
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in {
                "PATH",
                "VIRTUAL_ENV",
                "LANG",
                "LC_ALL",
                "LD_LIBRARY_PATH",
                "PYTHONPATH",
                "TMPDIR",
                "TZ",
            }
        }
        env.update(HOME=name, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        with patch.dict(os.environ, env, clear=True):
            broker = lab.free_port()
            (folder / "mosquitto.conf").write_text(
                f"listener {broker} {lab.HOST}\nallow_anonymous true\npersistence false\n"
                + ("log_type subscribe\n" if rule == "gateway" else "")
            )
            with local_broker(lab, broker, folder) as outage:
                port = lab.free_port()
                config = f"""homeassistant:
  name: OmniSpace Lab
  latitude: 0
  longitude: 0
  elevation: 0
  unit_system: metric
  time_zone: UTC
  country: CN
http:
  server_host: 127.0.0.1
  server_port: {port}
frontend:
automation: !include automations.yaml
"""
                core = Core(lab, folder, broker, port)
                component = lab.COMPONENT
                if rule == "gateway":
                    from .cyd_host import COMPONENT, COMPONENT_SHA, check_sources

                    check_sources(COMPONENT, COMPONENT_SHA)
                    component = COMPONENT
                    core.gateway_lab = True
                    core.broker_outage = outage
                else:
                    config += "quanyu_zhilian:\n"
                if rule == "bed":
                    config += "omni_trial:\n"
                    core.trial = secrets.token_hex(12)
                    os.environ.update(
                        OMNI_TRIAL_ROOT=str(folder),
                        OMNI_TRIAL_ID=core.trial,
                        OMNI_TRIAL_BROKER=str(broker),
                    )
                    unit = folder / "custom_components/omni_trial"
                    unit.mkdir(parents=True)
                    sources = ROOT / "tools/bed_trial"
                    for name in ("__init__.py", "gate.py", "manifest.json", "services.yaml"):
                        shutil.copy2(sources / name, unit / name)
                (folder / "configuration.yaml").write_text(config)
                if rule in (None, "bed", "gateway"):
                    (folder / "automations.yaml").write_text("[]\n")
                elif rule == "air":
                    shutil.copy(HERE / "air.yaml", folder / "automations.yaml")
                else:
                    raise ValueError("实验规则无效")
                target = folder / "custom_components/quanyu_zhilian"
                shutil.copytree(
                    component,
                    target,
                    ignore=shutil.ignore_patterns("__pycache__", "*.blend*", "*.glb"),
                )
                if core.gateway_lab:
                    check_sources(target, COMPONENT_SHA)
                yield core


def confirm_loopback(ha, port):
    """A fresh Core will revert unconfirmed HTTP settings after five minutes."""
    config = ha.call("http/config")
    pending = config["pending"]
    active = config["active_config_type"]
    current = pending if active == "pending" else config["stable"]
    if (
        active not in ("pending", "stable")
        or not current
        or current.get("server_host") != ["127.0.0.1"]
        or current.get("server_port") != port
        or current.get("error") is not None
        or bool(pending) != (active == "pending")
    ):
        raise RuntimeError("实验监听不符合临时回环配置")
    if pending:
        ha.call("http/config/promote")
        config = ha.call("http/config")
        if config["pending"] or config["revert_at"] or config["stable"] != current:
            raise RuntimeError("临时回环配置尚未确认")
    return active


class Core:
    def __init__(self, lab, folder, broker, port):
        self.lab = lab
        self.folder = folder
        self.broker = broker
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._token = None
        self.trial = None
        self.gateway_lab = False
        self.loopback_checks = []

    @contextmanager
    def running(self):
        lab = self.lab
        cmd = [sys.executable, "-m", "homeassistant", "-c", str(self.folder), "--skip-pip"]
        with lab.process(cmd, self.port, self.folder):
            lab.wait(lambda: lab.requests.get(self.base + "/api/onboarding", timeout=5).ok, 45)
            if self._token is None:
                user = lab.post(
                    self.base + "/api/onboarding/users",
                    client_id=self.base + "/",
                    name="Lab",
                    username="lab",
                    password=secrets.token_hex(18),
                    language="zh-Hans",
                )
                self._token = lab.authorize(self.base, user["auth_code"])
            with closing(self.client()) as ha:
                lab.wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
                if self.trial or self.gateway_lab:
                    self.loopback_checks.append(confirm_loopback(ha, self.port))
                yield ha

    def client(self):
        return self.lab.HA(self.base, self._token)

    def new_reader(self, ha):
        """A short-lived HA system-read-only identity local to this disposable lab."""
        login = self.base + "/auth/login_flow"
        name = "reader-" + secrets.token_hex(5)
        password = secrets.token_hex(18)
        groups = ["system-read-only"]
        user = ha.call("config/auth/create", name="Read only", group_ids=groups, local_only=True)[
            "user"
        ]
        assert user["group_ids"] == groups and user["local_only"] and not user["is_owner"]
        ha.call(
            "config/auth_provider/homeassistant/create",
            user_id=user["id"],
            username=name,
            password=password,
        )
        flow = self.lab.post(
            login,
            client_id=self.base + "/",
            handler=["homeassistant", None],
            redirect_uri=self.base + "/?auth_callback=1",
        )
        result = self.lab.post(
            login + "/" + flow["flow_id"], client_id=self.base + "/", username=name, password=password
        )
        token = self.lab.authorize(self.base, result["result"])
        with closing(self.lab.HA(self.base, token)) as reader:
            me = reader.call("auth/current_user")
            assert not me["is_admin"] and not me["is_owner"] and me["id"] == user["id"]
        return lambda: self.lab.HA(self.base, token)

    def setup_air(self, ha, air):
        import air_lab

        air_lab.lab = self.lab
        return air_lab.configure(ha, self.base, self._token, self.broker, air)

    def setup_mqtt(self):
        url = self.base + "/api/config/config_entries/flow"
        flow = self.lab.post(url, self._token, handler="mqtt")
        result = self.lab.post(
            url + "/" + flow["flow_id"],
            self._token,
            broker=self.lab.HOST,
            port=self.broker,
            protocol="3.1.1",
            other_settings={"set_ca_cert": "off", "set_client_cert": False, "transport": "tcp"},
        )
        assert result["type"] == "create_entry"

    def warnings(self):
        # Only retain component names. Never include request contents or authentication.
        lines = (self.folder / "lab.log").read_text(errors="replace").splitlines()
        return sorted(
            {
                s.split("[", 1)[-1].split("]", 1)[0]
                for s in lines
                if " ERROR " in s and "[homeassistant." in s
            }
        )
