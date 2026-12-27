"""Pytest configuration for chabokan-ctl tests (Windows symlink teardown guard)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Avoid WinError 448 teardown crashes on untrusted symlinks/junctions on Windows."""
    if sys.platform == "win32":
        import _pytest.pathlib as _p_pathlib
        import _pytest.tmpdir as _p_tmpdir

        _orig_cleanup: Any = _p_pathlib.cleanup_dead_symlinks

        def _safe_cleanup_dead_symlinks(root: Path) -> None:
            try:
                _orig_cleanup(root)
            except OSError as exc:
                if getattr(exc, "winerror", None) != 448:
                    raise
                for entry in root.iterdir():
                    try:
                        if entry.is_symlink() and not entry.resolve().exists():
                            entry.unlink()
                    except OSError as inner_exc:
                        if getattr(inner_exc, "winerror", None) != 448:
                            raise

        _p_pathlib.cleanup_dead_symlinks = _safe_cleanup_dead_symlinks
        _p_tmpdir.cleanup_dead_symlinks = _safe_cleanup_dead_symlinks
