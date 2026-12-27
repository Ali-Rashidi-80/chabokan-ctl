"""Repository root detection for both installed CLI and source-tree layouts."""

from __future__ import annotations

import os
from pathlib import Path


def _find_project_manifest(start_dir: Path) -> Path | None:
    chain = [start_dir, *start_dir.parents]
    for parent in chain:
        if (parent / "chabokan.project.yaml").is_file():
            return parent
    for parent in chain:
        if (parent / "chabokan.project.example.yaml").is_file():
            return parent
    return None


def detect_repo_root(start: Path | None = None) -> Path:
    """Resolve the active project root (CHABOKAN_REPO_ROOT -> cwd -> module tree).

    When ``start`` is explicitly supplied outside the installed ``chabokan_ctl``
    package, search ``start`` first so tests can override detection directly.
    """
    env_root = os.environ.get("CHABOKAN_REPO_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if candidate.is_dir():
            return candidate

    pkg_dir = Path(__file__).resolve().parent
    here = (start or Path(__file__)).resolve()
    if here.is_file():
        here = here.parent

    if start is not None and pkg_dir not in (here, *here.parents):
        found = _find_project_manifest(here)
        if found is not None:
            return found

    cwd = Path.cwd().resolve()
    cwd_found = _find_project_manifest(cwd)
    if cwd_found is not None:
        return cwd_found

    # Only traverse upward from this module when cwd itself lives inside that project tree.
    module_found = _find_project_manifest(here)
    if module_found is not None:
        try:
            in_module_tree = cwd == module_found or module_found in cwd.parents
        except OSError:
            in_module_tree = False
        if in_module_tree:
            return module_found

    if start is None:
        return cwd

    # Fallback: scripts/chabokan_ctl -> repo; packages/.../src/chabokan_ctl -> repo
    for n in (2, 3, 4):
        if len(here.parents) >= n:
            return here.parents[n - 1]
    return here
