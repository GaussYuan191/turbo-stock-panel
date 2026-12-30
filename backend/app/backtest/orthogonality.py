"""策略间正交性、相关性与残差 Alpha 检测模块（单一权威实现）。

供「防过拟合验证实验室」（`overfit_lab`）、「AI 交易分析」（`trade_ai_analysis`）
与研究诊断共用，避免各处各写一套相关系数或回归口径。
"""
from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

_PERIODS_PER_YEAR = 252.0
_ACTIVE_RET_EPS = 1e-12


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _round_or_none(val: float | None, digits: int = 4) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), digits)


def equity_curve_to_daily_returns(
    equity_curve: Sequence[Mapping[str, Any]] | None,
) -> dict[str, float]:
    """把净值曲线 `[{date, value}]` 转为 `{YYYY-MM-DD: daily_return}`。"""
    pts: list[tuple[str, float]] = []
    for pt in equity_curve or ():
        if not isinstance(pt, Mapping):
            continue
        day = str(pt.get("date") or "")[:10]
        val = _finite_float(pt.get("value"))
        if len(day) == 10 and val is not None and val > 0.0:
            pts.append((day, val))
    if len(pts) < 2:
        return {}
    pts.sort(key=lambda item: item[0])
    out: dict[str, float] = {}
    prev_day, prev_val = pts[0]
    for day, val in pts[1:]:
        if day == prev_day:
            prev_val = val
            continue
        ret = val / prev_val - 1.0
        if math.isfinite(ret):
            out[day] = float(ret)
        prev_day, prev_val = day, val
    return out


def extract_traded_symbols(trades: Sequence[Mapping[str, Any]] | None) -> set[str]:
    """提取交易记录中的去重标的集合。"""
    out: set[str] = set()
    for t in trades or ():
        if not isinstance(t, Mapping):
            continue
        sym = str(t.get("symbol") or "").strip()
        if sym:
            out.add(sym)
    return out


def _safe_pearson(x: np.ndarray, y: np.ndarray) -> float | None:
    if x.size < 3 or y.size < 3 or x.size != y.size:
        return None
    dx = x - float(np.mean(x))
    dy = y - float(np.mean(y))
    nx = float(np.sqrt(np.sum(dx * dx)))
    ny = float(np.sqrt(np.sum(dy * dy)))
    if nx <= 1e-12 or ny <= 1e-12:
        return None
    rho = float(np.sum(dx * dy) / (nx * ny))
    if not math.isfinite(rho):
        return None
    return max(-1.0, min(1.0, rho))


def _annualized_sharpe(rets: np.ndarray) -> float | None:
    if rets.size < 5:
        return None
    std = float(np.std(rets, ddof=1))
    if std <= 1e-12:
        return None
    sr = float(np.mean(rets) / std * math.sqrt(_PERIODS_PER_YEAR))
    return sr if math.isfinite(sr) else None


def _ols_with_intercept(
    y: np.ndarray,
    x_mat: np.ndarray,
) -> tuple[float, np.ndarray, float | None, float | None, float | None]:
    """带截距项 OLS: `y = alpha + X @ beta + eps`。

    返回 `(alpha, beta, r_squared, alpha_tstat, residual_sharpe)`。
    """
    n = int(y.size)
    k = int(x_mat.shape[1]) if x_mat.ndim == 2 else 1
    design = np.column_stack([np.ones(n, dtype=np.float64), x_mat.reshape(n, k)])
    coef, _, _, _ = np.linalg.lstsq(design, y, rcond=None)
    alpha = float(coef[0])
    beta = np.asarray(coef[1:], dtype=np.float64)
    fitted = design @ coef
    resid = y - fitted
    ss_res = float(np.sum(resid * resid))
    yc = y - float(np.mean(y))
    ss_tot = float(np.sum(yc * yc))
    r2: float | None = None
    if ss_tot > 1e-12:
        r2 = max(0.0, min(1.0, 1.0 - ss_res / ss_tot))

    tstat: float | None = None
    dof = n - (k + 1)
    if dof > 2:
        s2 = ss_res / float(dof)
        xtx = design.T @ design
        try:
            cov = np.linalg.pinv(xtx) * s2
            se_alpha = float(math.sqrt(max(0.0, float(cov[0, 0]))))
            if se_alpha > 1e-12:
                val = alpha / se_alpha
                if math.isfinite(val):
                    tstat = val
        except np.linalg.LinAlgError:
            tstat = None

    # 去 beta 后残差收益: r_target - X @ beta (= alpha + eps)
    alpha_plus_eps = y - (x_mat.reshape(n, k) @ beta)
    resid_sharpe = _annualized_sharpe(alpha_plus_eps)
    return alpha, beta, r2, tstat, resid_sharpe


