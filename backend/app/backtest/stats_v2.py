"""metrics_v2 统计函数 (P3) — Newey-West HAC t 值 / BH-FDR q 值 / DSR。

运行时零新增第三方依赖 (后端无 scipy/statsmodels), 全部 numpy 手写;
数值测试用固定黄金参考向量锁定 (tests/test_stats_v2.py)。

口径 (设计文档 factor-system-design.md §6):
- IC 序列因 h 日前瞻收益存在 h-1 阶移动平均自相关, 主口径 t 值取 NW HAC, 滞后 L=h。
- 多因子批量检验按 Benjamini-Hochberg 步进法控制 FDR。
- DSR (Deflated Sharpe Ratio, Bailey & Lopez de Prado 2014) 用于多重试验校正后的
  夏普显著性; 期望最大夏普 EM = sqrt(V[SR]) * ((1-gamma)Φ^-1(1-1/N) + gammaΦ^-1(1-1/(Ne)))
  其中 gamma 为欧拉-马歇罗尼常数。
"""
from __future__ import annotations

import math

import numpy as np

EULER_GAMMA = 0.5772156649015329


def _clean_values(values) -> np.ndarray:
    array = np.asarray([value for value in values if value is not None and np.isfinite(value)], dtype=float)
    return array


def newey_west_t(values, lag: int) -> tuple[float, float, float] | None:
    """Newey-West HAC 稳健 t 统计量 (Bartlett 核)。

    返回 (t值, 均值, NW标准误); 样本不足 (n <= lag+2) 或方差为零返回 None。
    """
    array = _clean_values(values)
    n = array.size
    if n <= lag + 2 or n < 3:
        return None
    mean = float(array.mean())
    centered = array - mean
    # 长方差 S = gamma0 + 2 Σ_l w_l gamma_l, w_l = 1 - l/(lag+1) (Bartlett)
    gamma = [float(np.dot(centered[: n - lag_i], centered[lag_i:]) / n) for lag_i in range(lag + 1)]
    long_variance = gamma[0]
    for lag_i in range(1, lag + 1):
        weight = 1.0 - lag_i / (lag + 1)
        long_variance += 2.0 * weight * gamma[lag_i]
    long_variance = max(long_variance, 0.0)
    nw_se = math.sqrt(long_variance / n)
    if nw_se == 0:
        return None
    return (mean - 0.0) / nw_se, mean, nw_se


def naive_t(values) -> float | None:
    array = _clean_values(values)
    n = array.size
    if n < 3:
        return None
    std = float(array.std(ddof=1))
    if std == 0:
        return None
    return float(array.mean()) / (std / math.sqrt(n))


def normal_two_sided_p(t_stat: float) -> float:
    """标准正态双侧 p 值: erfc(|t|/sqrt(2))。"""
    return math.erfc(abs(t_stat) / math.sqrt(2.0))


