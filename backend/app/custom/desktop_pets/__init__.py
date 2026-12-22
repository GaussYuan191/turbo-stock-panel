"""Install and serve data-only desktop pet skins."""
from __future__ import annotations

import io
import re
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from tivelo_contracts.extension_archive import read_archive

from app.api.auth import require_management
from app.desktop_pet_reactions import GARDEN_REACTION_SLOTS
from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION

EXTENSION_ID = "desktop-pets"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/desktop-pets", tags=["desktop-pets"])
MAX_PACK = 20 * 1024 * 1024
_BUILTIN_ROOT = Path(__file__).with_name("builtins")
_BUILTIN_IDS = (
    "tsp-bronze-yak", "tsp-zhenpan-tiger", "tsp-garden-panda", "tsp-bow-panda",
    "tsp-anastasia-ice", "tsp-seaside-sunhat", "tsp-whale-maid", "tsp-lavender-dragon",
)
_RETIRED_BUILTIN_IDS = frozenset({"tsp-seaside"})
_LOCK = threading.Lock()
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}\Z")
_IMAGE = re.compile(r"[a-z0-9_-]{1,40}\.png\Z")
_CORE = {"idle", "bullish", "bearish", "alert", "sleep"}
_SLOTS = _CORE | GARDEN_REACTION_SLOTS | {"rocket", "panic", "busy", "study", "poke", "drag", "cheer", "tea", "think",
                  "noodles", "rooftop", "catch_knife", "bicycle", "breakeven", "icu", "defend_3000", "chives",
                  "thigh_slap", "zen", "double_down", "missed_rocket", "long_wait", "forced_hold", "eat_dirt", "find_good_news",
                  "bull_ride", "count_cash", "boss_chair", "feast", "stock_god", "shopping", "rocket_rise", "seaview",
                  "opening_watch", "broken_board",
                  "garden_light", "garden_generator", "garden_hats", "garden_index_gap", "garden_shorts",
                  "garden_receipt", "garden_chip_pot", "garden_fortune", "garden_family", "garden_robot",
                  "garden_flower", "garden_water", "garden_tea", "garden_leaf", "garden_clean", "garden_nap"}
