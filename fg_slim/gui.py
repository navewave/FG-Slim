"""Dark-mode tkinter desktop GUI for FG-Slim."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Dict, Optional, Set

from fg_slim.core import history
from fg_slim.core.base import GameModule, ScanResult
from fg_slim.core.steam import find_game_dir
from fg_slim.games import ALL_MODULES

BG_DARK = "#12151c"
BG_PANEL = "#1b202b"
BG_CARD = "#232938"
FG_TEXT = "#e6eaf2"
FG_MUTED = "#8d96aa"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6aa0ff"
DANGER = "#e05d5d"


def _fmt_gb(b: int) -> str:
    return f"{b / 1e9:.2f} GB"


class FGSlimApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("FG-Slim  |  Fighting Game Shrinker")
        self.geometry("920x620")
        self.minsize(780, 520)
        self.configure(bg=BG_DARK)

        self._style = ttk.Style(self)
        self._style.theme_use("clam")
        self._style.configure("TProgressbar", troughcolor=BG_CARD, background=ACCENT, bordercolor=BG_CARD)

        self._game_dirs: Dict[str, Optional[Path]] = {}
        self._current_mod: Optional[GameModule] = None
        self._current_scan: Optional[ScanResult] = None
        self._option_vars: Dict[str, tk.BooleanVar] = {}
        self._keep_backup_var = tk.BooleanVar(value=True)
        self._busy = False

        self._build_ui()
        self._refresh_game_list()

    def _build_ui(self) -> None:
        # Left sidebar
        sidebar = tk.Frame(self, bg=BG_PANEL, width=250)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=(10, 5), pady=10)
        sidebar.pack_propagate(False)

        tk.Label(
            sidebar, text="FG-Slim", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 16, "bold")
        ).pack(anchor="w", padx=14, pady=(14, 2))
        tk.Label(
            sidebar, text="Steam Fighting Game Shrinker", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9)
        ).pack(anchor="w", padx=14, pady=(0, 10))

        self._listbox = tk.Listbox(
            sidebar,
            bg=BG_CARD,
            fg=FG_TEXT,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief=tk.FLAT,
            highlightthickness=0,
            font=("Segoe UI", 10),
            activestyle="none",
        )
        self._listbox.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self._listbox.bind("<<ListboxSelect>>", self._on_select_game)

        # Right main panel
        right = tk.Frame(self, bg=BG_PANEL)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 10), pady=10)

        hdr = tk.Frame(right, bg=BG_PANEL)
        hdr.pack(fill=tk.X, padx=16, pady=(14, 6))

        self._title_lbl = tk.Label(hdr, text="Select a game", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 15, "bold"))
        self._title_lbl.pack(anchor="w")
        self._path_lbl = tk.Label(hdr, text="", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9))
        self._path_lbl.pack(anchor="w")
        self._note_lbl = tk.Label(hdr, text="", bg=BG_PANEL, fg="#f5b942", font=("Segoe UI", 9, "bold"))
        self._note_lbl.pack(anchor="w", pady=(2, 0))

        # Scrollable options area
        opt_outer = tk.Frame(right, bg=BG_CARD)
        opt_outer.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        self._canvas = tk.Canvas(opt_outer, bg=BG_CARD, highlightthickness=0)
        scrollbar = ttk.Scrollbar(opt_outer, orient="vertical", command=self._canvas.yview)
        self._opt_frame = tk.Frame(self._canvas, bg=BG_CARD)
        self._opt_frame.bind(
            "<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )
        self._canvas.create_window((0, 0), window=self._opt_frame, anchor="nw")
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Summary & action bar
        bar = tk.Frame(right, bg=BG_PANEL)
        bar.pack(fill=tk.X, padx=16, pady=(4, 8))

        self._summary_lbl = tk.Label(bar, text="", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold"))
        self._summary_lbl.pack(anchor="w", pady=(0, 6))

        btns = tk.Frame(bar, bg=BG_PANEL)
        btns.pack(fill=tk.X)

        tk.Checkbutton(
            btns,
            text="Keep backup",
            variable=self._keep_backup_var,
            bg=BG_PANEL,
            fg=FG_TEXT,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=FG_TEXT,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 12))

        self._btn_rescan = self._make_btn(btns, "Rescan", BG_CARD, self._rescan_current)
        self._btn_rescan.pack(side=tk.LEFT, padx=4)
        self._btn_restore = self._make_btn(btns, "Restore Backup", DANGER, self._restore_current)
        self._btn_restore.pack(side=tk.LEFT, padx=4)
        self._btn_apply = self._make_btn(btns, "Slim Selected", ACCENT, self._apply_current)
        self._btn_apply.pack(side=tk.RIGHT)

        self._progress = ttk.Progressbar(right, mode="determinate", maximum=100)
        self._progress.pack(fill=tk.X, padx=16, pady=(0, 6))

        self._log = tk.Text(
            right, height=6, bg=BG_DARK, fg=FG_MUTED, relief=tk.FLAT, font=("Consolas", 9), state=tk.DISABLED
        )
        self._log.pack(fill=tk.X, padx=16, pady=(0, 12))

    def _make_btn(self, parent, text, bg, cmd) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg="#ffffff",
            activebackground=ACCENT_HOVER,
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )

    def _append_log(self, msg: str) -> None:
        self._log.configure(state=tk.NORMAL)
        self._log.insert(tk.END, msg + "\n")
        self._log.see(tk.END)
        self._log.configure(state=tk.DISABLED)

    def _refresh_game_list(self) -> None:
        self._listbox.delete(0, tk.END)
        self._game_dirs.clear()
        first_installed = None
        for idx, mod in enumerate(ALL_MODULES):
            gdir = find_game_dir(mod.app_id, mod.dir_hints)
            self._game_dirs[mod.id] = gdir
            tag = " [Installed]" if gdir else " (Not installed)"
            self._listbox.insert(tk.END, f"{mod.name}{tag}")
            if not gdir:
                self._listbox.itemconfig(idx, fg=FG_MUTED)
            elif first_installed is None:
                first_installed = idx
        if first_installed is not None:
            self._listbox.selection_set(first_installed)
            self._on_select_game()

    def _on_select_game(self, _event=None) -> None:
        sel = self._listbox.curselection()
        if not sel or self._busy:
            return
        mod = ALL_MODULES[sel[0]]
        self._current_mod = mod
        gdir = self._game_dirs.get(mod.id)
        self._title_lbl.configure(text=mod.name)
        self._path_lbl.configure(text=str(gdir) if gdir else "Not installed in Steam")
        self._note_lbl.configure(text=mod.launch_options_note)
        if gdir:
            self._rescan_current()
        else:
            self._clear_options("Install this game in Steam to scan and slim it.")

    def _clear_options(self, message: str = "") -> None:
        for w in self._opt_frame.winfo_children():
            w.destroy()
        self._option_vars.clear()
        self._current_scan = None
        self._summary_lbl.configure(text=message)

    def _rescan_current(self) -> None:
        if not self._current_mod or self._busy:
            return
        gdir = self._game_dirs.get(self._current_mod.id)
        if not gdir:
            return
        self._set_busy(True)
        self._append_log(f"Scanning {self._current_mod.name}...")

        def work():
            try:
                res = self._current_mod.scan(gdir)
                self.after(0, lambda: self._populate_scan(res))
            except Exception as exc:
                self.after(0, lambda: self._append_log(f"Scan error: {exc}"))
            finally:
                self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=work, daemon=True).start()

    def _populate_scan(self, res: ScanResult) -> None:
        self._clear_options()
        self._current_scan = res
        if res.notes:
            self._append_log(res.notes)
        if not res.options:
            self._summary_lbl.configure(text=f"Current size: {_fmt_gb(res.total_bytes)} (No slim options available)")
            return

        for opt in res.options:
            var = tk.BooleanVar(value=opt.default)
            var.trace_add("write", lambda *_: self._update_summary())
            self._option_vars[opt.id] = var
            row = tk.Frame(self._opt_frame, bg=BG_CARD)
            row.pack(fill=tk.X, pady=3, padx=4)
            sz_txt = f" (~{_fmt_gb(opt.size_bytes)})" if opt.size_bytes > 0 else ""
            cb = tk.Checkbutton(
                row,
                text=f"{opt.label}{sz_txt}",
                variable=var,
                bg=BG_CARD,
                fg=FG_TEXT,
                selectcolor=BG_DARK,
                activebackground=BG_CARD,
                activeforeground=FG_TEXT,
                font=("Segoe UI", 10, "bold"),
            )
            cb.pack(anchor="w")
            tk.Label(row, text=f"    {opt.description}", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(anchor="w")

        self._update_summary()

    def _update_summary(self) -> None:
        if not self._current_scan:
            return
        saved = sum(
            opt.size_bytes
            for opt in self._current_scan.options
            if self._option_vars.get(opt.id) and self._option_vars[opt.id].get()
        )
        orig = self._current_scan.total_bytes
        after = max(0, orig - saved)
        self._summary_lbl.configure(
            text=f"Estimated: {_fmt_gb(orig)} -> {_fmt_gb(after)}  (Save ~{_fmt_gb(saved)})"
        )

    def _apply_current(self) -> None:
        if not self._current_mod or not self._current_scan or self._busy:
            return
        gdir = self._game_dirs.get(self._current_mod.id)
        if not gdir:
            return
        selected: Set[str] = {oid for oid, v in self._option_vars.items() if v.get()}
        if not selected:
            messagebox.showinfo("FG-Slim", "Select at least one option.")
            return
        if not messagebox.askyesno("Confirm Slim", f"Apply selected slim options to {self._current_mod.name}?"):
            return

        self._set_busy(True)
        keep_bak = self._keep_backup_var.get()
        offered = [o.id for o in self._current_scan.options]

        def on_prog(done: int, total: int, msg: str) -> None:
            pct = int((done * 100) / total) if total > 0 else 0
            self.after(0, lambda: self._progress.configure(value=pct))

        def work():
            try:
                summary = history.slim(self._current_mod, gdir, selected, offered, keep_bak, on_prog)
                self.after(0, lambda: self._append_log(summary))
                self.after(0, lambda: messagebox.showinfo("FG-Slim", summary))
                self.after(0, self._rescan_current)
            except Exception as exc:
                self.after(0, lambda: self._append_log(f"Apply error: {exc}"))
                self.after(0, lambda: messagebox.showerror("Error", str(exc)))
            finally:
                self.after(0, lambda: self._progress.configure(value=0))
                self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=work, daemon=True).start()

    def _restore_current(self) -> None:
        if not self._current_mod or self._busy:
            return
        gdir = self._game_dirs.get(self._current_mod.id)
        if not gdir:
            return
        self._set_busy(True)

        def work():
            try:
                msg = history.undo(self._current_mod, gdir)
                self.after(0, lambda: self._append_log(msg))
                self.after(0, lambda: messagebox.showinfo("Restore", msg))
                self.after(0, self._rescan_current)
            except Exception as exc:
                self.after(0, lambda: messagebox.showerror("Error", str(exc)))
            finally:
                self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=work, daemon=True).start()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        self._btn_rescan.configure(state=state)
        self._btn_apply.configure(state=state)
        self._btn_restore.configure(state=state)


def launch_gui() -> None:
    app = FGSlimApp()
    app.mainloop()
