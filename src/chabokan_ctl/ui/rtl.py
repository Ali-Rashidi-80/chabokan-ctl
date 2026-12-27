"""Persian / RTL terminal display — automatic scenario judgment + reshape.

Memory and clipboard always keep **logical** Unicode.

At print time we pick one of three strategies:

=======  ===============================================================
Strategy Meaning
=======  ===============================================================
logical  Pass-through. **Required** on modern BiDi hosts (Windows
         Terminal, Cursor/VS Code, ConEmu): they shape *and* reorder.
         Feeding Arabic Presentation Forms there shows as disconnected
         LTR garbage (proven on live Cursor terminals).
shaped   ``arabic-reshaper`` only — rare manual override for hosts that
         reorder but do not shape (almost never needed on Windows).
visual   reshape + ``python-bidi`` ``get_display`` — full visual order
         for dumb consoles (legacy conhost, most Linux TTYs).
=======  ===============================================================

``CHABOKAN_RTL`` / ``--rtl``:

* ``auto`` (default) — detect host, then **silently judge** FA/EN/mixed
  / edge-case scenarios; fall back to ``logical`` if the pipeline is broken
* ``on`` / ``visual`` — force full visual pipeline
* ``shaped`` — force reshape-only (legacy / exotic)
* ``off`` / ``logical`` — never reshape

The ``rtl-probe`` command only *prints* the same automatic oracle used
internally on first display.
"""

from __future__ import annotations

import os
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

DisplayStrategy = Literal["logical", "shaped", "visual"]
RtlMode = Literal["auto", "on", "off", "shaped", "visual", "logical"]

# Logical Arabic letters only — presentation forms (FB50–FEFF) must NOT
# re-trigger reshape when Console.print runs after prepare_display_text.
_HAS_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_HAS_LATIN = re.compile(r"[A-Za-z]")
_HAS_DIGIT = re.compile(r"[0-9\u06F0-\u06F9]")
# Split Rich markup tags so BiDi never reorders `[green]…[/green]` markers.
_RICH_MARKUP = re.compile(r"(\[[^\[\]]*\])")
# Protect LTR islands (URLs, paths, emails, versions) inside mixed strings.
_LTR_ISLAND = re.compile(
    r"(?:"
    r"https?://[^\s\]]+"
    r"|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
    r"|[A-Za-z]:\\(?:[^\s\]]+)"
    r"|/(?:[\w.\-]+/)+[\w.\-]*"
    r"|v?\d+\.\d+(?:\.\d+)?"
    r"|[A-Za-z][A-Za-z0-9._/\-:+]{1,}"
    r")"
)
_LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\-:+]*")
_ZWNJ = "\u200c"
_PRESENTATION = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
# Keep Rich / Click box borders LTR when a line contains Arabic (otherwise the
# terminal's BiDi algorithm treats the line as RTL and orphans `│` glyphs).
_LRM = "\u200e"

try:
    import arabic_reshaper
    from arabic_reshaper import ArabicReshaper
except ImportError:  # pragma: no cover
    arabic_reshaper = None  # type: ignore[assignment]
    ArabicReshaper = None  # type: ignore[misc, assignment]

try:
    from bidi.algorithm import get_display as bidi_get_display
except ImportError:  # pragma: no cover
    bidi_get_display = None


class ScenarioKind(StrEnum):
    EMPTY = "empty"
    EN_ONLY = "en_only"
    FA_ONLY = "fa_only"
    BILINGUAL = "bilingual"
    MIXED_META = "mixed_meta"
    FA_WESTERN_DIGITS = "fa_western_digits"
    FA_PERSIAN_DIGITS = "fa_persian_digits"
    ZWNJ = "zwnj"
    MARKUP = "markup"
    URL_MIXED = "url_mixed"
    PATH_MIXED = "path_mixed"
    EMAIL_MIXED = "email_mixed"
    MULTILINE = "multiline"
    EMOJI_MIXED = "emoji_mixed"
    PUNCT_HEAVY = "punct_heavy"
    ALREADY_SHAPED = "already_shaped"


