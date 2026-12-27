"""Tk side-by-side judge for logical / shaped / visual samples (probe only)."""

from __future__ import annotations

from chabokan_ctl.ui.fonts import pick_ui_font, resolve_ui_font_family
from chabokan_ctl.ui.rtl import prepare_display_text

# Probe sample only — not shipped as product UI copy.
SAMPLE = "Restart skipped — metadata only · hello world"


def show_strategy_compare_dialog(*, block: bool = True) -> None:
    """Open a GUI window comparing display strategies (English chrome)."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Chabokan RTL — strategy judge")
    root.geometry("720x420")
    family = resolve_ui_font_family(root)
    title_font = pick_ui_font(root, 12, bold=True)
    body_font = pick_ui_font(root, 14)

    ttk.Label(
        root,
        text=f"Font: {family}  |  Compare logical / shaped / visual pipelines",
        font=title_font,
    ).pack(anchor="w", padx=12, pady=(12, 4))

    rows = (
        ("logical (in-app default on Cursor)", prepare_display_text(SAMPLE, strategy="logical")),
        ("shaped (Presentation Forms)", prepare_display_text(SAMPLE, strategy="shaped")),
        ("visual (reshape + bidi)", prepare_display_text(SAMPLE, strategy="visual")),
        ("GUI reference (UI font)", SAMPLE),
    )
    for label, text in rows:
        frame = ttk.LabelFrame(root, text=label, padding=8)
        frame.pack(fill="x", padx=12, pady=6)
        ttk.Label(frame, text=text, font=body_font, wraplength=680, justify="left").pack(anchor="w")

    ttk.Label(
        root,
        text="Product UI is English-only. Use rtl-probe for reshape experiments.",
        font=pick_ui_font(root, 10),
    ).pack(anchor="w", padx=12, pady=8)

    if block:
        root.mainloop()
    else:
        root.update_idletasks()
        root.after(50, root.destroy)
