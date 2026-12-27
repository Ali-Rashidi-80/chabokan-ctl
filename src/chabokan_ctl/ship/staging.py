from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from ..core.config import REPO_ROOT, get_project_config

_GENERIC_SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        "target",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "logs",
        "backups",
        "uploads",
        "dist",
        "build",
        "coverage",
        "htmlcov",
        "playwright-report",
        "test-results",
        "graphify-out",
        ".qa-audit-logs",
        ".agents",
        ".agent",
        ".cursor",
        ".next",
        ".nuxt",
        ".turbo",
    }
)


def _find_powershell() -> str | None:
    if os.name == "nt":
        return shutil.which("powershell") or shutil.which("pwsh")
    return shutil.which("pwsh") or shutil.which("powershell")


def _copy_generic_tree(src_root: Path, dst_root: Path) -> None:
    for current, dirs, files in os.walk(src_root):
        cur_path = Path(current)
        dirs[:] = [d for d in dirs if d not in _GENERIC_SKIP_DIR_NAMES and not d.startswith(".env")]
        rel_dir = cur_path.relative_to(src_root)
        target_dir = dst_root / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if (fname == ".env" or fname.startswith(".env.")) and not fname.endswith(".example"):
                continue
            if fname.endswith((".pyc", ".pyo")):
                continue
            shutil.copy2(cur_path / fname, target_dir / fname)


def _run_subprocess(cmd: list[str], *, service: str) -> None:
    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail_out = (proc.stdout or "")[-2000:]
        tail_err = (proc.stderr or "")[-2000:]
        raise RuntimeError(
            f"staging failed for {service} (exit {proc.returncode}).\n"
            f"--- stdout (tail) ---\n{tail_out}\n"
            f"--- stderr (tail) ---\n{tail_err}"
        )


def stage_service(service: str, stamp: str | None = None) -> Path:
    """Stage deploy bundle cleanly across Windows, Linux, and macOS repos."""
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    out = REPO_ROOT / "dist" / "chabokan" / f"_stage-{stamp}" / service
    out.parent.mkdir(parents=True, exist_ok=True)

    project = get_project_config()
    svc_spec = next((s for s in project.services if s.key == service), None)

    ps_script = REPO_ROOT / "scripts" / "chabokan-package.ps1"
    ps_bin = _find_powershell()
    sh_script = REPO_ROOT / "scripts" / "chabokan-package.sh"

    if ps_script.is_file() and ps_bin:
        _run_subprocess(
            [
                ps_bin,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps_script),
                "-Service",
                service,
                "-NoZip",
                "-StageDir",
                str(out),
            ],
            service=service,
        )
    elif sh_script.is_file():
        _run_subprocess(["sh", str(sh_script), service, str(out)], service=service)
    elif svc_spec and svc_spec.stage_command:
        tokens = shlex.split(
            svc_spec.stage_command.replace("{service}", service).replace("{stage_dir}", str(out))
        )
        _run_subprocess(tokens, service=service)
    else:
        src_rel = svc_spec.source_dir if (svc_spec and svc_spec.source_dir) else "."
        src_dir = (REPO_ROOT / src_rel).resolve()
        if not src_dir.is_dir():
            raise FileNotFoundError(
                f"Cannot stage '{service}': neither {ps_script} nor source_dir {src_dir} exists."
            )
        _copy_generic_tree(src_dir, out)

    if not out.is_dir() or not any(out.iterdir()):
        raise RuntimeError(
            f"stage directory empty: {out}\n"
            f"Packager exited 0 but produced no files — check staging allowlist / "
            f"build output for '{service}'."
        )
    return out


def stage_all(stamp: str | None = None) -> dict[str, Path]:
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    keys = get_project_config().service_keys() or ("api", "web")
    return {key: stage_service(key, stamp=stamp) for key in keys}


def cleanup_stage(stage_root: Path) -> None:
    if stage_root.is_dir():
        shutil.rmtree(stage_root, ignore_errors=True)
