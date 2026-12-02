import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api.auth import require_management
from app.custom.desktop_pets import inspect_pack, router
from app.desktop_watch import DesktopWatch, MainWindowBridge, Overlay, OverlayBridge, _pet_route
from app.services.import_center import inspect_uploads


def _image(mode="RGBA"):
    output = io.BytesIO()
    Image.new(mode, (20, 4)).save(output, "PNG")
    return output.getvalue()


def _pack(*, invalid=None, mode="RGBA", extra=None):
    doc = {"format": "tick-desktop-pet", "version": 1, "id": "demo-owl", "name": "小猫头鹰",
           "render_mode": "spritesheet", "sheets": {"sprite.png": {"rows": 1, "cols": 5}},
           "actions": {slot: {"sheet": "sprite.png", "start": i, "frames": 1, "fps": 6, "loop": True}
                       for i, slot in enumerate(("idle", "bullish", "bearish", "alert", "sleep"))}}
    if invalid:
        invalid(doc)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("pet.json", json.dumps(doc))
        archive.writestr("sprite.png", _image(mode))
        if extra:
            archive.writestr(extra, b"outside")
    return output.getvalue()


def test_import_install_serve_and_uninstall(tmp_path):
    data = _pack()
    assert inspect_uploads([("owl.zip", data)], tmp_path)["kind"] == "desktop_pet"
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.dependency_overrides[require_management] = lambda: None
    app.include_router(router)
    with TestClient(app) as client:
        base = "/api/custom/desktop-pets"
        assert client.post(base, files={"file": ("owl.zip", data)}).json()["id"] == "demo-owl"
        assert client.post(base, files={"file": ("owl.zip", data)}).status_code == 400
        items = {item["id"]: item for item in client.get(base).json()["items"]}
        assert items["demo-owl"]["name"] == "小猫头鹰"
        assert items["tsp-bronze-yak"]["builtin"] is True
        image = client.get(f"{base}/tsp-bronze-yak/sprite.png")
        assert image.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(image.content)) as atlas:
            assert atlas.size == (1536, 1024)
            assert atlas.getpixel((0, 0))[3] == 0
        assert client.delete(f"{base}/tsp-bronze-yak").status_code == 400
        reserved = _pack(invalid=lambda doc: doc.update(id="tsp-bronze-yak"))
        assert client.post(base, files={"file": ("yak.zip", reserved)}).status_code == 400
        image = client.get(f"{base}/demo-owl/sprite.png")
        assert image.headers["content-type"] == "image/png"
        assert image.content == _image()
        assert client.get(f"{base}/demo-owl/pet.json").status_code == 404
        assert client.delete(f"{base}/demo-owl").json() == {"ok": True}
        assert [item["id"] for item in client.get(base).json()["items"]] == [
            "tsp-bronze-yak", "tsp-zhenpan-tiger", "tsp-garden-panda", "tsp-bow-panda",
        ]


@pytest.mark.parametrize(("identifier", "name"), [
    ("tsp-zhenpan-tiger", "盯盘虎「镇盘」"),
    ("tsp-garden-panda", "花园熊猫"),
    ("tsp-bow-panda", "蝴蝶结熊猫"),
])
def test_builtin_serves_all_six_transparent_poses(tmp_path, identifier, name):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.dependency_overrides[require_management] = lambda: None
    app.include_router(router)
    with TestClient(app) as client:
        base = "/api/custom/desktop-pets"
        items = {item["id"]: item for item in client.get(base).json()["items"]}
        skin = items[identifier]
        assert skin["name"] == name
        assert skin["builtin"] is True
        assert skin["sheets"] == {"sprite.png": {"rows": 2, "cols": 3}}
        assert {slot: action["start"] for slot, action in skin["actions"].items()} == {
            "idle": 0, "bullish": 1, "bearish": 2, "alert": 3, "sleep": 4, "poke": 5,
        }
        response = client.get(f"{base}/{identifier}/sprite.png")
        assert response.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(response.content)) as atlas:
            assert atlas.size == (1536, 1024)
            alpha = atlas.getchannel("A")
            for i in range(6):
                x, y = (i % 3) * 512, (i // 3) * 512
                transparent, opaque = alpha.crop((x, y, x + 512, y + 512)).getextrema()
                assert transparent == 0 and opaque >= 240
        assert client.delete(f"{base}/{identifier}").status_code == 400


@pytest.mark.parametrize("options", [
    {"extra": "../sprite.png"},
    {"mode": "RGB"},
    {"invalid": lambda doc: doc.update(fallback={"cheer": "poke"})},
    {"invalid": lambda doc: doc["actions"]["idle"].update(start=5)},
    {"invalid": lambda doc: doc.update(id="../outside")},
])
def test_pet_import_rejects_unsafe_packages(options):
    with pytest.raises(ValueError):
        inspect_pack(_pack(**options))


def test_pet_bridge_bounds_navigation_and_persists_preferences(tmp_path, monkeypatch):
    path = tmp_path / "desktop_watch.json"
    watch = DesktopWatch(None, "http://127.0.0.1:3018", path)
    loaded = []
    watch.main = SimpleNamespace(load_url=loaded.append)
    overlay = Overlay("pet", None, None)
    bridge = OverlayBridge(watch, overlay)
    monkeypatch.setattr(bridge, "_call", lambda action: action())
    monkeypatch.setattr(watch, "_place", lambda _overlay: None)
    monkeypatch.setattr(watch, "_restore_main", lambda: None)
    monkeypatch.setattr(watch, "_notify_overlays", lambda: None)

    assert bridge.watch_fit_pet(160, 190)
    assert not bridge.watch_fit_pet(160, 600)
    assert overlay.pet_size == (160, 190)
    assert bridge.watch_open_route("/stock-analysis", {"symbol": "600000.SH"})
    assert loaded == ["http://127.0.0.1:3018/stock-analysis?symbol=600000.SH"]
    assert _pet_route("//elsewhere", {}) is None
    assert _pet_route("/review", {"area": "x&other=2"}) == "/review?area=x%26other%3D2"
    assert not bridge.watch_set_pet({"pet_scale": True})
    assert bridge.watch_set_pet({"pet_scale": 1.25, "pet_dnd": True})
    assert DesktopWatch(None, watch.url, path).pet["pet_dnd"] is True


def test_workshop_switches_builtin_skins_and_keeps_watchlist_group(tmp_path, monkeypatch):
    path = tmp_path / "desktop_watch.json"
    watch = DesktopWatch(None, "http://127.0.0.1:3018", path)
    bridge = MainWindowBridge(watch)
    opened, closed = [], []
    watch.group = "my-watchlist"
    monkeypatch.setattr(watch, "_call", lambda _source, callback: callback())
    monkeypatch.setattr(watch, "_show_overlay", lambda mode: opened.append(mode) or True)
    monkeypatch.setattr(watch, "_close_overlay", closed.append)
    monkeypatch.setattr(watch, "_notify_overlays", lambda: None)

    assert bridge.desktop_get_pet_skin() == "owl"
    assert not bridge.desktop_set_pet_skin("missing-skin")
    assert opened == []
    for identifier in ("tsp-zhenpan-tiger", "tsp-bronze-yak", "tsp-garden-panda", "tsp-bow-panda", "owl"):
        assert bridge.desktop_set_pet_skin(identifier)
        assert bridge.desktop_get_pet_skin() == identifier
        restored = DesktopWatch(None, watch.url, path)
        assert restored.pet["pet_id"] == identifier
        assert restored.pet["ball_style"] == "pet"
        assert restored.group == "my-watchlist"
    assert opened == ["pet"] * 5
    assert closed == ["ball"] * 5
