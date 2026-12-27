"""Interactive command menu — keyboard navigation + English help cards."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont

from chabokan_ctl.ui.command_catalog import (
    COMMANDS,
    CommandEntry,
    commands_by_category,
    format_entry_card,
    search_commands,
)
from chabokan_ctl.ui.fonts import pick_mono_font, pick_ui_font

# Shared palette with result_dialog (cool slate + teal)
_BG = "#0f1419"
_BG_PANEL = "#1a222d"
_BG_CARD = "#232d3b"
_BG_SEL = "#134e4a"
_BORDER = "#334155"
_TEXT = "#e8eef7"
_TEXT_MUTED = "#94a3b8"
_ACCENT = "#14b8a6"
_BTN_GHOST = "#2a3544"


def _pick_font(root: tk.Misc, size: int, *, bold: bool = False) -> tkfont.Font:
    return pick_ui_font(root, size, bold=bold)


def _clipboard_set(root: tk.Misc, text: str) -> None:
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update_idletasks()


def _button(
    parent: tk.Misc,
    *,
    text: str,
    command: Callable[[], None],
    font: tkfont.Font,
    primary: bool = False,
) -> tk.Button:
    if primary:
        return tk.Button(
            parent,
            text=text,
            font=font,
            fg=_BG,
            bg=_ACCENT,
            activebackground="#0d9488",
            activeforeground=_BG,
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
            command=command,
        )
    return tk.Button(
        parent,
        text=text,
        font=font,
        fg=_TEXT,
        bg=_BTN_GHOST,
        activebackground="#3b4a5c",
        activeforeground=_TEXT,
        relief="flat",
        padx=10,
        pady=6,
        cursor="hand2",
        command=command,
    )


def show_command_menu(
    *,
    parent: tk.Misc | None = None,
    block: bool = True,
    initial_query: str = "",
) -> None:
    """Open the interactive command browser (standalone or as child window)."""
    owns_root = parent is None
    root: tk.Tk | tk.Toplevel
    if owns_root:
        root = tk.Tk()
    else:
        root = tk.Toplevel(parent)
        if isinstance(parent, tk.Wm):
            root.transient(parent)

    root.title("Chabokan command menu")
    root.configure(bg=_BG)
    root.minsize(900, 560)

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = max(920, int(sw * 0.72)), max(580, int(sh * 0.78))
    x, y = (sw - w) // 2, (sh - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")

    font_title = _pick_font(root, 16, bold=True)
    font_sub = _pick_font(root, 10)
    font_body = _pick_font(root, 10)
    font_btn = _pick_font(root, 10, bold=True)
    font_mono = pick_mono_font(root, 10)

    toast = tk.StringVar(value="")
    query_var = tk.StringVar(value=initial_query)
    entries: list[CommandEntry] = list(COMMANDS)
    selected_id = tk.StringVar(value=entries[0].id if entries else "")

    # —— Header ——
    header = tk.Frame(root, bg=_BG_PANEL)
    header.pack(fill="x")
    tk.Frame(root, bg=_ACCENT, height=3).pack(fill="x")
    head = tk.Frame(header, bg=_BG_PANEL)
    head.pack(fill="x", padx=20, pady=14)
    tk.Label(
        head,
        text="Command menu",
        font=font_title,
        fg=_TEXT,
        bg=_BG_PANEL,
        anchor="e",
    ).pack(fill="x")
    tk.Label(
        head,
        text="↑↓ navigate · Enter copy example · / search · Esc close · Tab switch panel",
        font=font_sub,
        fg=_TEXT_MUTED,
        bg=_BG_PANEL,
        anchor="e",
    ).pack(fill="x", pady=4)

    # —— Search ——
    search_bar = tk.Frame(root, bg=_BG)
    search_bar.pack(fill="x", padx=20, pady=10)
    tk.Label(search_bar, text="Search", font=font_sub, fg=_TEXT_MUTED, bg=_BG, anchor="e").pack(
        side="right", padx=8
    )
    search_entry = tk.Entry(
        search_bar,
        textvariable=query_var,
        font=font_body,
        fg=_TEXT,
        bg=_BG_CARD,
        insertbackground=_ACCENT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=_BORDER,
        highlightcolor=_ACCENT,
    )
    search_entry.pack(side="right", fill="x", expand=True, ipady=6)

    # —— Body: categories | list | detail ——
    body = tk.Frame(root, bg=_BG)
    body.pack(fill="both", expand=True, padx=16, pady=8)

    cat_frame = tk.Frame(
        body, bg=_BG_PANEL, highlightbackground=_BORDER, highlightthickness=1, width=180
    )
    cat_frame.pack(side="right", fill="y", padx=4)
    cat_frame.pack_propagate(False)
    tk.Label(
        cat_frame,
        text="Categories",
        font=font_btn,
        fg=_ACCENT,
        bg=_BG_PANEL,
        anchor="e",
    ).pack(fill="x", padx=10, pady=10)

    list_frame = tk.Frame(
        body, bg=_BG_PANEL, highlightbackground=_BORDER, highlightthickness=1, width=280
    )
    list_frame.pack(side="right", fill="y", padx=4)
    list_frame.pack_propagate(False)
    tk.Label(
        list_frame,
        text="Commands",
        font=font_btn,
        fg=_ACCENT,
        bg=_BG_PANEL,
        anchor="e",
    ).pack(fill="x", padx=10, pady=10)

    detail_outer = tk.Frame(body, bg=_BG_PANEL, highlightbackground=_BORDER, highlightthickness=1)
    detail_outer.pack(side="right", fill="both", expand=True, padx=4)

    cat_list = tk.Listbox(
        cat_frame,
        bg=_BG_CARD,
        fg=_TEXT,
        selectbackground=_BG_SEL,
        selectforeground=_TEXT,
        activestyle="none",
        relief="flat",
        highlightthickness=0,
        font=font_body,
        exportselection=False,
        justify="right",
    )
    cat_list.pack(fill="both", expand=True, padx=8, pady=8)

    cmd_list = tk.Listbox(
        list_frame,
        bg=_BG_CARD,
        fg=_TEXT,
        selectbackground=_BG_SEL,
        selectforeground=_TEXT,
        activestyle="none",
        relief="flat",
        highlightthickness=0,
        font=font_body,
        exportselection=False,
        justify="right",
    )
    cmd_list.pack(fill="both", expand=True, padx=8, pady=8)

    detail_head = tk.Frame(detail_outer, bg=_BG_PANEL)
    detail_head.pack(fill="x", padx=14, pady=12)
    title_var = tk.StringVar(value="")
    syn_var = tk.StringVar(value="")
    tk.Label(
        detail_head,
        textvariable=title_var,
        font=font_title,
        fg=_TEXT,
        bg=_BG_PANEL,
        anchor="e",
        justify="right",
    ).pack(fill="x")
    tk.Label(
        detail_head,
        textvariable=syn_var,
        font=font_mono,
        fg=_ACCENT,
        bg=_BG_PANEL,
        anchor="e",
        justify="right",
    ).pack(fill="x", pady=4)

    detail_text = tk.Text(
        detail_outer,
        wrap="word",
        font=font_body,
        fg=_TEXT,
        bg=_BG_CARD,
        insertbackground=_ACCENT,
        selectbackground=_ACCENT,
        selectforeground=_BG,
        relief="flat",
        padx=14,
        pady=12,
        highlightthickness=1,
        highlightbackground=_BORDER,
        highlightcolor=_ACCENT,
    )
    detail_text.pack(fill="both", expand=True, padx=12, pady=4)

    suggest_bar = tk.Frame(detail_outer, bg=_BG_CARD)
    suggest_bar.pack(fill="x", padx=12, pady=8)
    suggest_var = tk.StringVar(value="")
    tk.Label(
        suggest_bar,
        text="Suggestion",
        font=font_btn,
        fg=_ACCENT,
        bg=_BG_CARD,
        anchor="e",
    ).pack(fill="x", padx=10, pady=4)
    tk.Label(
        suggest_bar,
        textvariable=suggest_var,
        font=font_body,
        fg=_TEXT,
        bg=_BG_CARD,
        anchor="e",
        justify="right",
        wraplength=520,
    ).pack(fill="x", padx=10, pady=4)

    actions = tk.Frame(detail_outer, bg=_BG_PANEL)
    actions.pack(fill="x", padx=12, pady=10)

    def _toast(msg: str) -> None:
        toast.set(msg)
        root.after(2000, lambda: toast.set("") if toast.get() == msg else None)

    def _current() -> CommandEntry | None:
        sid = selected_id.get()
        for e in entries:
            if e.id == sid:
                return e
        return entries[0] if entries else None

    def _show(entry: CommandEntry | None) -> None:
        if entry is None:
            title_var.set("")
            syn_var.set("")
            suggest_var.set("")
            detail_text.configure(state="normal")
            detail_text.delete("1.0", "end")
            detail_text.insert("1.0", "No matches.")
            return
        selected_id.set(entry.id)
        title_var.set(entry.title_en)
        syn_var.set(entry.synopsis)
        suggest_var.set(entry.suggestion)
        detail_text.configure(state="normal")
        detail_text.delete("1.0", "end")
        body_txt = f"Description\n{entry.description}\n\n" f"Example\n{entry.example}\n"
        if entry.keys:
            body_txt += f"\nKeys\n{entry.keys}\n"
        if entry.related:
            body_txt += f"\nRelated\n{', '.join(entry.related)}\n"
        detail_text.insert("1.0", body_txt)

    def _copy_example() -> None:
        entry = _current()
        if not entry:
            return
        try:
            _clipboard_set(root, entry.example)
            _toast("✓ Example copied")
        except Exception as exc:
            _toast(f"✗ Copy failed: {exc}")

    def _copy_card() -> None:
        entry = _current()
        if not entry:
            return
        try:
            _clipboard_set(root, format_entry_card(entry))
            _toast("✓ Command card copied")
        except Exception as exc:
            _toast(f"✗ Copy failed: {exc}")

    def _copy_synopsis() -> None:
        entry = _current()
        if not entry:
            return
        try:
            _clipboard_set(root, entry.synopsis)
            _toast("✓ Command copied")
        except Exception as exc:
            _toast(f"✗ Copy failed: {exc}")

    _button(
        actions, text="📋 Copy example", command=_copy_example, font=font_btn, primary=True
    ).pack(side="right", padx=4)
    _button(actions, text="Copy full card", command=_copy_card, font=font_btn).pack(
        side="right", padx=4
    )
    _button(actions, text="Copy synopsis", command=_copy_synopsis, font=font_btn).pack(
        side="right", padx=4
    )

    # Categories
    cat_names = ["All"] + list(commands_by_category().keys())
    for name in cat_names:
        cat_list.insert("end", f"  {name}  ")

    def _filtered() -> list[CommandEntry]:
        q = query_var.get()
        base = search_commands(q)
        sel = cat_list.curselection()
        if not sel or sel[0] == 0:
            return base
        cat = cat_names[sel[0]]
        return [e for e in base if e.category == cat]

    def _refresh_list(*, keep_id: str | None = None) -> None:
        nonlocal entries
        entries = _filtered()
        cmd_list.delete(0, "end")
        for e in entries:
            cmd_list.insert("end", f"  {e.title_en} · {e.id}  ")
        if not entries:
            _show(None)
            return
        idx = 0
        target = keep_id or selected_id.get()
        for i, e in enumerate(entries):
            if e.id == target:
                idx = i
                break
        cmd_list.selection_clear(0, "end")
        cmd_list.selection_set(idx)
        cmd_list.activate(idx)
        cmd_list.see(idx)
        _show(entries[idx])

    def _on_cmd_select(_event: object | None = None) -> None:
        sel = cmd_list.curselection()
        if not sel:
            return
        _show(entries[sel[0]])

    def _on_cat_select(_event: object | None = None) -> None:
        _refresh_list()

    def _on_query(*_args: object) -> None:
        _refresh_list(keep_id=selected_id.get())

    cat_list.bind("<<ListboxSelect>>", _on_cat_select)
    cmd_list.bind("<<ListboxSelect>>", _on_cmd_select)
    cmd_list.bind("<Double-Button-1>", lambda _e: _copy_example())
    cmd_list.bind("<Return>", lambda _e: (_copy_example(), "break"))
    query_var.trace_add("write", _on_query)

    def _nav_list(delta: int) -> str:
        if not entries:
            return "break"
        sel = cmd_list.curselection()
        idx = int(sel[0]) if sel else 0
        idx = max(0, min(len(entries) - 1, idx + delta))
        cmd_list.selection_clear(0, "end")
        cmd_list.selection_set(idx)
        cmd_list.activate(idx)
        cmd_list.see(idx)
        _show(entries[idx])
        return "break"

    def _nav_cat(delta: int) -> str:
        sel = cat_list.curselection()
        idx = int(sel[0]) if sel else 0
        idx = max(0, min(len(cat_names) - 1, idx + delta))
        cat_list.selection_clear(0, "end")
        cat_list.selection_set(idx)
        cat_list.activate(idx)
        cat_list.see(idx)
        _refresh_list()
        return "break"

    root.bind("<Up>", lambda _e: _nav_list(-1))
    root.bind("<Down>", lambda _e: _nav_list(1))
    root.bind("<Prior>", lambda _e: _nav_list(-8))
    root.bind("<Next>", lambda _e: _nav_list(8))
    root.bind("<Left>", lambda _e: _nav_cat(-1))
    root.bind("<Right>", lambda _e: _nav_cat(1))
    root.bind("<Return>", lambda _e: (_copy_example(), "break"))
    root.bind("<Control-c>", lambda _e: (_copy_example(), "break"))
    root.bind("<Control-f>", lambda _e: (search_entry.focus_set(), "break"))
    root.bind("/", lambda _e: (search_entry.focus_set(), "break"))

    def _close() -> None:
        root.destroy()

    footer = tk.Frame(root, bg=_BG_PANEL)
    footer.pack(fill="x", side="bottom")
    tk.Frame(footer, bg=_BORDER, height=1).pack(fill="x")
    foot = tk.Frame(footer, bg=_BG_PANEL)
    foot.pack(fill="x", padx=16, pady=10)
    tk.Label(foot, textvariable=toast, font=font_btn, fg=_ACCENT, bg=_BG_PANEL, anchor="w").pack(
        side="left"
    )
    _button(foot, text="Close", command=_close, font=font_btn, primary=True).pack(
        side="right", padx=4
    )
    root.bind("<Escape>", lambda _e: _close())
    root.protocol("WM_DELETE_WINDOW", _close)

    cat_list.selection_set(0)
    _refresh_list()
    cmd_list.focus_set()

    if owns_root:
        root.lift()
        root.attributes("-topmost", True)
        root.after(180, lambda: root.attributes("-topmost", False))
        root.focus_force()
        if block:
            root.mainloop()
        else:
            root.update()
    else:
        root.lift()
        root.focus_force()
        if block:
            root.wait_window()


def install_result_menubar(
    root: tk.Tk,
    *,
    on_copy_all: Callable[[], None],
    on_copy_errors: Callable[[], None],
    on_copy_logs: Callable[[], None],
    on_copy_selection: Callable[[], None],
    on_goto: Callable[[str], None] | None = None,
    on_close: Callable[[], None],
) -> None:
    """Attach an English menubar to a result dialog window."""
    menubar = tk.Menu(root, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)

    file_m = tk.Menu(menubar, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
    file_m.add_command(label="Copy report", command=on_copy_all, accelerator="Ctrl+Shift+C")
    file_m.add_command(label="Copy errors", command=on_copy_errors, accelerator="Ctrl+Shift+E")
    file_m.add_command(label="Copy logs", command=on_copy_logs, accelerator="Ctrl+Shift+L")
    file_m.add_separator()
    file_m.add_command(label="Close", command=on_close, accelerator="Esc")
    menubar.add_cascade(label="File", menu=file_m)

    edit_m = tk.Menu(menubar, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
    edit_m.add_command(label="Copy selection", command=on_copy_selection, accelerator="Ctrl+C")
    edit_m.add_command(
        label="Command menu",
        command=lambda: show_command_menu(parent=root, block=False),
        accelerator="F1",
    )
    menubar.add_cascade(label="Edit", menu=edit_m)

    nav_m = tk.Menu(menubar, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
    if on_goto:
        nav_m.add_command(label="Top", command=lambda: on_goto("top"), accelerator="Home")
        nav_m.add_command(label="Findings", command=lambda: on_goto("findings"))
        nav_m.add_command(label="Raw log", command=lambda: on_goto("raw"))
        nav_m.add_command(label="Bottom", command=lambda: on_goto("bottom"), accelerator="End")
    else:
        nav_m.add_command(label="(navigation unavailable)", state="disabled")
    menubar.add_cascade(label="Navigate", menu=nav_m)

    cmd_m = tk.Menu(menubar, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
    by_cat = commands_by_category()
    for cat, items in by_cat.items():
        sub = tk.Menu(cmd_m, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
        for entry in items:

            def _open(eid: str = entry.id) -> None:
                show_command_menu(parent=root, block=False, initial_query=eid)

            sub.add_command(
                label=f"{entry.title_en} — {entry.synopsis}",
                command=_open,
            )
        cmd_m.add_cascade(label=cat, menu=sub)
    cmd_m.add_separator()
    cmd_m.add_command(
        label="Open full browser",
        command=lambda: show_command_menu(parent=root, block=False),
        accelerator="F1",
    )
    menubar.add_cascade(label="Commands", menu=cmd_m)

    help_m = tk.Menu(menubar, tearoff=0, bg=_BG_PANEL, fg=_TEXT, activebackground=_BG_SEL)
    help_m.add_command(
        label="Command help",
        command=lambda: show_command_menu(parent=root, block=False),
        accelerator="F1",
    )
    help_m.add_command(
        label="About",
        command=lambda: _about(root),
    )
    menubar.add_cascade(label="Help", menu=help_m)

    root.config(menu=menubar)
    root.bind("<F1>", lambda _e: (show_command_menu(parent=root, block=False), "break"))


def _about(parent: tk.Misc) -> None:
    win = tk.Toplevel(parent)
    win.title("About")
    win.configure(bg=_BG)
    win.geometry("420x200")
    if isinstance(parent, tk.Wm):
        win.transient(parent)
    font_b = _pick_font(win, 11)
    tk.Label(
        win,
        text="chabokan-ctl · command menu",
        font=_pick_font(win, 13, bold=True),
        fg=_TEXT,
        bg=_BG,
    ).pack(pady=20)
    tk.Label(
        win,
        text="F1 command menu · Esc close · ↑↓ navigate",
        font=font_b,
        fg=_TEXT_MUTED,
        bg=_BG,
    ).pack()
    _button(
        win, text="OK", command=win.destroy, font=_pick_font(win, 10, bold=True), primary=True
    ).pack(pady=16)
