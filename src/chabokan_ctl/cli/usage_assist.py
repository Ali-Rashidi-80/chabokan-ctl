"""Intelligent CLI usage guidance for Chabokan CTL.

Recovers common user mistakes (bare flags, typos, wrong positionals),
surfaces bilingual advice, and never relies on stack traces for usage errors.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Any

logger = logging.getLogger(__name__)

# ── Catalog ──────────────────────────────────────────────────────────────────

ROOT_COMMANDS: frozenset[str] = frozenset(
    {
        "login",
        "service",
        "deploy",
        "ship",
        "preflight",
        "stacks",
        "predeploy-audit",
        "cost",
        "monitor",
        "doctor",
        "file-logs",
        "menu",
        "env-hints",
        "panel-env",
        "status",
        "connectivity",
        "rtl-probe",
        "package",
        "services",
        "domain",
        "vps",
        "coupon",
        "deploy-api",
        "ftp",
        "credentials",
    }
)

GROUP_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "services": frozenset({"list", "resize"}),
    "domain": frozenset({"connect", "remove"}),
    "vps": frozenset(
        {
            "list",
            "providers",
            "locations",
            "plans",
            "os",
            "os-versions",
            "name-check",
            "create",
            "action",
            "change-wallet",
        }
    ),
    "coupon": frozenset({"check"}),
    "ftp": frozenset({"test", "sync"}),
    "credentials": frozenset({"fetch"}),
}

SERVICE_KEYS: frozenset[str] = frozenset({"all", "api", "web", "wp"})


def _known_service_keys() -> frozenset[str]:
    try:
        from ..core.config import get_project_config

        keys = set(get_project_config().service_keys())
    except Exception:
        keys = set()
    return frozenset(SERVICE_KEYS | keys | {"all"})


SERVICE_ACTIONS: frozenset[str] = frozenset({"start", "stop", "restart", "logs"})

# Flags accepted per command path (space-joined for groups).
COMMAND_FLAGS: dict[str, frozenset[str]] = {
    "login": frozenset({"token", "t"}),
    "service": frozenset({"tail", "watch", "interval"}),
    "deploy": frozenset(
        {
            "dry-run",
            "clean",
            "force",
            "force-restart",
            "no-purge-orphans",
            "skip-restart",
            "wait",
            "wait-timeout",
        }
    ),
    "ship": frozenset(
        {
            "clean",
            "force",
            "force-restart",
            "no-purge-orphans",
            "no-wait",
            "wait-timeout",
            "no-health-wait",
            "health-timeout",
            "no-connectivity",
            "preflight",
            "relay-api",
            "no-relay-auto",
        }
    ),
    "preflight": frozenset(),
    "stacks": frozenset({"coverage"}),
    "predeploy-audit": frozenset(),
    "doctor": frozenset({"source", "remote-dir"}),
    "file-logs": frozenset({"remote-dir"}),
    "menu": frozenset({"no-gui", "plain"}),
    "env-hints": frozenset({"section"}),
    "package": frozenset({"no-zip"}),
    "services list": frozenset({"project-only", "all"}),
    "ftp test": frozenset(),
    "ftp sync": frozenset({"dry-run", "clean", "force", "no-purge-orphans"}),
    "credentials fetch": frozenset({"show-secrets"}),
    "rtl-probe": frozenset({"json-out"}),
}

# Positionals that are valid "words" for a command (not flags).
COMMAND_POSITIONALS: dict[str, frozenset[str]] = {
    "ship": SERVICE_KEYS,
    "deploy": SERVICE_KEYS,
    "preflight": SERVICE_KEYS,
    "predeploy-audit": SERVICE_KEYS,
    "doctor": SERVICE_KEYS,
    "package": SERVICE_KEYS,
    "file-logs": SERVICE_KEYS,
    "ftp test": SERVICE_KEYS,
    "ftp sync": SERVICE_KEYS,
    "service": SERVICE_ACTIONS | SERVICE_KEYS,
    "credentials fetch": frozenset({"wp", "api", "web"}),
}

GLOBAL_FLAG_NAMES: frozenset[str] = frozenset(
    {
        "env-file",
        "plain",
        "json",
        "verbose",
        "rtl",
        "gui",
        "no-gui",
        "version",
        "help",
        "install-completion",
        "show-completion",
    }
)

GLOBAL_VALUE_OPTS: frozenset[str] = frozenset({"--env-file", "--rtl"})

_USAGE_EXC_NAMES: frozenset[str] = frozenset(
    {
        "UsageError",
        "NoSuchOption",
        "NoSuchCommand",
        "BadParameter",
        "MissingParameter",
        "BadOptionUsage",
        "BadArgumentUsage",
        "NoSuchArgument",
    }
)

_EXTRA_ARG_RE = re.compile(
    r"Got unexpected extra argument\(s\)\s*\((.+?)\)",
    re.IGNORECASE,
)
_NO_SUCH_OPTION_RE = re.compile(
    r"No such option:\s*(\S+)",
    re.IGNORECASE,
)
_NO_SUCH_COMMAND_RE = re.compile(
    r"No such command\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ArgvRewrite:
    """Result of normalizing bare flags / near-miss options."""

    argv: list[str]
    notices: tuple[str, ...] = ()
    changed: bool = False


@dataclass(frozen=True)
class UsageAdvice:
    """Structured bilingual guidance for a CLI usage mistake."""

    problem_fa: str
    problem_en: str
    suggestions: tuple[str, ...] = ()
    hints_fa: tuple[str, ...] = ()
    hints_en: tuple[str, ...] = ()
    help_cmds: tuple[str, ...] = ()
    original_argv: tuple[str, ...] = field(default_factory=tuple)


# ── Exception detection ──────────────────────────────────────────────────────


def is_usage_exception(exc: BaseException) -> bool:
    """True for Click/Typer usage errors (incl. typer's vendored click)."""
    if isinstance(exc, SystemExit | KeyboardInterrupt):
        return False
    name = type(exc).__name__
    if name in _USAGE_EXC_NAMES:
        return True
    mod = type(exc).__module__ or ""
    if name == "ClickException" and ("click.exceptions" in mod or "typer._click.exceptions" in mod):
        return True
    # Duck-type ClickException from any click fork
    if (
        name.endswith("Error")
        and hasattr(exc, "format_message")
        and hasattr(exc, "exit_code")
        and ("click" in mod or "typer" in mod)
    ):
        return name != "Abort"
    try:
        import rich_click

        if isinstance(exc, rich_click.ClickException):
            return type(exc).__name__ != "Abort"
    except ImportError as e:
        logger.debug("rich_click not installed: %s", e)
    try:
        import click

        if isinstance(exc, click.ClickException):
            return type(exc).__name__ != "Abort"
    except ImportError as e:
        logger.debug("click not installed: %s", e)
    return False


def usage_exception_message(exc: BaseException) -> str:
    fmt = getattr(exc, "format_message", None)
    if callable(fmt):
        try:
            return str(fmt()).strip()
        except (TypeError, ValueError, AttributeError) as e:
            logger.debug("format_message evaluation failed: %s", e)
    return str(exc).strip() or type(exc).__name__


# ── Argv parsing helpers ─────────────────────────────────────────────────────


def _flag_name(token: str) -> str | None:
    if token.startswith("--"):
        body = token[2:]
        if "=" in body:
            body = body.split("=", 1)[0]
        return body.lower() or None
    if token.startswith("-") and len(token) > 1 and not token[1:].isdigit():
        # short opt like -v / -t / -h
        body = token[1:]
        if "=" in body:
            body = body.split("=", 1)[0]
        return body.lower() or None
    return None


def _is_option_token(token: str) -> bool:
    return token.startswith("-") and token not in {"-", "--"}


def _normalize_bare(token: str) -> str:
    t = token.strip()
    if t.startswith("--"):
        return t[2:].split("=", 1)[0].lower()
    if t.startswith("-") and len(t) > 1:
        return t[1:].split("=", 1)[0].lower()
    return t.lower()


def resolve_command_path(argv: list[str]) -> tuple[str | None, int]:
    """Return (command_path, index_after_command) or (None, 0)."""
    i = 0
    n = len(argv)
    while i < n:
        tok = argv[i]
        if tok in GLOBAL_VALUE_OPTS:
            i += 2
            continue
        if tok.startswith("--env-file=") or tok.startswith("--rtl="):
            i += 1
            continue
        flag = _flag_name(tok)
        if flag and flag in GLOBAL_FLAG_NAMES:
            i += 1
            continue
        if _is_option_token(tok):
            i += 1
            continue
        break
    if i >= n:
        return None, i
    root = argv[i].lower()
    i += 1
    if root in GROUP_SUBCOMMANDS:
        if i < n and not _is_option_token(argv[i]):
            sub = argv[i].lower()
            if sub in GROUP_SUBCOMMANDS[root]:
                return f"{root} {sub}", i + 1
        return root, i
    return root, i


def flags_for_command(command_path: str | None) -> frozenset[str]:
    if not command_path:
        return GLOBAL_FLAG_NAMES
    known = COMMAND_FLAGS.get(command_path, frozenset())
    return frozenset(known | GLOBAL_FLAG_NAMES)


def positionals_for_command(command_path: str | None) -> frozenset[str]:
    if not command_path:
        return frozenset()
    if command_path == "service":
        return SERVICE_ACTIONS | _known_service_keys()
    if command_path in {
        "ship",
        "deploy",
        "preflight",
        "predeploy-audit",
        "doctor",
        "package",
        "file-logs",
        "ftp test",
        "ftp sync",
    }:
        return _known_service_keys()
    return COMMAND_POSITIONALS.get(command_path, frozenset())


def _close(word: str, choices: list[str] | frozenset[str], n: int = 3) -> list[str]:
    pool = sorted(choices)
    if not word or not pool:
        return []
    # Prefer high-confidence matches; fall back to looser for short words
    cutoff = 0.55 if len(word) > 3 else 0.7
    hits = get_close_matches(word, pool, n=n, cutoff=cutoff)
    if hits:
        return hits
    if len(word) <= 3:
        return get_close_matches(word, pool, n=n, cutoff=0.5)
    return []


# ── Rewrite / recover ────────────────────────────────────────────────────────


def prepare_argv(argv: list[str] | None) -> ArgvRewrite:
    """Normalize safe mistakes before Typer parses argv.

    Exact bare flag names (e.g. ``clean`` → ``--clean``) are rewritten.
    Never raises — malformed input is returned unchanged.
    """
    try:
        raw = list(argv) if argv is not None else list(sys.argv[1:])
    except Exception:
        return ArgvRewrite(argv=[], notices=(), changed=False)

    if not raw:
        return ArgvRewrite(argv=[], notices=(), changed=False)

    try:
        return _prepare_argv_impl(raw)
    except Exception:
        return ArgvRewrite(argv=list(raw), notices=(), changed=False)


def _prepare_argv_impl(raw: list[str]) -> ArgvRewrite:
    command_path, start = resolve_command_path(raw)
    if command_path is None:
        return ArgvRewrite(argv=list(raw), notices=(), changed=False)

    # Unknown root — leave for advice layer
    root = command_path.split()[0]
    if root not in ROOT_COMMANDS and root not in GROUP_SUBCOMMANDS:
        return ArgvRewrite(argv=list(raw), notices=(), changed=False)

    flags = flags_for_command(command_path)
    positionals = positionals_for_command(command_path)
    out = list(raw[:start])
    notices: list[str] = []
    i = start
    expect_value_for: str | None = None

    while i < len(raw):
        tok = raw[i]
        if expect_value_for is not None:
            out.append(tok)
            expect_value_for = None
            i += 1
            continue

        if _is_option_token(tok):
            name = _flag_name(tok) or ""
            # single-dash long lookalike: -clean → --clean
            if (
                tok.startswith("-")
                and not tok.startswith("--")
                and len(tok) > 2
                and name in flags
                and name not in {"v", "t", "h"}
            ):
                fixed = f"--{name}"
                out.append(fixed)
                notices.append(f"'{tok}' → '{fixed}' (long flags use --)")
                if name in {
                    "wait-timeout",
                    "health-timeout",
                    "tail",
                    "interval",
                    "source",
                    "remote-dir",
                    "section",
                    "token",
                    "env-file",
                    "rtl",
                }:
                    expect_value_for = name
                i += 1
                continue
            out.append(tok)
            if (
                name
                in {
                    "wait-timeout",
                    "health-timeout",
                    "tail",
                    "interval",
                    "source",
                    "remote-dir",
                    "section",
                    "token",
                    "env-file",
                    "rtl",
                }
                and "=" not in tok
            ):
                expect_value_for = name
            i += 1
            continue

        bare = tok.strip().lower()
        if not bare:
            i += 1
            continue

        # Exact bare flag (not a valid positional for this command)
        if bare in flags and bare not in positionals:
            fixed = f"--{bare}"
            out.append(fixed)
            notices.append(f"'{tok}' → '{fixed}' (this is a flag, use --{bare})")
            if bare in {
                "wait-timeout",
                "health-timeout",
                "tail",
                "interval",
                "source",
                "remote-dir",
                "section",
                "token",
            }:
                expect_value_for = bare
            i += 1
            continue

        out.append(tok)
        i += 1

    changed = out != raw
    return ArgvRewrite(
        argv=out,
        notices=tuple(notices),
        changed=changed,
    )


# ── Advice builders ──────────────────────────────────────────────────────────


def _format_suggested_cmd(argv: list[str]) -> str:
    body = " ".join(argv)
    if os.name == "nt":
        try:
            from ..core.paths import detect_repo_root

            if (detect_repo_root() / "scripts" / "chabokan.ps1").is_file():
                return f".\\scripts\\chabokan.ps1 {body}".rstrip()
        except (ImportError, OSError) as exc:
            logger.debug("Repo script detection failed in _format_suggested_cmd: %s", exc)
    return f"chabokan {body}".rstrip()


def _extra_tokens_from_message(message: str) -> list[str]:
    m = _EXTRA_ARG_RE.search(message or "")
    if not m:
        return []
    inner = m.group(1).strip()
    if not inner:
        return []
    return [p for p in re.split(r"[\s,]+", inner) if p]


def build_usage_advice(
    argv: list[str],
    *,
    message: str = "",
    exc: BaseException | None = None,
) -> UsageAdvice:
    """Build precise bilingual advice for a usage failure (never raises)."""
    try:
        return _build_usage_advice_impl(argv, message=message, exc=exc)
    except Exception:
        return UsageAdvice(
            problem_fa="Command usage error",
            problem_en="Command usage error",
            suggestions=(),
            hints_fa=("Try: chabokan --help or chabokan menu",),
            hints_en=("Try: chabokan --help or chabokan menu",),
            help_cmds=("chabokan --help", "chabokan menu"),
            original_argv=tuple(argv or ()),
        )


def _build_usage_advice_impl(
    argv: list[str],
    *,
    message: str = "",
    exc: BaseException | None = None,
) -> UsageAdvice:
    msg = (message or (usage_exception_message(exc) if exc else "")).strip()
    argv = list(argv or ())
    command_path, start = resolve_command_path(argv)
    flags = flags_for_command(command_path)
    positionals = positionals_for_command(command_path)
    suggestions: list[str] = []
    hints_fa: list[str] = []
    hints_en: list[str] = []
    help_cmds: list[str] = []

    # 1) Unexpected extra argument(s)
    extras = _extra_tokens_from_message(msg)
    if extras or "unexpected extra argument" in msg.lower():
        if not extras:
            # fallback: trailing non-option tokens after first positional
            extras = [t for t in argv[start + 1 :] if not _is_option_token(t)]
        fixed = list(argv)
        problem_bits_fa: list[str] = []
        problem_bits_en: list[str] = []
        for extra in extras:
            bare = _normalize_bare(extra)
            if bare in flags:
                # rewrite that token in a copy
                try:
                    idx = fixed.index(extra)
                    fixed[idx] = f"--{bare}"
                except ValueError:
                    # token may already be absent; append flag
                    fixed.append(f"--{bare}")
                problem_bits_fa.append(f"'{extra}' is a flag — write '--{bare}'")
                problem_bits_en.append(f"'{extra}' is a flag — write '--{bare}'")
            else:
                close_flags = _close(bare, flags)
                close_pos = _close(bare, positionals)
                if close_flags:
                    problem_bits_fa.append(f"'{extra}' looks like flag '--{close_flags[0]}'")
                    problem_bits_en.append(f"'{extra}' looks like flag '--{close_flags[0]}'")
                    cand = list(argv)
                    try:
                        cand[cand.index(extra)] = f"--{close_flags[0]}"
                    except ValueError:
                        cand.append(f"--{close_flags[0]}")
                    suggestions.append(_format_suggested_cmd(cand))
                elif close_pos:
                    problem_bits_fa.append(
                        f"'{extra}' is not a valid argument; did you mean '{close_pos[0]}'?"
                    )
                    problem_bits_en.append(
                        f"'{extra}' is not valid; did you mean '{close_pos[0]}'?"
                    )
                    cand = list(argv)
                    if extra in cand:
                        cand[cand.index(extra)] = close_pos[0]
                    suggestions.append(_format_suggested_cmd(cand))
                else:
                    problem_bits_fa.append(f"Unexpected extra argument: '{extra}'")
                    problem_bits_en.append(f"Unexpected extra argument: '{extra}'")

        if fixed != argv and any(_normalize_bare(e) in flags for e in extras):
            suggestions.insert(0, _format_suggested_cmd(fixed))

        if command_path:
            help_cmds.append(f"chabokan {command_path} --help")
            help_cmds.append(f"chabokan menu {command_path.split()[0]}")
        hints_fa.append("Flags start with -- (example: --clean --preflight).")
        hints_en.append("Flags start with -- (example: --clean --preflight).")
        hints_fa.append("Allowed services: all | api | web | wp")
        hints_en.append("Allowed services: all | api | web | wp")

        return UsageAdvice(
            problem_fa="; ".join(problem_bits_fa) or "Unexpected extra argument",
            problem_en="; ".join(problem_bits_en) or "Unexpected extra argument",
            suggestions=tuple(dict.fromkeys(suggestions)),
            hints_fa=tuple(hints_fa),
            hints_en=tuple(hints_en),
            help_cmds=tuple(dict.fromkeys(help_cmds)),
            original_argv=tuple(argv),
        )

    # 2) No such option
    m_opt = _NO_SUCH_OPTION_RE.search(msg)
    if m_opt or "no such option" in msg.lower():
        bad = m_opt.group(1) if m_opt else ""
        bare = _normalize_bare(bad) if bad else ""
        close = _close(bare, flags) if bare else []
        problem_fa = f"Unknown flag: '{bad or '?'}'"
        problem_en = f"Unknown option: '{bad or '?'}'"
        if close:
            cand = []
            for t in argv:
                if _normalize_bare(t) == bare and _is_option_token(t):
                    cand.append(f"--{close[0]}")
                else:
                    cand.append(t)
            suggestions.append(_format_suggested_cmd(cand))
            hints_fa.append(f"Did you mean '--{close[0]}'?")
            hints_en.append(f"Did you mean '--{close[0]}'?")
        if command_path:
            help_cmds.append(f"chabokan {command_path} --help")
        return UsageAdvice(
            problem_fa=problem_fa,
            problem_en=problem_en,
            suggestions=tuple(dict.fromkeys(suggestions)),
            hints_fa=tuple(hints_fa),
            hints_en=tuple(hints_en),
            help_cmds=tuple(dict.fromkeys(help_cmds)),
            original_argv=tuple(argv),
        )

    # 3) No such command / unknown root
    m_cmd = _NO_SUCH_COMMAND_RE.search(msg)
    unknown_cmd = m_cmd.group(1) if m_cmd else None
    if unknown_cmd is None and argv:
        root, _ = resolve_command_path(argv)
        if root and root.split()[0] not in ROOT_COMMANDS:
            unknown_cmd = root.split()[0]
    if unknown_cmd or "no such command" in msg.lower():
        bad = unknown_cmd or (argv[0] if argv else "?")
        close = _close(bad.lower(), ROOT_COMMANDS)
        problem_fa = f"Unknown command: '{bad}'"
        problem_en = f"Unknown command: '{bad}'"
        for c in close:
            rest = argv[1:] if argv and argv[0].lower() == bad.lower() else argv
            suggestions.append(_format_suggested_cmd([c, *rest]))
        hints_fa.append("Command list: chabokan --help  |  help menu: chabokan menu")
        hints_en.append("Command list: chabokan --help  |  guided menu: chabokan menu")
        help_cmds.extend(["chabokan --help", "chabokan menu"])
        return UsageAdvice(
            problem_fa=problem_fa,
            problem_en=problem_en,
            suggestions=tuple(dict.fromkeys(suggestions)),
            hints_fa=tuple(hints_fa),
            hints_en=tuple(hints_en),
            help_cmds=tuple(dict.fromkeys(help_cmds)),
            original_argv=tuple(argv),
        )

    # 4) Group missing / bad subcommand
    if command_path and command_path in GROUP_SUBCOMMANDS:
        # e.g. user typed `ftp` without subcommand, or bad sub
        subs = sorted(GROUP_SUBCOMMANDS[command_path])
        # look at token after group
        _, _idx = resolve_command_path(argv)
        bad_sub: str | None = None
        root = command_path
        # Re-parse: if path has no space, sub may be wrong
        if " " not in command_path:
            # find first non-global token after root
            i = 0
            while i < len(argv):
                if argv[i].lower() == root:
                    i += 1
                    break
                i += 1
            if i < len(argv) and not _is_option_token(argv[i]):
                cand_sub = argv[i].lower()
                if cand_sub not in GROUP_SUBCOMMANDS.get(root, frozenset()):
                    bad_sub = cand_sub
            close = _close(bad_sub or "", GROUP_SUBCOMMANDS.get(root, frozenset()))
            problem_fa = (
                f"Invalid subcommand for '{root}': '{bad_sub}'"
                if bad_sub
                else f"'{root}' requires a subcommand: {', '.join(subs)}"
            )
            problem_en = (
                f"Invalid subcommand for '{root}': '{bad_sub}'"
                if bad_sub
                else f"'{root}' needs a subcommand: {', '.join(subs)}"
            )
            for c in close or subs[:2]:
                rest = argv[i + 1 :] if bad_sub else argv[i:]
                suggestions.append(_format_suggested_cmd([root, c, *rest]))
            help_cmds.append(f"chabokan {root} --help")
            return UsageAdvice(
                problem_fa=problem_fa,
                problem_en=problem_en,
                suggestions=tuple(dict.fromkeys(suggestions)),
                hints_fa=("Example: chabokan ftp test  |  chabokan ftp sync",),
                hints_en=("Example: chabokan ftp test  |  chabokan ftp sync",),
                help_cmds=tuple(dict.fromkeys(help_cmds)),
                original_argv=tuple(argv),
            )

    # 5) Bad service / positional typo (soft — from remaining tokens)
    if command_path and positionals and start < len(argv):
        first_pos = None
        for t in argv[start:]:
            if not _is_option_token(t):
                first_pos = t
                break
        if first_pos and first_pos.lower() not in positionals:
            bare = first_pos.lower()
            # if it's an exact flag we already handle via rewrite; here advise
            if bare in flags:
                cand = [t for t in argv if t != first_pos]
                # insert --flag after command
                insert_at = start
                cand = cand[:insert_at] + [f"--{bare}"] + cand[insert_at:]
                return UsageAdvice(
                    problem_fa=(
                        f"'{first_pos}' is not a service; flag is '--{bare}' "
                        f"(default service: all)"
                    ),
                    problem_en=(
                        f"'{first_pos}' is not a service; it is flag '--{bare}' "
                        f"(default service: all)"
                    ),
                    suggestions=(_format_suggested_cmd(cand),),
                    hints_fa=("Services: all | api | web | wp",),
                    hints_en=("Services: all | api | web | wp",),
                    help_cmds=(f"chabokan {command_path} --help",),
                    original_argv=tuple(argv),
                )
            close = _close(bare, positionals)
            if close:
                cand = list(argv)
                if first_pos in cand:
                    cand[cand.index(first_pos)] = close[0]
                return UsageAdvice(
                    problem_fa=f"'{first_pos}' is invalid; did you mean '{close[0]}'?",
                    problem_en=f"Invalid value '{first_pos}'; did you mean '{close[0]}'?",
                    suggestions=(_format_suggested_cmd(cand),),
                    hints_fa=(f"Allowed values: {', '.join(sorted(positionals))}",),
                    hints_en=(f"Allowed: {', '.join(sorted(positionals))}",),
                    help_cmds=(f"chabokan {command_path} --help",),
                    original_argv=tuple(argv),
                )

    # 6) Generic fallback
    if command_path:
        help_cmds.append(f"chabokan {command_path} --help")
        help_cmds.append(f"chabokan menu {command_path.split()[0]}")
    else:
        help_cmds.extend(["chabokan --help", "chabokan menu"])
    return UsageAdvice(
        problem_fa=msg or "Command usage error",
        problem_en=msg or "Command usage error",
        suggestions=tuple(suggestions),
        hints_fa=("Use --help on that command or open chabokan menu.",),
        hints_en=("Use --help on the same command, or open chabokan menu.",),
        help_cmds=tuple(dict.fromkeys(help_cmds)),
        original_argv=tuple(argv),
    )


def render_usage_advice(advice: UsageAdvice, *, console: Any | None = None) -> None:
    """Print a clear usage panel (no traceback). Safe against console failures."""
    try:
        from rich.text import Text

        from chabokan_ctl.ui.console import get_console
        from chabokan_ctl.ui.stylekit import (
            GLYPH_ERR,
            GLYPH_OK,
            GLYPH_STEP,
            bi,
            get_emit,
            t,
        )

        c = console or get_console()
        emit = get_emit(c)
        body = Text()
        body.append(f"{GLYPH_ERR} ", style="glyph.err")
        body.append(t(advice.problem_en or advice.problem_fa), style="title")
        body.append("\n")

        if advice.suggestions:
            body.append("\n")
            body.append(f"{GLYPH_OK} ", style="glyph.ok")
            body.append(t(bi("Suggested command", "Suggested command")), style="success")
            body.append("\n")
            for s in advice.suggestions:
                body.append(f"  {GLYPH_STEP} {s}\n", style="info")

        hints = advice.hints_en or advice.hints_fa
        if hints:
            body.append("\n")
            body.append(t(bi("Hints", "Hints")), style="warn")
            body.append("\n")
            for h in hints:
                body.append(f"  · {t(h)}\n", style="meta")

        if advice.help_cmds:
            body.append("\n")
            for h in advice.help_cmds:
                body.append(f"  {GLYPH_STEP} {h}\n", style="http")

        emit.panel(
            body,
            title_fa="Command guide",
            title_en="Command guide",
            kind="error",
            fit=True,
        )
    except Exception:
        stream = sys.stderr
        print(f"Error: {advice.problem_en}", file=stream)
        print(f"      {advice.problem_en or advice.problem_fa}", file=stream)
        for s in advice.suggestions:
            print(f"Suggested: {s}", file=stream)
        for h in advice.help_cmds:
            print(f"Help: {h}", file=stream)


def render_rewrite_notices(
    notices: tuple[str, ...] | list[str], *, console: Any | None = None
) -> None:
    if not notices:
        return
    try:
        from chabokan_ctl.ui.console import get_console
        from chabokan_ctl.ui.stylekit import get_emit

        emit = get_emit(console or get_console())
        emit.warn("Auto-corrected syntax", en="Auto-corrected syntax")
        for n in notices:
            emit.dim(n)
    except Exception:
        for n in notices:
            print(f"note: {n}", file=sys.stderr)