def compute_pairwise_orthogonality(
    target_returns: Mapping[str, float],
    peer_returns: Mapping[str, float],
    *,
    target_symbols: set[str] | None = None,
    peer_symbols: set[str] | None = None,
    min_common_days: int = 30,
) -> dict[str, Any] | None:
    """计算目标策略相对于单个参照策略的相关性、重叠度与残差 Alpha。"""
    common = sorted(set(target_returns) & set(peer_returns))
    if len(common) < max(5, int(min_common_days)):
        return None
    y = np.asarray([float(target_returns[d]) for d in common], dtype=np.float64)
    x = np.asarray([float(peer_returns[d]) for d in common], dtype=np.float64)
    valid = np.isfinite(y) & np.isfinite(x)
    y = y[valid]
    x = x[valid]
    if y.size < max(5, int(min_common_days)):
        return None

    pearson = _safe_pearson(y, x)
    active_mask = (np.abs(y) > _ACTIVE_RET_EPS) | (np.abs(x) > _ACTIVE_RET_EPS)
    active_corr = _safe_pearson(y[active_mask], x[active_mask]) if int(np.sum(active_mask)) >= 5 else None

    alpha, beta_arr, r2, alpha_tstat, resid_sharpe = _ols_with_intercept(y, x.reshape(-1, 1))
    beta = float(beta_arr[0]) if beta_arr.size else None

    jaccard: float | None = None
    if target_symbols and peer_symbols:
        union = len(target_symbols | peer_symbols)
        if union > 0:
            jaccard = len(target_symbols & peer_symbols) / float(union)

    return {
        "common_days": int(y.size),
        "pearson_corr": _round_or_none(pearson),
        "active_corr": _round_or_none(active_corr),
        "beta": _round_or_none(beta),
        "r_squared": _round_or_none(r2),
        "alpha_annual": _round_or_none(alpha * _PERIODS_PER_YEAR),
        "alpha_tstat": _round_or_none(alpha_tstat, 3),
        "residual_sharpe": _round_or_none(resid_sharpe),
        "symbol_jaccard": _round_or_none(jaccard),
    }


