"""Cocoa window operations for the shared desktop watch bridges."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import Future
from types import SimpleNamespace

from app.desktop_watch import _LABELS, _MODES, DesktopWatch, Overlay, OverlayBridge, WorkArea

logger = logging.getLogger(__name__)
_WINDOWS_ONLY = {"watch_set_resident", "watch_set_through", "watch_recovery_anchor"}


def _on_main(callback):
    if threading.current_thread() is threading.main_thread():
        return callback()
    from PyObjCTools import AppHelper

    result = Future()

    def run():
        if result.set_running_or_notify_cancel():
            try:
                result.set_result(callback())
            except Exception as exc:  # noqa: BLE001 - propagate AppKit errors to the bridge thread
                result.set_exception(exc)

    AppHelper.callAfter(run)
    try:
        return result.result(timeout=5)
    finally:
        result.cancel()


def _screen_key(screen) -> str:
    return f"mac:{screen.deviceDescription()['NSScreenNumber']}"


def _work_area(screen) -> WorkArea:
    frame = screen.visibleFrame()
    return WorkArea(round(frame.origin.x), round(-frame.origin.y - frame.size.height),
                    round(frame.size.width), round(frame.size.height))


class MacDesktopWatch(DesktopWatch):
    def __init__(self, webview, url, path) -> None:
        super().__init__(webview, url, path)
        self._lock = threading.RLock()

    def attach(self, window) -> None:
        self._attach_main_bridge(window)
        window.events.closed += self._main_closed
        if self.pet["ball_style"] == "pet":
            window.events.shown += self._restore_pet

    def _restore_pet(self) -> None:
        with self._lock:
            self._show_overlay("pet")

    def _main_closed(self) -> None:
        with self._lock:
            self.quitting = True
            for mode in tuple(self.overlays):
                self._close_overlay(mode)

    def _call(self, source, callback, *, overlay: bool = False):
        # Cocoa's pywebview creates secondary windows from worker threads and
        # dispatches their construction to the AppKit event loop.
        with self._lock:
            if (self.main.events.closed.is_set() or source is None or source.events.closed.is_set()
                    or not self._allows_source(source, overlay=overlay)):
                return False
            return callback()

    def _show_overlay(self, mode: str) -> bool:
        if mode not in _MODES or self.quitting or self.main.events.closed.is_set():
            return False
        existing = self.overlays.get(mode)
        if existing is not None and not existing.window.events.closed.is_set():
            _on_main(existing.window.native.orderFrontRegardless)
            return True

        width, height = _MODES[mode]
        overlay = Overlay(mode, None, None, composited=True)
        bridge = OverlayBridge(self, overlay)
        api = SimpleNamespace(**{fn.__name__: fn for fn in bridge._methods() if fn.__name__ not in _WINDOWS_ONLY})
        window = self.webview.create_window(
            f"TSP · {_LABELS[mode]}", self.url + f"/desktop-watch?native=1&mode={mode}",
            width=width, height=height, min_size=(1, 1), hidden=True, transparent=True,
            resizable=False, frameless=True, easy_drag=False, on_top=True, shadow=False, js_api=api,
        )
        if window is None:
            return False
        overlay.window = window
        try:
            if not window.events.shown.wait(5):
                from PyObjCTools import AppHelper

                def discard():
                    if window.native is not None and not window.events.closed.is_set():
                        window.native.close()

                AppHelper.callAfter(discard)
                logger.warning("Cocoa 盯盘窗口初始化超时：%s", mode)
                return False
            if self.main.events.closed.is_set():
                window.destroy()
                return False
            self.overlays[mode] = overlay
            window.events.closed += lambda: self._overlay_closed(overlay)
            window.events.moved += lambda _x, _y: self._schedule_position_save(overlay)
            self._place(overlay)
            _on_main(window.native.orderFrontRegardless)
        except Exception:
            self._overlay_closed(overlay)
            window.destroy()
            logger.exception("无法打开 Cocoa 盯盘窗口：%s", mode)
            return False
        return True

    def _overlay_closed(self, overlay: Overlay) -> None:
        with self._lock:
            if self.overlays.get(overlay.mode) is overlay:
                self.overlays.pop(overlay.mode)
            if overlay.timer is not None:
                overlay.timer.cancel()

    def _restore_main(self) -> None:
        self.main.restore()
        self.main.show()

    def _close_overlay(self, mode: str) -> None:
        overlay = self.overlays.get(mode)
        if overlay is not None and not overlay.window.events.closed.is_set():
            try:
                self._remember_position(overlay, reposition=False)
            except Exception:
                logger.exception("无法记录 Cocoa 盯盘窗口位置：%s", mode)
            finally:
                self._overlay_closed(overlay)
                overlay.window.destroy()

    def _close_after_reply(self, overlay: Overlay) -> None:
        def close():
            with self._lock:
                if self.overlays.get(overlay.mode) is overlay:
                    self._close_overlay(overlay.mode)

        timer = threading.Timer(0.12, close)
        timer.daemon = True
        timer.start()

    def _place(self, overlay: Overlay, display_key: str | None = None) -> None:
        def place():
            from AppKit import NSMakeRect, NSScreen

            screens = {_screen_key(screen): screen for screen in NSScreen.screens()}
            screen = screens.get(display_key or self.displays.get(overlay.mode)) or next(iter(screens.values()))
            area = _work_area(screen)
            width, height = self._measure_in_area(overlay, area)
            x, y = area.position((width, height), self._placement_anchor(overlay, _screen_key(screen)))
            overlay.placed = (x, y)
            overlay.window.native.setFrame_display_(NSMakeRect(x, -y - height, width, height), True)

        _on_main(place)

    def _schedule_position_save(self, overlay: Overlay) -> None:
        with self._lock:
            if self.overlays.get(overlay.mode) is not overlay:
                return
            if overlay.timer is not None:
                overlay.timer.cancel()

            def settle():
                from AppKit import NSEvent

                with self._lock:
                    if self.overlays.get(overlay.mode) is not overlay or overlay.timer is not timer:
                        return
                    if _on_main(NSEvent.pressedMouseButtons) & 1:
                        self._schedule_position_save(overlay)
                    else:
                        self._remember_position(overlay)

            timer = threading.Timer(0.35, settle)
            timer.daemon = True
            overlay.timer = timer
            timer.start()

    def _position(self, overlay: Overlay):
        from AppKit import NSScreen

        native = overlay.window.native
        screen = native.screen() or NSScreen.screens()[0]
        frame = native.frame()
        return (_screen_key(screen), _work_area(screen), (round(frame.size.width), round(frame.size.height)),
                (round(frame.origin.x), round(-frame.origin.y - frame.size.height)))

    def _remember_position(self, overlay: Overlay, *, reposition: bool = True) -> None:
        key, area, size, point = _on_main(lambda: self._position(overlay))
        if point == overlay.placed:
            return
        self._record_position(overlay, key, area, size, point)
        if reposition:
            previous_edge = overlay.pet_edge
            self._place(overlay, key)
            if overlay.pet_edge != previous_edge:
                self._notify_page(overlay.window, "tsp-desktop-watch-changed")

    def _reset_position(self, overlay: Overlay) -> bool:
        key, _, _, _ = _on_main(lambda: self._position(overlay))
        self.positions[overlay.mode].pop(key, None)
        self.displays[overlay.mode] = key
        self._place(overlay, key)
        self._save()
        self._notify_page(overlay.window, "tsp-desktop-watch-changed")
        return True
