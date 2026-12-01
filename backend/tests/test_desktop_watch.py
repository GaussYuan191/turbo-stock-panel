import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

from app.desktop_watch import DesktopWatch, Overlay
from app.desktop_watch_win import WorkArea


def test_startup_opens_both_overlays_even_if_one_fails(tmp_path, monkeypatch):
    manager = DesktopWatch(None, "http://127.0.0.1:3018", tmp_path / "desktop_watch.json")
    manager.main = SimpleNamespace(native=SimpleNamespace(Visible=True, Activate=Mock()))
    open_overlay = Mock(side_effect=[RuntimeError("ticker unavailable"), True])
    monkeypatch.setattr(manager, "_show_overlay", open_overlay)

    manager._open_default_overlays()

    assert [call.args for call in open_overlay.call_args_list] == [("ticker",), ("ball",)]
    manager.main.native.Activate.assert_called_once()
    manager.quitting = True
    manager._open_default_overlays()
    assert open_overlay.call_count == 2


def test_ticker_recovery_stays_available_without_opening_the_menu(tmp_path):
    manager = DesktopWatch(None, "http://127.0.0.1:3018", tmp_path / "desktop_watch.json")
    manager.windows = SimpleNamespace(dpi=lambda _: 144)
    recovery = Mock()
    anchor = (300, 5, 64, 28)
    ticker = Overlay("ticker", SimpleNamespace(native=object()), Mock(),
                     through=True, recovery=recovery, recovery_anchor=anchor)

    manager._sync_recovery(ticker)
    recovery.show.assert_called_once_with(None, 1.5)
    assert not ticker.ticker_menu

    ticker.ticker_menu = True
    manager._sync_recovery(ticker)
    recovery.show.assert_called_with(anchor, 1.5)


def test_work_area_clamps_negative_origin_and_rescales_saved_anchor():
    original = WorkArea(-1600, 120, 1600, 860)
    anchor = original.anchor((300, 200), (-300, 780))
    assert anchor == (1, 1)
    assert original.position((300, 200), anchor) == (-300, 780)
    changed = WorkArea(-2400, -200, 2000, 1240)
    assert changed.position((450, 300), anchor) == (-850, 740)
    assert changed.position((3000, 1500), anchor) == (-2400, -200)


def test_each_overlay_restores_each_monitor_and_recovers_after_unplug(tmp_path, monkeypatch):
    primary = SimpleNamespace(DeviceName="internal", WorkingArea=SimpleNamespace(Left=0, Top=0, Width=1600, Height=900))
    external = SimpleNamespace(DeviceName="external", WorkingArea=SimpleNamespace(Left=-1900, Top=50, Width=1900, Height=1010))
    screen = SimpleNamespace(
        PrimaryScreen=primary,
        FromPoint=lambda point: external if point[0] < 0 else primary,
        FromControl=lambda form: external if form.Left < 0 else primary,
    )
    drawing = ModuleType("System.Drawing")
    drawing.Point = drawing.Size = lambda x, y: (x, y)
    forms = ModuleType("System.Windows.Forms")
    forms.Screen = screen
    monkeypatch.setitem(sys.modules, "System.Drawing", drawing)
    monkeypatch.setitem(sys.modules, "System.Windows.Forms", forms)

    class Form:
        Left, Top = 0, 0
        Width, Height = 200, 200

        def move(self, position):
            self.Left, self.Top = position

        def resize(self, size):
            self.Width, self.Height = size

        Location = property(lambda self: (self.Left, self.Top), move)
        Size = property(lambda self: (self.Width, self.Height), resize)

    path = tmp_path / "desktop_watch.json"
    path.write_text(json.dumps({"position": [180, 600], "group_id": "my-group", "resident": True}), encoding="utf-8")
    manager = DesktopWatch(None, "http://127.0.0.1:3018", path)
    manager.windows = SimpleNamespace(
        display_identity=lambda name: name, dpi=lambda form: 144 if form.Left < 0 else 96, shape=Mock(),
    )
    screens = {"internal": primary, "external": external}
    monkeypatch.setattr(manager, "_screens", lambda: screens)
    monkeypatch.setattr(manager, "_notify_page", Mock())
    ticker = Overlay("ticker", SimpleNamespace(native=Form()), Mock())
    ball = Overlay("ball", SimpleNamespace(native=Form()), Mock())
    assert manager.group == "my-group" and manager.resident

    manager._place(ticker)
    assert ticker.window.native.Location == (180, 600)
    assert ticker.window.native.Width == 550
    manager._place(ball)
    ball.window.native.Location = (980, 222)
    manager._remember_position(ball)
    manager._move_to_screen(ball, "external")
    ball.window.native.Location = (-1300, 250)
    manager._remember_position(ball)
    assert ball.window.native.Location == (-1300, 250)
    assert manager.displays == {"ticker": "internal", "ball": "external"}

    manager._move_to_screen(ball, "internal")
    assert ball.window.native.Location == (980, 222)
    manager._move_to_screen(ball, "external")
    assert ball.window.native.Location == (-1300, 250)

    screens.pop("external")
    manager._place(ball)
    assert ball.window.native.Location == (980, 222)
    assert manager.displays["ball"] == "external"
    screens["external"] = external
    manager._place(ball)
    assert ball.window.native.Location == (-1300, 250)
    saved = DesktopWatch(None, manager.url, path)
    assert saved.legacy_position is None
    assert saved.positions == manager.positions

    assert manager._configure_ticker(ticker, "top", 1, True)
    assert ticker.window.native.Location == (445, 0)
    assert ticker.window.native.Width == 710
    assert DesktopWatch(None, manager.url, path).ticker_layout["columns"] == 4
    assert manager._configure_ticker(ticker, None, -1, None)
    assert ticker.window.native.Location == (525, 0)
    assert ticker.window.native.Width == 550
    assert manager._configure_ticker(ticker, "bottom-full", None, None)
    assert ticker.window.native.Location == (0, 826)
    assert ticker.window.native.Width == 1600
    assert ticker.window.native.Height == 74
    assert manager._fit_ticker(ticker, True)
    assert ticker.window.native.Location == (0, 786)
    assert ticker.window.native.Height == 114
    assert manager._fit_ticker(ticker, False)
    assert ticker.window.native.Location == (0, 826)
    assert not manager._fit_ticker(ball, True)
    assert not manager._fit_ticker(ticker, 1)
    assert manager._configure_ticker(ticker, "free", None, None)
    assert ticker.window.native.Location == (180, 600)
    assert not manager._configure_ticker(ticker, "left", None, None)
    assert not manager._configure_ticker(ticker, None, 7.5, None)
    assert not manager._configure_ticker(ticker, None, ticker.max_columns + 1, None)
    assert DesktopWatch(None, manager.url, path).ticker_layout == {"dock": "free", "columns": 3, "auto_scroll": True}

    pet = Overlay("pet", SimpleNamespace(native=Form()), Mock(), composited=True)
    manager._place(pet, external)
    assert pet.window.native.Size == (240, 225)
    assert pet.pet_edge is None
    manager.windows.shape.assert_called_with(pet.window.native, circle=False, radius=0)

    pet.window.native.Location = (-1875, 380)
    manager._remember_position(pet)
    assert pet.window.native.Location == (-1900, 380)
    assert pet.pet_edge == "left"
    assert DesktopWatch(None, manager.url, path).positions["pet"]["external"][0] == 0

    assert manager._set_expanded(pet, True)
    manager.windows.shape.assert_called_with(pet.window.native, circle=False, radius=12)
    assert manager._set_expanded(pet, False)
    assert pet.pet_edge == "left"
    pet.window.native.Location = (-1100, 380)
    manager._remember_position(pet)
    assert pet.pet_edge is None


