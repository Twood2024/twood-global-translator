"""
twood全域翻譯助手 (Windows System-Wide)
Global Hotkeys:
  - Alt + Q         : Snip any screen region (local manga, PDF, game, subtitles)
  - Alt + R         : Re-translate last snipped region (ideal for games/subtitles)
  - Alt + W         : Translate highlighted text (auto: Foreign -> zh-HK, Chinese -> English)
  - Alt + E         : In-place Input Box Translate & Replace (type Chinese -> press Alt+E -> replaced with English!)
  - Alt + Shift + T : Toggle Quick Bi-directional Translator Window
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk
from pathlib import Path

# Ensure sibling modules resolve cleanly regardless of working directory
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import (
    APP_NAME,
    ENGLISH_TONE_OPTIONS,
    LOCATION_OPTIONS,
    MODEL_OPTIONS,
    TARGET_LANG_OPTIONS,
    load_config,
    save_config,
)
from snip_overlay import BubbleOverlayWindow, FloatingResultCard, SnipSelector, grab_region
from vertex_adc import VertexAdcClient
from win_native import (
    MOD_ALT,
    MOD_SHIFT,
    VK_E,
    VK_Q,
    VK_R,
    VK_T,
    VK_W,
    GlobalHotkeyManager,
    capture_selected_text,
    enable_dpi_awareness,
    get_cursor_pos,
    get_primary_work_area,
    get_virtual_screen_bounds,
    make_window_no_activate,
    paste_text_in_place,
    set_clipboard_text,
)


class ToastNotifier:
    """Non-focus-stealing bottom-right toast notification."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.win: tk.Toplevel | None = None
        self._after_id: str | None = None

    def show(self, message: str, is_error: bool = False, duration_ms: int = 2400) -> None:
        self.hide()
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-disabled", True)
        except Exception:
            pass

        bg = "#7f1d1d" if is_error else "#0f172a"
        border = "#f87171" if is_error else "#3b82f6"
        frame = tk.Frame(win, bg=bg, highlightbackground=border, highlightthickness=2, padx=14, pady=9)
        frame.pack()
        lbl = tk.Label(
            frame,
            text=message,
            bg=bg,
            fg="#f8fafc",
            font=("Microsoft JhengHei UI", 10, "bold"),
            wraplength=340,
            justify="left",
        )
        lbl.pack()

        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        wk_left, wk_top, wk_right, wk_bottom = get_primary_work_area()
        x = max(wk_left + 12, wk_right - w - 18)
        y = max(wk_top + 12, wk_bottom - h - 68)
        win.geometry(f"+{x}+{y}")
        make_window_no_activate(win)

        self.win = win
        if duration_ms > 0:
            self._after_id = self.root.after(duration_ms, self.hide)

    def hide(self) -> None:
        if self._after_id:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self.win:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None


