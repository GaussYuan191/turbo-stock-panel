"""Store research labels and immutable event evidence in the workspace data directory."""

import json
from pathlib import Path
from threading import Lock

from app.services.fs_utils import atomic_write_text

_LOCK = Lock()


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("趋势工作台存档格式异常")
    return data


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2), mode=0o600)


def read_labels(data_dir: Path) -> dict:
    return _read(data_dir / "user_data" / "research_flow_labels.json")


def save_label(data_dir: Path, symbol: str, category: str, track: str) -> dict:
    path = data_dir / "user_data" / "research_flow_labels.json"
    with _LOCK:
        labels = _read(path)
        if category or track:
            labels[symbol] = {"category": category, "track": track}
        else:
            labels.pop(symbol, None)
        _write(path, labels)
    return labels


def _archive_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / "research_flow_event_archive.json"


def read_archive(data_dir: Path) -> list[dict]:
    return sorted(_read(_archive_path(data_dir)).values(), key=lambda event: (event["date"], event["id"]), reverse=True)


def archive_events(data_dir: Path, events: list[dict]) -> int:
    path = _archive_path(data_dir)
    with _LOCK:
        archive = _read(path)
        initial = len(archive)
        for event in events:
            archive.setdefault(event["id"], event)
        added = len(archive) - initial
        if added:
            _write(path, archive)
    return added


DEFAULT_PORTFOLIO_ACCOUNT = "默认账户"
_MAX_ACCOUNT_LEN = 40


def _accounts_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / "portfolio_accounts.json"


def _format_accounts(raw: dict) -> list[dict]:
    items = []
    for name, meta in raw.items():
        if not isinstance(name, str) or not name.strip():
            continue
        meta_dict = meta if isinstance(meta, dict) else {}
        items.append({
            "name": name.strip(),
            "note": str(meta_dict.get("note") or ""),
            "color": str(meta_dict.get("color") or "blue"),
        })
    items.sort(key=lambda item: (item["name"] != DEFAULT_PORTFOLIO_ACCOUNT, item["name"]))
    return items


def read_portfolio_accounts(data_dir: Path) -> list[dict]:
    return _format_accounts(_read(_accounts_path(data_dir)))


def save_portfolio_account(data_dir: Path, name: str, note: str = "", color: str = "blue") -> list[dict]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("账户名称不能为空")
    if len(clean_name) > _MAX_ACCOUNT_LEN:
        raise ValueError(f"账户名称不能超过 {_MAX_ACCOUNT_LEN} 个字符")
    clean_note = (note or "").strip()[:120]
    clean_color = (color or "").strip()[:24] or "blue"
    path = _accounts_path(data_dir)
    with _LOCK:
        accounts = _read(path)
        accounts[clean_name] = {"note": clean_note, "color": clean_color}
        _write(path, accounts)
        return _format_accounts(accounts)


def delete_portfolio_account(data_dir: Path, name: str) -> list[dict]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("账户名称不能为空")
    if clean_name == DEFAULT_PORTFOLIO_ACCOUNT:
        raise ValueError("默认账户不可删除")
    path = _accounts_path(data_dir)
    with _LOCK:
        accounts = _read(path)
        if clean_name in accounts:
            accounts.pop(clean_name, None)
            _write(path, accounts)
        return _format_accounts(accounts)
