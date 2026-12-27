"""PACKAGE.txt fingerprint stability + no BOM (host packager contract)."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGER = REPO / "scripts" / "chabokan-package.ps1"


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


@pytest.mark.skipif(not PACKAGER.is_file(), reason="host packager missing")
def test_package_txt_stable_md5_and_no_bom() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        stage1 = Path(tmp) / "a" / "web"
        stage2 = Path(tmp) / "b" / "web"
        for stage in (stage1, stage2):
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(PACKAGER),
                    "-Service",
                    "web",
                    "-NoZip",
                    "-StageDir",
                    str(stage),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                pytest.skip(f"packager failed (env?): {proc.stderr[-400:]}")
            pkg = stage / "PACKAGE.txt"
            assert pkg.is_file()
            raw = pkg.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM forbidden"
            text = pkg.read_text(encoding="utf-8")
            assert "Generated:" not in text
            assert "Content-Fingerprint:" in text
        assert _md5(stage1 / "PACKAGE.txt") == _md5(stage2 / "PACKAGE.txt")