_FALLBACK = {"rocket": "bullish", "panic": "bearish", "busy": "idle", "study": "idle", "poke": "cheer",
             "drag": "idle", "cheer": "bullish", "tea": "sleep", "think": "idle", "noodles": "bearish",
             "rooftop": "sleep", "catch_knife": "panic", "bicycle": "bearish", "breakeven": "cheer",
             "icu": "sleep", "defend_3000": "alert", "chives": "poke",
             "thigh_slap": "bearish", "zen": "tea", "double_down": "panic", "missed_rocket": "panic",
             "long_wait": "sleep", "forced_hold": "sleep", "eat_dirt": "bearish", "find_good_news": "study",
             "bull_ride": "rocket", "count_cash": "cheer", "boss_chair": "bullish", "feast": "cheer",
             "stock_god": "cheer", "shopping": "cheer", "rocket_rise": "rocket", "seaview": "tea",
             "opening_watch": "alert", "broken_board": "panic"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Sheet(_Model):
    rows: int = Field(ge=1, le=32)
    cols: int = Field(ge=1, le=32)


class Action(_Model):
    sheet: str
    start: int = Field(ge=0)
    frames: int = Field(ge=1, le=64)
    fps: int = Field(ge=1, le=14)
    loop: bool


class Manifest(_Model):
    format: Literal["tick-desktop-pet"]
    version: Literal[1]
    id: str
    name: str = Field(min_length=1, max_length=40)
    render_mode: Literal["spritesheet", "sticker_rig"]
    sheets: dict[str, Sheet] = Field(min_length=1, max_length=len(_SLOTS))
    actions: dict[str, Action]
    fallback: dict[str, str] = Field(default_factory=dict)


def _manifest(raw: bytes) -> Manifest:
    if len(raw) > 16_384:
        raise ValueError("桌宠清单超过大小限制")
    try:
        manifest = Manifest.model_validate_json(raw)
    except ValidationError as exc:
        raise ValueError("桌宠清单格式不正确") from exc
    if not _ID.fullmatch(manifest.id) or manifest.id == "owl" or not manifest.name.strip():
        raise ValueError("皮肤标识无效或为内置标识")
    if not _CORE <= manifest.actions.keys() <= _SLOTS:
        raise ValueError("缺少核心动作或包含未知动作")
    if not manifest.fallback.keys() <= _SLOTS or not set(manifest.fallback.values()) <= _SLOTS:
        raise ValueError("桌宠回退动作无效")
    for slot in manifest.fallback:
        visited = set()
        while slot in manifest.fallback:
            if slot in visited:
                raise ValueError("桌宠动作回退不能循环")
            visited.add(slot)
            slot = manifest.fallback[slot]
    for slot in _SLOTS - manifest.actions.keys():
        visited = set()
        while slot not in manifest.actions:
            if slot in visited:
                raise ValueError("桌宠动作回退不能循环")
            visited.add(slot)
            slot = manifest.fallback.get(slot, _FALLBACK.get(slot, "idle"))
    for filename in manifest.sheets:
        if not _IMAGE.fullmatch(filename) or filename == "avatar.png":
            raise ValueError("桌宠贴图文件名无效")
    for action in manifest.actions.values():
        sheet = manifest.sheets.get(action.sheet)
        if sheet is None or action.start + action.frames > sheet.rows * sheet.cols:
            raise ValueError("桌宠动作超出贴图网格")
        if manifest.render_mode == "sticker_rig" and action.frames != 1:
            raise ValueError("贴图模式的动作必须为单帧")
    return manifest


def _dimensions(raw: bytes) -> tuple[int, int]:
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            width, height = image.size
            if min(width, height) < 1 or max(width, height) > 4096:
                raise ValueError("PNG 贴图尺寸不能超过 4096×4096")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("请使用静态 PNG 图集")
            if "A" not in image.getbands() and "transparency" not in image.info:
                raise ValueError("PNG 贴图必须含透明通道")
            image.load()
            return width, height
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("桌宠贴图不是有效的 PNG") from exc


def inspect_pack(data: bytes) -> tuple[Manifest, dict[str, bytes]]:
    if not 0 < len(data) <= MAX_PACK:
        raise ValueError("桌宠包大小无效")
    files = read_archive(data, {".json", ".png", ".md"}, "桌宠包只允许清单、PNG 与说明文件")
    if "pet.json" not in files or sum(map(len, files.values())) > MAX_PACK:
        raise ValueError("桌宠包缺少 pet.json 或解压体积超过上限")
    manifest = _manifest(files["pet.json"])
    if manifest.id in _BUILTIN_IDS or manifest.id in _RETIRED_BUILTIN_IDS:
        raise ValueError("皮肤标识已由内置桌宠使用")
    required = {"pet.json", *manifest.sheets}
    if not required <= files.keys() <= required | {"avatar.png", "README.md"}:
        raise ValueError("桌宠包文件与清单不一致")
    for filename, sheet in manifest.sheets.items():
        width, height = _dimensions(files[filename])
        if width % sheet.cols or height % sheet.rows:
            raise ValueError("贴图尺寸不能被网格行列整除")
    if "avatar.png" in files:
        _dimensions(files["avatar.png"])
    files["pet.json"] = manifest.model_dump_json().encode()
    return manifest, files


def _safe_directory(path: Path) -> Path:
    if path.is_symlink() or path.resolve() != path.parent.resolve() / path.name:
        raise ValueError("桌宠存储目录无效")
    return path


def install_pack(root: Path, data: bytes) -> Manifest:
    manifest, files = inspect_pack(data)
    with _LOCK:
        _safe_directory(root).mkdir(parents=True, exist_ok=True)
        destination = _safe_directory(root / manifest.id)
        if destination.exists():
            raise ValueError("同名桌宠已安装，请更换皮肤标识")
        with tempfile.TemporaryDirectory(prefix=".pet-", dir=root) as temp:
            staging = Path(temp) / "skin"
            staging.mkdir()
            for filename, raw in files.items():
                (staging / filename).write_bytes(raw)
            staging.rename(destination)
    return manifest


def _root(request: Request) -> Path:
    return _safe_directory(request.app.state.repo.store.data_dir / "desktop_pets")


def _read(root: Path, identifier: str) -> tuple[Path, Manifest]:
    if not _ID.fullmatch(identifier) or identifier == "owl" or identifier in _RETIRED_BUILTIN_IDS:
        raise ValueError("皮肤标识无效")
    folder = _safe_directory(_safe_directory(root) / identifier)
    marker = folder / "pet.json"
    if marker.is_symlink():
        raise ValueError("皮肤清单路径无效")
    with marker.open("rb") as stream:
        manifest = _manifest(stream.read(16_385))
    if manifest.id != identifier:
        raise ValueError("桌宠目录与清单标识不一致")
    return folder, manifest


def _find_skin(root: Path, identifier: str) -> tuple[Path, Manifest]:
    return _read(_BUILTIN_ROOT if identifier in _BUILTIN_IDS else root, identifier)


@router.get("")
def listed(request: Request):
    items = []
    for identifier in _BUILTIN_IDS:
        try:
            _, manifest = _read(_BUILTIN_ROOT, identifier)
            items.append({**manifest.model_dump(), "builtin": True})
        except (OSError, ValueError):
            continue
    root = _root(request)
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if path.name in _BUILTIN_IDS:
                continue
            try:
                _, manifest = _read(root, path.name)
                items.append(manifest.model_dump())
            except (OSError, ValueError):
                continue
    return {"items": items}


@router.post("", dependencies=[Depends(require_management)])
async def install(request: Request, file: Annotated[UploadFile, File()]):
    try:
        data = await file.read(MAX_PACK + 1)
        return await run_in_threadpool(install_pack, _root(request), data)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        await file.close()


@router.get("/{identifier}/{filename}")
def asset(request: Request, identifier: str, filename: str):
    try:
        folder, manifest = _find_skin(_root(request), identifier)
        path = folder / filename
        if filename not in manifest.sheets and filename != "avatar.png":
            raise ValueError("贴图不存在")
        if path.is_symlink() or path.resolve().parent != folder.resolve():
            raise ValueError("贴图路径无效")
        with path.open("rb") as stream:
            raw = stream.read(MAX_PACK + 1)
        if len(raw) > MAX_PACK or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("贴图文件无效")
        headers = {"X-Content-Type-Options": "nosniff"}
        if identifier in _BUILTIN_IDS:
            headers["Cache-Control"] = "public, max-age=3600"
        return Response(raw, media_type="image/png", headers=headers)
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "桌宠贴图不存在") from exc


@router.delete("/{identifier}", dependencies=[Depends(require_management)])
def uninstall(request: Request, identifier: str):
    try:
        if identifier in _BUILTIN_IDS:
            raise ValueError("内置桌宠不能卸载")
        with _LOCK:
            folder, manifest = _read(_root(request), identifier)
            if any(path.is_symlink() or not path.is_file() for path in folder.iterdir()):
                raise ValueError("皮肤目录含外部链接或子目录")
            expected = {"pet.json", "README.md", "avatar.png", *manifest.sheets}
            if any(path.name not in expected for path in folder.iterdir()):
                raise ValueError("皮肤目录含用户附加文件，请先移出")
            shutil.rmtree(folder)
        return {"ok": True}
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


def setup(registrar):
    registrar.include_router(router)