def test_opacity_is_validated_and_persisted_per_surface(tmp_path, monkeypatch):
    path = tmp_path / "desktop_watch.json"
    path.write_text(json.dumps({"opacity": {"ball": 80, "panel": "50", "ticker": 101}}), encoding="utf-8")
    manager = DesktopWatch(None, "http://127.0.0.1:3018", path)
    changed = Mock()
    monkeypatch.setattr(manager, "_notify_overlays", changed)
    ball = Overlay("ball", None, None, composited=True)
    ticker = Overlay("ticker", None, None, composited=True)

    assert manager.opacity == {"ball": 80, "panel": 88, "ticker": 92}
    assert not manager._set_opacity(ball, "ticker", 40)
    assert not manager._set_opacity(ball, "panel", 24)
    assert not manager._set_opacity(ticker, "ticker", True)
    assert manager._set_opacity(ball, "panel", 46)
    assert manager._set_opacity(ticker, "ticker", 70)
    assert manager._set_opacity(ticker, "ticker", 70)
    assert changed.call_count == 2
    assert DesktopWatch(None, manager.url, path).opacity == {"ball": 80, "panel": 46, "ticker": 70}


def test_expanded_panel_resizes_for_quote_count_and_appearance(tmp_path, monkeypatch):
    manager = DesktopWatch(None, "http://127.0.0.1:3018", tmp_path / "desktop_watch.json")
    monkeypatch.setattr(manager, "_remember_position", Mock())
    place = Mock()
    monkeypatch.setattr(manager, "_place", place)
    ball = Overlay("ball", None, None)
    assert not manager._fit_panel(ball, 1, False)
    ball.expanded = True
    assert manager._fit_panel(ball, 1, False)
    assert ball.panel_height == 162
    assert manager._fit_panel(ball, 3, True)
    assert ball.panel_height == 312
    assert manager._fit_panel(ball, 3, True)
    assert not manager._fit_panel(ball, 12, False)
    assert place.call_count == 2


def test_passthrough_rolls_back_when_recovery_control_cannot_show(tmp_path, monkeypatch):
    manager = DesktopWatch(None, "http://127.0.0.1:3018", tmp_path / "desktop_watch.json")
    manager.tray = object()
    manager.windows = SimpleNamespace(click_through=Mock(return_value=True), dpi=lambda form: 96)
    form = object()
    recovery = Mock()
    recovery.show.side_effect = RuntimeError("cannot show")
    monkeypatch.setattr("app.desktop_watch.RecoveryButton", Mock(return_value=recovery))
    ticker = Overlay("ticker", SimpleNamespace(native=form), Mock())

    assert not manager._set_through(ticker, True)
    assert not ticker.through
    assert [call.args for call in manager.windows.click_through.call_args_list] == [(form, True), (form, False)]