def compute_pool_orthogonality(
    target_returns: Mapping[str, float],
    peer_series: Mapping[str, Mapping[str, float]],
    *,
    peer_names: Mapping[str, str] | None = None,
    target_symbols: set[str] | None = None,
    peer_symbols_map: Mapping[str, set[str]] | None = None,
    max_corr_warn: float = 0.65,
    max_corr_fail: float = 0.80,
    min_common_days: int = 30,
) -> dict[str, Any]:
    """评估目标策略相对参照策略池的正交性与残差 Alpha。"""
    if not target_returns or not peer_series:
        return {
            "status": "skipped",
            "verdict": "insufficient",
            "reason": "目标或参照策略日收益为空",
            "peers_evaluated": 0,
            "peers": [],
            "warnings": [],
        }

    names = dict(peer_names or {})
    sym_map = peer_symbols_map or {}
    pair_rows: list[dict[str, Any]] = []
    for pid, prets in peer_series.items():
        if not prets:
            continue
        metrics = compute_pairwise_orthogonality(
            target_returns,
            prets,
            target_symbols=target_symbols,
            peer_symbols=sym_map.get(pid),
            min_common_days=min_common_days,
        )
        if metrics is None:
            continue
        pair_rows.append({
            "strategy_id": pid,
            "strategy_name": names.get(pid, pid),
            **metrics,
        })

    if not pair_rows:
        return {
            "status": "skipped",
            "verdict": "insufficient",
            "reason": f"重叠交易日不足 {min_common_days} 天，无法计算正交性",
            "peers_evaluated": 0,
            "peers": [],
            "warnings": [],
        }

    pair_rows.sort(
        key=lambda r: abs(r["pearson_corr"]) if r["pearson_corr"] is not None else -1.0,
        reverse=True,
    )
    most_sim = pair_rows[0]
    corr_vals = [r["pearson_corr"] for r in pair_rows if r["pearson_corr"] is not None]
    active_vals = [r["active_corr"] for r in pair_rows if r["active_corr"] is not None]
    jaccard_vals = [r["symbol_jaccard"] for r in pair_rows if r["symbol_jaccard"] is not None]
    max_corr = max(corr_vals) if corr_vals else None
    max_active_corr = max(active_vals) if active_vals else None
    max_jaccard = max(jaccard_vals) if jaccard_vals else None

    # 多策略 OLS 回归：选取相关性最高的至多 5 个参照策略，剥离策略池 beta 后的独立残差 Alpha
    top_k_ids = [r["strategy_id"] for r in pair_rows[: min(5, len(pair_rows))]]
    joint_dates = set(target_returns)
    for pid in top_k_ids:
        joint_dates &= set(peer_series[pid])
    joint_sorted = sorted(joint_dates)

    pool_r2: float | None = None
    pool_alpha_ann: float | None = None
    pool_resid_sr: float | None = None
    pool_alpha_tstat: float | None = None
    if len(joint_sorted) >= max(5, int(min_common_days)):
        y = np.asarray([float(target_returns[d]) for d in joint_sorted], dtype=np.float64)
        cols = [
            np.asarray([float(peer_series[pid][d]) for d in joint_sorted], dtype=np.float64)
            for pid in top_k_ids
        ]
        x_mat = np.column_stack(cols)
        valid = np.isfinite(y) & np.all(np.isfinite(x_mat), axis=1)
        y = y[valid]
        x_mat = x_mat[valid]
        if y.size >= max(5, int(min_common_days)):
            alpha, _, r2, tstat, resid_sr = _ols_with_intercept(y, x_mat)
            pool_r2 = _round_or_none(r2)
            pool_alpha_ann = _round_or_none(alpha * _PERIODS_PER_YEAR)
            pool_resid_sr = _round_or_none(resid_sr)
            pool_alpha_tstat = _round_or_none(tstat, 3)

    redundant_corr = (
        (max_corr is not None and max_corr >= max_corr_fail)
        or (pool_r2 is not None and pool_r2 >= 0.70)
    )
    moderate_corr = (
        (max_corr is not None and max_corr >= max_corr_warn)
        or (pool_r2 is not None and pool_r2 >= 0.50)
    )
    has_independent_alpha = (
        (pool_resid_sr is not None and pool_resid_sr >= 0.50)
        and (pool_alpha_tstat is not None and pool_alpha_tstat >= 2.0)
    )

    warnings: list[str] = []
    if redundant_corr and not has_independent_alpha:
        verdict = "redundant"
        warnings.append(
            f"与现役策略高度同质（最高相关 {max_corr:.2f} / 池解释度 "
            f"{(pool_r2 or 0):.0%}），且剥离后残差 Alpha 不显著。"
            if max_corr is not None
            else "与现役策略池高度同质，独立增量 Alpha 不显著。"
        )
    elif redundant_corr or moderate_corr:
        verdict = "moderate_overlap"
        if redundant_corr:
            warnings.append(
                f"与现役策略相关性较高（{max_corr:.2f}），但剥离后仍具正交残差 Alpha"
                f"（残差夏普 {pool_resid_sr:.2f}, t={pool_alpha_tstat:.2f}）。"
                if (max_corr is not None and pool_resid_sr is not None and pool_alpha_tstat is not None)
                else "与现役策略存在较高相关性，但具备部分独立增量 Alpha。"
            )
        else:
            warnings.append(
                f"与「{most_sim['strategy_name']}」存在中等相关性"
                f"（{(most_sim['pearson_corr'] or 0):.2f}），建议组合配权时控制同质敞口。"
            )
    else:
        verdict = "orthogonal"

    return {
        "status": "ok",
        "verdict": verdict,
        "peers_evaluated": len(pair_rows),
        "max_corr": _round_or_none(max_corr),
        "most_similar_strategy_id": most_sim["strategy_id"],
        "most_similar_strategy_name": most_sim["strategy_name"],
        "max_active_corr": _round_or_none(max_active_corr),
        "max_symbol_jaccard": _round_or_none(max_jaccard),
        "pool_r_squared": pool_r2,
        "pool_residual_alpha_annual": pool_alpha_ann,
        "pool_residual_sharpe": pool_resid_sr,
        "pool_alpha_tstat": pool_alpha_tstat,
        "peers": pair_rows[:10],
        "warnings": warnings,
    }


def _select_peer_strategies(
    strategy_engine: Any,
    target_strategy_id: str,
    target_tags: set[str],
    *,
    asset_type: str,
    max_peers: int,
) -> list[Any]:
    """选取可比现役参照策略：优先标签重合 + 快速 matrix_native 后端。"""
    candidates: list[tuple[tuple[int, int, int, str], Any]] = []
    listing: list[Any] = []
    if hasattr(strategy_engine, "list_strategies"):
        listing = list(strategy_engine.list_strategies() or ())
    elif hasattr(strategy_engine, "list_all"):
        listing = list(strategy_engine.list_all() or ())
    for item in listing:
        sdef = item if hasattr(item, "meta") else None
        if sdef is None and isinstance(item, Mapping):
            raw_id = str(item.get("id") or "")
            if not raw_id:
                continue
            try:
                sdef = strategy_engine.get(raw_id)
            except ValueError:
                continue
        if sdef is None:
            continue
        meta = sdef.meta or {}
        sid = str(meta.get("id") or "")
        if not sid or sid == target_strategy_id:
            continue
        if meta.get("research_only"):
            continue
        backend = str(getattr(sdef, "execution_backend", "") or "")
        if backend in {"composite", "minute_filter"}:
            continue
        asset_types = meta.get("asset_types") or ["stock"]
        if asset_type not in asset_types:
            continue
        tags = {str(t) for t in (meta.get("tags") or ())}
        tag_overlap = len(tags & target_tags)
        is_matrix = 1 if backend == "matrix_native" else 0
        is_builtin = 1 if str(getattr(sdef, "source", "")) == "builtin" else 0
        candidates.append(((-tag_overlap, -is_matrix, -is_builtin, sid), sdef))
    candidates.sort(key=lambda pair: pair[0])
    return [sdef for _, sdef in candidates[: max(1, int(max_peers))]]


