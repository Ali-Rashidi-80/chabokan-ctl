# GUI and menu

`chabokan menu` opens an interactive **Tk** command browser on Windows (when Tkinter is
available). On headless hosts or with `--no-gui`, it prints the same English catalog to
the terminal.

```bash
chabokan menu
chabokan menu ship
chabokan menu --no-gui
CHABOKAN_HEADLESS=1 chabokan menu
```

Global flags (`--plain`, `--json`, etc.) must appear **before** the subcommand.

---

## Command menu

- **Keyboard:** arrow keys navigate categories; Enter runs or drills into a command card.
- **Search:** type to filter command ids (e.g. `ship`, `doctor`, `ftp`).
- **Cards:** each entry shows the exact CLI invocation, short description, and related flags.

Implementation: `ui/menu_app.py` → `show_command_menu()`.

---

## Result dialogs

After `doctor`, `file-logs`, or `ship`, Rich output can open a **Tk result window** with:

| Menubar | Actions |
|---------|---------|
| **File** | Copy selection, save transcript |
| **Edit** | Open command menu (F1) |
| **Navigate** | Jump to sections (issues, health, FTP recap, …) |
| **Commands** | Browse command tree by category |
| **Help** | Open command menu (F1) |

Disable dialogs:

```bash
chabokan ship all --no-gui
chabokan doctor api --no-gui
```

Or set `CHABOKAN_HEADLESS=1`.

---

## Windows helper

`scripts/chabokan.ps1` sets UTF-8 console encoding before invoking the package:

```powershell
.\scripts\chabokan.ps1 menu
.\scripts\chabokan.ps1 ship all --preflight
```

---

## Product language

All menu labels, dialog copy, and CLI help are **English-only**. Persian terminal
experiments use `chabokan rtl-probe` — not the product UI. See [i18n-persian.md](i18n-persian.md).
