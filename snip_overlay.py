"""
Screenshot Snipping Selector, In-Place Manga/Screen Bubble Overlay,
and Floating Translation Card for twood全域翻譯助手.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable

from PIL import Image, ImageEnhance, ImageGrab, ImageTk

from config import APP_NAME
from win_native import get_virtual_screen_bounds, set_clipboard_text


def grab_region(region: tuple[int, int, int, int]) -> Image.Image:
    """Capture an exact screen region (left, top, right, bottom) across multi-monitor setups."""
    return ImageGrab.grab(bbox=region, all_screens=True)


class SnipSelector:
    """Fullscreen frozen screenshot snipping tool (like Windows Snipping Tool)."""

    def __init__(
        self,
        parent: tk.Tk,
        on_captured: Callable[[Image.Image, tuple[int, int, int, int]], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.parent = parent
        self.on_captured = on_captured
        self.on_cancel = on_cancel

        self.v_left, self.v_top, self.v_w, self.v_h = get_virtual_screen_bounds()
        self.full_img = ImageGrab.grab(all_screens=True)
        # Ensure captured image size matches virtual screen metrics
        if self.full_img.size != (self.v_w, self.v_h):
            self.full_img = self.full_img.resize((self.v_w, self.v_h))
        self.dim_img = ImageEnhance.Brightness(self.full_img).enhance(0.45)

        self.win = tk.Toplevel(parent)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{self.v_w}x{self.v_h}+{self.v_left}+{self.v_top}")
        self.win.configure(cursor="crosshair", bg="#000000")

        self.canvas = tk.Canvas(
            self.win,
            width=self.v_w,
            height=self.v_h,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self._dim_photo = ImageTk.PhotoImage(self.dim_img)
        self._bright_photo = None
        self.canvas.create_image(0, 0, anchor="nw", image=self._dim_photo)

        # Helpful hint banner near top center of primary monitor
        hint_x = max(240, (-self.v_left) + 640)
        hint_y = max(36, (-self.v_top) + 34)
        self.canvas.create_rectangle(
            hint_x - 210, hint_y - 18, hint_x + 210, hint_y + 18,
            fill="#0f172a", outline="#3b82f6", width=1.5,
        )
        self.canvas.create_text(
            hint_x, hint_y,
            text="拖曳框選要翻譯的區域（右鍵或 Esc 取消）",
            fill="#f8fafc",
            font=("Microsoft JhengHei UI", 11, "bold"),
        )

        self.start_x = 0
        self.start_y = 0
        self.rect_id = None
        self.crop_img_id = None
        self.size_text_id = None

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", self._cancel)
        self.win.bind("<Escape>", self._cancel)

        self.win.focus_force()
        self.win.grab_set()

    def _on_press(self, event: tk.Event) -> None:
        self.start_x = event.x
        self.start_y = event.y

    def _on_drag(self, event: tk.Event) -> None:
        x1, x2 = sorted((self.start_x, event.x))
        y1, y2 = sorted((self.start_y, event.y))
        if x2 - x1 < 4 or y2 - y1 < 4:
            return

        if self.crop_img_id:
            self.canvas.delete(self.crop_img_id)
        if self.rect_id:
            self.canvas.delete(self.rect_id)
        if self.size_text_id:
            self.canvas.delete(self.size_text_id)

        crop = self.full_img.crop((x1, y1, x2, y2))
        self._bright_photo = ImageTk.PhotoImage(crop)
        self.crop_img_id = self.canvas.create_image(x1, y1, anchor="nw", image=self._bright_photo)
        self.rect_id = self.canvas.create_rectangle(
            x1, y1, x2, y2, outline="#3b82f6", width=2,
        )
        self.size_text_id = self.canvas.create_text(
            x1 + 6, max(12, y1 - 12), anchor="w",
            text=f"{x2 - x1} × {y2 - y1}",
            fill="#93c5fd",
            font=("Consolas", 10, "bold"),
        )

    def _on_release(self, event: tk.Event) -> None:
        x1, x2 = sorted((self.start_x, event.x))
        y1, y2 = sorted((self.start_y, event.y))
        self._close()

        if x2 - x1 < 16 or y2 - y1 < 16:
            if self.on_cancel:
                self.on_cancel()
            return

        cropped = self.full_img.crop((x1, y1, x2, y2))
        abs_region = (
            self.v_left + x1,
            self.v_top + y1,
            self.v_left + x2,
            self.v_top + y2,
        )
        self.on_captured(cropped, abs_region)

    def _cancel(self, _event: tk.Event | None = None) -> None:
        self._close()
        if self.on_cancel:
            self.on_cancel()

    def _close(self) -> None:
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass


class BubbleOverlayWindow:
    """
    Renders translated bubbles directly over the snipped region on screen.
    Includes Original/Translated toggle, Copy All, Re-translate (Alt+R), and Esc close.
    """

    def __init__(
        self,
        parent: tk.Tk,
        pil_img: Image.Image,
        region: tuple[int, int, int, int],
        bubbles: list[dict],
        on_retranslate: Callable[[], None] | None = None,
    ) -> None:
        self.bubbles = bubbles
        self.show_bubbles = True
        self.on_retranslate = on_retranslate

        left, top, right, bottom = region
        width = max(240, right - left)
        height = max(120, bottom - top)
        toolbar_h = 34

        self.win = tk.Toplevel(parent)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#0f172a")
        self.win.geometry(f"{width}x{height + toolbar_h}+{left}+{max(0, top - toolbar_h)}")

        # Mini top toolbar (also draggable)
        bar = tk.Frame(self.win, bg="#0f172a", height=toolbar_h)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)

        self._drag_x = 0
        self._drag_y = 0

        def start_drag(e: tk.Event) -> None:
            self._drag_x = e.x
            self._drag_y = e.y

        def do_drag(e: tk.Event) -> None:
            nx = self.win.winfo_x() + (e.x - self._drag_x)
            ny = self.win.winfo_y() + (e.y - self._drag_y)
            self.win.geometry(f"+{nx}+{ny}")

        title = tk.Label(
            bar,
            text=f" {APP_NAME} · 覆蓋翻譯（{len(bubbles)} 處）",
            bg="#0f172a",
            fg="#e2e8f0",
            font=("Microsoft JhengHei UI", 9, "bold"),
            cursor="fleur",
        )
        title.pack(side="left", padx=4)
        title.bind("<ButtonPress-1>", start_drag)
        title.bind("<B1-Motion>", do_drag)
        bar.bind("<ButtonPress-1>", start_drag)
        bar.bind("<B1-Motion>", do_drag)

        def make_btn(text: str, cmd: Callable[[], None], bg: str = "#1e293b") -> tk.Button:
            b = tk.Button(
                bar,
                text=text,
                command=cmd,
                bg=bg,
                fg="#f8fafc",
                activebackground="#3b82f6",
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                padx=8,
                pady=2,
                font=("Microsoft JhengHei UI", 9, "bold"),
                cursor="hand2",
            )
            b.pack(side="right", padx=2, pady=4)
            return b

        make_btn("✕", self.close, bg="#7f1d1d")
        if on_retranslate:
            make_btn("重翻", self._trigger_retranslate)
        self.copy_btn = make_btn("複製全部", self._copy_all)
        self.toggle_btn = make_btn("原圖對照", self._toggle_bubbles)

        # Canvas with original cropped screenshot + translated bubbles
        self.canvas = tk.Canvas(
            self.win,
            width=width,
            height=height,
            bg="#0f172a",
            highlightthickness=2,
            highlightbackground="#3b82f6",
        )
        self.canvas.pack(fill="both", expand=True)

        display_img = pil_img.resize((width, height)) if pil_img.size != (width, height) else pil_img
        self._photo = ImageTk.PhotoImage(display_img)
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

        self._bubble_items: list[int] = []
        self._draw_bubbles(width, height)

        self.win.bind("<Escape>", lambda _e: self.close())
        self.win.focus_force()

    def _draw_bubbles(self, w: int, h: int) -> None:
        for item_id in self._bubble_items:
            self.canvas.delete(item_id)
        self._bubble_items.clear()

        if not self.show_bubbles:
            return

        for b in self.bubbles:
            ymin, xmin, ymax, xmax = b["box_2d"]
            x1 = max(2, int((xmin / 1000.0) * w) - 3)
            y1 = max(2, int((ymin / 1000.0) * h) - 3)
            x2 = min(w - 2, int((xmax / 1000.0) * w) + 3)
            y2 = min(h - 2, int((ymax / 1000.0) * h) + 3)
            bw = max(36, x2 - x1)
            bh = max(24, y2 - y1)

            bg_type = b.get("bg_type", "light")
            if bg_type == "dark":
                fill, fg, outline = "#0f172a", "#f8fafc", "#475569"
            elif bg_type == "sfx":
                fill, fg, outline = "#fef3c7", "#92400e", "#d97706"
            else:
                fill, fg, outline = "#ffffff", "#0f172a", "#cbd5e1"

            rect = self.canvas.create_rectangle(
                x1, y1, x1 + bw, y1 + bh,
                fill=fill, outline=outline, width=1.5,
            )
            self._bubble_items.append(rect)

            text = b["translation"]
            font_size = max(9, min(18, int(math.sqrt((bw * bh * 0.52) / max(1, len(text))))))
            txt = self.canvas.create_text(
                x1 + bw / 2,
                y1 + bh / 2,
                text=text,
                fill=fg,
                width=max(28, bw - 8),
                justify="center",
                font=("Microsoft JhengHei UI", font_size, "bold"),
            )
            self._bubble_items.append(txt)

    def _toggle_bubbles(self) -> None:
        self.show_bubbles = not self.show_bubbles
        self.toggle_btn.configure(text="顯示譯文" if not self.show_bubbles else "原圖對照")
        self._draw_bubbles(self.canvas.winfo_width(), self.canvas.winfo_height())

    def _copy_all(self) -> None:
        combined = "\n".join(b["translation"] for b in self.bubbles if b.get("translation"))
        set_clipboard_text(combined)
        self.copy_btn.configure(text="已複製 ✓")
        self.win.after(1200, lambda: self.copy_btn.configure(text="複製全部"))

    def _trigger_retranslate(self) -> None:
        self.close()
        if self.on_retranslate:
            self.on_retranslate()

    def close(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass


class FloatingResultCard:
    """Crisp floating dark card placed near cursor for Alt+W selection or card-mode OCR."""

    def __init__(
        self,
        parent: tk.Tk,
        title: str,
        translated_text: str,
        original_text: str = "",
        pos: tuple[int, int] | None = None,
    ) -> None:
        self.translated_text = translated_text
        self.win = tk.Toplevel(parent)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#1e293b")

        outer = tk.Frame(self.win, bg="#0f172a", highlightbackground="#3b82f6", highlightthickness=2)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg="#1e293b", height=32)
        header.pack(fill="x")

        self._dx = 0
        self._dy = 0

        def on_press(e: tk.Event) -> None:
            self._dx, self._dy = e.x, e.y

        def on_drag(e: tk.Event) -> None:
            self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

        lbl = tk.Label(
            header, text=f" {title}", bg="#1e293b", fg="#93c5fd",
            font=("Microsoft JhengHei UI", 10, "bold"), cursor="fleur",
        )
        lbl.pack(side="left", padx=6, pady=5)
        lbl.bind("<ButtonPress-1>", on_press)
        lbl.bind("<B1-Motion>", on_drag)
        header.bind("<ButtonPress-1>", on_press)
        header.bind("<B1-Motion>", on_drag)

        close_btn = tk.Button(
            header, text="✕", command=self.close, bg="#1e293b", fg="#cbd5e1",
            activebackground="#dc2626", activeforeground="#ffffff",
            relief="flat", bd=0, padx=8, font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        )
        close_btn.pack(side="right")

        self.copy_btn = tk.Button(
            header, text="複製", command=self._copy, bg="#2563eb", fg="#ffffff",
            activebackground="#1d4ed8", activeforeground="#ffffff",
            relief="flat", bd=0, padx=9, pady=2, font=("Microsoft JhengHei UI", 9, "bold"), cursor="hand2",
        )
        self.copy_btn.pack(side="right", padx=4, pady=4)

        body = tk.Frame(outer, bg="#0f172a", padx=12, pady=10)
        body.pack(fill="both", expand=True)

        text_box = tk.Text(
            body,
            wrap="word",
            width=46,
            height=min(14, max(3, translated_text.count("\n") + math.ceil(len(translated_text) / 26) + 1)),
            bg="#0f172a",
            fg="#f8fafc",
            insertbackground="#f8fafc",
            relief="flat",
            bd=0,
            font=("Microsoft JhengHei UI", 11),
        )
        text_box.insert("1.0", translated_text)
        text_box.configure(state="disabled")
        text_box.pack(fill="both", expand=True)

        if original_text:
            orig_preview = original_text if len(original_text) <= 200 else original_text[:197] + "..."
            orig_lbl = tk.Label(
                body,
                text=orig_preview,
                bg="#0f172a",
                fg="#64748b",
                justify="left",
                anchor="w",
                wraplength=420,
                font=("Microsoft JhengHei UI", 9),
            )
            orig_lbl.pack(fill="x", pady=(8, 0))

        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        h = self.win.winfo_reqheight()
        v_left, v_top, v_w, v_h = get_virtual_screen_bounds()
        cx, cy = pos or (v_left + v_w // 2 - w // 2, v_top + v_h // 2 - h // 2)
        x = max(v_left + 12, min(v_left + v_w - w - 12, cx + 12))
        y = max(v_top + 12, min(v_top + v_h - h - 12, cy + 16))
        self.win.geometry(f"+{x}+{y}")

        self.win.bind("<Escape>", lambda _e: self.close())

    def _copy(self) -> None:
        set_clipboard_text(self.translated_text)
        self.copy_btn.configure(text="已複製 ✓")
        self.win.after(1200, lambda: self.copy_btn.configure(text="複製"))

    def close(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass
