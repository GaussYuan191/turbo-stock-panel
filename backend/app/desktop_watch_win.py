"""Windows window messages, pointer hit testing and per-display placement."""
from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkArea:
    left: int
    top: int
    width: int
    height: int

    def position(self, size: tuple[int, int], anchor: tuple[float, float] | None) -> tuple[int, int]:
        width, height = self.room(size)
        x, y = (round(width * anchor[0]), round(height * anchor[1])) if anchor else (
            max(0, width - 12), max(0, height - 12),
        )
        return self.left + x, self.top + y

    def anchor(self, size: tuple[int, int], point: tuple[int, int]) -> tuple[float, float]:
        width, height = self.room(size)
        return (
            round(min(1, max(0, (point[0] - self.left) / max(1, width))), 6),
            round(min(1, max(0, (point[1] - self.top) / max(1, height))), 6),
        )

    def room(self, size: tuple[int, int]) -> tuple[int, int]:
        return max(0, self.width - size[0]), max(0, self.height - size[1])


class RecoveryButton:
    """A separate HWND keeps the recovery control clickable over a transparent HWND."""

    def __init__(self, owner, restore) -> None:
        from System.Drawing import Color, Font
        from System.Windows.Forms import (
            Button,
            DockStyle,
            FlatStyle,
            Form,
            FormBorderStyle,
            FormStartPosition,
            ToolTip,
        )

        self.owner = owner
        self.form = Form()
        self.form.Text = "TSP · 取消穿透"
        self.form.StartPosition = FormStartPosition.Manual
        self.form.FormBorderStyle = getattr(FormBorderStyle, "None")
        self.form.ShowInTaskbar = False
        self.form.TopMost = True
        self.button = Button()
        self.button.Dock = DockStyle.Fill
        self.button.FlatStyle = FlatStyle.Flat
        self.button.FlatAppearance.BorderSize = 0
        self.button.Font = Font("Microsoft YaHei UI", 8)
        self.button.BackColor = Color.FromArgb(41, 74, 117)
        self.button.ForeColor = Color.FromArgb(240, 247, 255)
        self.button.AccessibleName = "取消鼠标穿透"
        self.button.Click += lambda _sender, _args: restore()
        self.form.Controls.Add(self.button)
        self.tooltip = ToolTip()
        self.tooltip.SetToolTip(self.button, "取消鼠标穿透")

    def show(self, anchor: tuple[int, int, int, int] | None, scale: float) -> None:
        from System.Drawing import Point, Rectangle
        from System.Windows.Forms import Screen

        if self.form.IsDisposed:
            return
        area = Screen.FromControl(self.owner).WorkingArea
        if anchor is None:
            x, y = self.owner.Left + self.owner.Width + 3, self.owner.Top
            width, height = 68, 26
        else:
            left, top, width, height = anchor
            point = self.owner.PointToScreen(Point(round(left * scale), round(top * scale)))
            x, y = point.X, point.Y
        self.button.Text = "取消穿透" if width >= 56 else "↶"
        width, height = round(width * scale), round(height * scale)
        self.form.Bounds = Rectangle(max(area.Left, min(x, area.Right - width)),
                                     max(area.Top, min(y, area.Bottom - height)), width, height)
        if not self.form.Visible:
            self.form.Show(self.owner)

    def hide(self) -> None:
        if not self.form.IsDisposed:
            self.form.Hide()

    def dispose(self) -> None:
        self.tooltip.Dispose()
        self.form.Dispose()


