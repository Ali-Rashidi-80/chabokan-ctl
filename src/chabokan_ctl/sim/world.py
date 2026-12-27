"""Ultra-realistic offline Chabokan world — no production network/FTP.

Used by ``test_cli_full_simulation.py`` to exercise every CLI surface.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from chabokan_ctl.core.config import (
    FtpTarget,
    ServiceTarget,
    load_project_config,
)
from chabokan_ctl.core.credentials import BootstrapCredentials
from chabokan_ctl.ftp.ftp_client import FileFingerprint, RemoteIndexEntry, UploadStats
from chabokan_ctl.health.health import HealthResult
from chabokan_ctl.logs.file_logs import FileLogPullResult
from chabokan_ctl.logs.logs_analysis import PredeployAudit

READY_API_LOG = (
    "INFO:     Uvicorn running on http://0.0.0.0:8000\n"
    "INFO:     Application startup complete\n"
    "2026-08-07 12:00:00,000 - WARNING - Slow request GET /api/v1/sync/files\n"
)

READY_WEB_LOG = (
    "Dockerfile is building please wait\n"
    "1#1: start worker process 88\n"
    '203.0.113.10 - - [07/Aug/2026:12:32:42 +0000] "GET / HTTP/1.1" 200 13989\n'
    "/docker-entrypoint.sh: Configuration complete; ready for start up\n"
)


@dataclass
class SimWorld:
    """Mutable simulation state shared across fake clients."""

    root: Path
    env_file: Path
    actions: list[tuple[str, str]] = field(default_factory=list)
    uploads: list[str] = field(default_factory=list)
    restarts: list[str] = field(default_factory=list)
    subprocess_calls: list[list[str]] = field(default_factory=list)
    force_upload_changes: bool = True

    def ns(self, **kwargs: Any) -> SimpleNamespace:
        base = {
            "env_file": str(self.env_file),
            "plain": True,
            "json_mode": False,
            "verbose": False,
            "gui": False,
        }
        base.update(kwargs)
        return SimpleNamespace(**base)


class FakeApiClient:
    def __init__(self, world: SimWorld, *args: Any, **kwargs: Any) -> None:
        self.world = world
        self.token = "sim-token"

    def account_info(self) -> dict[str, Any]:
        return {"email": "sim@example.test", "id": 1}

    def list_wallets(self) -> list[dict[str, Any]]:
        return [{"name": "اصلی", "amount": 1_500_000}]

    def list_services(self) -> list[dict[str, Any]]:
        return [
            {
                "main_name": "sim-api",
                "status": "on",
                "ram": 1.65,
                "cpu": 0.65,
                "disk": 7.0,
                "checkout_price": 747,
                "checkout_type": "hourly",
                "platform": {"name": "docker"},
            },
            {
                "main_name": "sim-web",
                "status": "on",
                "ram": 0.4,
                "cpu": 0.15,
                "disk": 1.0,
                "checkout_price": 251,
                "checkout_type": "hourly",
                "platform": {"name": "docker"},
            },
            {
                "main_name": "sim-redis",
                "status": "on",
                "ram": 0.15,
                "cpu": 0.15,
                "disk": 1.0,
                "checkout_price": 173,
                "checkout_type": "hourly",
                "platform": {"name": "redis"},
            },
        ]

    def get_service(self, main_name: str) -> dict[str, Any] | None:
        for svc in self.list_services():
            if svc.get("main_name") == main_name:
                return svc
        return None

    def service_action(self, main_name: str, action: str) -> str:
        self.world.actions.append((main_name, action))
        if action == "logs":
            if "web" in main_name:
                return READY_WEB_LOG
            if "wp" in main_name:
                return (
                    "WordPress ready\n"
                    "WP_APP_PASSWORD=sim-app-pass-xxxx\n"
                    "WOO_CONSUMER_KEY=ck_sim_key\n"
                    "WOO_CONSUMER_SECRET=cs_sim_secret\n"
                )
            return READY_API_LOG
        if action == "restart":
            self.world.restarts.append(main_name)
        return '{"ok": true}'


class FakeFtpClient:
    def __init__(self, world: SimWorld, ftp: FtpTarget | None = None, *a: Any, **k: Any) -> None:
        self.world = world
        self.ftp = ftp

    def connect(self) -> None:
        return None

    def close(self) -> None:
        return None

    def __enter__(self) -> FakeFtpClient:
        self.connect()
        return self

    def __exit__(self, *exc: Any) -> bool:
        self.close()
        return False

    def test_list(self) -> list[str]:
        return ["app", "logs", "PACKAGE.txt"]

    def collect_local_manifest(self, *a: Any, **k: Any) -> dict[str, FileFingerprint]:
        return {
            "app/main.py": FileFingerprint(size=12, mtime=1, md5="aaa"),
            "PACKAGE.txt": FileFingerprint(size=4, mtime=1, md5="bbb"),
        }

    def upload_tree(self, *a: Any, **k: Any) -> UploadStats:
        if self.world.force_upload_changes:
            self.world.uploads.append("app/main.py")
            return UploadStats(
                files=1,
                bytes=12,
                skipped=1,
                hash_verified=1,
                uploaded_paths=["app/main.py"],
                proven_paths=["app/main.py", "PACKAGE.txt"],
            )
        return UploadStats(
            files=0,
            bytes=0,
            skipped=2,
            hash_verified=2,
            uploaded_paths=[],
            proven_paths=["app/main.py", "PACKAGE.txt"],
        )

    def fetch_remote_manifest(self, *a: Any, **k: Any) -> dict[str, dict[str, object]]:
        return {
            "app/main.py": {"md5": "aaa", "size": 12},
            "PACKAGE.txt": {"md5": "bbb", "size": 4},
        }

    def verify_remote_manifest(self, *a: Any, **k: Any) -> tuple[list[str], list[str]]:
        return [], []

    def purge_orphans(self, *a: Any, **k: Any) -> int:
        return 0

    def clean_remote_root(self, *a: Any, **k: Any) -> int:
        return 0

    def clear_remote_manifest(self, *a: Any, **k: Any) -> bool:
        return True

    def store_remote_manifest(self, *a: Any, **k: Any) -> None:
        return None

    def build_remote_index(self, *a: Any, **k: Any) -> dict[str, RemoteIndexEntry]:
        return {
            "app/main.py": RemoteIndexEntry(size=12, mtime=1),
            "PACKAGE.txt": RemoteIndexEntry(size=4, mtime=1),
        }

    def present_manifest_subset(
        self, manifest: dict[str, FileFingerprint]
    ) -> dict[str, FileFingerprint]:
        return dict(manifest)

    def upload_file(self, *a: Any, **k: Any) -> bool:
        remote = str(k.get("remote_path") or (a[1] if len(a) > 1 else "app/main.py"))
        self.world.uploads.append(remote)
        return True

    def index_remote_tree(self, *a: Any, **k: Any) -> dict[str, Any]:
        return self.build_remote_index()


def _fake_health(target: ServiceTarget) -> list[HealthResult]:
    url = (target.public_url or "https://sim.example").rstrip("/")
    if target.key == "api":
        return [
            HealthResult("API health", f"{url}/health", 200, True),
            HealthResult("API root", f"{url}/", 502, True, note="stealth"),
        ]
    return [
        HealthResult("Web health", f"{url}/health", 200, True),
        HealthResult("Web home", f"{url}/", 200, True),
    ]


def _fake_wait_health(*a: Any, **k: Any) -> tuple[bool, list[HealthResult]]:
    target = a[0] if a else k.get("target")
    assert target is not None
    return True, _fake_health(target)


def _fake_stage(world: SimWorld) -> Callable[[str], Path]:
    def stage(key: str) -> Path:
        stage_dir = world.root / "dist" / "stage" / key
        stage_dir.mkdir(parents=True, exist_ok=True)
        (stage_dir / "PACKAGE.txt").write_text("sim\n", encoding="utf-8")
        app = stage_dir / "app"
        app.mkdir(exist_ok=True)
        (app / "main.py").write_text("print('sim')\n", encoding="utf-8")
        return stage_dir

    return stage


def _fake_file_logs(target: ServiceTarget, **kwargs: Any) -> FileLogPullResult:
    local = Path(".")
    audit = PredeployAudit(
        raw=READY_API_LOG if target.key == "api" else READY_WEB_LOG,
        line_count=3,
        ready=True,
        issues=[],
        tail_preview="sim tail",
    )
    return FileLogPullResult(
        service_key=target.key,
        label=target.label,
        remote_dir="logs",
        local_dir=local,
        files=[],
        audit=audit,
        error=None,
    )


def _fake_subprocess(world: SimWorld) -> Callable[..., Any]:
    def run(cmd: list[str] | tuple[str, ...], **kwargs: Any) -> Any:
        world.subprocess_calls.append([str(x) for x in cmd])
        completed = MagicMock()
        completed.returncode = 0
        # panel-env script "writes" guide
        joined = " ".join(str(x) for x in cmd)
        if "gen-panel-env" in joined or "panel-env" in joined:
            out = world.root / "docs" / "private" / "panel-env.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("# sim panel env\n", encoding="utf-8")
        if "connectivity" in joined:
            print("=== Chabokan connectivity - Sim ===")
            print("  OK   API root HTTP 502 (stealth/edge expected)")
            print("  OK   API health HTTP 200")
            print("PASSED: 2  FAILED: 0")
        if "chabokan-package" in joined:
            print("Staged sim (offline)")
        return completed

    return run


def install_sim_world(monkeypatch: Any, tmp_path: Path, *, force_upload: bool = True) -> SimWorld:
    """Install isolated project + fake API/FTP/health/subprocess for offline CLI."""
    root = tmp_path
    root.mkdir(parents=True, exist_ok=True)
    yaml_text = """
