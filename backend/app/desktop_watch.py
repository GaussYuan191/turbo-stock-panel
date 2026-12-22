"""Desktop watch preferences, webview bridges and the Windows window controller."""
from __future__ import annotations

import json
import logging
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from app.desktop_watch_win import RecoveryButton, WindowsWatch, WorkArea

logger = logging.getLogger(__name__)
_SYMBOL = re.compile(r"[0-9]{6}\.(SH|SZ|BJ)\Z")
_GROUP = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_QUOTE_WIDTH = 160
_TICKER_CHROME = 70
_MIN_COLUMNS, _MAX_COLUMNS = 3, 20
_DEFAULT_COLUMNS = 3
_DOCKS = {"free", "top", "bottom", "bottom-full"}
_TICKER_MENU_HEIGHT = 40
_MODES = {"ticker": (_DEFAULT_COLUMNS * _QUOTE_WIDTH + _TICKER_CHROME, 74), "ball": (62, 62), "pet": (160, 150)}
_LABELS = {"ticker": "行情横幅", "ball": "悬浮球", "pet": "桌宠"}
_PET_SNAP_DISTANCE = 24
_BACKGROUND_OPACITY = {"ball": 88, "panel": 88, "ticker": 92}
_PET_ROUTES = frozenset(("/monitor", "/abnormal", "/regime", "/paper", "/event-calendar",
                         "/kline-training", "/review", "/stock-analysis", "/watchlist", "/research/portfolio"))
_PET_DEFAULTS = {"ball_style": "ball", "pet_id": "tsp-garden-panda", "pet_scale": 1.0,
                 "show_quote_pill": True, "pet_dnd": False, "scope": "group",
                 "focus_symbol": "", "paper_account": "", "surge": 3.0, "plunge": 3.0, "market_alerts": False,
                 "feast_gain": 200, "defense_point": 3000}