class WindowsWatch:
    _HOTKEY_ID = 0x5453

    def __init__(self, form, on_hide, on_display_change) -> None:
        import ctypes as ct
        from ctypes import wintypes as wt

        self._ct, self._wt = ct, wt
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.controls = ct.WinDLL("comctl32", use_last_error=True)
        self.gdi = ct.WinDLL("gdi32", use_last_error=True)
        self.dwm = ct.WinDLL("dwmapi", use_last_error=True)
        self.handle = self.hwnd(form)
        self.shortcut = None
        self.user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
        self.user.GetDpiForWindow.argtypes = [wt.HWND]
        self.user.GetDpiForWindow.restype = wt.UINT
        self.user.SetWindowLongW.argtypes = [wt.HWND, ct.c_int, ct.c_long]
        self.user.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.COLORREF, wt.BYTE, wt.DWORD]
        self.user.SetWindowRgn.argtypes = [wt.HWND, wt.HANDLE, wt.BOOL]
        self.user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
        self.user.RegisterHotKey.argtypes = [wt.HWND, ct.c_int, wt.UINT, wt.UINT]
        self.user.UnregisterHotKey.argtypes = [wt.HWND, ct.c_int]
        self.gdi.CreateEllipticRgn.restype = wt.HANDLE
        self.gdi.CreateRoundRectRgn.restype = wt.HANDLE
        self.gdi.DeleteObject.argtypes = [wt.HANDLE]
        self.dwm.DwmExtendFrameIntoClientArea.argtypes = [wt.HWND, ct.c_void_p]
        self.dwm.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]

        callback = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, ct.c_size_t, ct.c_size_t)
        self.controls.SetWindowSubclass.argtypes = [wt.HWND, callback, ct.c_size_t, ct.c_size_t]
        self.controls.RemoveWindowSubclass.argtypes = [wt.HWND, callback, ct.c_size_t]
        self.controls.DefSubclassProc.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        self.controls.DefSubclassProc.restype = ct.c_ssize_t

        @callback
        def message(hwnd, msg, wparam, lparam, _id, _ref):
            if msg == 0x0312 and wparam == self._HOTKEY_ID:  # WM_HOTKEY
                self._invoke(on_hide)
                return 0
            if msg in (0x007E, 0x001A):  # WM_DISPLAYCHANGE, WM_SETTINGCHANGE
                self._invoke(on_display_change)
            if msg == 0x0082:  # WM_NCDESTROY
                self.close()
            return self.controls.DefSubclassProc(hwnd, msg, wparam, lparam)

        self.callback = message
        self.attached = bool(self.controls.SetWindowSubclass(self.handle, message, self._HOTKEY_ID, 0))
        if self.attached:
            for modifiers, label in ((0x06, "Ctrl+Shift+B"), (0x07, "Ctrl+Alt+Shift+B")):
                if self.user.RegisterHotKey(self.handle, self._HOTKEY_ID, 0x4000 | modifiers, ord("B")):
                    self.shortcut = label
                    break

    @staticmethod
    def _invoke(action) -> None:
        try:
            action()
        except Exception:
            logger.exception("桌面盯盘窗口消息处理失败")

    def hwnd(self, form):
        return self._wt.HWND(form.Handle.ToInt64())

    def dpi(self, form) -> int:
        return self.user.GetDpiForWindow(self.hwnd(form)) or 96

    def close(self) -> None:
        if self.shortcut:
            self.user.UnregisterHotKey(self.handle, self._HOTKEY_ID)
            self.shortcut = None
        if self.attached:
            self.controls.RemoveWindowSubclass(self.handle, self.callback, self._HOTKEY_ID)
            self.attached = False

    def overlay_taskbar(self, form) -> None:
        # Mutating WinForms ShowInTaskbar would recreate WebView2's HWND.
        handle = self.hwnd(form)
        style = self.user.GetWindowLongW(handle, -20)
        self.user.SetWindowLongW(handle, -20, (style | 0x80) & ~0x40000)

    def raise_overlay(self, form) -> None:
        # Hiding the owned recovery window can leave another topmost window in front.
        self.user.SetWindowPos(self.hwnd(form), self._wt.HWND(-1), 0, 0, 0, 0, 0x13)

    def prepare_surface(self, form) -> bool:
        from System.Drawing import Color

        ct = self._ct
        handle = self.hwnd(form)
        # Suppress the Windows 11 rectangle even when the renderer is circular.
        for attr, value in ((33, 1), (34, 0xFFFFFFFE)):
            setting = self._wt.DWORD(value)
            self.dwm.DwmSetWindowAttribute(handle, attr, ct.byref(setting), ct.sizeof(setting))
        if not hasattr(form.webview, "DefaultBackgroundColor"):
            return False
        margins = (ct.c_int * 4)(-1, -1, -1, -1)
        if self.dwm.DwmExtendFrameIntoClientArea(handle, ct.byref(margins)) != 0:
            return False
        # Black WinForms pixels in the extended DWM frame have zero alpha.
        # The renderer then composites its CSS surfaces and opaque text over the desktop.
        form.BackColor = Color.Black
        form.webview.DefaultBackgroundColor = Color.Transparent
        return True

    def click_through(self, form, enabled: bool) -> bool:
        handle = self.hwnd(form)
        style = self.user.GetWindowLongW(handle, -20)
        layered_transparent = 0x80000 | 0x20
        if not enabled:
            self.user.SetWindowLongW(handle, -20, style & ~layered_transparent)
            return self.user.GetWindowLongW(handle, -20) & layered_transparent == 0
        self.user.SetWindowLongW(handle, -20, style | layered_transparent)
        if self.user.SetLayeredWindowAttributes(handle, 0, 255, 0x02):
            return True
        self.user.SetWindowLongW(handle, -20, style)
        return False

    def shape(self, form, circle: bool, radius: int) -> None:
        if not circle and radius == 0:
            self.user.SetWindowRgn(self.hwnd(form), None, True)
            return
        if circle:
            region = self.gdi.CreateEllipticRgn(0, 0, form.Width, form.Height)
        else:
            diameter = round(2 * radius * self.dpi(form) / 96)
            region = self.gdi.CreateRoundRectRgn(0, 0, form.Width, form.Height, diameter, diameter)
        if not self.user.SetWindowRgn(self.hwnd(form), region, True) and region:
            self.gdi.DeleteObject(region)

    def display_identity(self, device: str) -> str:
        ct, wt = self._ct, self._wt

        class DisplayDevice(ct.Structure):
            _fields_ = (
                ("size", wt.DWORD), ("name", ct.c_wchar * 32), ("label", ct.c_wchar * 128),
                ("flags", wt.DWORD), ("identity", ct.c_wchar * 128), ("key", ct.c_wchar * 128),
            )

        monitor = DisplayDevice()
        monitor.size = ct.sizeof(monitor)
        if self.user.EnumDisplayDevicesW(ct.c_wchar_p(device), 0, ct.byref(monitor), 1) and monitor.identity:
            return monitor.identity.casefold()
        return device.casefold()