@dataclass(frozen=True)
class DisplayScenario:
    """One automatic judgment case for terminal Persian display."""

    kind: ScenarioKind
    logical: str
    # Tokens that must survive shaped (and usually visual) unchanged.
    must_keep: tuple[str, ...] = ()
    # Substrings that must remain after any strategy (structural).
    must_contain: tuple[str, ...] = ()
    expect_arabic: bool = False
    expect_reshape: bool = False  # presentation forms under shaped
    expect_visual_differs: bool = False  # visual != shaped
    expect_noop_all: bool = False  # all strategies == logical
    preserve_markup: bool = False
    preserve_zwnj: bool = False
    preserve_newlines: bool = False


def _built_in_scenarios() -> tuple[DisplayScenario, ...]:
    return (
        DisplayScenario(
            kind=ScenarioKind.EMPTY,
            logical="",
            expect_noop_all=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.EN_ONLY,
            logical="Restart skipped — metadata only",
            must_keep=("Restart", "skipped", "metadata"),
            expect_noop_all=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.FA_ONLY,
            logical="ری‌استارت رد شد",
            expect_arabic=True,
            expect_reshape=True,
            expect_visual_differs=True,
            preserve_zwnj=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.BILINGUAL,
            logical="وضعیت · Status",
            must_keep=("Status",),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.MIXED_META,
            logical="اخطارها · وضعیت · ری‌استارت رد شد — فقط metadata",
            must_keep=("metadata",),
            expect_arabic=True,
            expect_reshape=True,
            preserve_zwnj=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.FA_WESTERN_DIGITS,
            logical="سلام دنیا 123",
            must_keep=("123",),
            expect_arabic=True,
            expect_reshape=True,
            expect_visual_differs=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.FA_PERSIAN_DIGITS,
            logical="نسخه ۲.۰.۴ آماده است",
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.ZWNJ,
            logical="می‌خواهم فایل را هم‌گام‌سازی کنم",
            expect_arabic=True,
            expect_reshape=True,
            preserve_zwnj=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.MARKUP,
            logical="[green]موفق[/green] · OK",
            must_keep=("OK",),
            must_contain=("[green]", "[/green]"),
            expect_arabic=True,
            expect_reshape=True,
            preserve_markup=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.URL_MIXED,
            logical="مستندات: https://hub.chabokan.net/docs",
            must_keep=("https://hub.chabokan.net/docs",),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.PATH_MIXED,
            logical="مرحله: dist/chabokan/_stage/api",
            must_keep=("dist/chabokan/_stage/api",),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.EMAIL_MIXED,
            logical="پشتیبانی: ops@example.com",
            must_keep=("ops@example.com",),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.MULTILINE,
            logical="خط یک فارسی\nline two English\nخط سه",
            must_keep=("line", "two", "English"),
            expect_arabic=True,
            expect_reshape=True,
            preserve_newlines=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.EMOJI_MIXED,
            logical="✅ ارسال موفق · Ship OK",
            must_keep=("Ship", "OK", "✅"),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.PUNCT_HEAVY,
            logical="خطا: «اتصال FTP» (timeout) — کد=502؟",
            must_keep=("FTP", "timeout", "502"),
            must_contain=("؟",),
            expect_arabic=True,
            expect_reshape=True,
        ),
        DisplayScenario(
            kind=ScenarioKind.ALREADY_SHAPED,
            # Filled at runtime from a shaped FA sample so double-prepare is tested.
            logical="",  # placeholder — see ensure + judge
            expect_noop_all=True,
        ),
    )


DISPLAY_SCENARIOS: tuple[DisplayScenario, ...] = _built_in_scenarios()


def rtl_mode() -> RtlMode:
    raw = (os.environ.get("CHABOKAN_RTL") or "auto").strip().lower()
    aliases: dict[str, RtlMode] = {
        "auto": "auto",
        "on": "on",
        "off": "off",
        "shaped": "shaped",
        "visual": "visual",
        "logical": "logical",
        "reshape": "shaped",
        "bidi": "visual",
        "full": "visual",
        "none": "off",
    }
    return aliases.get(raw, "auto")