def evaluate_strategy_orthogonality(
    *,
    strategy_id: str,
    target_equity_curve: Sequence[Mapping[str, Any]] | None,
    target_trades: Sequence[Mapping[str, Any]] | None,
    start: date,
    end: date,
    backtest_engine: Any,
    strategy_engine: Any,
    asset_type: str = "stock",
    entry_fill: str = "open_t+1",
    exit_fill: str = "open_t+1",
    max_positions: int = 5,
    initial_capital: float = 1_000_000.0,
    commission_pct: float = 0.0002,
    stamp_tax_pct: float = 0.001,
    slippage_bps: float = 5.0,
    price_basis: str = "qfq",
    max_peers: int = 8,
    min_common_days: int = 30,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """在同区间同撮合口径下回测参照策略并计算正交性与残差 Alpha。"""
    from app.backtest.strategy import StrategyBacktestConfig, StrategyBacktestService

    target_returns = equity_curve_to_daily_returns(target_equity_curve)
    if len(target_returns) < min_common_days:
        return {
            "status": "skipped",
            "verdict": "insufficient",
            "reason": f"目标策略有效交易日不足 {min_common_days} 天",
            "peers_evaluated": 0,
            "peers": [],
            "warnings": [],
        }
    target_symbols = extract_traded_symbols(target_trades)
    target_tags: set[str] = set()
    try:
        target_def = strategy_engine.get(strategy_id)
        target_tags = {str(t) for t in ((target_def.meta or {}).get("tags") or ())}
    except Exception:  # noqa: BLE001
        pass

    peers = _select_peer_strategies(
        strategy_engine,
        strategy_id,
        target_tags,
        asset_type=asset_type,
        max_peers=max_peers,
    )
    if not peers:
        return {
            "status": "skipped",
            "verdict": "insufficient",
            "reason": "未找到可比参照策略",
            "peers_evaluated": 0,
            "peers": [],
            "warnings": [],
        }

    svc = StrategyBacktestService(backtest_engine, strategy_engine)
    override_loader = getattr(strategy_engine, "_override_loader", None)
    peer_series: dict[str, dict[str, float]] = {}
    peer_names: dict[str, str] = {}
    peer_symbols_map: dict[str, set[str]] = {}

    for idx, peer_def in enumerate(peers, start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("cancelled")
        pid = str((peer_def.meta or {}).get("id") or "")
        pname = str((peer_def.meta or {}).get("name") or pid)
        if progress_cb is not None:
            progress_cb(f"策略库正交性对比 ({idx}/{len(peers)}: {pname})...")
        overrides: dict[str, Any] = {}
        if callable(override_loader):
            try:
                overrides = override_loader(pid) or {}
            except Exception:  # noqa: BLE001
                overrides = {}
        try:
            params = strategy_engine.resolve_params(peer_def, overrides=overrides)
            cfg = StrategyBacktestConfig(
                strategy_id=pid,
                symbols=None,
                start=start,
                end=end,
                params=dict(params),
                overrides=overrides or None,
                matching=entry_fill,
                entry_fill=entry_fill,
                exit_fill=exit_fill,
                commission_pct=commission_pct,
                stamp_tax_pct=stamp_tax_pct,
                slippage_bps=slippage_bps,
                max_positions=max_positions,
                initial_capital=initial_capital,
                mode="position",
                asset_type=asset_type,
                price_basis=price_basis,  # type: ignore[arg-type]
            )
            res = svc.run(cfg, cancel_event=cancel_event)
            if res.error:
                logger.debug("正交性参照策略 %s 回测跳过: %s", pid, res.error)
                continue
            rets = equity_curve_to_daily_returns(res.equity_curve)
            if len(rets) >= min_common_days:
                peer_series[pid] = rets
                peer_names[pid] = pname
                peer_symbols_map[pid] = extract_traded_symbols(res.trades)
        except Exception as exc:
            if "cancelled" in str(exc).lower():
                raise
            logger.debug("正交性参照策略 %s 执行异常: %s", pid, exc)

    return compute_pool_orthogonality(
        target_returns,
        peer_series,
        peer_names=peer_names,
        target_symbols=target_symbols,
        peer_symbols_map=peer_symbols_map,
        min_common_days=min_common_days,
    )