def bh_fdr_qvalues(pvalues: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg 步进法 q 值 (与输入等长, None 透传)。

    m 取可检验假设数 (None 不计入); q_i = min over j>=rank_i { p_j * m / rank_j },
    从大到小单调回填保证递增约束。
    """
    indexed = [
        (index, p) for index, p in enumerate(pvalues)
        if p is not None and np.isfinite(p)
    ]
    qvalues: list[float | None] = [None] * len(pvalues)
    if not indexed:
        return qvalues
    m = len(indexed)
    indexed.sort(key=lambda pair: pair[1])
    running_min = float("inf")
    for reverse_rank in range(len(indexed) - 1, -1, -1):
        index, p = indexed[reverse_rank]
        rank = reverse_rank + 1
        candidate = p * m / rank
        running_min = min(running_min, candidate)
        qvalues[index] = min(1.0, running_min)
    return qvalues


def _normal_ppf(probability: float) -> float:
    """标准正态分位数 Acklam 逆逼近 (相对误差 < 1.15e-9), 零依赖替代 scipy.stats.norm.ppf。"""
    if not (0.0 < probability < 1.0):
        raise ValueError("probability 必须在 (0,1) 开区间")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    p_low, p_high = 0.02425, 1 - 0.02425
    if probability < p_low:
        q_value = math.sqrt(-2 * math.log(probability))
        return (((((c[0] * q_value + c[1]) * q_value + c[2]) * q_value + c[3]) * q_value + c[4]) * q_value + c[5]) / \
               ((((d[0] * q_value + d[1]) * q_value + d[2]) * q_value + d[3]) * q_value + 1)
    if probability <= p_high:
        q_value = probability - 0.5
        r = q_value * q_value
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q_value / \
               (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    q_value = math.sqrt(-2 * math.log(1 - probability))
    return -(((((c[0] * q_value + c[1]) * q_value + c[2]) * q_value + c[3]) * q_value + c[4]) * q_value + c[5]) / \
        ((((d[0] * q_value + d[1]) * q_value + d[2]) * q_value + d[3]) * q_value + 1)


def expected_max_sharpe(n_trials: int, variance_sharpes: float) -> float:
    """N 次独立试验的期望最大夏普 EM (方差>0 时); 单次试验不校正。"""
    if n_trials <= 1 or variance_sharpes <= 0:
        return 0.0
    z1 = _normal_ppf(1.0 - 1.0 / n_trials)
    z2 = _normal_ppf(1.0 - 1.0 / (n_trials * math.e))
    return math.sqrt(variance_sharpes) * ((1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2)


def deflated_sharpe_psr(
    sharpe: float,
    n_obs: int,
    skewness: float | None = None,
    kurtosis: float | None = None,
    expected_max_sharpe: float = 0.0,
) -> float | None:
    """Deflated Sharpe (PSR 对 EM 校正) 概率; 参数不足或退化返回 None。

    PSR = Φ( (SR - SR*) * sqrt(n-1) / sqrt(1 - gamma3 SR + (gamma4-1)/4 SR^2) )
    """
    if n_obs < 5 or not np.isfinite(sharpe):
        return None
    skewness = 0.0 if skewness is None else skewness
    kurtosis = 3.0 if kurtosis is None else kurtosis
    denominator = 1.0 - skewness * sharpe + (kurtosis - 1.0) / 4.0 * sharpe * sharpe
    if denominator <= 0:
        return None
    statistic = (sharpe - expected_max_sharpe) * math.sqrt(n_obs - 1) / math.sqrt(denominator)
    return 0.5 * (1.0 + math.erf(statistic / math.sqrt(2.0)))


def compute_cscv_pbo(
    matrix,
    *,
    max_splits: int = 252,
    seed: int = 42,
) -> dict:
    """CSCV / PBO（Combinatorially Symmetric Cross-Validation / Probability of Backtest Overfitting）。

    输入 ``matrix`` 为 ``(S, M)`` 二维数组（``S`` 个时间分块 × ``M`` 组参数配置，已按
    优化方向归一为「越大越好」）。含 NaN/Inf/None 的参数列会被自动过滤。
    """
    import itertools

    raw = np.asarray(
        [
            [np.nan if v is None else float(v) for v in row]
            for row in matrix
        ],
        dtype=np.float64,
    ) if len(matrix) else np.empty((0, 0), dtype=np.float64)

    if raw.ndim != 2:
        return {
            "status": "insufficient",
            "reason": "矩阵维度无效，需为 (segments, candidates)",
            "pbo": None,
            "n_segments": 0,
            "n_candidates": 0,
            "n_splits": 0,
        }

    s_len, m_raw = raw.shape
    if s_len < 4:
        return {
            "status": "insufficient",
            "reason": f"验证段数不足（当前 K={s_len}，CSCV/PBO 至少需要 4 段）",
            "pbo": None,
            "n_segments": int(s_len),
            "n_candidates": int(m_raw),
            "n_splits": 0,
        }

    valid_cols = np.all(np.isfinite(raw), axis=0)
    clean = raw[:, valid_cols]
    m_len = int(clean.shape[1])
    if m_len < 2:
        return {
            "status": "insufficient",
            "reason": f"有效参数组合不足（当前 {m_len} 组，CSCV/PBO 至少需要 2 组）",
            "pbo": None,
            "n_segments": int(s_len),
            "n_candidates": m_len,
            "n_splits": 0,
        }

    half = s_len // 2
    total_combos = math.comb(s_len, half)
    if total_combos <= max_splits:
        is_combos = list(itertools.combinations(range(s_len), half))
    else:
        rng = np.random.default_rng(seed)
        seen: set[tuple[int, ...]] = set()
        while len(seen) < max_splits:
            pick = tuple(sorted(int(x) for x in rng.choice(s_len, size=half, replace=False)))
            seen.add(pick)
        is_combos = sorted(seen)

    all_idx = set(range(s_len))
    logits: list[float] = []
    oos_ranks: list[float] = []
    oos_losses = 0

    for is_idx in is_combos:
        oos_idx = sorted(all_idx.difference(is_idx))
        is_perf = clean[list(is_idx)].mean(axis=0)
        oos_perf = clean[oos_idx].mean(axis=0)
        best = int(np.argmax(is_perf))
        val = float(oos_perf[best])
        if val < 0.0:
            oos_losses += 1
        # 中位秩（范围 [1, M]）：全同值平局时 rank=(M+1)/2 -> w=0.5 -> logit=0 -> 判为过拟合
        less = int(np.sum(oos_perf < val))
        equal = int(np.sum(oos_perf == val))
        rank = less + 0.5 * (equal + 1)
        w = rank / (m_len + 1.0)
        w = min(max(w, 1e-6), 1.0 - 1e-6)
        logits.append(math.log(w / (1.0 - w)))
        oos_ranks.append(w)

    n_splits = len(logits)
    pbo = float(sum(1 for lam in logits if lam <= 0.0) / n_splits)
    prob_oos_loss = float(oos_losses / n_splits)
    median_logit = float(np.median(np.asarray(logits, dtype=np.float64)))
    mean_rank_pct = float(np.mean(np.asarray(oos_ranks, dtype=np.float64)))

    # 10 柱直方图供前端直接渲染
    lo = min(logits)
    hi = max(logits)
    if abs(hi - lo) < 1e-9:
        lo -= 1.0
        hi += 1.0
    n_bins = 10
    counts, edges = np.histogram(np.asarray(logits, dtype=np.float64), bins=n_bins, range=(lo, hi))
    histogram = [
        {
            "bin_start": round(float(edges[i]), 3),
            "bin_end": round(float(edges[i + 1]), 3),
            "count": int(counts[i]),
            "is_overfit": float(0.5 * (edges[i] + edges[i + 1])) <= 0.0,
        }
        for i in range(n_bins)
    ]

    if pbo < 0.25:
        risk_level = "low"
    elif pbo < 0.50:
        risk_level = "medium"
    else:
        risk_level = "high"

    return {
        "status": "ok",
        "pbo": round(pbo, 4),
        "prob_oos_loss": round(prob_oos_loss, 4),
        "median_logit": round(median_logit, 4),
        "mean_oos_rank_pct": round(mean_rank_pct, 4),
        "n_segments": int(s_len),
        "n_candidates": m_len,
        "n_splits": int(n_splits),
        "risk_level": risk_level,
        "logit_histogram": histogram,
    }