class FloatingDockBar:
    """
    Persistent always-on-top bottom-right translation bar with WS_EX_NOACTIVATE.
    Clicking buttons NEVER steals focus from Discord, Word, PDF, or games!
    """

    def __init__(
        self,
        root: tk.Tk,
        cfg: dict,
        callbacks: dict,
        on_state_changed,
    ) -> None:
        self.root = root
        self.cfg = cfg
        self.callbacks = callbacks
        self.on_state_changed = on_state_changed
        self.collapsed = bool(cfg.get("dock_collapsed", False))

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#0f172a")
        try:
            self.win.attributes("-alpha", 0.94)
        except Exception:
            pass

        self.container = tk.Frame(
            self.win,
            bg="#0f172a",
            highlightbackground="#3b82f6",
            highlightthickness=2,
            padx=4,
            pady=4,
        )
        self.container.pack()

        self._drag_origin_x = 0
        self._drag_origin_y = 0
        self._win_origin_x = 0
        self._win_origin_y = 0
        self._dragged = False

        self._render_buttons()
        self._place_initial_position()
        make_window_no_activate(self.win)

    def _make_pill(
        self,
        parent: tk.Frame,
        text: str,
        cmd,
        bg: str = "#1e293b",
        hover_bg: str = "#2563eb",
        fg: str = "#f8fafc",
        padx: int = 9,
    ) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            padx=padx,
            pady=5,
            font=("Microsoft JhengHei UI", 9, "bold"),
            cursor="hand2",
        )
        lbl.bind("<Enter>", lambda _e: lbl.configure(bg=hover_bg, fg="#ffffff"))
        lbl.bind("<Leave>", lambda _e: lbl.configure(bg=bg, fg=fg))
        lbl.bind("<ButtonRelease-1>", lambda _e: cmd())
        return lbl

    def _bind_drag(self, widget: tk.Widget, click_cmd=None) -> None:
        def on_down(e: tk.Event) -> None:
            self._drag_origin_x = e.x_root
            self._drag_origin_y = e.y_root
            self._win_origin_x = self.win.winfo_x()
            self._win_origin_y = self.win.winfo_y()
            self._dragged = False

        def on_move(e: tk.Event) -> None:
            dx = e.x_root - self._drag_origin_x
            dy = e.y_root - self._drag_origin_y
            if abs(dx) > 3 or abs(dy) > 3:
                self._dragged = True
            self.win.geometry(f"+{self._win_origin_x + dx}+{self._win_origin_y + dy}")

        def on_up(_e: tk.Event) -> None:
            if self._dragged:
                self.cfg["dock_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
                self.on_state_changed()
            elif click_cmd:
                click_cmd()

        widget.bind("<ButtonPress-1>", on_down)
        widget.bind("<B1-Motion>", on_move)
        widget.bind("<ButtonRelease-1>", on_up)

    def _render_buttons(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()

        if self.collapsed:
            pill = tk.Label(
                self.container,
                text=" 譯 ",
                bg="#2563eb",
                fg="#ffffff",
                padx=8,
                pady=5,
                font=("Microsoft JhengHei UI", 10, "bold"),
                cursor="hand2",
            )
            pill.pack()
            pill.bind("<Enter>", lambda _e: pill.configure(bg="#1d4ed8"))
            pill.bind("<Leave>", lambda _e: pill.configure(bg="#2563eb"))
            self._bind_drag(pill, click_cmd=self.toggle_collapse)
            return

        handle = tk.Label(
            self.container,
            text="⋮",
            bg="#0f172a",
            fg="#64748b",
            padx=4,
            pady=5,
            font=("Segoe UI", 10, "bold"),
            cursor="fleur",
        )
        handle.pack(side="left")
        self._bind_drag(handle)

        buttons = [
            ("截圖", self.callbacks["snip"], "#2563eb", "#1d4ed8", "#ffffff"),
            ("重翻", self.callbacks["resnip"], "#1e293b", "#334155", "#e2e8f0"),
            ("選字", self.callbacks["selection"], "#1e293b", "#2563eb", "#f8fafc"),
            ("中→英", self.callbacks["inplace"], "#0f766e", "#0d9488", "#ffffff"),
            ("視窗", self.callbacks["toggle_win"], "#1e293b", "#334155", "#93c5fd"),
            ("−", self.toggle_collapse, "#0f172a", "#334155", "#94a3b8"),
        ]
        for text, cmd, bg, hbg, fg in buttons:
            btn = self._make_pill(self.container, text, cmd, bg=bg, hover_bg=hbg, fg=fg, padx=8 if text != "−" else 6)
            btn.pack(side="left", padx=2)

    def _place_initial_position(self) -> None:
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        h = self.win.winfo_reqheight()
        wk_left, wk_top, wk_right, wk_bottom = get_primary_work_area()
        v_left, v_top, v_w, v_h = get_virtual_screen_bounds()

        saved = self.cfg.get("dock_pos")
        if isinstance(saved, list) and len(saved) == 2:
            sx, sy = int(saved[0]), int(saved[1])
            if v_left - 20 <= sx <= v_left + v_w - 40 and v_top - 20 <= sy <= v_top + v_h - 30:
                self.win.geometry(f"+{sx}+{sy}")
                return

        x = max(wk_left + 12, wk_right - w - 16)
        y = max(wk_top + 12, wk_bottom - h - 14)
        self.win.geometry(f"+{x}+{y}")

    def toggle_collapse(self) -> None:
        old_right = self.win.winfo_x() + self.win.winfo_width()
        old_bottom = self.win.winfo_y() + self.win.winfo_height()

        self.collapsed = not self.collapsed
        self.cfg["dock_collapsed"] = self.collapsed
        self._render_buttons()
        self.win.update_idletasks()

        new_w = self.win.winfo_reqwidth()
        new_h = self.win.winfo_reqheight()
        v_left, v_top, v_w, v_h = get_virtual_screen_bounds()
        nx = max(v_left + 8, min(v_left + v_w - new_w - 8, old_right - new_w))
        ny = max(v_top + 8, min(v_top + v_h - new_h - 8, old_bottom - new_h))
        self.win.geometry(f"+{nx}+{ny}")
        self.cfg["dock_pos"] = [nx, ny]
        self.on_state_changed()
        make_window_no_activate(self.win)

    def hide(self) -> None:
        try:
            self.win.withdraw()
        except Exception:
            pass

    def show(self) -> None:
        try:
            self.win.deiconify()
            make_window_no_activate(self.win)
        except Exception:
            pass

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass


class DesktopTranslatorApp:
    def __init__(self) -> None:
        enable_dpi_awareness()
        self.cfg = load_config()
        self.client = VertexAdcClient()
        self._ui_queue: queue.Queue = queue.Queue()
        self._busy_snip = False
        self._active_overlay: BubbleOverlayWindow | None = None
        self._active_card: FloatingResultCard | None = None

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("780x630")
        self.root.minsize(700, 540)
        self.root.configure(bg="#0b1120")
        if self.cfg.get("always_on_top", True):
            self.root.attributes("-topmost", True)

        self.toast = ToastNotifier(self.root)
        self._setup_styles()
        self._build_ui()

        # Persistent bottom-right floating dock (never steals focus!)
        self.dock = FloatingDockBar(
            self.root,
            self.cfg,
            callbacks={
                "snip": self.start_snip_translate,
                "resnip": self.retranslate_last_region,
                "selection": lambda: threading.Thread(target=self._run_selection_translate, daemon=True).start(),
                "inplace": lambda: threading.Thread(target=self._run_inplace_translate, daemon=True).start(),
                "toggle_win": self.toggle_window,
            },
            on_state_changed=lambda: save_config(self.cfg),
        )

        # Optional system-wide hotkeys (can be disabled in settings to avoid conflicts)
        self.hotkeys: GlobalHotkeyManager | None = None
        self._sync_hotkeys()

        # Clicking X hides main window while keeping the bottom-right dock ready
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        # Start unobtrusively with only the bottom-right floating dock visible
        self.root.withdraw()
        self.toast.show(f"{APP_NAME} 翻譯欄已在右下角就緒（點「視窗」開啟雙向打字與設定）", duration_ms=3200)

        self._poll_ui_queue()
        self._check_adc_async()

    def _sync_hotkeys(self) -> None:
        if self.hotkeys:
            self.hotkeys.stop()
            self.hotkeys = None
        if not self.cfg.get("enable_hotkeys", True):
            return
        self.hotkeys = GlobalHotkeyManager(self._on_hotkey_thread)
        self.hotkeys.start(
            [
                ("snip", MOD_ALT, VK_Q),
                ("resnip", MOD_ALT, VK_R),
                ("selection", MOD_ALT, VK_W),
                ("inplace", MOD_ALT, VK_E),
                ("toggle_win", MOD_ALT | MOD_SHIFT, VK_T),
            ]
        )

    def _setup_styles(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground="#1e293b",
            background="#1e293b",
            foreground="#f8fafc",
            arrowcolor="#93c5fd",
            bordercolor="#334155",
        )

    def _build_ui(self) -> None:
        bg = "#0b1120"
        card_bg = "#111827"
        fg = "#f8fafc"
        muted = "#94a3b8"

        # Header
        top = tk.Frame(self.root, bg=bg, padx=14, pady=10)
        top.pack(fill="x")

        tk.Label(
            top, text=APP_NAME, bg=bg, fg=fg,
            font=("Microsoft JhengHei UI", 13, "bold"),
        ).pack(side="left")

        self.status_lbl = tk.Label(
            top, text="檢查 Vertex AI 連線中…", bg="#1e293b", fg="#93c5fd",
            padx=9, pady=3, font=("Microsoft JhengHei UI", 9, "bold"),
        )
        self.status_lbl.pack(side="right")

        # Hotkey action strip
        strip = tk.Frame(self.root, bg=card_bg, padx=10, pady=8, highlightbackground="#1f2937", highlightthickness=1)
        strip.pack(fill="x", padx=14, pady=(0, 10))

        def action_btn(text: str, cmd, accent: bool = False) -> tk.Button:
            b = tk.Button(
                strip,
                text=text,
                command=cmd,
                bg="#2563eb" if accent else "#1e293b",
                fg="#ffffff",
                activebackground="#1d4ed8" if accent else "#334155",
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                padx=10,
                pady=5,
                font=("Microsoft JhengHei UI", 9, "bold"),
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 6))
            return b

        action_btn("截圖翻譯 (Alt+Q)", self.start_snip_translate, accent=True)
        action_btn("重翻上次 (Alt+R)", self.retranslate_last_region)
        action_btn("連線設定", self.open_connection_dialog)
        action_btn("背景隱藏", self.hide_window)

        quit_btn = tk.Button(
            strip, text="完全結束", command=self.quit_app,
            bg="#450a0a", fg="#fecaca", activebackground="#7f1d1d", activeforeground="#ffffff",
            relief="flat", bd=0, padx=8, pady=5, font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        )
        quit_btn.pack(side="right")

        # Quick settings bar (Model, Tone, Target Lang + Checkboxes on dedicated row)
        cfg_bar = tk.Frame(self.root, bg=card_bg, padx=12, pady=10, highlightbackground="#1f2937", highlightthickness=1)
        cfg_bar.pack(fill="x", padx=14, pady=(0, 10))

        def make_dark_dropdown(parent_frame: tk.Frame, var: tk.StringVar, options: list[tuple[str, str]], on_pick, width: int = 24) -> tk.Menubutton:
            mb = tk.Menubutton(
                parent_frame,
                textvariable=var,
                bg="#1e293b",
                fg="#f8fafc",
                activebackground="#2563eb",
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                highlightbackground="#334155",
                highlightthickness=1,
                padx=10,
                pady=4,
                width=width,
                anchor="w",
                indicatoron=True,
                font=("Microsoft JhengHei UI", 9, "bold"),
                cursor="hand2",
            )
            menu = tk.Menu(
                mb,
                tearoff=False,
                bg="#1e293b",
                fg="#f8fafc",
                activebackground="#2563eb",
                activeforeground="#ffffff",
                font=("Microsoft JhengHei UI", 9),
            )
            for value, label in options:
                menu.add_command(label=label, command=lambda v=value, l=label: on_pick(v, l))
            mb.configure(menu=menu)
            return mb

        row1 = tk.Frame(cfg_bar, bg=card_bg)
        row1.pack(fill="x", pady=(0, 7))

        tk.Label(row1, text="模型：", bg=card_bg, fg=muted, font=("Microsoft JhengHei UI", 9)).pack(side="left")
        self.model_var = tk.StringVar(value=self.cfg.get("text_model", "gemini-3.8-flash"))

        def pick_model(val: str, _lbl: str) -> None:
            if val == "__custom__":
                self._prompt_custom_model()
                return
            self.model_var.set(val)
            self._on_quick_setting_change()

        model_choices = [(mid, f"{mid} — {desc.split('（')[-1].rstrip('）')}" if "（" in desc else desc) for mid, desc in MODEL_OPTIONS]
        model_choices.append(("__custom__", "手動輸入自訂模型 ID…"))
        self.model_btn = make_dark_dropdown(row1, self.model_var, model_choices, pick_model, width=22)
        self.model_btn.pack(side="left", padx=(2, 16))

        tk.Label(row1, text="中翻英語氣：", bg=card_bg, fg=muted, font=("Microsoft JhengHei UI", 9)).pack(side="left")
        self.tone_map = {label: code for code, label in ENGLISH_TONE_OPTIONS}
        self.tone_rev = {code: label for code, label in ENGLISH_TONE_OPTIONS}
        self.tone_var = tk.StringVar(value=self.tone_rev.get(self.cfg.get("english_tone", "natural"), ENGLISH_TONE_OPTIONS[0][1]))

        def pick_tone(_val: str, lbl: str) -> None:
            self.tone_var.set(lbl)
            self._on_quick_setting_change()

        self.tone_btn = make_dark_dropdown(row1, self.tone_var, ENGLISH_TONE_OPTIONS, pick_tone, width=24)
        self.tone_btn.pack(side="left", padx=(2, 0))

        row2 = tk.Frame(cfg_bar, bg=card_bg)
        row2.pack(fill="x", pady=(0, 7))

        tk.Label(row2, text="外文譯為：", bg=card_bg, fg=muted, font=("Microsoft JhengHei UI", 9)).pack(side="left")
        self.lang_map = {label: code for code, label in TARGET_LANG_OPTIONS}
        self.lang_rev = {code: label for code, label in TARGET_LANG_OPTIONS}
        self.lang_var = tk.StringVar(value=self.lang_rev.get(self.cfg.get("target_lang", "zh-HK"), TARGET_LANG_OPTIONS[0][1]))

        def pick_lang(_val: str, lbl: str) -> None:
            self.lang_var.set(lbl)
            self._on_quick_setting_change()

        self.lang_btn = make_dark_dropdown(row2, self.lang_var, TARGET_LANG_OPTIONS, pick_lang, width=28)
        self.lang_btn.pack(side="left", padx=(2, 0))

        row3 = tk.Frame(cfg_bar, bg=card_bg)
        row3.pack(fill="x")

        self.overlay_var = tk.BooleanVar(value=self.cfg.get("vision_overlay_mode", "overlay") == "overlay")
        tk.Checkbutton(
            row3, text="截圖原位氣泡覆蓋", variable=self.overlay_var,
            command=self._on_quick_setting_change,
            bg=card_bg, fg=fg, selectcolor="#1e293b", activebackground=card_bg, activeforeground=fg,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side="left", padx=(0, 14))

        self.topmost_var = tk.BooleanVar(value=bool(self.cfg.get("always_on_top", True)))
        tk.Checkbutton(
            row3, text="視窗置頂", variable=self.topmost_var,
            command=self._on_quick_setting_change,
            bg=card_bg, fg=fg, selectcolor="#1e293b", activebackground=card_bg, activeforeground=fg,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side="left", padx=(0, 14))

        self.hotkeys_var = tk.BooleanVar(value=bool(self.cfg.get("enable_hotkeys", True)))
        tk.Checkbutton(
            row3, text="啟用全域熱鍵", variable=self.hotkeys_var,
            command=self._on_quick_setting_change,
            bg=card_bg, fg=fg, selectcolor="#1e293b", activebackground=card_bg, activeforeground=fg,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side="left")

        # Bi-directional Quick Translate Box (Type Chinese -> English or paste anything)
        editor = tk.Frame(self.root, bg=bg, padx=14)
        editor.pack(fill="both", expand=True)

        src_head = tk.Frame(editor, bg=bg)
        src_head.pack(fill="x", pady=(0, 4))
        tk.Label(
            src_head, text="輸入原文（打中文自動翻英文，貼外文自動翻繁中 · Ctrl+Enter 翻譯）",
            bg=bg, fg=muted, font=("Microsoft JhengHei UI", 9),
        ).pack(side="left")

        self.src_text = tk.Text(
            editor, height=6, wrap="word", bg="#111827", fg="#f8fafc",
            insertbackground="#60a5fa", relief="flat", padx=10, pady=8,
            highlightbackground="#334155", highlightthickness=1,
            font=("Microsoft JhengHei UI", 11),
        )
        self.src_text.pack(fill="both", expand=True)
        self.src_text.bind("<Control-Return>", lambda _e: self._translate_editor("auto"))

        mid_btns = tk.Frame(editor, bg=bg, pady=8)
        mid_btns.pack(fill="x")

        tk.Button(
            mid_btns, text="智能翻譯 (Ctrl+Enter)", command=lambda: self._translate_editor("auto"),
            bg="#2563eb", fg="#ffffff", activebackground="#1d4ed8", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=5, font=("Microsoft JhengHei UI", 10, "bold"), cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            mid_btns, text="強制翻英文", command=lambda: self._translate_editor("to_english"),
            bg="#0f766e", fg="#ffffff", activebackground="#115e59", activeforeground="#ffffff",
            relief="flat", bd=0, padx=10, pady=5, font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            mid_btns, text="清空", command=self._clear_editor,
            bg="#1e293b", fg="#cbd5e1", activebackground="#334155", activeforeground="#ffffff",
            relief="flat", bd=0, padx=10, pady=5, font=("Microsoft JhengHei UI", 9), cursor="hand2",
        ).pack(side="left")

        self.copy_out_btn = tk.Button(
            mid_btns, text="複製譯文", command=self._copy_output,
            bg="#1e293b", fg="#93c5fd", activebackground="#334155", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=5, font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        )
        self.copy_out_btn.pack(side="right")

        self.out_text = tk.Text(
            editor, height=7, wrap="word", bg="#0f172a", fg="#e2e8f0",
            insertbackground="#60a5fa", relief="flat", padx=10, pady=8,
            highlightbackground="#1d4ed8", highlightthickness=1,
            font=("Microsoft JhengHei UI", 11),
        )
        self.out_text.pack(fill="both", expand=True)

        # Bottom shortcut legend
        footer = tk.Label(
            self.root,
            text="右下角翻譯欄不搶焦點，可直接滑鼠點用（選字 / 中→英 / 截圖）；若無熱鍵衝突亦可勾選啟用全域熱鍵",
            bg="#0f172a", fg="#94a3b8", pady=7, padx=10, font=("Microsoft JhengHei UI", 9),
        )
        footer.pack(fill="x", side="bottom", pady=(8, 0))

    def _prompt_custom_model(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("自訂模型 ID")
        dlg.geometry("360x140")
        dlg.configure(bg="#0f172a")
        dlg.attributes("-topmost", True)
        dlg.grab_set()

        box = tk.Frame(dlg, bg="#0f172a", padx=14, pady=12)
        box.pack(fill="both", expand=True)
        tk.Label(box, text="輸入 Vertex AI 模型 ID（例如 gemini-3.1-pro）：", bg="#0f172a", fg="#e2e8f0", font=("Microsoft JhengHei UI", 9)).pack(anchor="w")
        ent = tk.Entry(box, bg="#1e293b", fg="#f8fafc", insertbackground="#60a5fa", relief="flat", font=("Consolas", 10))
        ent.insert(0, self.model_var.get())
        ent.pack(fill="x", ipady=5, pady=(6, 12))
        ent.focus_set()

        def apply_custom(_e=None) -> None:
            val = ent.get().strip()
            if val:
                self.model_var.set(val)
                self._on_quick_setting_change()
                self.toast.show(f"已切換模型：{val}", duration_ms=1800)
            dlg.destroy()

        ent.bind("<Return>", apply_custom)
        tk.Button(box, text="套用", command=apply_custom, bg="#2563eb", fg="#ffffff", relief="flat", padx=14, pady=4, font=("Microsoft JhengHei UI", 9, "bold")).pack(side="right")

    def _on_quick_setting_change(self, _event=None) -> None:
        model = self.model_var.get().strip() or "gemini-3.8-flash"
        tone = self.tone_map.get(self.tone_var.get(), "natural")
        lang = self.lang_map.get(self.lang_var.get(), "zh-HK")
        self.cfg["text_model"] = model
        self.cfg["vision_model"] = model
        self.cfg["english_tone"] = tone
        self.cfg["target_lang"] = lang
        self.cfg["vision_lang"] = lang
        self.cfg["vision_overlay_mode"] = "overlay" if self.overlay_var.get() else "card"
        self.cfg["always_on_top"] = bool(self.topmost_var.get())
        hotkeys_changed = bool(self.cfg.get("enable_hotkeys", True)) != bool(self.hotkeys_var.get())
        self.cfg["enable_hotkeys"] = bool(self.hotkeys_var.get())
        self.root.attributes("-topmost", self.cfg["always_on_top"])
        save_config(self.cfg)
        if hotkeys_changed:
            self._sync_hotkeys()
            self.toast.show(
                "已開啟全域快捷鍵" if self.cfg["enable_hotkeys"] else "已關閉全域快捷鍵（改用右下角翻譯欄操作）",
                duration_ms=2200,
            )

    def _check_adc_async(self) -> None:
        def worker() -> None:
            try:
                if self.cfg.get("connection_mode") == "cloud_gateway":
                    info = self.client.check_gateway_health(
                        self.cfg.get("gateway_url", ""),
                        self.cfg.get("gateway_token", ""),
                    )
                    proj = info.get("projectId") or "Cloud Run"
                    self._post_ui(lambda: self.status_lbl.configure(text=f"雲端閘道就緒 · {proj}", bg="#14532d", fg="#bbf7d0"))
                else:
                    proj = self.client.get_project_id(self.cfg.get("project_id", ""))
                    self.client.get_access_token(False)
                    self._post_ui(lambda: self.status_lbl.configure(text=f"本機 ADC 就緒 · {proj}", bg="#14532d", fg="#bbf7d0"))
            except Exception as err:
                msg = str(err)[:42]
                self._post_ui(lambda: self.status_lbl.configure(text=f"連線未就緒：{msg}", bg="#7f1d1d", fg="#fecaca"))

        threading.Thread(target=worker, daemon=True).start()

    def open_connection_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("連線設定（本機 ADC / Cloud Run 雲端閘道）")
        dlg.geometry("460x310")
        dlg.configure(bg="#0f172a")
        dlg.attributes("-topmost", True)
        dlg.grab_set()

        pad = tk.Frame(dlg, bg="#0f172a", padx=16, pady=14)
        pad.pack(fill="both", expand=True)

        tk.Label(pad, text="連線模式：", bg="#0f172a", fg="#e2e8f0", font=("Microsoft JhengHei UI", 10, "bold")).pack(anchor="w")
        mode_var = tk.StringVar(value=self.cfg.get("connection_mode", "adc"))
        modes_row = tk.Frame(pad, bg="#0f172a")
        modes_row.pack(fill="x", pady=(4, 10))
        tk.Radiobutton(
            modes_row, text="本機 gcloud ADC（需本機登入 gcloud）", variable=mode_var, value="adc",
            bg="#0f172a", fg="#f8fafc", selectcolor="#1e293b", activebackground="#0f172a", activeforeground="#f8fafc",
            font=("Microsoft JhengHei UI", 9),
        ).pack(anchor="w")
        tk.Radiobutton(
            modes_row, text="Cloud Run 個人閘道（免裝 gcloud，新筆電推薦）", variable=mode_var, value="cloud_gateway",
            bg="#0f172a", fg="#93c5fd", selectcolor="#1e293b", activebackground="#0f172a", activeforeground="#93c5fd",
            font=("Microsoft JhengHei UI", 9, "bold"),
        ).pack(anchor="w")

        tk.Label(pad, text="Cloud Run 閘道網址（HTTPS）：", bg="#0f172a", fg="#94a3b8", font=("Microsoft JhengHei UI", 9)).pack(anchor="w")
        url_entry = tk.Entry(pad, bg="#1e293b", fg="#f8fafc", insertbackground="#60a5fa", relief="flat", font=("Consolas", 10))
        url_entry.insert(0, self.cfg.get("gateway_url", ""))
        url_entry.pack(fill="x", ipady=5, pady=(3, 10))

        tk.Label(pad, text="私人密鑰（GATEWAY_SECRET）：", bg="#0f172a", fg="#94a3b8", font=("Microsoft JhengHei UI", 9)).pack(anchor="w")
        token_entry = tk.Entry(pad, show="*", bg="#1e293b", fg="#f8fafc", insertbackground="#60a5fa", relief="flat", font=("Consolas", 10))
        token_entry.insert(0, self.cfg.get("gateway_token", ""))
        token_entry.pack(fill="x", ipady=5, pady=(3, 14))

        btns = tk.Frame(pad, bg="#0f172a")
        btns.pack(fill="x")

        def save_and_close() -> None:
            self.cfg["connection_mode"] = mode_var.get()
            self.cfg["gateway_url"] = url_entry.get().strip()
            self.cfg["gateway_token"] = token_entry.get().strip()
            save_config(self.cfg)
            dlg.destroy()
            self.status_lbl.configure(text="重新驗證連線中…", bg="#1e293b", fg="#93c5fd")
            self._check_adc_async()
            self.toast.show("連線設定已儲存 ✓", duration_ms=2000)

        tk.Button(
            btns, text="儲存並測試連線", command=save_and_close,
            bg="#2563eb", fg="#ffffff", relief="flat", padx=14, pady=6,
            font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btns, text="取消", command=dlg.destroy,
            bg="#1e293b", fg="#cbd5e1", relief="flat", padx=12, pady=6,
            font=("Microsoft JhengHei UI", 9), cursor="hand2",
        ).pack(side="right", padx=(0, 8))

    def _post_ui(self, fn) -> None:
        self._ui_queue.put(fn)

    def _poll_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
                fn()
            except queue.Empty:
                break
            except Exception:
                pass
        self.root.after(40, self._poll_ui_queue)

    def _on_hotkey_thread(self, name: str) -> None:
        if name == "snip":
            self._post_ui(self.start_snip_translate)
        elif name == "resnip":
            self._post_ui(self.retranslate_last_region)
        elif name == "selection":
            threading.Thread(target=self._run_selection_translate, daemon=True).start()
        elif name == "inplace":
            threading.Thread(target=self._run_inplace_translate, daemon=True).start()
        elif name == "toggle_win":
            self._post_ui(self.toggle_window)

    def toggle_window(self) -> None:
        if self.root.state() == "withdrawn" or not self.root.winfo_viewable():
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.src_text.focus_set()
        else:
            self.hide_window()

    def hide_window(self) -> None:
        self.root.withdraw()

    def quit_app(self) -> None:
        if self.hotkeys:
            self.hotkeys.stop()
        self.dock.destroy()
        self.toast.hide()
        self.root.destroy()

    # ---------- Quick Window Bi-directional Translation ----------
    def _translate_editor(self, direction: str) -> str:
        src = self.src_text.get("1.0", "end").strip()
        if not src:
            return "break"
        self.out_text.delete("1.0", "end")
        self.out_text.insert("1.0", "翻譯中…")
        cfg_snap = dict(self.cfg)

        def worker() -> None:
            try:
                res = self.client.translate_text(src, cfg_snap, direction=direction)
                out = res["translation"]
                self._post_ui(lambda: self._set_output(out))
            except Exception as err:
                msg = f"翻譯失敗：{err}"
                self._post_ui(lambda: self._set_output(msg))

        threading.Thread(target=worker, daemon=True).start()
        return "break"

    def _set_output(self, text: str) -> None:
        self.out_text.delete("1.0", "end")
        self.out_text.insert("1.0", text)

    def _clear_editor(self) -> None:
        self.src_text.delete("1.0", "end")
        self.out_text.delete("1.0", "end")
        self.src_text.focus_set()

    def _copy_output(self) -> None:
        text = self.out_text.get("1.0", "end").strip()
        if not text:
            return
        set_clipboard_text(text)
        self.copy_out_btn.configure(text="已複製 ✓")
        self.root.after(1200, lambda: self.copy_out_btn.configure(text="複製譯文"))

    # ---------- Alt+W: Highlighted Text Translate ----------
    def _run_selection_translate(self) -> None:
        cursor = get_cursor_pos()
        text, old_clip = capture_selected_text(select_all_if_empty=False)
        if not text.strip():
            self._post_ui(lambda: self.toast.show("未偵測到反白文字，請先選取文字再按 Alt+W。", is_error=True))
            return

        self._post_ui(lambda: self.toast.show("正在翻譯選取文字…", duration_ms=10000))
        try:
            res = self.client.translate_text(text, dict(self.cfg), direction="auto")
            translated = res["translation"]
            title = f"{APP_NAME} → {res['target_label']}"

            def show_card() -> None:
                self.toast.hide()
                if self._active_card:
                    self._active_card.close()
                self._active_card = FloatingResultCard(
                    self.root, title=title, translated_text=translated,
                    original_text=text.strip(), pos=cursor,
                )

            self._post_ui(show_card)
        except Exception as err:
            msg = str(err)
            self._post_ui(lambda: self.toast.show(f"翻譯失敗：{msg}", is_error=True, duration_ms=4200))
        finally:
            if old_clip:
                set_clipboard_text(old_clip)

    # ---------- Alt+E: In-Place Input Box Chinese -> English Replace ----------
    def _run_inplace_translate(self) -> None:
        text, old_clip = capture_selected_text(select_all_if_empty=True)
        if not text.strip():
            self._post_ui(lambda: self.toast.show("輸入框中沒有偵測到文字。", is_error=True))
            return

        self._post_ui(lambda: self.toast.show("正在翻譯並準備原地替換…", duration_ms=12000))
        try:
            # Auto direction: if user typed Chinese -> English; if English -> zh-HK
            res = self.client.translate_text(text, dict(self.cfg), direction="auto")
            translated = res["translation"]
            paste_text_in_place(translated, restore_clipboard=old_clip)
            label = "英文" if res["target_label"] == "English" else "中文"
            self._post_ui(lambda: self.toast.show(f"已原地替換為{label} ✓", duration_ms=2000))
        except Exception as err:
            msg = str(err)
            self._post_ui(lambda: self.toast.show(f"替換失敗：{msg}", is_error=True, duration_ms=4200))

    # ---------- Alt+Q / Alt+R: Screenshot Snip & Manga/Screen Overlay ----------
    def start_snip_translate(self) -> None:
        if self._busy_snip:
            return
        self._busy_snip = True
        if self._active_overlay:
            self._active_overlay.close()
            self._active_overlay = None

        # Briefly hide main window and dock so they don't appear in the screenshot
        was_visible = self.root.winfo_viewable()
        if was_visible:
            self.root.withdraw()
        self.dock.hide()

        def open_selector() -> None:
            def on_captured(img, region) -> None:
                self._busy_snip = False
                self.dock.show()
                self.cfg["last_region"] = list(region)
                save_config(self.cfg)
                self._translate_screenshot(img, region)

            def on_cancel() -> None:
                self._busy_snip = False
                self.dock.show()

            SnipSelector(self.root, on_captured=on_captured, on_cancel=on_cancel)

        self.root.after(120, open_selector)

    def retranslate_last_region(self) -> None:
        region = self.cfg.get("last_region")
        if not region or len(region) != 4:
            self.toast.show("尚未有上次框選區域，請先按 Alt+Q 框選一次。", is_error=True)
            return
        if self._active_overlay:
            self._active_overlay.close()
            self._active_overlay = None

        def grab_and_go() -> None:
            bbox = tuple(int(v) for v in region)
            img = grab_region(bbox)
            self._translate_screenshot(img, bbox)

        self.root.after(80, grab_and_go)

    def _translate_screenshot(self, pil_img, region: tuple[int, int, int, int]) -> None:
        self.toast.show("正在使用 Vertex AI 辨識並翻譯畫面…", duration_ms=20000)
        cfg_snap = dict(self.cfg)

        def worker() -> None:
            try:
                res = self.client.translate_image(pil_img, cfg_snap)
                bubbles = res["bubbles"]

                def render() -> None:
                    self.toast.hide()
                    if not bubbles:
                        self.toast.show("框選區域內未偵測到可翻譯文字。", is_error=True)
                        return

                    if cfg_snap.get("vision_overlay_mode", "overlay") == "overlay":
                        if self._active_overlay:
                            self._active_overlay.close()
                        self._active_overlay = BubbleOverlayWindow(
                            self.root,
                            pil_img=pil_img,
                            region=region,
                            bubbles=bubbles,
                            on_retranslate=self.retranslate_last_region,
                        )
                    else:
                        combined = "\n\n".join(b["translation"] for b in bubbles)
                        orig = "\n".join(b["original"] for b in bubbles if b.get("original"))
                        if self._active_card:
                            self._active_card.close()
                        self._active_card = FloatingResultCard(
                            self.root,
                            title=f"{APP_NAME} · 截圖翻譯（{len(bubbles)} 段）",
                            translated_text=combined,
                            original_text=orig,
                            pos=(region[0], region[3]),
                        )

                self._post_ui(render)
            except Exception as err:
                msg = str(err)
                self._post_ui(lambda: self.toast.show(f"截圖翻譯失敗：{msg}", is_error=True, duration_ms=4500))

        threading.Thread(target=worker, daemon=True).start()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    try:
        DesktopTranslatorApp().run()
    except Exception as exc:
        import traceback
        log_path = APP_DIR / "error.log"
        log_path.write_text(traceback.format_exc(), encoding="utf-8")
        try:
            from tkinter import messagebox
            err_root = tk.Tk()
            err_root.withdraw()
            messagebox.showerror(f"{APP_NAME}啟動失敗", f"{exc}\n\n詳細日誌已存於：{log_path}")
            err_root.destroy()
        except Exception:
            pass
        raise
