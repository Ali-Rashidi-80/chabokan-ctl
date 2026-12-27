"""Restart policy after FTP sync — ignore metadata-only uploads."""

from __future__ import annotations

from pathlib import PurePosixPath

METADATA_BASENAMES = frozenset(
    {
        "PACKAGE.txt",
        ".chabokan-deploy-manifest.json",
    }
)


def is_metadata_path(path: str) -> bool:
    name = PurePosixPath(path.replace("\\", "/")).name
    return name in METADATA_BASENAMES


def content_upload_paths(uploaded_paths: list[str] | tuple[str, ...] | None) -> list[str]:
    if not uploaded_paths:
        return []
    return [p for p in uploaded_paths if not is_metadata_path(p)]


def should_restart_after_ftp(
    *,
    uploaded_files: int | None = None,
    uploaded_paths: list[str] | tuple[str, ...] | None = None,
    orphans_removed: int = 0,
    cleaned_entries: int = 0,
    force_restart: bool = False,
) -> bool:
    """Restart only when remote *content* changed or operator forced restart.

    Metadata-only uploads (PACKAGE.txt, deploy manifest) never trigger restart.
    Legacy callers may pass ``uploaded_files`` alone; prefer ``uploaded_paths``.
    """
    if force_restart:
        return True
    if orphans_removed > 0 or cleaned_entries > 0:
        return True
    if uploaded_paths is not None:
        return len(content_upload_paths(uploaded_paths)) > 0
    # Legacy: unknown paths — treat count as content (safe for old call sites
    # that only counted real uploads after PACKAGE skip).
    return int(uploaded_files or 0) > 0


def restart_skip_reason(
    *,
    uploaded_paths: list[str] | tuple[str, ...] | None = None,
    orphans_removed: int = 0,
    cleaned_entries: int = 0,
    force_restart: bool = False,
) -> str | None:
    """Return a short reason when restart is skipped, else None."""
    if force_restart or orphans_removed or cleaned_entries:
        return None
    if uploaded_paths is None:
        return None
    content = content_upload_paths(uploaded_paths)
    if content:
        return None
    if uploaded_paths:
        return "metadata_only"
    return "no_ftp_changes"