def _modern_bidi_terminal() -> bool:
    """True when the host already applies Unicode BiDi (reorder)."""
    if os.environ.get("WT_SESSION"):
        return True
    term_program = (os.environ.get("TERM_PROGRAM") or "").lower()
    if term_program in {"vscode", "cursor", "warp", "iterm.app"}:
        return True
    if os.environ.get("CURSOR_TRACE_ID") or os.environ.get("VSCODE_PID"):
        return True
    if os.environ.get("TERM_PROGRAM_VERSION") and term_program:
        if "code" in term_program or "cursor" in term_program:
            return True
    if os.environ.get("ConEmuANSI") or os.environ.get("ConEmuPID"):
        return True
    if (os.environ.get("WT_PROFILE_ID") or "").strip():
        return True
    flag = (os.environ.get("CHABOKAN_BIDI_HOST") or "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    if flag in {"0", "false", "no", "off"}:
        return False
    term = (os.environ.get("TERM") or "").lower()
    if term in {"mlterm", "fbterm"}:
        return True
    return False


def _stdout_is_tty() -> bool:
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


def detect_display_strategy() -> DisplayStrategy:
    """Pick the best print strategy for the current process host (pre-judgment)."""
    mode = rtl_mode()
    if mode in {"off", "logical"}:
        return "logical"
    if mode in {"shaped"}:
        return "shaped"
    if mode in {"on", "visual"}:
        return "visual"

    # auto
    if not _stdout_is_tty():
        # Redirects / CI: keep logical for editors with BiDi.
        return "logical"
    if _modern_bidi_terminal():
        # WT / Cursor / VS Code already shape+reorder. Presentation forms
        # from arabic-reshaper render as broken LTR glyphs there.
        return "logical"
    # Legacy Windows conhost and most Linux TTYs need full visual order.
    return "visual"


def contains_arabic_script(text: str) -> bool:
    return bool(_HAS_ARABIC.search(text or ""))


def classify_text(text: str) -> ScenarioKind:
    """Heuristic classifier used by docs/probe — not required for transform."""
    if not text:
        return ScenarioKind.EMPTY
    if not contains_arabic_script(text):
        if _PRESENTATION.search(text):
            return ScenarioKind.ALREADY_SHAPED
        return ScenarioKind.EN_ONLY
    has_latin = bool(_HAS_LATIN.search(text))
    if "[" in text and "]" in text:
        return ScenarioKind.MARKUP
    if "://" in text or "@" in text:
        return ScenarioKind.URL_MIXED if "://" in text else ScenarioKind.EMAIL_MIXED
    if "\n" in text:
        return ScenarioKind.MULTILINE
    if _ZWNJ in text:
        return ScenarioKind.ZWNJ
    if has_latin and contains_arabic_script(text):
        return ScenarioKind.BILINGUAL
    if _HAS_DIGIT.search(text):
        return ScenarioKind.FA_WESTERN_DIGITS
    return ScenarioKind.FA_ONLY


@lru_cache(maxsize=1)
def _reshaper() -> Any | None:
    if ArabicReshaper is None:
        return None
    return ArabicReshaper(
        configuration={
            "delete_harakat": False,
            "support_ligatures": True,
            "RIAL SIGN": True,
            "delete_tatweel": False,
        }
    )


def _reshape_plain(text: str) -> str:
    engine = _reshaper()
    if engine is None:
        if arabic_reshaper is None:
            return text
        return arabic_reshaper.reshape(text)
    return engine.reshape(text)  # type: ignore[no-any-return]


def _needs_arabic_transform(chunk: str) -> bool:
    return contains_arabic_script(chunk) or bool(_PRESENTATION.search(chunk))


def _protect_ltr_islands(text: str, transform: Callable[[str], str]) -> str:
    """Transform Arabic/presentation spans; keep URL/path/email/Latin islands."""
    if not text:
        return text
    parts: list[str] = []
    last = 0
    for m in _LTR_ISLAND.finditer(text):
        if m.start() > last:
            chunk = text[last : m.start()]
            parts.append(transform(chunk) if _needs_arabic_transform(chunk) else chunk)
        parts.append(m.group(0))
        last = m.end()
    if last < len(text):
        chunk = text[last:]
        parts.append(transform(chunk) if _needs_arabic_transform(chunk) else chunk)
    return "".join(parts)


def _apply_strategy(plain: str, strategy: DisplayStrategy) -> str:
    if not plain or strategy == "logical" or not contains_arabic_script(plain):
        return plain
    if arabic_reshaper is None and _reshaper() is None:
        return plain

    def _shape_chunk(chunk: str) -> str:
        if not contains_arabic_script(chunk):
            return chunk
        try:
            return _reshape_plain(chunk)
        except Exception:
            return chunk

    try:
        if "\n" in plain:
            return "\n".join(_apply_strategy(line, strategy) for line in plain.split("\n"))

        shaped = _protect_ltr_islands(plain, _shape_chunk)
    except Exception:
        return plain

    if strategy == "shaped":
        return shaped

    if bidi_get_display is None:
        return shaped

    def _visual_chunk(chunk: str) -> str:
        if not _needs_arabic_transform(chunk):
            return chunk
        try:
            res = bidi_get_display(chunk)
            return res.decode("utf-8") if isinstance(res, bytes) else str(res)
        except Exception:
            return chunk

    try:
        return _protect_ltr_islands(shaped, _visual_chunk)
    except Exception:
        return shaped


def anchor_ltr_paragraph(text: str) -> str:
    """Prefix LRM so box-drawing / column chrome stays LTR around Persian runs."""
    if not text or not contains_arabic_script(text):
        return text
    if text.startswith(_LRM) or text.startswith("\u2066"):
        return text
    return _LRM + text


def _transform_preserving_markup(text: str, strategy: DisplayStrategy) -> str:
    if strategy == "logical":
        # Pure logical Unicode. Do NOT auto-inject LRM here — on Cursor/WT it
        # creates blank padded rows and looks like "تکه‌تکه". Box chrome that
        # needs LRM must call ``anchor_ltr_paragraph`` / ``bilingual`` explicitly.
        return text

    if not contains_arabic_script(text):
        return text
    if "[" not in text or "]" not in text:
        return _apply_strategy(text, strategy)
    parts = _RICH_MARKUP.split(text)
    out: list[str] = []
    for part in parts:
        if part.startswith("[") and part.endswith("]") and not contains_arabic_script(part):
            out.append(part)
        else:
            out.append(_apply_strategy(part, strategy))
    return "".join(out)


def prepare_display_text(
    text: str,
    *,
    force: bool | None = None,
    strategy: DisplayStrategy | None = None,
) -> str:
    """Return text safe for the current terminal strategy.

    On ``auto``, the first call silently judges built-in FA/EN/mixed scenarios
    and may fall back to ``logical`` if the reshape pipeline is unhealthy.
    Never ASCII-replaces Persian characters.
    """
    if not text:
        return text
    if strategy is None:
        if force is True:
            strategy = "visual"
        elif force is False:
            strategy = "logical"
        else:
            strategy = resolve_display_strategy()
    return _transform_preserving_markup(text, strategy)


def english_terminal_chrome() -> bool:
    """UI chrome is English-only.

    Retained for callers / env probes; always ``True``. RTL reshape tooling
    (``rtl-probe``, ``prepare_display_text``) is unchanged for optional probes.
    ``CHABOKAN_FA_SURFACE`` is ignored for shipped labels.
    """
    return True


def bilingual(fa: str, en: str) -> str:
    """Return English UI copy (``en`` if non-empty, else ``fa``).

    Call sites keep ``bi(fa, en)`` / ``bilingual(fa, en)`` for historical
    convenience; Persian is never shipped as user-facing chrome.
    """
    fa_s, en_s = fa.strip(), en.strip()
    return en_s if en_s else fa_s


# ── Automatic scenario judgment ─────────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioVerdict:
    kind: ScenarioKind
    ok: bool
    notes: tuple[str, ...]


@dataclass(frozen=True)
class RtlProbeSample:
    name: str
    logical: str
    shaped: str
    visual: str
    active: str = ""


@dataclass(frozen=True)
class RtlProbeReport:
    mode: RtlMode
    strategy: DisplayStrategy
    modern_bidi_host: bool
    stdout_tty: bool
    reshaper_available: bool
    bidi_available: bool
    samples: tuple[RtlProbeSample, ...]
    judgments: tuple[str, ...]
    scenario_verdicts: tuple[ScenarioVerdict, ...] = ()
    ok: bool = False
    auto_fallback: bool = False


def _no_question_wipe(text: str, logical: str) -> bool:
    if "?" not in text:
        return True
    return text.count("?") <= logical.count("?")


def _latin_runs_preserved(logical: str, shaped: str) -> bool:
    for m in _LATIN_RUN.finditer(logical):
        token = m.group(0)
        if token not in shaped:
            return False
    return True


def _judge_one_scenario(scenario: DisplayScenario) -> ScenarioVerdict:
    notes: list[str] = []
    ok = True
    logical = scenario.logical

    if scenario.kind == ScenarioKind.ALREADY_SHAPED and not logical:
        # Build from a live shaped sample.
        logical = prepare_display_text("سلام", strategy="shaped")
        scenario = DisplayScenario(
            kind=ScenarioKind.ALREADY_SHAPED,
            logical=logical,
            expect_noop_all=True,
        )

    shaped = prepare_display_text(logical, strategy="shaped")
    visual = prepare_display_text(logical, strategy="visual")
    as_logical = prepare_display_text(logical, strategy="logical")

    def _logical_equiv(a: str, b: str) -> bool:
        if a == b:
            return True
        if a == anchor_ltr_paragraph(b) or b == anchor_ltr_paragraph(a):
            return True

        # Markup: compare with LRM stripped from each segment.
        def _strip_lrm(s: str) -> str:
            return s.replace(_LRM, "")

        return _strip_lrm(a) == _strip_lrm(b)

    if not _logical_equiv(as_logical, logical):
        ok = False
        notes.append("logical strategy mutated text")
    else:
        notes.append("logical pass-through OK")

    if scenario.expect_noop_all:
        if shaped != logical or visual != logical:
            # already_shaped: shaped/visual must be idempotent on presentation forms
            if scenario.kind == ScenarioKind.ALREADY_SHAPED:
                if shaped != logical:
                    ok = False
                    notes.append("already-shaped re-mangled under shaped")
                else:
                    notes.append("already-shaped stable under shaped")
                # visual may reorder presentation forms — allow diff but no '?'
                if not _no_question_wipe(visual, logical):
                    ok = False
                    notes.append("already-shaped ASCII wipe under visual")
            elif not contains_arabic_script(logical) and not _PRESENTATION.search(logical):
                if shaped != logical or visual != logical:
                    ok = False
                    notes.append("EN/empty unexpectedly transformed")
                else:
                    notes.append("EN/empty noop OK")
            else:
                ok = False
                notes.append("expected noop but transform changed text")
        else:
            notes.append("noop OK")

    if not _no_question_wipe(shaped, logical) or not _no_question_wipe(visual, logical):
        ok = False
        notes.append("ASCII '?' wipe")
    else:
        notes.append("no ASCII wipe")

    for token in scenario.must_keep:
        if token not in shaped:
            ok = False
            notes.append(f"shaped lost {token!r}")
        if token not in visual and scenario.kind not in {
            ScenarioKind.FA_ONLY,
        }:
            # Under full visual, some tokens may move but should still exist.
            if token not in visual:
                ok = False
                notes.append(f"visual lost {token!r}")
    if scenario.must_keep and all(t in shaped for t in scenario.must_keep):
        notes.append("must_keep preserved under shaped")

    for token in scenario.must_contain:
        if token not in shaped or token not in visual:
            ok = False
            notes.append(f"missing required {token!r}")

    if scenario.expect_arabic and not contains_arabic_script(logical):
        ok = False
        notes.append("fixture missing Arabic")

    if scenario.expect_reshape and contains_arabic_script(logical):
        if not _PRESENTATION.search(shaped):
            ok = False
            notes.append("shaped lacks presentation forms")
        else:
            notes.append("presentation forms OK")

    if scenario.expect_visual_differs and contains_arabic_script(logical):
        if visual == shaped:
            ok = False
            notes.append("visual==shaped (BiDi missing)")
        else:
            notes.append("visual≠shaped OK")

    if scenario.preserve_markup:
        if "[green]" not in shaped or "[/green]" not in shaped:
            ok = False
            notes.append("markup broken under shaped")
        if "[green]" not in visual or "[/green]" not in visual:
            ok = False
            notes.append("markup broken under visual")
        else:
            notes.append("markup preserved")

    if scenario.preserve_zwnj and _ZWNJ in logical:
        if _ZWNJ not in shaped:
            ok = False
            notes.append("ZWNJ lost under shaped")
        else:
            notes.append("ZWNJ preserved")

    if scenario.preserve_newlines:
        if shaped.count("\n") != logical.count("\n"):
            ok = False
            notes.append("newline count changed under shaped")
        if visual.count("\n") != logical.count("\n"):
            ok = False
            notes.append("newline count changed under visual")
        else:
            notes.append("newlines preserved")

    if contains_arabic_script(logical) and not _latin_runs_preserved(logical, shaped):
        ok = False
        notes.append("Latin run broken under shaped")
    elif _LATIN_RUN.search(logical) and contains_arabic_script(logical):
        notes.append("Latin runs OK")

    return ScenarioVerdict(kind=scenario.kind, ok=ok, notes=tuple(notes))


def judge_all_scenarios(
    scenarios: tuple[DisplayScenario, ...] | None = None,
) -> tuple[ScenarioVerdict, ...]:
    """Run the full automatic judgment matrix (FA / EN / mixed / edge cases)."""
    out: list[ScenarioVerdict] = []
    for scenario in scenarios or DISPLAY_SCENARIOS:
        out.append(_judge_one_scenario(scenario))
    return tuple(out)


def judge_rtl_pipeline() -> RtlProbeReport:
    """Deterministic oracle: deps + host strategy + every display scenario."""
    mode = rtl_mode()
    strategy = detect_display_strategy()
    modern = _modern_bidi_terminal()
    tty = _stdout_is_tty()
    has_reshape = _reshaper() is not None or arabic_reshaper is not None
    has_bidi = bidi_get_display is not None

    judgments: list[str] = []
    ok = True

    if not has_reshape:
        ok = False
        judgments.append("FAIL: arabic-reshaper is not importable")
    else:
        judgments.append("PASS: arabic-reshaper available")

    if not has_bidi:
        ok = False
        judgments.append("FAIL: python-bidi get_display is not importable")
    else:
        judgments.append("PASS: python-bidi available")

    verdicts = judge_all_scenarios()
    samples: list[RtlProbeSample] = []
    for scenario, verdict in zip(DISPLAY_SCENARIOS, verdicts, strict=False):
        logical = scenario.logical
        if scenario.kind == ScenarioKind.ALREADY_SHAPED and not logical:
            logical = prepare_display_text("سلام", strategy="shaped")
        shaped = prepare_display_text(logical, strategy="shaped")
        visual = prepare_display_text(logical, strategy="visual")
        samples.append(
            RtlProbeSample(
                name=scenario.kind.value,
                logical=logical,
                shaped=shaped,
                visual=visual,
                active=prepare_display_text(logical, strategy=strategy),
            )
        )
        tag = "PASS" if verdict.ok else "FAIL"
        if not verdict.ok:
            ok = False
        detail = "; ".join(verdict.notes)
        judgments.append(f"{tag}[{scenario.kind.value}]: {detail}")

    if mode == "auto":
        if not tty and strategy != "logical":
            ok = False
            judgments.append("FAIL: auto+non-TTY should be logical")
        elif tty and modern and strategy != "logical":
            ok = False
            judgments.append(
                f"FAIL: auto+BiDi-host should be logical (not shaped), got {strategy!r}"
            )
        elif tty and not modern and strategy != "visual":
            ok = False
            judgments.append(f"FAIL: auto+dumb-host should be visual, got {strategy!r}")
        else:
            judgments.append(f"PASS: auto resolved to {strategy!r}")

    judgments.append(
        f"INFO: mode={mode} strategy={strategy} bidi_host={modern} tty={tty} "
        f"scenarios={len(verdicts)} pass={sum(1 for v in verdicts if v.ok)}"
    )
    return RtlProbeReport(
        mode=mode,
        strategy=strategy,
        modern_bidi_host=modern,
        stdout_tty=tty,
        reshaper_available=has_reshape,
        bidi_available=has_bidi,
        samples=tuple(samples),
        judgments=tuple(judgments),
        scenario_verdicts=verdicts,
        ok=ok,
    )


# ── Silent auto-calibration (first display) ─────────────────────────────────

_calib_lock = threading.Lock()
_calib_strategy: DisplayStrategy | None = None
_calib_report: RtlProbeReport | None = None
_calib_warned = False


def reset_display_calibration() -> None:
    """Test helper — clear cached auto strategy."""
    global _calib_strategy, _calib_report, _calib_warned
    with _calib_lock:
        _calib_strategy = None
        _calib_report = None
        _calib_warned = False


def resolve_display_strategy() -> DisplayStrategy:
    """Host detection + one-shot scenario judgment (cached per process).

    If ``CHABOKAN_RTL=auto`` and the reshape/BiDi scenario matrix fails,
    falls back to ``logical`` so UI never ships broken Persian silently.
    """
    global _calib_strategy, _calib_report, _calib_warned
    mode = rtl_mode()
    if mode in {"off", "logical"}:
        return "logical"
    if mode == "shaped":
        return "shaped"
    if mode in {"on", "visual"}:
        return "visual"

    with _calib_lock:
        if _calib_strategy is not None:
            return _calib_strategy

        detected = detect_display_strategy()
        report = judge_rtl_pipeline()
        _calib_report = report

        if not report.ok:
            # Pipeline unhealthy — safest is logical (editors / WT BiDi still OK).
            _calib_strategy = "logical"
            if not _calib_warned and (os.environ.get("CHABOKAN_RTL_VERBOSE") or "").strip():
                _calib_warned = True
                sys.stderr.write(
                    "chabokan-ctl: RTL scenario judgment FAILED — "
                    "falling back to logical. Run: chabokan rtl-probe\n"
                )
        else:
            _calib_strategy = detected
        return _calib_strategy


def detect_rtl_terminal_extension() -> bool:
    """True if Cursor/VS Code «RTL Terminal» (ar-terminal) is installed locally."""
    home = Path.home()
    roots = (
        home / ".cursor" / "extensions",
        home / ".vscode" / "extensions",
    )
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                name = child.name.lower()
                if "ar-terminal" in name or name.startswith("khalid-alzahrani.ar-terminal"):
                    return True
        except OSError:
            continue
    return False


@dataclass(frozen=True)
class StrategyRank:
    """Host-aware ranking of one display approach."""

    id: str
    score: int  # 0–100, higher is better for *this* host
    verdict: str  # PASS / WARN / FAIL for live use here
    why: str


def rank_host_strategies(*, modern_bidi_host: bool | None = None) -> tuple[StrategyRank, ...]:
    """Judge every practical approach for the current host (not just reshape)."""
    modern = _modern_bidi_terminal() if modern_bidi_host is None else modern_bidi_host
    rtl_ext = detect_rtl_terminal_extension()
    ranks: list[StrategyRank] = []

    ranks.append(
        StrategyRank(
            id="rtl_terminal_ext",
            score=99 if rtl_ext else 92,
            verdict="PASS" if rtl_ext else "WARN",
            why=(
                "Cursor/VS Code extension khalid-alzahrani.ar-terminal "
                "(DOM overlay joins letters)"
                + (" — INSTALLED" if rtl_ext else " — install: scripts/install-rtl-terminal.ps1")
            ),
        )
    )
    ranks.append(
        StrategyRank(
            id="gui_tk_vazir",
            score=98,
            verdict="PASS",
            why="Tk + Vazirmatn (chabokan menu) — real shaping via OS fonts",
        )
    )
    ranks.append(
        StrategyRank(
            id="linux_vte_mlterm",
            score=95,
            verdict="PASS",
            why="GNOME Terminal / VTE≥0.58 / mlterm — native CTL+BiDi (Linux)",
        )
    )
    ranks.append(
        StrategyRank(
            id="wt_experimental_bidi",
            score=70,
            verdict="WARN",
            why="Windows Terminal Preview experimental BiDi (PRs #20377/#20410) — not in Cursor xterm.js",
        )
    )

    if modern:
        ranks.extend(
            (
                StrategyRank(
                    id="logical",
                    score=72,
                    verdict="PASS",
                    why="Best *in-app* default on Cursor/WT: leave logical Unicode; host may half-shape",
                ),
                StrategyRank(
                    id="shaped",
                    score=15,
                    verdict="FAIL",
                    why="Presentation Forms on BiDi hosts → disconnected LTR garbage (proven)",
                ),
                StrategyRank(
                    id="visual",
                    score=20,
                    verdict="FAIL",
                    why="reshape+bidi on BiDi hosts double-processes → usually worse",
                ),
            )
        )
    else:
        ranks.extend(
            (
                StrategyRank(
                    id="visual",
                    score=80,
                    verdict="PASS",
                    why="Dumb TTY: reshape + python-bidi is the classic fix",
                ),
                StrategyRank(
                    id="shaped",
                    score=55,
                    verdict="WARN",
                    why="Reshape-only: joins letters but order may stay wrong without bidi",
                ),
                StrategyRank(
                    id="logical",
                    score=25,
                    verdict="FAIL",
                    why="Logical on dumb TTY → reversed/disconnected for most readers",
                ),
            )
        )

    return tuple(sorted(ranks, key=lambda r: (-r.score, r.id)))


def recommend_best_for_host() -> StrategyRank:
    """Top-ranked approach for this machine."""
    return rank_host_strategies()[0]


def last_calibration_report() -> RtlProbeReport | None:
    resolve_display_strategy()
    return _calib_report


def format_rtl_probe_report(report: RtlProbeReport | None = None) -> str:
    """Human-readable probe for ``chabokan rtl-probe``."""
    report = report or judge_rtl_pipeline()
    ranks = rank_host_strategies(modern_bidi_host=report.modern_bidi_host)
    best = ranks[0]
    lines = [
        "چابکان RTL Probe · automatic Persian display judge",
        f"mode={report.mode}  strategy={report.strategy}  "
        f"bidi_host={report.modern_bidi_host}  tty={report.stdout_tty}",
        f"arabic-reshaper={'yes' if report.reshaper_available else 'NO'}  "
        f"python-bidi={'yes' if report.bidi_available else 'NO'}  "
        f"rtl_terminal_ext={'yes' if detect_rtl_terminal_extension() else 'NO'}",
        f"scenarios={len(report.scenario_verdicts)}  "
        f"pass={sum(1 for v in report.scenario_verdicts if v.ok)}  "
        f"fail={sum(1 for v in report.scenario_verdicts if not v.ok)}",
        "",
        f"BEST FOR THIS HOST: {best.id} (score={best.score}) [{best.verdict}]",
        f"  → {best.why}",
        "",
        "— ranked approaches (higher = better here) —",
    ]
    for r in ranks:
        lines.append(f"  {r.score:3d}  {r.verdict:4s}  {r.id:22s}  {r.why}")
    lines.append("")
    lines.append("— scenarios (logical → shaped → visual → active) —")
    for s in report.samples:
        lines.append(f"[{s.name}]")
        lines.append(
            f"  logical: {s.logical!r}" if "\n" in s.logical else f"  logical: {s.logical}"
        )
        if "\n" in s.logical:
            lines.append(f"  shaped:  {s.shaped!r}")
            lines.append(f"  visual:  {s.visual!r}")
            lines.append(f"  active:  {s.active!r}")
        else:
            lines.append(f"  shaped:  {s.shaped}")
            lines.append(f"  visual:  {s.visual}")
            lines.append(f"  active:  {s.active}")
    lines.append("")
    lines.append("— judgments —")
    lines.extend(f"  {j}" for j in report.judgments)
    lines.append("")
    lines.append("RESULT: " + ("PASS" if report.ok else "FAIL"))
    lines.append(
        "In-app auto stays logical on Cursor/WT. For joined Persian letters use "
        "RTL Terminal (Ctrl+Shift+T) or: .\\scripts\\chabokan.ps1 menu"
    )
    lines.append("Install overlay: .\\scripts\\install-rtl-terminal.ps1")
    return "\n".join(lines)
