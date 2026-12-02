import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from app.desktop_watch_mac import MacDesktopWatch


def _rect(x, y, width, height):
    return SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=width, height=height))


class _WebviewEvent(Event):
    def __init__(self):
        super().__init__()
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def set(self):
        super().set()
        for handler in self.handlers:
            handler()


def _events():
    return SimpleNamespace(**{name: _WebviewEvent() for name in ("shown", "closed", "moved", "loaded")})


def test_macos_pet_skin_creates_transparent_overlay_and_restores_after_restart(tmp_path, monkeypatch):
    primary = SimpleNamespace(visibleFrame=lambda: _rect(0, 48, 1000, 720),
                              deviceDescription=lambda: {"NSScreenNumber": 1})
    external = SimpleNamespace(visibleFrame=lambda: _rect(-1200, 200, 1200, 740),
                               deviceDescription=lambda: {"NSScreenNumber": 2})
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(
        NSMakeRect=_rect, NSScreen=SimpleNamespace(screens=lambda: [primary, external]),
    ))
    url = "http://127.0.0.1:3018"
    path = tmp_path / "desktop_watch.json"
    opened = []

    def create_window(title, location, *, js_api, **options):
        native = SimpleNamespace(screen=lambda: primary, orderFrontRegardless=Mock())
        native.setFrame_display_ = lambda rect, _display: setattr(native, "frame", lambda: rect)
        events = _events()
        events.shown.set()
        window = SimpleNamespace(native=native, events=events, destroy=Mock(side_effect=events.closed.set),
                                 get_current_url=Mock(return_value=location))
        opened.append((window, js_api, options))
        return window

    def attach(watch):
        api = {}
        main = SimpleNamespace(
            events=_events(), expose=lambda *fns: api.update({fn.__name__: fn for fn in fns}),
            get_current_url=Mock(return_value=url), load_url=Mock(), restore=Mock(), show=Mock(),
        )
        watch.attach(main)
        return main, SimpleNamespace(**api)

    webview = SimpleNamespace(create_window=create_window)
    watch = MacDesktopWatch(webview, url, path)
    main, api = attach(watch)
    main.events.shown.set()
    assert not opened
    main.get_current_url.return_value = "https://example.com"
    assert not api.desktop_set_pet_skin("tsp-garden-panda")
    main.get_current_url.return_value = url
    assert not api.desktop_set_pet_skin("missing-skin")
    assert not opened

    assert api.desktop_set_pet_skin("tsp-garden-panda")
    window, overlay, options = opened[0]
    assert options["hidden"] and options["frameless"] and options["transparent"] and options["on_top"]
    assert window.get_current_url() == url + "/desktop-watch?native=1&mode=pet"
    window.native.orderFrontRegardless.assert_called_once()
    state = overlay.watch_state()
    assert state["pet"]["pet_id"] == "tsp-garden-panda"
    assert state["composited"] and not state["tray"]
    assert not hasattr(overlay, "watch_set_through")
    assert not hasattr(overlay, "watch_set_resident")
    assert overlay.watch_fit_pet(192, 190)
    assert window.native.frame().size.width == 192
    assert overlay.watch_set_expanded(True)
    assert window.native.frame().size.width == 336
    assert overlay.watch_set_expanded(False)
    assert window.native.frame().size.height == 190
    assert overlay.watch_open_route("/review", {"area": "test"})
    main.load_url.assert_called_once_with(url + "/review?area=test")

    assert api.desktop_set_pet_skin("tsp-bow-panda")
    assert len(opened) == 1
    assert overlay.watch_state()["pet"]["pet_id"] == "tsp-bow-panda"
    window.native.screen = lambda: external
    window.native.setFrame_display_(_rect(-1190, 375, 192, 190), True)
    watch._remember_position(watch.overlays["pet"])
    assert window.native.frame().origin.x == -1200
    assert overlay.watch_state()["pet_edge"] == "left"
    main.events.closed.set()
    window.destroy.assert_called_once()
    assert not overlay.watch_state()

    reopened = MacDesktopWatch(webview, url, path)
    new_main, new_api = attach(reopened)
    new_main.events.shown.set()
    assert len(opened) == 2
    assert new_api.desktop_get_pet_skin() == "tsp-bow-panda"
    assert opened[-1][0].native.frame().origin.x == -1200
