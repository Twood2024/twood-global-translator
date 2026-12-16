"""
Pure-ctypes Windows native helpers (zero external dependencies, no admin rights):
- Per-Monitor DPI awareness & virtual desktop metrics (multi-monitor safe)
- Global hotkeys via Win32 RegisterHotKey
- Reliable modifier-release wait + Ctrl+C / Ctrl+A / Ctrl+V input synthesis
- Thread-safe Win32 Unicode clipboard read/write
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
import time
from typing import Callable

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Clipboard constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

# Hotkey modifiers
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

# Virtual key codes
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_A = 0x41
VK_C = 0x43
VK_E = 0x45
VK_Q = 0x51
VK_R = 0x52
VK_T = 0x54
VK_V = 0x56
VK_W = 0x57

KEYEVENTF_KEYUP = 0x0002

# Configure ctypes signatures for 64-bit pointer safety
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL


def make_window_no_activate(tk_window) -> None:
    """
    Apply WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW to a Tkinter Toplevel window so
    clicking its buttons NEVER steals keyboard focus from Discord/Word/PDF/games.
    """
    try:
        tk_window.update_idletasks()
        hwnd = user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
        style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def get_primary_work_area() -> tuple[int, int, int, int]:
    """Return primary monitor work area (left, top, right, bottom) excluding taskbar."""
    SPI_GETWORKAREA = 0x0030
    rect = wintypes.RECT()
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    return 0, 0, w, max(100, h - 48)


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness so screenshots and overlays align pixel-perfectly."""
    try:
        # Per-Monitor V2 DPI awareness context (-4)
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) covering all connected monitors."""
    left = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    top = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    width = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
    height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    if width <= 0 or height <= 0:
        width = user32.GetSystemMetrics(0)
        height = user32.GetSystemMetrics(1)
        left, top = 0, 0
    return left, top, width, height


def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return pt.x, pt.y
    return 200, 200


def get_clipboard_text() -> str:
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.02)
    return ""


def set_clipboard_text(text: str) -> bool:
    data = (text or "") + "\0"
    size = len(data) * ctypes.sizeof(ctypes.c_wchar)
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
                if not hglobal:
                    return False
                ptr = kernel32.GlobalLock(hglobal)
                if not ptr:
                    kernel32.GlobalFree(hglobal)
                    return False
                try:
                    ctypes.memmove(ptr, ctypes.create_unicode_buffer(data), size)
                finally:
                    kernel32.GlobalUnlock(hglobal)
                if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
                    kernel32.GlobalFree(hglobal)
                    return False
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.02)
    return False


def wait_modifiers_released(timeout: float = 0.5) -> None:
    """Wait until user releases Alt/Ctrl/Shift so synthesized Ctrl+C/V never misfires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        alt_down = user32.GetAsyncKeyState(VK_MENU) & 0x8000
        ctrl_down = user32.GetAsyncKeyState(VK_CONTROL) & 0x8000
        shift_down = user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
        if not (alt_down or ctrl_down or shift_down):
            break
        time.sleep(0.015)
    # Explicitly ensure Alt is logically up
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.03)


def send_ctrl_combo(vk_key: int) -> None:
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.015)
    user32.keybd_event(vk_key, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk_key, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def capture_selected_text(select_all_if_empty: bool = False) -> tuple[str, str]:
    """
    Copy currently selected text in the active Windows app.
    If select_all_if_empty=True (for input box translate & replace), automatically
    sends Ctrl+A + Ctrl+C when no text was highlighted.
    Returns (captured_text, original_clipboard_text).
    """
    wait_modifiers_released()
    old_clip = get_clipboard_text()
    seq_before = user32.GetClipboardSequenceNumber()

    send_ctrl_combo(VK_C)
    captured = ""
    deadline = time.time() + 0.35
    while time.time() < deadline:
        if user32.GetClipboardSequenceNumber() != seq_before:
            time.sleep(0.02)
            captured = get_clipboard_text()
            break
        time.sleep(0.02)

    if not captured.strip() and select_all_if_empty:
        seq_before = user32.GetClipboardSequenceNumber()
        send_ctrl_combo(VK_A)
        time.sleep(0.05)
        send_ctrl_combo(VK_C)
        deadline = time.time() + 0.40
        while time.time() < deadline:
            if user32.GetClipboardSequenceNumber() != seq_before:
                time.sleep(0.02)
                captured = get_clipboard_text()
                break
            time.sleep(0.02)

    return captured, old_clip


def paste_text_in_place(new_text: str, restore_clipboard: str | None = None) -> None:
    """Paste replacement text into the currently focused input box."""
    wait_modifiers_released()
    set_clipboard_text(new_text)
    time.sleep(0.04)
    send_ctrl_combo(VK_V)
    if restore_clipboard is not None:
        time.sleep(0.25)
        set_clipboard_text(restore_clipboard)


class GlobalHotkeyManager:
    """Registers Windows system-wide hotkeys on a dedicated message-loop thread."""

    def __init__(self, on_hotkey: Callable[[str], None]) -> None:
        self._on_hotkey = on_hotkey
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._id_to_name: dict[int, str] = {}
        self.registered: dict[str, bool] = {}

    def start(self, bindings: list[tuple[str, int, int]]) -> None:
        ready = threading.Event()

        def loop() -> None:
            self._thread_id = kernel32.GetCurrentThreadId()
            for idx, (name, mods, vk) in enumerate(bindings, start=1):
                ok = bool(user32.RegisterHotKey(None, idx, mods | MOD_NOREPEAT, vk))
                self.registered[name] = ok
                if ok:
                    self._id_to_name[idx] = name
            ready.set()

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    name = self._id_to_name.get(msg.wParam)
                    if name:
                        try:
                            self._on_hotkey(name)
                        except Exception:
                            pass

            for idx in list(self._id_to_name.keys()):
                user32.UnregisterHotKey(None, idx)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()
        ready.wait(timeout=2.0)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