def _valid_pet_setting(key, value):
    if key in ("show_quote_pill", "pet_dnd", "market_alerts"):
        return type(value) is bool
    if key in ("pet_scale", "surge", "plunge"):
        limits = (0.75, 1.5) if key == "pet_scale" else (0.5, 30)
        return type(value) in (int, float) and limits[0] <= value <= limits[1]
    if key == "feast_gain":
        return type(value) is int and 0 <= value <= 100_000_000
    if key == "defense_point":
        return type(value) is int and 100 <= value <= 100_000
    if not isinstance(value, str):
        return False
    return (
        (key == "ball_style" and value in ("ball", "pet"))
        or (key == "pet_id" and value != "owl" and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", value) is not None)
        or (key == "scope" and value in ("group", "symbol", "paper"))
        or (key == "focus_symbol" and (not value or _SYMBOL.fullmatch(value) is not None))
        or (key == "paper_account" and (not value or _GROUP.fullmatch(value) is not None))
    )


def _pet_route(path, query):
    if not isinstance(path, str) or path not in _PET_ROUTES:
        return None
    if query is None:
        return path
    if not isinstance(query, dict) or len(query) > 8 or not all(
        isinstance(key, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", key)
        and isinstance(value, str) and len(value) <= 160 for key, value in query.items()
    ):
        return None
    return path + ("?" + urlencode(query) if query else "")


@dataclass
class Overlay:
    mode: str
    window: object
    timer: object
    expanded: bool = False
    ticker_menu: bool = False
    through: bool = False
    composited: bool = False
    panel_height: int = 165
    placed: tuple[int, int] | None = None
    recovery: RecoveryButton | None = None
    recovery_anchor: tuple[int, int, int, int] | None = None
    max_columns: int = _MAX_COLUMNS
    pet_edge: str | None = None
    pet_size: tuple[int, int] | None = None


class DesktopWatch:
    def __init__(self, webview, url: str, path: Path) -> None:
        self.webview = webview
        self.url = url
        self.path = path
        self.main = None
        self.overlays: dict[str, Overlay] = {}
        self.tray = None
        self.menu = None
        self.icon = None
        self.windows = None
        self.display_timer = None
        self.display_menus = {}
        self.overlay_items = {}
        self.through_items = {}
        self.hidden = False
        self.quitting = False
        self.pending_stock = None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        saved = saved if isinstance(saved, dict) else {}
        if saved.get("pet_id") == "tsp-seaside":
            saved["pet_id"] = "tsp-seaside-sunhat"
        self.pet = {key: saved[key] if _valid_pet_setting(key, saved.get(key)) else default
                    for key, default in _PET_DEFAULTS.items()}
        group = saved.get("group_id")
        self.group = group if isinstance(group, str) and _GROUP.fullmatch(group) else None
        self.resident = saved.get("resident") is True
        pos = saved.get("position")
        self.legacy_position = tuple(pos) if isinstance(pos, list) and len(pos) == 2 and all(
            type(value) is int and abs(value) < 100_000 for value in pos
        ) else None
        displays = saved.get("displays")
        self.displays = {
            mode: key for mode, key in displays.items() if mode in _MODES and isinstance(key, str)
        } if isinstance(displays, dict) else {}
        anchors = saved.get("positions")
        self.positions: dict[str, dict[str, tuple[float, float]]] = {mode: {} for mode in _MODES}
        opacity = saved.get("opacity")
        self.opacity = {
            kind: opacity[kind] if isinstance(opacity, dict) and type(opacity.get(kind)) is int
            and 25 <= opacity[kind] <= 100 else default
            for kind, default in _BACKGROUND_OPACITY.items()
        }
        ticker_layout = saved.get("ticker_layout")
        ticker_layout = ticker_layout if isinstance(ticker_layout, dict) else {}
        dock, columns = ticker_layout.get("dock"), ticker_layout.get("columns")
        self.ticker_layout = {
            "dock": dock if isinstance(dock, str) and dock in _DOCKS else "free",
            "columns": columns if type(columns) is int and _MIN_COLUMNS <= columns <= _MAX_COLUMNS else _DEFAULT_COLUMNS,
            "auto_scroll": ticker_layout.get("auto_scroll") is True,
        }
        for mode, positions in self.positions.items():
            raw = anchors.get(mode) if isinstance(anchors, dict) else None
            if isinstance(raw, dict):
                for key, anchor in raw.items():
                    if isinstance(anchor, list) and len(anchor) == 2 and all(
                        type(value) in (int, float) and 0 <= value <= 1 for value in anchor
                    ):
                        positions[key] = tuple(anchor)

    @property
    def ticker(self):
        overlay = self.overlays.get("ticker")
        return overlay.window if overlay else None

    def attach(self, window) -> None:
        self._attach_main_bridge(window)
        window.events.before_show += self._install_tray

    def _attach_main_bridge(self, window) -> None:
        self.main = window
        bridge = MainWindowBridge(self)
        window.expose(
            bridge.desktop_open_watch, bridge.desktop_take_stock,
            bridge.desktop_get_pet_skin, bridge.desktop_set_pet_skin,
        )

    def _save(self) -> None:
        try:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({
                "group_id": self.group, "resident": self.resident, "position": self.legacy_position,
                "displays": self.displays, "positions": self.positions, "opacity": self.opacity,
                "ticker_layout": self.ticker_layout,
                **self.pet,
            }), encoding="utf-8")
            temporary.replace(self.path)
        except OSError:
            logger.warning("无法保存桌面盯盘偏好", exc_info=True)

    def _install_tray(self) -> None:
        native = self.main.native
        if native is None or not hasattr(native, "FormClosing"):
            return
        native.FormClosing += self._main_closing
        try:
            from System import Action
            from System.Drawing import Icon, SystemIcons
            from System.Windows.Forms import ContextMenuStrip, NotifyIcon, Timer, ToolStripMenuItem

            self.display_timer = Timer()
            self.display_timer.Interval = 240
            self.display_timer.Tick += self._display_changed
            self.windows = WindowsWatch(native, self._toggle_hidden, self._schedule_display_change)
            self.icon = Icon.ExtractAssociatedIcon(sys.executable) if getattr(sys, "frozen", False) else None
            self.menu = ContextMenuStrip()

            def add(label, action=None):
                item = ToolStripMenuItem(label)
                if action is not None:
                    item.Click += lambda _sender, _args: action()
                self.menu.Items.Add(item)
                return item
            add("打开 TSP", self._restore_main)
            for mode, label in _LABELS.items():
                self.overlay_items[mode] = add(f"显示／关闭{label}", lambda mode=mode: self._toggle_overlay(mode))
            self.hide_item = add("隐藏全部盯盘窗口", self._toggle_hidden)
            for mode, label in _LABELS.items():
                self.through_items[mode] = add(f"{label}鼠标穿透", lambda mode=mode: self._toggle_through(mode))
                self.display_menus[mode] = add(f"将{label}移到屏幕")
            self.resident_item = add("关闭主窗口后继续运行", self._toggle_resident)
            self.resident_item.Checked = self.resident
            add("退出 TSP", self._exit)
            self.menu.Opening += self._refresh_menu

            self.tray = NotifyIcon()
            self.tray.Icon = self.icon or SystemIcons.Application
            self.tray.Text = "TSP · 桌面盯盘"
            self.tray.ContextMenuStrip = self.menu
            self.tray.DoubleClick += lambda _sender, _args: self._restore_main()
            self.tray.Visible = True
            # Creating a child window waits for pywebview's main window to be shown.
            native.BeginInvoke(Action(self._open_default_overlays))
        except Exception:
            self._dispose_tray()
            logger.exception("Windows 盯盘托盘初始化失败")

    def _open_default_overlays(self) -> None:
        if self.quitting:
            return
        for mode in ("ticker", self.pet["ball_style"]):
            try:
                if not self._show_overlay(mode):
                    logger.warning("启动时无法打开%s", _LABELS[mode])
            except Exception:
                logger.exception("启动时无法打开%s", _LABELS[mode])
        if self.main.native.Visible:
            self.main.native.Activate()

    def _dispose_tray(self) -> None:
        if self.windows is not None:
            self.windows.close()
        if self.display_timer is not None:
            self.display_timer.Stop()
            self.display_timer.Dispose()
            self.display_timer = None
        for item in (self.tray, self.menu, self.icon):
            if item is not None:
                item.Dispose()
        self.tray = self.menu = self.icon = None

    def _allows_source(self, source, *, overlay: bool) -> bool:
        if source is None or self.quitting:
            return False
        location = urlsplit(str(source.get_current_url() or ""))
        return f"{location.scheme}://{location.netloc}" == self.url and (
            not overlay or location.path == "/desktop-watch"
        )

    def _call(self, source, callback, *, overlay: bool = False):
        if not self._allows_source(source, overlay=overlay):
            return False
        native = self.main.native
        if native is None or native.IsDisposed:
            return False
        if not native.InvokeRequired:
            return callback()
        from System import Action

        result = []
        native.Invoke(Action(lambda: result.append(False if self.quitting else callback())))
        return result[0]

    def _main_closing(self, sender, args) -> None:
        from System.Windows.Forms import CloseReason

        if self.resident and self.tray is not None and not self.quitting and args.CloseReason == CloseReason.UserClosing:
            args.Cancel = True
            sender.Hide()
            return
        self.quitting = True
        for mode in tuple(self.overlays):
            self._close_overlay(mode)
        self._dispose_tray()

    def _exit(self) -> None:
        self.quitting = True
        self.main.native.Close()

    def _restore_main(self) -> None:
        from System.Windows.Forms import FormWindowState

        form = self.main.native
        form.Show()
        if form.WindowState == FormWindowState.Minimized:
            form.WindowState = FormWindowState.Normal
        form.Activate()

    def _notify_page(self, window, event: str) -> None:
        if window is None or not window.events.loaded.is_set():
            return

        def notify():
            try:
                window.run_js(f"window.dispatchEvent(new Event({json.dumps(event)}))")
            except Exception:
                logger.exception("无法通知桌面窗口页面切换")

        # Edge's JS execution may wait for a GUI completion callback.
        threading.Thread(target=notify, daemon=True).start()

    def _screens(self):
        from System.Windows.Forms import Screen

        return {self.windows.display_identity(str(screen.DeviceName)): screen for screen in Screen.AllScreens}

    @staticmethod
    def _area(screen) -> WorkArea:
        area = screen.WorkingArea
        return WorkArea(area.Left, area.Top, area.Width, area.Height)

    def _measure(self, overlay, area: WorkArea) -> tuple[int, int]:
        ratio = self.windows.dpi(overlay.window.native) / 96
        return self._measure_in_area(overlay, area, ratio)

    def _measure_in_area(self, overlay, area: WorkArea, ratio: float = 1) -> tuple[int, int]:
        width, height = (336, overlay.panel_height) if overlay.expanded else _MODES[overlay.mode]
        if overlay.mode == "pet" and not overlay.expanded:
            width, height = overlay.pet_size or (round(160 * self.pet["pet_scale"]), round(150 * self.pet["pet_scale"]))
        if overlay.mode == "ticker":
            if overlay.ticker_menu:
                height += _TICKER_MENU_HEIGHT
            overlay.max_columns = min(_MAX_COLUMNS, max(_MIN_COLUMNS, int((area.width / ratio - _TICKER_CHROME) // _QUOTE_WIDTH)))
            if self.ticker_layout["dock"] == "bottom-full":
                return area.width, min(round(height * ratio), area.height)
            width = _TICKER_CHROME + _QUOTE_WIDTH * min(self.ticker_layout["columns"], overlay.max_columns)
        return min(round(width * ratio), area.width), min(round(height * ratio), area.height)

    def _place(self, overlay: Overlay, screen=None) -> None:
        from System.Drawing import Point, Size
        from System.Windows.Forms import Screen

        form = overlay.window.native
        if overlay.mode == "ticker" and self.legacy_position is not None:
            legacy = Screen.FromPoint(Point(*self.legacy_position))
            key = self.windows.display_identity(str(legacy.DeviceName))
            area = self._area(legacy)
            self.positions[overlay.mode][key] = area.anchor(self._measure(overlay, area), self.legacy_position)
            self.displays[overlay.mode] = key
            self.legacy_position = None
            self._save()
        if screen is None:
            screen = self._screens().get(self.displays.get(overlay.mode)) or Screen.PrimaryScreen
        key = self.windows.display_identity(str(screen.DeviceName))
        area = self._area(screen)
        if str(Screen.FromControl(form).DeviceName) != str(screen.DeviceName):
            # Let WinForms update DeviceDpi on the destination before sizing.
            form.Location = Point(area.left + 1, area.top + 1)
        size = self._measure(overlay, area)
        form.Size = Size(*size)
        point = area.position(size, self._placement_anchor(overlay, key))
        form.Location = Point(*point)
        overlay.placed = (form.Left, form.Top)
        overlay.timer.Stop()
        full_alpha = overlay.mode == "pet" and not overlay.expanded and overlay.composited
        self.windows.shape(form, circle=overlay.mode == "ball" and not overlay.expanded,
                           radius=0 if full_alpha else 12)
        self._sync_recovery(overlay)

    def _placement_anchor(self, overlay: Overlay, key: str):
        anchor = self.positions[overlay.mode].get(key)
        if overlay.mode == "ticker" and self.ticker_layout["dock"] != "free":
            return (0.5, 0 if self.ticker_layout["dock"] == "top" else 1)
        if overlay.mode == "pet":
            anchor = anchor or (0.94, 0.78)
            overlay.pet_edge = {0: "left", 1: "right"}.get(anchor[0])
        if overlay.mode == "ball":
            return anchor or (0.985, 0.18)
        return anchor

    def _record_position(self, overlay, key, area, size, point, ratio=1):
        self.displays[overlay.mode] = key
        if overlay.mode != "ticker" or self.ticker_layout["dock"] == "free":
            anchor = area.anchor(size, point)
            if overlay.mode == "pet" and not overlay.expanded:
                left = abs(point[0] - area.left)
                right = abs(point[0] + size[0] - (area.left + area.width))
                if min(left, right) <= round(_PET_SNAP_DISTANCE * ratio):
                    anchor = (0.0 if left <= right else 1.0, anchor[1])
            self.positions[overlay.mode][key] = anchor
        self._save()

    def _remember_position(self, overlay: Overlay) -> None:
        from System.Windows.Forms import Screen

        form = overlay.window.native
        point = (form.Left, form.Top)
        if point == overlay.placed:
            return
        screen = Screen.FromControl(form)
        key = self.windows.display_identity(str(screen.DeviceName))
        self._record_position(overlay, key, self._area(screen), (form.Width, form.Height),
                              point, self.windows.dpi(form) / 96)
        previous_edge = overlay.pet_edge
        self._place(overlay, screen)
        if overlay.pet_edge != previous_edge:
            self._notify_page(overlay.window, "tsp-desktop-watch-changed")

    def _schedule_display_change(self) -> None:
        if self.display_timer is not None and not self.quitting:
            for overlay in self.overlays.values():
                overlay.timer.Stop()
            self.display_timer.Stop()
            self.display_timer.Start()

    def _display_changed(self, _sender, _args) -> None:
        self.display_timer.Stop()
        for overlay in self.overlays.values():
            max_columns = overlay.max_columns
            self._place(overlay)
            if overlay.max_columns != max_columns or overlay.mode == "pet":
                self._notify_page(overlay.window, "tsp-desktop-watch-changed")

    def _move_to_screen(self, overlay: Overlay, key: str) -> None:
        screen = self._screens().get(key)
        if screen is None:
            return
        self._remember_position(overlay)
        self.displays[overlay.mode] = key
        self._place(overlay, screen)
        self._save()
        self._notify_page(overlay.window, "tsp-desktop-watch-changed")

    def _refresh_menu(self, _sender, _args) -> None:
        from System.Windows.Forms import Screen, ToolStripMenuItem

        shortcut = self.windows.shortcut or "快捷键被占用"
        self.hide_item.Text = f"{'恢复' if self.hidden else '隐藏'}全部盯盘窗口（{shortcut}）"
        self.hide_item.Enabled = bool(self.overlays)
        screens = self._screens()
        for mode, item in self.overlay_items.items():
            overlay = self.overlays.get(mode)
            item.Checked = overlay is not None
            through = self.through_items[mode]
            through.Enabled = overlay is not None
            through.Checked = bool(overlay and overlay.through)
            menu = self.display_menus[mode]
            menu.Enabled = overlay is not None and len(screens) > 1
            while menu.DropDownItems.Count:
                item = menu.DropDownItems[0]
                menu.DropDownItems.RemoveAt(0)
                item.Dispose()
            if overlay is None:
                continue
            current = Screen.FromControl(overlay.window.native)
            for index, (key, screen) in enumerate(screens.items(), 1):
                option = ToolStripMenuItem(f"屏幕 {index}{' · 主屏' if screen.Primary else ''}")
                option.Checked = str(screen.DeviceName) == str(current.DeviceName)
                option.Click += lambda _s, _a, view=overlay, target=key: self._move_to_screen(view, target)
                menu.DropDownItems.Add(option)

    def _notify_overlays(self) -> None:
        for overlay in self.overlays.values():
            self._notify_page(overlay.window, "tsp-desktop-watch-changed")

    def _toggle_hidden(self) -> None:
        if self.quitting or not self.overlays:
            return
        self.hidden = not self.hidden
        for overlay in self.overlays.values():
            form = overlay.window.native
            if self.hidden:
                self._remember_position(overlay)
                form.Hide()
            else:
                self._place(overlay)
                form.Show()
            self._sync_recovery(overlay)
        self._notify_overlays()

    def _set_through(self, overlay: Overlay, enabled: bool) -> bool:
        if self.tray is None or type(enabled) is not bool:
            return False
        if overlay.through != enabled:
            if enabled and overlay.recovery is None:
                try:
                    overlay.recovery = RecoveryButton(overlay.window.native, lambda: self._set_through(overlay, False))
                except Exception:
                    logger.exception("无法提供取消鼠标穿透按钮")
                    return False
            if not self.windows.click_through(overlay.window.native, enabled):
                return False
            overlay.through = enabled
            try:
                self._sync_recovery(overlay)
                if not enabled and not self.hidden:
                    self.windows.raise_overlay(overlay.window.native)
            except Exception:
                if enabled and self.windows.click_through(overlay.window.native, False):
                    overlay.through = False
                    if overlay.recovery is not None:
                        overlay.recovery.hide()
                logger.exception("取消鼠标穿透按钮显示失败")
                return False
            self._notify_page(overlay.window, "tsp-desktop-watch-changed")
        return True

    def _sync_recovery(self, overlay: Overlay) -> None:
        if overlay.recovery is not None:
            if overlay.through and not self.hidden and not self.quitting:
                anchor = None if overlay.mode == "ticker" and not overlay.ticker_menu else overlay.recovery_anchor
                overlay.recovery.show(anchor, self.windows.dpi(overlay.window.native) / 96)
            else:
                overlay.recovery.hide()

    def _configure_ticker(self, overlay: Overlay, dock, step, toggle_scroll) -> bool:
        if overlay.mode != "ticker":
            return False
        if dock is not None and (not isinstance(dock, str) or dock not in _DOCKS):
            return False
        if step is not None and (type(step) is not int or step not in (-1, 1)):
            return False
        if toggle_scroll is not None and type(toggle_scroll) is not bool:
            return False
        columns = None
        if step is not None:
            current = min(self.ticker_layout["columns"], overlay.max_columns)
            columns = max(_MIN_COLUMNS, min(overlay.max_columns, current + step))
        auto_scroll = not self.ticker_layout["auto_scroll"] if toggle_scroll else None
        updates = {key: value for key, value in (("dock", dock), ("columns", columns), ("auto_scroll", auto_scroll))
                   if value is not None and value != self.ticker_layout[key]}
        if updates:
            if "dock" in updates or "columns" in updates:
                self._remember_position(overlay)
            self.ticker_layout.update(updates)
            if "dock" in updates or "columns" in updates:
                self._place(overlay)
            self._save()
        return True

    def _fit_ticker(self, overlay: Overlay, menu: bool) -> bool:
        if overlay.mode != "ticker" or type(menu) is not bool:
            return False
        if overlay.ticker_menu != menu:
            self._remember_position(overlay)
            overlay.ticker_menu = menu
            self._place(overlay)
        return True

    def _toggle_through(self, mode: str) -> None:
        overlay = self.overlays.get(mode)
        if overlay is not None:
            self._set_through(overlay, not overlay.through)

    def _set_expanded(self, overlay: Overlay, expanded: bool) -> bool:
        if overlay.mode not in ("ball", "pet") or overlay.through or type(expanded) is not bool:
            return False
        if overlay.expanded != expanded:
            self._remember_position(overlay)
            overlay.expanded = expanded
            self._place(overlay)
        return True

    def _fit_panel(self, overlay: Overlay, rows: int, appearance: bool, pet_config: bool = False) -> bool:
        if overlay.mode not in ("ball", "pet") or not overlay.expanded or type(rows) is not int or not 0 <= rows <= 6:
            return False
        height = max(134, 59 + rows * 43 + (96 if appearance else 0) + (205 if pet_config else 0)) + 28
        if height != overlay.panel_height:
            self._remember_position(overlay)
            overlay.panel_height = height
            self._place(overlay)
        return True

    def _set_opacity(self, overlay: Overlay, kind: str, opacity: int) -> bool:
        allowed = {"ball": ("ball", "panel"), "pet": ("panel",), "ticker": ("ticker",)}[overlay.mode]
        if not overlay.composited or kind not in allowed or type(opacity) is not int or not 25 <= opacity <= 100:
            return False
        if opacity != self.opacity[kind]:
            self.opacity[kind] = opacity
            self._save()
            self._notify_overlays()
        return True

    def _show_overlay(self, mode: str) -> bool:
        from System.Windows.Forms import Control, MouseButtons, Timer

        if mode not in _MODES or self.windows is None:
            return False
        if mode in self.overlays:
            if self.hidden:
                self._toggle_hidden()
            return True
        width, height = _MODES[mode]
        window = self.webview.create_window(
            f"TSP · {_LABELS[mode]}", self.url + f"/desktop-watch?native=1&mode={mode}",
            width=width, height=height, min_size=(1, 1), hidden=True,
            resizable=False, frameless=True, easy_drag=False, on_top=True, shadow=False, background_color="#17171b",
        )
        if window is None or window.native is None:
            return False
        timer = Timer()
        timer.Interval = 350
        overlay = Overlay(mode, window, timer)
        self.overlays[mode] = overlay
        window.expose(*OverlayBridge(self, overlay)._methods())
        form = window.native
        self.windows.overlay_taskbar(form)
        overlay.composited = self.windows.prepare_surface(form)
        self._place(overlay)

        def save_position(_sender, _args):
            timer.Stop()
            if self.display_timer is None or not self.display_timer.Enabled:
                self._remember_position(overlay)

        def settle_position(sender, args):
            if overlay.mode != "pet" or Control.MouseButtons != MouseButtons.Left:
                save_position(sender, args)

        def moved(_sender, _args):
            self._sync_recovery(overlay)
            timer.Stop()
            timer.Start()

        def closed(_sender, _args):
            if overlay.recovery is not None:
                overlay.recovery.dispose()
            timer.Stop()
            timer.Dispose()
            self.overlays.pop(mode, None)
            if not self.overlays:
                self.hidden = False

        timer.Tick += settle_position
        form.LocationChanged += moved
        form.FormClosing += save_position
        form.FormClosed += closed
        if self.hidden:
            self._toggle_hidden()
        else:
            form.Show()
        return True

    def _close_overlay(self, mode: str) -> None:
        overlay = self.overlays.get(mode)
        if overlay is not None and not overlay.window.native.IsDisposed:
            overlay.window.native.Close()

    def _close_after_reply(self, overlay: Overlay) -> None:
        from System.Windows.Forms import Timer

        timer = Timer()
        timer.Interval = 120

        def close(_sender, _args):
            timer.Stop()
            timer.Dispose()
            if self.overlays.get(overlay.mode) is overlay:
                self._close_overlay(overlay.mode)

        timer.Tick += close
        timer.Start()

    def _reset_position(self, overlay: Overlay) -> bool:
        from System.Windows.Forms import Screen

        screen = Screen.FromControl(overlay.window.native)
        key = self.windows.display_identity(str(screen.DeviceName))
        self.positions[overlay.mode].pop(key, None)
        self.displays[overlay.mode] = key
        self._place(overlay, screen)
        self._save()
        if overlay.mode == "pet":
            self._notify_page(overlay.window, "tsp-desktop-watch-changed")
        return True

    def _toggle_overlay(self, mode: str) -> None:
        if mode in self.overlays and not self.hidden:
            self._close_overlay(mode)
        else:
            try:
                self._show_overlay(mode)
            except Exception:
                logger.exception("无法从托盘打开桌面盯盘")

    def _set_group(self, group: str | None) -> bool:
        if group is not None and (not isinstance(group, str) or not _GROUP.fullmatch(group)):
            return False
        if group != self.group:
            self.group = group
            self._save()
            self._notify_overlays()
        return True

    def _set_resident(self, enabled: bool) -> bool:
        if type(enabled) is not bool or self.tray is None:
            return False
        self.resident = enabled
        self.resident_item.Checked = enabled
        self._save()
        self._notify_overlays()
        return True

    def _toggle_resident(self) -> None:
        self._set_resident(not self.resident)

    def _open_stock(self, symbol: str) -> bool:
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
            return False
        self.pending_stock = symbol
        self._restore_main()
        self._notify_page(self.main, "tsp-desktop-stock")
        return True


class MainWindowBridge:
    def __init__(self, controller: DesktopWatch) -> None:
        self._controller = controller

    def desktop_open_watch(self, group: str | None, mode: str = "ticker") -> bool:
        ctrl = self._controller

        def open_watch():
            if not isinstance(mode, str) or mode not in _MODES or not ctrl._set_group(group):
                return False
            return ctrl._show_overlay(mode)

        return ctrl._call(ctrl.main, open_watch)

    def desktop_take_stock(self) -> str | None:
        ctrl = self._controller

        def take():
            symbol, ctrl.pending_stock = ctrl.pending_stock, None
            return symbol

        return ctrl._call(ctrl.main, take) or None

    def desktop_get_pet_skin(self) -> str | bool:
        ctrl = self._controller
        return ctrl._call(ctrl.main, lambda: ctrl.pet["pet_id"])

    def desktop_set_pet_skin(self, identifier: str) -> bool:
        if not _valid_pet_setting("pet_id", identifier):
            return False
        ctrl = self._controller

        def select():
            from app.custom.desktop_pets import _find_skin

            try:
                _find_skin(ctrl.path.parent / "desktop_pets", identifier)
            except (OSError, ValueError):
                return False
            if not ctrl._show_overlay("pet"):
                return False
            ctrl.pet.update(pet_id=identifier, ball_style="pet")
            ctrl._save()
            ctrl._close_overlay("ball")
            ctrl._notify_overlays()
            return True

        return ctrl._call(ctrl.main, select)


class OverlayBridge:
    def __init__(self, controller: DesktopWatch, overlay: Overlay) -> None:
        self._controller = controller
        self._overlay = overlay

    def _methods(self):
        return (
            self.watch_state, self.watch_set_group, self.watch_set_resident, self.watch_open_stock,
            self.watch_open_main, self.watch_reset_position, self.watch_close,
            self.watch_set_expanded, self.watch_set_through, self.watch_set_opacity, self.watch_fit_panel,
            self.watch_recovery_anchor, self.watch_configure_ticker, self.watch_fit_ticker,
            self.watch_fit_pet, self.watch_open_route, self.watch_set_pet,
        )

    def _call(self, callback):
        ctrl, overlay = self._controller, self._overlay
        return ctrl._call(overlay.window, lambda: (
            callback() if ctrl.overlays.get(overlay.mode) is overlay else False
        ), overlay=True)

    def watch_state(self):
        ctrl, overlay = self._controller, self._overlay

        def trading_day():
            if overlay.mode != "pet":
                return None
            from app.market_time import cn_today
            from app.services.daily_bootstrap import _sessions

            today = cn_today()
            days = _sessions("XSHG", today.year)
            return today in days if days is not None else False if today.weekday() >= 5 else None

        return self._call(lambda: {
            "group_id": ctrl.group, "resident": ctrl.resident, "tray": ctrl.tray is not None,
            "visible": not ctrl.hidden, "through": overlay.through, "expanded": overlay.expanded,
            "shortcut": getattr(ctrl.windows, "shortcut", None), "composited": overlay.composited,
            "opacity": ctrl.opacity.copy(),
            "ticker_layout": {**ctrl.ticker_layout, "max_columns": overlay.max_columns},
            "pet_edge": overlay.pet_edge,
            "pet": ctrl.pet.copy(),
            "trading_day": trading_day(),
        })

    def watch_fit_pet(self, width: int, height: int) -> bool:
        if not (type(width) is int and type(height) is int and 100 <= width <= 320 and 100 <= height <= 360):
            return False

        def fit():
            overlay = self._overlay
            if overlay.mode != "pet" or overlay.expanded:
                return False
            if overlay.pet_size != (width, height):
                overlay.pet_size = (width, height)
                self._controller._place(overlay)
            return True

        return self._call(fit)

    def watch_open_route(self, path: str, query=None) -> bool:
        route = _pet_route(path, query)
        if route is None:
            return False
        ctrl = self._controller

        def navigate():
            ctrl._restore_main()
            ctrl.main.load_url(ctrl.url + route)
            return True

        return self._call(navigate)

    def watch_set_pet(self, settings: dict) -> bool:
        if not isinstance(settings, dict) or not settings or not all(
            _valid_pet_setting(key, value) for key, value in settings.items()
        ):
            return False
        ctrl, overlay = self._controller, self._overlay

        def update():
            mode = settings.get("ball_style")
            if mode and mode != overlay.mode and not ctrl._show_overlay(mode):
                return False
            ctrl.pet.update(settings)
            ctrl._save()
            ctrl._notify_overlays()
            if "pet_id" in settings:
                ctrl._notify_page(ctrl.main, "tsp-desktop-watch-changed")
            if mode and mode != overlay.mode and overlay.mode in ("ball", "pet"):
                # Wait until the bridge response has left the current WebView.
                ctrl._close_after_reply(overlay)
            return True

        return self._call(update)

    def watch_set_group(self, group: str | None, expected: str | None = None) -> bool:
        ctrl = self._controller
        return self._call(lambda: (
            True if expected is not None and ctrl.group != expected else ctrl._set_group(group)
        ))

    def watch_set_resident(self, enabled: bool) -> bool:
        return self._call(lambda: self._controller._set_resident(enabled))

    def watch_open_stock(self, symbol: str) -> bool:
        return self._call(lambda: self._controller._open_stock(symbol))

    def watch_set_expanded(self, enabled: bool) -> bool:
        return self._call(lambda: self._controller._set_expanded(self._overlay, enabled))

    def watch_set_through(self, enabled: bool) -> bool:
        return self._call(lambda: self._controller._set_through(self._overlay, enabled))

    def watch_recovery_anchor(self, x: int, y: int, width: int, height: int) -> bool:
        if not all(type(value) is int and 0 <= value <= 20_000 for value in (x, y, width, height)):
            return False

        def move():
            self._overlay.recovery_anchor = (x, y, width, height) if width and height else None
            self._controller._sync_recovery(self._overlay)
            return True

        return self._call(move)

    def watch_configure_ticker(self, dock=None, step=None, toggle_scroll=None) -> bool:
        return self._call(lambda: self._controller._configure_ticker(self._overlay, dock, step, toggle_scroll))

    def watch_set_opacity(self, kind: str, opacity: int) -> bool:
        return self._call(lambda: self._controller._set_opacity(self._overlay, kind, opacity))

    def watch_fit_panel(self, rows: int, appearance: bool = False, pet_config: bool = False) -> bool:
        return self._call(lambda: self._controller._fit_panel(self._overlay, rows, appearance is True, pet_config is True))

    def watch_fit_ticker(self, menu: bool) -> bool:
        return self._call(lambda: self._controller._fit_ticker(self._overlay, menu))

    def watch_open_main(self, login: bool = False, watchlist: bool = False) -> bool:
        ctrl = self._controller

        def open_main():
            ctrl._restore_main()
            if login is True:
                ctrl.main.load_url(ctrl.url + "/login?redirect=%2Fwatchlist")
            elif watchlist is True:
                ctrl.main.load_url(ctrl.url + "/watchlist")
            return True

        return self._call(open_main)

    def watch_reset_position(self) -> bool:
        return self._call(lambda: self._controller._reset_position(self._overlay))

    def watch_close(self) -> bool:
        return self._call(lambda: self._controller._close_overlay(self._overlay.mode) or True)
