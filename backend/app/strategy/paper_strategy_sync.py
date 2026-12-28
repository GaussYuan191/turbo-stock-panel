"""策略 -> 模拟盘账户自动同步域模块。

职责:
1. 首次安装 (无任何模拟账户且无引导标记) 自动为所有启用中的公开策略创建
   同本金、同费率的模拟盘跟单账户, 方便持续追踪收益与胜率。
2. 新增 / 发布 / 导入策略时, 幂等补建对应的模拟盘追踪账户。
3. 提供「缺失追踪账户的策略」查询与一键补齐入口。

所有账户与规则写入复用 paper / paper_auto 域模块及其锁语义; 失败时回滚
半成品账户。避免读取全局 settings.data_dir, 全部以传入 data_dir 为准。
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from app.services.fs_utils import atomic_write_text
from app.strategy import paper, paper_auto

logger = logging.getLogger(__name__)

DEFAULT_STRATEGY_INITIAL_CASH = 1_000_000.0
DEFAULT_STRATEGY_SIZE_MODE = "pct_equity"
DEFAULT_STRATEGY_SIZE_VALUE = 20.0
DEFAULT_STRATEGY_POSITION_SIZING = "equal"
DEFAULT_STRATEGY_MAX_EXPOSURE_PCT = 1.0
DEFAULT_STRATEGY_ENTRY_FILL = "open_t+1"
DEFAULT_STRATEGY_EXIT_FILL = "open_t+1"
DEFAULT_STRATEGY_ORDER_TYPE = "next_open"
DEFAULT_STRATEGY_COOLDOWN_DAYS = 5
DEFAULT_STRATEGY_MAX_POSITIONS = 5
BOOTSTRAP_MARKER_NAME = ".strategy_accounts_bootstrapped_v1"


def strategy_account_id(strategy_id: str) -> str:
    """为策略生成确定性、合法的模拟盘账户 ID (16 字符)。"""
    digest = hashlib.sha1(strategy_id.encode("utf-8")).hexdigest()[:10]
    return f"strat_{digest}"


def tracked_strategy_ids(data_dir: Path) -> set[str]:
    """返回已有模拟盘账户追踪的策略 ID 集合 (含禁用规则与参数快照绑定)。"""
    data_dir = Path(data_dir)
    ids: set[str] = set()
    exec_root = data_dir / "user_data" / "extensions" / "paper_execution"
    for acc_id in paper.list_account_ids(data_dir):
        acc = paper.get_account(data_dir, acc_id)
        if isinstance(acc, dict):
            sid = str(acc.get("strategy_id") or "").strip()
            if sid:
                ids.add(sid)
        for rule in paper_auto.load_auto_rules(data_dir, acc_id, enabled_only=False):
            if rule.get("match_kind") == "strategy":
                mid = str(rule.get("match_id") or "").strip()
                if mid:
                    ids.add(mid)
        exec_path = exec_root / f"{acc_id}.json"
        if exec_path.is_file():
            try:
                state = json.loads(exec_path.read_text(encoding="utf-8"))
                snap = state.get("snapshot") if isinstance(state, dict) else None
                sid = str(snap.get("strategy_id") or "").strip() if isinstance(snap, dict) else ""
                if sid:
                    ids.add(sid)
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
    return ids


def active_public_strategies(data_dir: Path, strategy_engine: Any) -> list[dict[str, str]]:
    """返回所有未归档的公开策略 [{id, name}] (不触碰全局 settings.data_dir)。"""
    if strategy_engine is None:
        return []
    data_dir = Path(data_dir)
    raw = strategy_engine.list_strategies(include_research=False)
    pool_path = data_dir / "user_data" / "strategy_pool.json"
    if pool_path.is_file():
        meta: dict[str, dict] = {}
        try:
            from app.services import strategy_pool

            meta = strategy_pool.library_metadata(data_dir)
        except Exception as exc:  # noqa: BLE001 — 池文件异常时软降级不阻断
            logger.warning("paper strategy sync: load library_metadata failed: %s", exc)
        out: list[dict[str, str]] = []
        for s in raw:
            sid = str(s.get("id") or "").strip()
            if not sid:
                continue
            if meta.get(sid, {}).get("archived") is True:
                continue
            out.append({"id": sid, "name": str(s.get("name") or sid)})
        return out

    from app.strategy.default_pool import DEFAULT_ACTIVE_STRATEGIES, DEFAULT_BUILTIN_POOL

    default_archived = set(DEFAULT_BUILTIN_POOL) - set(DEFAULT_ACTIVE_STRATEGIES)
    order_rank = {sid: idx for idx, sid in enumerate(DEFAULT_ACTIVE_STRATEGIES)}
    items: list[tuple[int, str, dict[str, str]]] = []
    for s in raw:
        sid = str(s.get("id") or "").strip()
        if not sid or sid in default_archived:
            continue
        rank = order_rank.get(sid, len(DEFAULT_ACTIVE_STRATEGIES))
        items.append((rank, sid, {"id": sid, "name": str(s.get("name") or sid)}))
    items.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in items]


def missing_strategy_accounts(data_dir: Path, strategy_engine: Any) -> list[dict[str, str]]:
    """返回尚未在模拟盘建立追踪账户的启用中公开策略列表。"""
    tracked = tracked_strategy_ids(data_dir)
    return [s for s in active_public_strategies(data_dir, strategy_engine) if s["id"] not in tracked]


def ensure_strategy_account(
    data_dir: Path,
    strategy_id: str,
    name: str | None = None,
    *,
    initial_cash: float = DEFAULT_STRATEGY_INITIAL_CASH,
    commission_pct: float = paper.DEFAULT_COMMISSION_PCT,
    stamp_tax_pct: float = paper.DEFAULT_STAMP_TAX_PCT,
    slippage_bps: float = paper.DEFAULT_SLIPPAGE_BPS,
    queue_limit_orders: bool = False,
    max_positions: int = DEFAULT_STRATEGY_MAX_POSITIONS,
    entry_fill: str = DEFAULT_STRATEGY_ENTRY_FILL,
    exit_fill: str = DEFAULT_STRATEGY_EXIT_FILL,
    position_sizing: str = DEFAULT_STRATEGY_POSITION_SIZING,
    max_exposure_pct: float = DEFAULT_STRATEGY_MAX_EXPOSURE_PCT,
    cooldown_days: int = DEFAULT_STRATEGY_COOLDOWN_DAYS,
    match_regime_label: bool = False,
    regime_filter: dict | None = None,
) -> dict[str, Any] | None:
    """幂等为单个策略创建模拟盘追踪账户 + 启用中的 auto 跟单规则。

    已存在任意追踪该策略的账户 (含 arena_*/strat_*/promo_*/手动/禁用规则/
    参数快照绑定) 时返回 None, 不重复建户。
    """
    sid = (strategy_id or "").strip()
    if not sid:
        return None
    data_dir = Path(data_dir)
    with paper.PAPER_LOCK:
        if sid in tracked_strategy_ids(data_dir):
            return None
        account_id = strategy_account_id(sid)
        if paper.get_account(data_dir, account_id) is not None:
            account_id = f"strat_{uuid.uuid4().hex[:10]}"
        display_name = (name or "").strip() or sid
        paper.create_account(
            data_dir,
            initial_cash,
            account_id=paper.validate_account_id(account_id),
            name=display_name,
            commission_pct=commission_pct,
            stamp_tax_pct=stamp_tax_pct,
            slippage_bps=slippage_bps,
            queue_limit_orders=queue_limit_orders,
            strategy_id=sid,
            auto_created=True,
        )
        try:
            order_type = paper_auto._FILL_TO_ORDER_TYPE.get(entry_fill, DEFAULT_STRATEGY_ORDER_TYPE)
            rule = paper_auto.create_auto_rule(
                data_dir,
                {
                    "name": f"策略·{display_name}",
                    "match_kind": "strategy",
                    "match_id": sid,
                    "side": "auto",
                    "size_mode": DEFAULT_STRATEGY_SIZE_MODE,
                    "size_value": DEFAULT_STRATEGY_SIZE_VALUE,
                    "position_sizing": position_sizing,
                    "max_exposure_pct": max_exposure_pct,
                    "order_type": order_type,
                    "entry_fill": entry_fill,
                    "exit_fill": exit_fill,
                    "cooldown_days": cooldown_days,
                    "max_positions": max_positions,
                    "match_regime_label": match_regime_label,
                    "regime_filter": regime_filter,
                    "enabled": True,
                },
                account_id=account_id,
            )
        except Exception:
            paper.delete_account(data_dir, account_id, force=True)
            raise
        return {
            "account": account_id,
            "strategy_id": sid,
            "name": display_name,
            "rule_id": rule["id"],
        }


def ensure_strategy_account_from_state(
    app_state: Any,
    data_dir: Path,
    strategy_id: str,
    name: str | None = None,
) -> dict[str, Any] | None:
    """API 层便捷钩子: 为新建/发布/导入的策略自动建户并同步 paper_watch。

    辅助钩子, 任何异常只记告警, 绝不阻断策略保存/导入主流程。
    """
    try:
        sid = (strategy_id or "").strip()
        if not sid:
            return None
        display_name = name
        strategy_engine = getattr(app_state, "strategy_engine", None)
        if strategy_engine is not None:
            try:
                strat = strategy_engine.get(sid)
                if strat.meta.get("research_only"):
                    return None
                if not (display_name or "").strip():
                    display_name = str(strat.meta.get("name") or sid)
            except ValueError:
                pass
        created = ensure_strategy_account(data_dir, sid, name=display_name)
        if created is not None:
            from app.strategy import paper_watch

            paper_watch.sync_from_state(app_state, Path(data_dir))
            if getattr(app_state, "indicators_ready", False):
                repo = getattr(app_state, "repo", None)
                if repo is not None and strategy_engine is not None:
                    import threading

                    target_acc = created["account"]
                    target_dir = Path(data_dir)

                    def _initial_run() -> None:
                        try:
                            latest = repo.latest_enriched_date("stock")
                            if latest is None:
                                return
                            from app.strategy import paper_strategy_runner

                            paper_strategy_runner.run_for_date(
                                target_dir,
                                repo,
                                strategy_engine,
                                latest,
                                mode="close",
                                account_ids=[target_acc],
                            )
                        except Exception as exc:  # noqa: BLE001 — 后台首跑不阻断主流程
                            logger.warning("paper strategy initial run failed for %s: %s", target_acc, exc)

                    threading.Thread(target=_initial_run, name=f"paper-init-{target_acc}", daemon=True).start()
        return created
    except Exception as exc:  # noqa: BLE001 — 辅助钩子不阻断主流程
        logger.warning("paper strategy auto-create failed for %s (ignored): %s", strategy_id, exc)
        return None


def _write_bootstrap_marker(marker: Path, text: str) -> None:
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(marker, text)


def sync_missing_strategy_accounts(
    data_dir: Path,
    strategy_engine: Any,
    *,
    initial_cash: float = DEFAULT_STRATEGY_INITIAL_CASH,
    commission_pct: float = paper.DEFAULT_COMMISSION_PCT,
    stamp_tax_pct: float = paper.DEFAULT_STAMP_TAX_PCT,
    slippage_bps: float = paper.DEFAULT_SLIPPAGE_BPS,
    queue_limit_orders: bool = False,
    include_archived: bool = False,
    max_positions: int = DEFAULT_STRATEGY_MAX_POSITIONS,
    entry_fill: str = DEFAULT_STRATEGY_ENTRY_FILL,
    exit_fill: str = DEFAULT_STRATEGY_EXIT_FILL,
    position_sizing: str = DEFAULT_STRATEGY_POSITION_SIZING,
    max_exposure_pct: float = DEFAULT_STRATEGY_MAX_EXPOSURE_PCT,
    cooldown_days: int = DEFAULT_STRATEGY_COOLDOWN_DAYS,
    match_regime_label: bool = False,
    regime_filter: dict | None = None,
) -> list[dict[str, Any]]:
    """为缺失模拟盘追踪账户的策略批量补建账户 (幂等)。"""
    data_dir = Path(data_dir)
    if strategy_engine is None:
        return []
    if include_archived:
        targets = [
            {"id": str(s.get("id") or "").strip(), "name": str(s.get("name") or s.get("id") or "")}
            for s in strategy_engine.list_strategies(include_research=False)
            if str(s.get("id") or "").strip()
        ]
    else:
        targets = active_public_strategies(data_dir, strategy_engine)
    created: list[dict[str, Any]] = []
    with paper.PAPER_LOCK:
        for item in targets:
            res = ensure_strategy_account(
                data_dir,
                item["id"],
                name=item["name"],
                initial_cash=initial_cash,
                commission_pct=commission_pct,
                stamp_tax_pct=stamp_tax_pct,
                slippage_bps=slippage_bps,
                queue_limit_orders=queue_limit_orders,
                max_positions=max_positions,
                entry_fill=entry_fill,
                exit_fill=exit_fill,
                position_sizing=position_sizing,
                max_exposure_pct=max_exposure_pct,
                cooldown_days=cooldown_days,
                match_regime_label=match_regime_label,
                regime_filter=regime_filter,
            )
            if res is not None:
                created.append(res)
        marker = data_dir / "paper" / BOOTSTRAP_MARKER_NAME
        if not marker.exists():
            _write_bootstrap_marker(marker, f"synced: {len(created)}\n")
    return created


def bootstrap_first_install(data_dir: Path, strategy_engine: Any) -> list[dict[str, Any]]:
    """首次安装引导: 仅在无引导标记且没有任何模拟账户时自动建户。

    已存在标记或已有账户 (老用户升级 / 用户手动删光后重启) 时只落标记跳过,
    避免重启复活用户主动删除的账户。
    """
    data_dir = Path(data_dir)
    marker = data_dir / "paper" / BOOTSTRAP_MARKER_NAME
    with paper.PAPER_LOCK:
        if marker.exists():
            return []
        if paper.list_account_ids(data_dir):
            _write_bootstrap_marker(marker, "skipped: existing accounts\n")
            return []
        created: list[dict[str, Any]] = []
        for item in active_public_strategies(data_dir, strategy_engine):
            res = ensure_strategy_account(data_dir, item["id"], name=item["name"])
            if res is not None:
                created.append(res)
        _write_bootstrap_marker(marker, f"bootstrapped: {len(created)}\n")
        if created:
            logger.info("paper strategy sync: bootstrapped %d strategy accounts", len(created))
        return created