name: sim
display_name: Simulation App
project_prefix: sim
services:
  api:
    label: FastAPI Backend
    service_name: sim-api
    public_url: https://api.sim.example
    stack: python-fastapi
    ftp_host: ftp.sim.example
    ftp_user: sim
    ftp_pass: secret
    ftp_remote_root: app
  web:
    label: React Frontend
    service_name: sim-web
    public_url: https://www.sim.example
    stack: nginx-static
    ftp_host: ftp.sim.example
    ftp_user: sim
    ftp_pass: secret
    ftp_remote_root: /
"""
    (root / "chabokan.project.yaml").write_text(yaml_text, encoding="utf-8")
    env_file = root / ".env.chabokan"
    env_file.write_text(
        "\n".join(
            [
                "CHABOKAN_API_TOKEN=sim-token-abcdefghijklmnopqrstuvwxyz",
                "CHABOKAN_API_SERVICE=sim-api",
                "CHABOKAN_WEB_SERVICE=sim-web",
                "CHABOKAN_WP_SERVICE=sim-wp",
                "CHABOKAN_API_URL=https://api.sim.example",
                "CHABOKAN_WEB_URL=https://www.sim.example",
                "CHABOKAN_API_FTP_HOST=ftp.sim.example",
                "CHABOKAN_API_FTP_USER=sim",
                "CHABOKAN_API_FTP_PASS=secret",
                "CHABOKAN_WEB_FTP_HOST=ftp.sim.example",
                "CHABOKAN_WEB_FTP_USER=sim",
                "CHABOKAN_WEB_FTP_PASS=secret",
                "CHABOKAN_HUB_API_URL=https://hub.sim.example/fa/api/v1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "docs" / "private").mkdir(parents=True, exist_ok=True)
    # Minimal env-hints template (cmd_env_hints reads REPO_ROOT template)
    example = root / ".env.chabokan.split.example"
    example.write_text(
        "## API\nCHABOKAN_API_TOKEN=\nCHABOKAN_API_URL=\n## WEB\nCHABOKAN_WEB_URL=\n",
        encoding="utf-8",
    )

    world = SimWorld(root=root, env_file=env_file, force_upload_changes=force_upload)

    for key in (
        "CHABOKAN_API_SERVICE",
        "CHABOKAN_WEB_SERVICE",
        "CHABOKAN_WP_SERVICE",
        "CHABOKAN_PROJECT_PREFIX",
        "CHABOKAN_PROJECT_DISPLAY",
        "CHABOKAN_API_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("CHABOKAN_GUI", "0")
    monkeypatch.setenv("CHABOKAN_HEADLESS", "1")
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("CHABOKAN_API_TOKEN", "sim-token-abcdefghijklmnopqrstuvwxyz")
    monkeypatch.setenv("CHABOKAN_WP_SERVICE", "sim-wp")

    cfg = load_project_config(repo_root=root)
    import chabokan_ctl.cli.app as app_mod
    import chabokan_ctl.cli.commands as commands
    import chabokan_ctl.core.config as config_mod
    import chabokan_ctl.ship.pipeline as pipeline

    monkeypatch.setattr(config_mod, "_project", cfg)
    monkeypatch.setattr(config_mod, "DEFAULT_ENV_FILE", env_file)
    monkeypatch.setattr(config_mod, "REPO_ROOT", root)
    monkeypatch.setattr(config_mod, "get_project_config", lambda: cfg)

    def _load_env(path: Path | None = None) -> dict[str, str]:
        data: dict[str, str] = {}
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            data[k.strip()] = v.strip()
        return data

    monkeypatch.setattr(config_mod, "load_env_file", _load_env)
    monkeypatch.setattr(commands, "load_env_file", _load_env)
    monkeypatch.setattr(commands, "DEFAULT_ENV_FILE", env_file)
    monkeypatch.setattr(commands, "REPO_ROOT", root)
    monkeypatch.setattr(commands, "get_project_config", lambda: cfg)
    monkeypatch.setattr(pipeline, "REPO_ROOT", root)
    monkeypatch.setattr(pipeline, "get_project_config", lambda: cfg)
    monkeypatch.setattr(app_mod, "get_project_config", lambda: cfg)
    monkeypatch.setattr(app_mod, "_load_env", lambda _c: None)

    def _api_factory(*a: Any, **k: Any) -> FakeApiClient:
        return FakeApiClient(world, *a, **k)

    def _ftp_factory(*a: Any, **k: Any) -> FakeFtpClient:
        ftp = a[0] if a else k.get("ftp")
        return FakeFtpClient(world, ftp)

    for mod in (commands, pipeline):
        monkeypatch.setattr(mod, "ChabokanApiClient", _api_factory)
        monkeypatch.setattr(mod, "FtpSyncClient", _ftp_factory)
        monkeypatch.setattr(mod, "stage_service", _fake_stage(world))
        monkeypatch.setattr(mod, "cleanup_stage", lambda _p: None)

    monkeypatch.setattr(commands, "check_service_health", _fake_health)
    monkeypatch.setattr(pipeline, "check_service_health", _fake_health)
    monkeypatch.setattr(pipeline, "wait_for_health", _fake_wait_health)

    monkeypatch.setattr(
        "chabokan_ctl.logs.file_logs.analyze_service_file_logs",
        _fake_file_logs,
    )
    # doctor imports inside function
    monkeypatch.setattr(
        commands,
        "fetch_remote_credentials",
        lambda name=None: BootstrapCredentials(
            wp_app_password="sim-app-pass-xxxx",
            woo_consumer_key="ck_sim_key",
            woo_consumer_secret="cs_sim_secret",
            admin_password="sim-admin",
        ),
    )

    monkeypatch.setattr(commands.subprocess, "run", _fake_subprocess(world))

    # env-hints reads REPO_ROOT / .env.chabokan.split.example — already created

    return world


def all_cmd_specs(world: SimWorld) -> list[tuple[str, Callable[[], int]]]:
    """Return (name, zero-arg runner) for every user-facing command."""
    from chabokan_ctl.cli import commands as cmd

    return [
        ("rtl-probe", lambda: cmd.cmd_rtl_probe(world.ns(json_out=False))),
        (
            "login",
            lambda: cmd.cmd_login(
                world.ns(token="sim-token-abcdefghijklmnopqrstuvwxyz", env_file=str(world.env_file))
            ),
        ),
        ("services-list", lambda: cmd.cmd_services_list(world.ns(project_only=True))),
        (
            "service-logs",
            lambda: cmd.cmd_service_action(
                world.ns(name="api", action="logs", tail=20, watch=False, interval=10)
            ),
        ),
        (
            "service-restart",
            lambda: cmd.cmd_service_action(
                world.ns(name="api", action="restart", tail=20, watch=False, interval=10)
            ),
        ),
        ("ftp-test", lambda: cmd.cmd_ftp_test(world.ns(service="all"))),
        (
            "ftp-sync-dry",
            lambda: cmd.cmd_ftp_sync(
                world.ns(
                    service="api",
                    dry_run=True,
                    clean=False,
                    force=False,
                    no_purge_orphans=False,
                )
            ),
        ),
        (
            "ftp-sync",
            lambda: cmd.cmd_ftp_sync(
                world.ns(
                    service="api",
                    dry_run=False,
                    clean=False,
                    force=False,
                    no_purge_orphans=False,
                )
            ),
        ),
        ("cost", lambda: cmd.cmd_cost(world.ns())),
        ("monitor", lambda: cmd.cmd_monitor(world.ns())),
        (
            "doctor",
            lambda: cmd.cmd_doctor(
                world.ns(service="all", source="hub", remote_dir=None, gui=False)
            ),
        ),
        (
            "file-logs",
            lambda: cmd.cmd_file_logs(world.ns(service="api", remote_dir=None, gui=False)),
        ),
        ("menu-headless", lambda: cmd.cmd_menu(world.ns(query="", plain=True, gui=False))),
        ("preflight", lambda: cmd.cmd_preflight(world.ns(service="all"))),
        ("stacks", lambda: cmd.cmd_stacks(world.ns(coverage=False))),
        ("predeploy-audit", lambda: cmd.cmd_predeploy_audit(world.ns(service="all"))),
        (
            "ship",
            lambda: cmd.cmd_ship(
                world.ns(
                    service="all",
                    clean=False,
                    force=False,
                    force_restart=False,
                    no_purge_orphans=False,
                    no_wait=True,
                    wait_timeout=30,
                    no_health_wait=True,
                    health_timeout=30,
                    no_connectivity=True,
                    preflight=False,
                    relay_api=False,
                    no_relay_auto=True,
                    gui=False,
                )
            ),
        ),
        (
            "deploy",
            lambda: cmd.cmd_deploy(
                world.ns(
                    service="api",
                    dry_run=False,
                    clean=False,
                    force=False,
                    force_restart=False,
                    no_purge_orphans=False,
                    skip_restart=False,
                    wait=False,
                    wait_timeout=30,
                )
            ),
        ),
        ("status", lambda: cmd.cmd_status(world.ns())),
        ("env-hints", lambda: cmd.cmd_env_hints(world.ns(section=None))),
        ("panel-env", lambda: cmd.cmd_panel_env(world.ns())),
        (
            "credentials-fetch",
            lambda: cmd.cmd_credentials_fetch(world.ns(name="sim-wp", show_secrets=False)),
        ),
        ("connectivity", lambda: cmd.cmd_connectivity(world.ns())),
        ("package", lambda: cmd.cmd_package(world.ns(service="api", no_zip=True))),
        (
            "ship-via-main",
            lambda: _run_main_ship(world),
        ),
    ]


def _run_main_ship(world: SimWorld) -> int:
    from chabokan_ctl.cli.app import main

    return main(
        [
            "--no-gui",
            "ship",
            "api",
            "--no-wait",
            "--no-health-wait",
            "--no-connectivity",
        ]
    )
