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
            "tsp-anastasia-ice", "tsp-seaside-sunhat", "tsp-whale-maid", "tsp-lavender-dragon",
        ]


@pytest.mark.parametrize(("identifier", "name"), [
    ("tsp-bronze-yak", "青铜小牦牛"),
    ("tsp-zhenpan-tiger", "镇盘虎"),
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
        assert skin["sheets"]["sprite.png"] == {"rows": 2, "cols": 3}
        assert {slot: action["start"] for slot, action in skin["actions"].items() if action["sheet"] == "sprite.png"} == {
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

        idle_rows = (
            ("garden_light", "garden_generator", "garden_hats", "garden_index_gap"),
            ("garden_shorts", "garden_receipt", "garden_chip_pot", "garden_fortune"),
            ("garden_family", "garden_robot", "garden_flower", "garden_water"),
            ("garden_tea", "garden_leaf", "garden_clean", "garden_nap"),
        )
        idle_sheets = tuple(f"idle-actions-{part}-v1.png" for part in "abcd")
        slots = ("noodles", "rooftop", "catch_knife", "bicycle", "breakeven", "icu", "defend_3000", "chives",
                 "thigh_slap", "zen", "double_down", "missed_rocket", "long_wait", "forced_hold", "eat_dirt", "find_good_news",
                 "bull_ride", "count_cash", "boss_chair", "feast", "stock_god", "shopping",
                 "rocket_rise", "seaview", "opening_watch", "broken_board")
        assert skin["render_mode"] == "spritesheet"
        assert set(slots) <= skin["actions"].keys()
        for filename, sheet in skin["sheets"].items():
            if filename == "sprite.png" or filename in idle_sheets:
                continue
            result = client.get(f"{base}/{identifier}/{filename}")
            assert result.status_code == 200
            with Image.open(io.BytesIO(result.content)) as atlas:
                assert atlas.width % sheet["cols"] == atlas.height % sheet["rows"] == 0
                width, height = atlas.width // sheet["cols"], atlas.height // sheet["rows"]
                for slot in slots:
                    action = skin["actions"][slot]
                    if action["sheet"] != filename:
                        continue
                    assert action["frames"] >= 4 and not action["loop"]
                    frames = []
                    for index in range(action["start"], action["start"] + action["frames"]):
                        x, y = index % sheet["cols"] * width, index // sheet["cols"] * height
                        frame = atlas.crop((x, y, x + width, y + height))
                        low, high = frame.getchannel("A").getextrema()
                        assert low == 0 and high >= 240
                        frames.append(frame.tobytes())
                    assert len(set(frames)) >= 3

        for filename, row_actions in zip(idle_sheets, idle_rows, strict=True):
            assert skin["sheets"][filename] == {"rows": 4, "cols": 4}
            result = client.get(f"{base}/{identifier}/{filename}")
            assert result.status_code == 200
            with Image.open(io.BytesIO(result.content)) as atlas:
                assert atlas.size == (1024, 1024)
                for row, slot in enumerate(row_actions):
                    action = skin["actions"][slot]
                    assert (action["sheet"], action["start"], action["frames"], action["loop"]) == (filename, row * 4, 4, False)
                    frames = [atlas.crop((x, row * 256, x + 256, (row + 1) * 256)) for x in range(0, 1024, 256)]
                    assert len({frame.tobytes() for frame in frames}) == 4
                    for frame in frames:
                        transparent, opaque = frame.getchannel("A").getextrema()
                        assert transparent == 0 and opaque >= 240
                        assert all(frame.getpixel(point)[3] == 0 for point in ((20, 20), (235, 20), (25, 230), (230, 230)))


def test_garden_panda_uses_the_sample_alignment_for_all_actions(tmp_path):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.dependency_overrides[require_management] = lambda: None
    app.include_router(router)
    base = "/api/custom/desktop-pets"
    identifier = "tsp-garden-panda"
    sheets = (
        ("garden-panda-sample-v1.png", 4, 3, 4, ("idle", "garden_tea")),
        ("noodles-sad-v2.png", 5, 1, 5, ("noodles",)),
        ("garden-panda-core-v2.png", 3, 2, 1, (None, "bullish", "bearish", "alert", "sleep", "poke")),
        ("garden-panda-classic-a-v2.png", 4, 4, 4, (None, "rooftop", "catch_knife", "bicycle")),
        ("garden-panda-classic-b-v2.png", 4, 4, 4, ("breakeven", "icu", "defend_3000", "chives")),
        ("garden-panda-trading-a-v2.png", 4, 4, 4, ("thigh_slap", "zen", "double_down", "missed_rocket")),
        ("garden-panda-trading-b-v2.png", 4, 4, 4, ("long_wait", "forced_hold", "eat_dirt", "find_good_news")),
        ("garden-panda-rally-a-v2.png", 4, 4, 4, ("bull_ride", "count_cash", "boss_chair", "feast")),
        ("garden-panda-rally-b-v2.png", 4, 4, 4, ("stock_god", "shopping", "rocket_rise", "seaview")),
        ("garden-panda-market-a-v2.png", 4, 4, 4, ("garden_light", "garden_generator", "garden_hats", "garden_index_gap")),
        ("garden-panda-market-b-v2.png", 4, 4, 4, ("garden_shorts", "garden_receipt", "garden_chip_pot", "garden_fortune")),
        ("garden-panda-garden-a-v2.png", 4, 4, 4, ("garden_family", "garden_robot", "garden_flower", "garden_water")),
        ("garden-panda-garden-b-v2.png", 4, 4, 4, (None, "garden_leaf", "garden_clean", "garden_nap")),
        ("garden-panda-reactions-a-v1.png", 4, 4, 4, (
            "garden_dive", "garden_selloff", "garden_board_break", "garden_board_reseal",
        )),
        ("garden-panda-reactions-b-v1.png", 4, 4, 4, (
            "garden_v_rebound", "garden_late_red", "garden_peak_hold", "garden_sold_early",
        )),
    )
    with TestClient(app) as client:
        items = {item["id"]: item for item in client.get(base).json()["items"]}
        skin = items[identifier]
        assert skin["name"] == "花园熊猫"
        assert skin["builtin"] is True
        assert skin["render_mode"] == "spritesheet"
        assert set(skin["sheets"]) == {filename for filename, *_ in sheets}
        assert set(skin["actions"]) == {slot for *_, slots in sheets for slot in slots if slot is not None}
        for filename, cols, rows, frame_count, slots in sheets:
            assert skin["sheets"][filename] == {"rows": rows, "cols": cols}
            result = client.get(f"{base}/{identifier}/{filename}")
            assert result.status_code == 200
            assert result.headers["content-type"] == "image/png"
            with Image.open(io.BytesIO(result.content)) as atlas:
                assert atlas.size == (cols * 256, rows * 256)
                for cell, slot in enumerate(slots):
                    if slot is None:
                        continue
                    start = cell * frame_count
                    action = skin["actions"][slot]
                    assert (action["sheet"], action["start"], action["frames"], action["loop"]) == (
                        filename, start, frame_count, frame_count == 1 or slot == "idle",
                    )
                    frames = set()
                    for index in range(start, start + frame_count):
                        x, y = index % cols * 256, index // cols * 256
                        frame = atlas.crop((x, y, x + 256, y + 256))
                        frames.add(frame.tobytes())
                        alpha = frame.getchannel("A")
                        transparent, opaque = alpha.getextrema()
                        assert transparent == 0 and opaque >= 240, (slot, index)
                        bounds = alpha.point(lambda value: 255 if value >= 128 else 0).getbbox()
                        assert bounds is not None
                        left, top, right, bottom = bounds
                        assert 2 <= left < right <= 254 and top >= 2, (slot, index, bounds)
                        assert abs(bottom - 239) <= 2, (slot, index, bounds)
                    assert len(frames) == frame_count, slot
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
    assert bridge.watch_open_route("/research/portfolio")
    assert loaded[-1] == "http://127.0.0.1:3018/research/portfolio"
    assert _pet_route("//elsewhere", {}) is None
    assert _pet_route("/review", {"area": "x&other=2"}) == "/review?area=x%26other%3D2"
    assert not bridge.watch_set_pet({"pet_scale": True})
    assert not bridge.watch_set_pet({"defense_point": 0})
    assert not bridge.watch_set_pet({"feast_gain": False})
    assert not bridge.watch_set_pet({"pet_id": "owl"})
    assert bridge.watch_set_pet({"pet_scale": 1.25, "pet_dnd": True})
    assert bridge.watch_set_pet({"defense_point": 3200, "feast_gain": 500})
    restored = DesktopWatch(None, watch.url, path).pet
    assert restored["pet_dnd"] is True
    assert restored["defense_point"] == 3200
    assert restored["feast_gain"] == 500


@pytest.mark.parametrize(("identifier", "name"), [
    ("tsp-anastasia-ice", "安娜丝塔夏"),
    ("tsp-seaside-sunhat", "海边少女"),
    ("tsp-whale-maid", "鲸鱼女仆"),
    ("tsp-lavender-dragon", "龙娘"),
])
def test_builtin_character_serves_full_panda_action_set(tmp_path, identifier, name):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.dependency_overrides[require_management] = lambda: None
    app.include_router(router)

    with TestClient(app) as client:
        base = "/api/custom/desktop-pets"
        skins = {skin["id"]: skin for skin in client.get(base).json()["items"]}
        skin = skins[identifier]
        assert skin["builtin"] is True
        assert skin["name"] == name
        assert skin["render_mode"] == "spritesheet"
        panda_actions = skins["tsp-bow-panda"]["actions"]
        assert set(skin["actions"]) == panda_actions.keys() | {"drag", "tea", "rocket", "panic"}
        for slot, reference in panda_actions.items():
            assert skin["actions"][slot]["frames"] == reference["frames"]
            assert skin["actions"][slot]["fps"] == reference["fps"]
        for filename, grid in skin["sheets"].items():
            response = client.get(f"{base}/{identifier}/{filename}")
            assert response.headers["content-type"] == "image/png"
            with Image.open(io.BytesIO(response.content)) as atlas:
                assert atlas.size == (grid["cols"] * 256, grid["rows"] * 256)
                assert atlas.mode == "RGBA"
                for clip in skin["actions"].values():
                    if clip["sheet"] != filename:
                        continue
                    frames = []
                    for index in range(clip["start"], clip["start"] + clip["frames"]):
                        x, y = index % grid["cols"] * 256, index // grid["cols"] * 256
                        frame = atlas.crop((x, y, x + 256, y + 256))
                        min_alpha, max_alpha = frame.getchannel("A").getextrema()
                        assert min_alpha == 0 and max_alpha >= 240
                        assert frame.crop((0, 0, 256, 1)).getchannel("A").getbbox() is None
                        frames.append(frame.tobytes())
                    assert len(set(frames)) >= max(1, clip["frames"] - 1)

        reserved = _pack(invalid=lambda doc: doc.update(id=identifier))
        assert client.post(base, files={"file": ("pet.zip", reserved)}).status_code == 400
        assert client.delete(f"{base}/{identifier}").status_code == 400
        assert not (tmp_path / "desktop_pets").exists()


def test_every_builtin_serves_a_distinct_slow_noodles_animation(tmp_path):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(router)
    base = "/api/custom/desktop-pets"
    with TestClient(app) as client:
        skins = [skin for skin in client.get(base).json()["items"] if skin["builtin"]]
        assert len(skins) == 8
        artwork = set()
        for skin in skins:
            action = skin["actions"]["noodles"]
            filename = action["sheet"]
            assert action == {"sheet": "noodles-sad-v2.png", "start": 0, "frames": 5, "fps": 3, "loop": False}
            assert skin["sheets"][filename] == {"rows": 1, "cols": 5}
            response = client.get(f"{base}/{skin['id']}/{filename}")
            assert response.headers["content-type"] == "image/png"
            artwork.add(response.content)
            with Image.open(io.BytesIO(response.content)) as atlas:
                assert atlas.size == (1280, 256) and atlas.mode == "RGBA"
                frames = [atlas.crop((x, 0, x + 256, 256)) for x in range(0, 1280, 256)]
                for frame in frames:
                    alpha = frame.getchannel("A")
                    assert alpha.getextrema() == (0, 255)
                    left, top, right, bottom = alpha.getbbox()
                    assert 0 < left < right < 256 and 0 < top < bottom < 256
                assert len({frame.tobytes() for frame in frames}) == 5
        assert len(artwork) == len(skins)


def test_removed_seaside_preset_migrates_to_sunhat_and_has_no_card(tmp_path):
    path = tmp_path / "desktop_watch.json"
    path.write_text(json.dumps({"pet_id": "tsp-seaside", "ball_style": "pet"}), encoding="utf-8")
    watch = DesktopWatch(None, "http://127.0.0.1:3018", path)
    assert watch.pet["pet_id"] == "tsp-seaside-sunhat"
    assert watch.pet["ball_style"] == "pet"

    # Profiles created before the skin became built-in can still contain the earlier ZIP.
    data_dir = tmp_path / "desktop_pets" / "tsp-seaside"
    data_dir.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(_pack(invalid=lambda doc: doc.update(id="tsp-seaside")))) as old:
        (data_dir / "pet.json").write_bytes(old.read("pet.json"))
        (data_dir / "sprite.png").write_bytes(old.read("sprite.png"))
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(router)
    with TestClient(app) as client:
        base = "/api/custom/desktop-pets"
        skins = {skin["id"]: skin for skin in client.get(base).json()["items"]}
        assert "tsp-seaside" not in skins
        assert skins["tsp-seaside-sunhat"]["name"] == "海边少女"
    assert (data_dir / "sprite.png").exists()


def test_workshop_switches_builtin_skins_and_keeps_watchlist_group(tmp_path, monkeypatch):
    path = tmp_path / "desktop_watch.json"
    assert DesktopWatch(None, "http://127.0.0.1:3018", path).pet["pet_id"] == "tsp-garden-panda"
    path.write_text(json.dumps({"pet_id": "owl", "ball_style": "pet", "group_id": "my-watchlist"}), encoding="utf-8")
    watch = DesktopWatch(None, "http://127.0.0.1:3018", path)
    bridge = MainWindowBridge(watch)
    opened, closed = [], []
    monkeypatch.setattr(watch, "_call", lambda _source, callback: callback())
    monkeypatch.setattr(watch, "_show_overlay", lambda mode: opened.append(mode) or True)
    monkeypatch.setattr(watch, "_close_overlay", closed.append)
    monkeypatch.setattr(watch, "_notify_overlays", lambda: None)

    assert bridge.desktop_get_pet_skin() == "tsp-garden-panda"
    assert not bridge.desktop_set_pet_skin("owl")
    assert not bridge.desktop_set_pet_skin("missing-skin")
    assert opened == []
    identifiers = (
        "tsp-zhenpan-tiger", "tsp-bronze-yak", "tsp-garden-panda", "tsp-bow-panda",
        "tsp-anastasia-ice", "tsp-seaside-sunhat", "tsp-whale-maid", "tsp-lavender-dragon",
    )
    for identifier in identifiers:
        assert bridge.desktop_set_pet_skin(identifier)
        assert bridge.desktop_get_pet_skin() == identifier
        restored = DesktopWatch(None, watch.url, path)
        assert restored.pet["pet_id"] == identifier
        assert restored.pet["ball_style"] == "pet"
        assert restored.group == "my-watchlist"
    assert opened == ["pet"] * len(identifiers)
    assert closed == ["ball"] * len(identifiers)
