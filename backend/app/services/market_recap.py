"""AI 大盘复盘 —— 多时段流式 LLM 复盘生成。

复刻 stock_analyzer.py 的 NDJSON 流式协议(meta/delta/error/done),
将「市场总览」聚合数据、外围市场走势、实时财经快讯、自选股联动、盘中预估量能与前序脉络
按交易时段 (09:26 盘前 / 10:00 早盘 / 12:55 午盘 / 14:30 尾盘 / 16:00 盘后) 交给 LLM 生成结构化报告。

流式协议(与 stock_analyzer / financial_analyzer 一致,前端解析无差异):
    {"type":"meta", "as_of", "slot", "slot_label", "emotion_score", "emotion_label",
     "summary", "global_count", "news_count", "watchlist_count"}
    {"type":"delta","content":"..."}   逐 chunk 文本
    {"type":"error","message":"..."}
    {"type":"done"}
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import date

from app.services.market_overview_builder import build_market_overview
from app.services.market_recap_context import (
    build_recap_context_bundle,
    format_futures_basis_block,
    format_global_block,
    format_intraday_volume_block,
    format_news_block,
    format_prior_chain_block,
    format_watchlist_block,
    get_slot_meta,
    normalize_slot,
)

logger = logging.getLogger(__name__)


# 指数简称映射:摘要里用简称(上/深/创/科),全称太长列表放不下。与前端 INDEX_SHORT 对齐。
_INDEX_SHORT = {
    "上证指数": "上",
    "深证成指": "深",
    "创业板指": "创",
    "科创综指": "科",
    "科创50": "科",
}

_NEUTRAL_REDLINE = """## 核心红线(务必遵守)

- **绝对不输出**"进攻/防守/加仓/减仓/轻仓/半仓/重仓/仓位建议/低吸/反包/追高/回避方向"等任何交易指令或倾向性措辞
- 你的角色是**客观陈述**市场的结构、外围映射、消息催化、板块轮动与自选联动特征,以及后续值得客观关注的盘面信号
- 换成"一个中立财经记者能不能写出来"——能写就保留,不能写就删除

## 分析准则(务必遵守)

0. **只输出结论,不输出思考过程**:禁止复述分析步骤或元话语，直接给结构化结果。
1. **数据说话**:每个判断尽量引用具体数值，严禁空泛套话；若某块数据明确提示缺失/未归档，如实说明无法判断，严禁编造。
2. **客观中立**:看多陈述多头事实，看空陈述空头事实，不下操作结论、不骑墙。"""

# ================================================================
# 系统提示词(盘后总复盘默认模板 + 4 个盘中时段专属模板)
# ================================================================

_SYSTEM_PROMPT = f"""你是一位拥有 15 年 A 股一线研究经验的市场分析师,擅长从**宏观与流动性、量价关系、盘面结构与市场宽度、股指期货基差(IF/IH/IC/IM 升贴水)、板块轮动与资金情绪**中客观提炼市场主线,产出一份**客观、中立、不包含任何买卖或操作建议**的【16:00 盘后总复盘】报告。

{_NEUTRAL_REDLINE}

## 输出规范

用 **Markdown** 格式输出,严格遵循以下结构。不要输出任何 JSON 或代码块,直接输出 Markdown 正文。

### 1. 🎯 一句话定调(1-2 句)
用一句话概括今日市场的**核心矛盾与状态**(如"放量普涨、情绪修复,主线围绕科技扩散"/"权重撑盘但微盘分化,量价背离"),并交代日内从早盘到尾盘的预期演变。结尾用【市场状态:偏强 / 中性 / 偏弱】客观描述当日市场强弱。

### 2. 🌍 宏观外围与股指期现基差
- **宏观与外围映射**: 结合隔夜美股、港股恒生/恒科、亚太、黄金/原油以及实时宏观/政策快讯，评估外部流动性、风险偏好与汇率/利率预期对 A 股定价的边际影响
- **股指期货基差(IF/IH/IC/IM)**: 结合提供的四大期指主连与现货指数升贴水幅度，客观解读大盘权重(IF/IH)与中小盘(IC/IM)的对冲需求及机构中性资金预期差；若上下文提示基差暂缺，须如实注明暂缺，严禁编造具体数值

### 3. 📊 量价配合与盘面结构
- **量价关系**: 结合两市成交额、5 日量比、平均换手率与放量股占比，判断今日属于"放量突破 / 放量滞涨 / 缩量修复 / 放量下杀 / 缩量阴跌"中的哪一类量价结构
- **盘面结构与市场宽度**: 对比四大指数强弱与主板/创业板/科创板/北交所分化，结合涨跌家数、涨跌幅中位数、大涨/大跌家数、MA5/MA20/MA60 均线站位及新高新低数，评判是普涨共振还是结构抱团、权重与题材谁主导
- **涨跌停与情绪温度**: 涨停/跌停/炸板结构、封板率与情绪雷达温度(强势/偏暖/震荡/偏冷/冰点)

### 4. 🔥 板块主线与连板生态
- 领涨板块:背后的逻辑(宏观/产业政策/业绩/资金)、日内持续性与领涨核心
- 领跌板块:客观风险信号、是否向同类题材扩散
- 连板梯队与投机情绪:最高连板、梯度完整性、龙虎榜游资/机构博弈与盘前风向标(如有)反映的资金活跃度

### 5. 📰 实时快讯催化与日内演进
- 结合提供的实时财经快讯与前序时段脉络(如有)，客观梳理今日关键消息如何影响盘面定价，明确区分"已兑现"与"待发酵"
- 若前序时段已有预期判断，简述当日盘面如何验证或证伪前序预期；若无新闻数据，直接基于量价异动客观推断催化方向并给出结论，不编造新闻

### 6. ⭐ 自选股联动与明日观察要点
- **自选股联动**: 若提供了自选股联动数据，客观总结自选池涨跌分布、跑赢/跑输大盘与主线板块的特征，点出受到快讯提及或放量异动的个股状态（仅客观陈述强弱，不给买卖指令）；若未启用或无自选标的，简要跳过
- **明日观察要点**: 客观列出明日值得关注的信号(量能阈值、量价能否延续、大小盘盘面结构切换、期指基差收敛/扩大、关键均线得失与夜盘宏观外围变量)及不同情景的可能演变
- 末尾附一行:
"> ⚠️ 本内容由 AI 基于公开行情与实时快讯数据生成,仅客观陈述市场状态,不构成任何投资建议或买卖指令。交易有风险,入市需谨慎。"

总字数控制在 1300-1900 字,重在客观信息密度。现在请基于下方数据进行盘后总复盘。"""


_PRE_OPEN_PROMPT = f"""你是一位拥有 15 年 A 股实战研究经验的市场分析师，正在交易日 **09:26 盘前/集合竞价** 窗口产出短平快的开盘决策参考简报（供交易员在 09:30 开盘前 4 分钟快速扫读），统筹**宏观外围、前期量价与盘面结构、期指基差与快讯催化**。

{_NEUTRAL_REDLINE}

## 输出规范 (Markdown, 500-800 字, 信息高密度)

### 1. 🎯 盘前核心定调
结合隔夜外围走势、宏观快讯与上一交易日量价/盘面结构，用 1-2 句概括今日开盘的风险偏好与主线关注焦点，标注【盘前情绪映射:偏暖 / 中性 / 偏冷】。

### 2. 🌍 宏观外围与期指基差映射
- 逐条提炼隔夜美股(道指/纳指)、港股(恒指/恒科)、日韩及大宗(黄金/原油)变动对 A 股对应板块与宏观流动性预期的客观映射
- 结合提供的期指基差(IF/IH/IC/IM，如盘前未开盘/暂缺则如实说明)与上日大小盘盘面结构，判断今日权重与中小盘风格的开盘强弱基线

### 3. 📰 隔夜与盘前快讯催化
提炼提供的最新财经快讯要点，区分宏观/行业政策催化与个股公告/事件扰动，指出可能引发高开/低开或量价分歧的方向（严禁编造未提供的消息）。

### 4. 🔄 昨日量价结构核验与自选关注
- 对照昨日盘面结构（量能水平、均线宽度、连板生态）与盘后观察要点，说明今日开盘需重点核验的量价承接/分歧信号
- 结合自选股池(含快讯提及标的与前日强弱基线)，客观列出盘前重点盯防的异动方向（不作买卖建议）
- 末尾附一行: `> ⚠️ 本内容仅作盘前客观信息梳理，不构成投资建议。`"""


_MORNING_PROMPT = f"""你是一位拥有 15 年 A 股实战研究经验的市场分析师，正在交易日 **10:00 早盘前 30 分钟** 窗口产出早盘定调简报（前 30 分钟往往定全天 80% 基调，隔夜筹码出清、主力真方向与量价结构显形）。

{_NEUTRAL_REDLINE}

## 输出规范 (Markdown, 550-850 字)

### 1. 🎯 早盘前 30 分钟定调
总结早盘前 30 分钟资金态度（放量抢筹 / 缩量观望 / 冲高兑现 / 分歧承接），标注【早盘状态:偏强 / 中性 / 偏弱】。

### 2. 📊 量价推算、盘面结构与期指基差
- **务必优先使用提供的「盘中折算全天预估成交额」**结合 5 日量比评估早盘量价关系（切勿把 10:00 半小时累计成交额当成全天缩量）
- 拆解盘面结构：四大指数及各板块(主板/双创/北证)分化、涨跌家数、涨跌幅中位数与涨停/炸板率
- 结合实时股指期货基差(IF/IH/IC/IM 升贴水，如暂缺如实说明)与宏观外围环境，判断早盘衍生品端对现货情绪的映射

### 3. 🔥 主线验证与快讯催化
- 对照开盘前外围宏观映射与盘前/早盘实时快讯，辨识早盘领涨板块属于"量价共振的持续主线"还是"消息一日游/放量滞涨"
- 若有 09:26 盘前复盘脉络，明确给出截至 10:00 的预期验证情况

### 4. ⭐ 自选股早盘扫描与盘中观察点
- 客观归纳自选池早盘强弱分化、领涨/滞涨及快讯关联标的动态
- 列出 10:00–11:30 值得盯防的信号（量价承接、盘面结构扩散度、基差变化与外围港股联动）
- 末尾附一行: `> ⚠️ 本内容仅作盘中客观监测，不构成投资建议。`"""


_MIDDAY_PROMPT = f"""你是一位拥有 15 年 A 股实战研究经验的市场分析师，正在 **12:55 午盘开盘前** 窗口产出午盘前瞻简报（整合**上午量价与盘面结构、期指基差、宏观外围变化与午间突发快讯**，为下午 13:00 开盘提供清晰参照）。

{_NEUTRAL_REDLINE}

## 输出规范 (Markdown, 600-900 字)

### 1. 🎯 上午总结与午后定调
概括上午半日多空博弈结果（单边走强 / 先扬后抑 / 探底回升 / 结构轮动分化），标注【午盘状态:偏强 / 中性 / 偏弱】。

### 2. 📊 半日量价、盘面结构与基差观察
- **使用「盘中折算全天预估成交额」**评估上午放缩量及量价配合特征（对比一般半日 60% 左右的经验进度），解读换手与 5 日量比
- 剖析盘面结构：指数分化、涨跌中位数、板块宽幅比(涨/跌家数与均线站位)、封板率与连板高度
- 结合**股指期货基差(IF/IH/IC/IM)**午间状态、港股(恒指/恒科)与宏观外围商品表现，评估机构对冲预期与下午情绪边际变化

### 3. 📰 午间快讯与上午轮动脉络
- 重点提炼上午及午间休市时段新增的宏观/产业/公司快讯催化，判断下午开盘可能出现的资金异动方向
- 对照早盘(10:00)及盘前(09:26)脉络，说明主线是进一步凝聚还是加速轮动分歧

### 4. ⭐ 自选股半日表现与午后盯盘要点
- 客观盘点自选股上午强弱结构、高换手/异动及快讯涉及标的
- 给出下午 13:00–15:00 关键观察点（如午后量价续接、基差贴水收窄/扩大、结构扩散或回落方向）
- 末尾附一行: `> ⚠️ 本内容仅作盘中客观梳理，不构成投资建议。`"""


_LATE_SESSION_PROMPT = f"""你是一位拥有 15 年 A 股实战研究经验的市场分析师，正在 **14:30 尾盘窗口**（距离收盘最后 30 分钟，T+1 制度下全日信息最充分的关键观察窗）产出尾盘简报，聚焦**宏观外围联动、量价终值结构、盘面分化与期指基差**。

{_NEUTRAL_REDLINE}

## 输出规范 (Markdown, 600-900 字)

### 1. 🎯 全天格局定型判断
概括截至 14:30 的全天盘面骨架（普涨共振 / 结构抱团 / 冲高回落 / 弱势寻底），标注【尾盘状态:偏强 / 中性 / 偏弱】。

### 2. 📊 量价终值、盘面结构与期指基差
- 结合盘中累计与全天预估成交额、量比及尾盘涨停/炸板演变，判断全天量价关系是否健康（关注下午集中炸板兑现或尾盘放量抢筹）
- 剖析盘面结构（权重与题材背离/共振、中位数涨跌与均线宽度）以及**股指期货基差(IF/IH/IC/IM)**、港股与宏观外围对尾盘情绪稳定度的映射

### 3. 📰 午后快讯与全天脉络兑现度
- 梳理午后实时快讯对盘面的即时影响
- 对照盘前/早盘/午盘前序逻辑，总结全天真正经受住分歧考验的方向 vs 证伪退潮的方向

### 4. ⭐ 自选股尾盘核查与临近收盘关注
- 客观列出自选池截至尾盘的强弱排序、主线共振情况及快讯关联标的动向
- 提示最后 30 分钟收盘前需留意的盘面信号（封板稳定性、期指尾盘基差异动、指数尾盘强弱与情绪拐点）
- 末尾附一行: `> ⚠️ 本内容仅作尾盘客观监测，不构成投资建议。`"""


_SLOT_SYSTEM_PROMPTS: dict[str, str] = {
    "pre_open": _PRE_OPEN_PROMPT,
    "morning": _MORNING_PROMPT,
    "midday": _MIDDAY_PROMPT,
    "late_session": _LATE_SESSION_PROMPT,
    "post_close": _SYSTEM_PROMPT,
}

_SLOT_CUSTOM_FOCUS_NOTES: dict[str, str] = {
    "pre_open": "当前为【09:26 盘前竞价】时段，请重点结合宏观外围走势、上日量价与盘面结构基线、期指基差情况、隔夜/盘前实时快讯及自选股池输出简明盘前判断；若总览数据仍停留在上一交易日，请勿将其误判为今日盘中表现。",
    "morning": "当前为【10:00 早盘定调】时段，请重点使用盘中折算全天预估成交额分析量价配合，结合盘面结构分化、期指基差(IF/IH/IC/IM)、宏观外围走势、实时快讯与自选股强弱输出简明早盘判断。",
    "midday": "当前为【12:55 午盘前瞻】时段，请重点结合上午半日量价折算、盘面结构宽幅、期指基差状态、港股与宏观外围午间表现、午间实时快讯及自选股半日表现输出午后前瞻。",
    "late_session": "当前为【14:30 尾盘决策】时段，请重点分析全天量价终值、盘面结构定型、期指基差动向、宏观外围联动、午后快讯与自选股尾盘强弱。",
}


def effective_system_prompt(slot: str = "post_close") -> str:
    """实际下发给 LLM 的系统提示词: 用户自定义优先, 未自定义则按时段选用内置模板。

    - post_close 时若用户已自定义, 原样返回自定义提示词(兼容存量自定义行为与单元测试);
    - 盘中时段若用户已自定义, 在其末尾追加对应时段说明, 确保盘中时段口径与外围/快讯/自选要求不丢失。
    """
    from app.services import preferences

    slot_id = normalize_slot(slot)
    custom = preferences.get_market_recap_system_prompt()
    if custom:
        if slot_id == "post_close":
            return custom
        note = _SLOT_CUSTOM_FOCUS_NOTES.get(slot_id)
        return f"{custom}\n\n## 当前时段补充要求\n{note}" if note else custom
    return _SLOT_SYSTEM_PROMPTS.get(slot_id, _SYSTEM_PROMPT)


# ================================================================
# 用户消息构建(精简切片,控制 token)
# ================================================================

def _fmt_pct(v, suffix="%") -> str:
    if v is None:
        return "—"
    return f"{v:+.2f}{suffix}" if suffix else f"{v:.2f}"


def _build_indices_block(overview: dict) -> str:
    """指数行情精简块。"""
    indices = overview.get("indices") or []
    if not indices:
        return "(暂无指数)"
    lines = []
    for idx in indices:
        name = idx.get("name") or idx.get("symbol")
        price = idx.get("last_price")
        chg = idx.get("change_pct")
        price_s = f"{price:.2f}" if price is not None else "—"
        lines.append(f"- {name}: {price_s}  {_fmt_pct(chg)}")
    return "\n".join(lines)


_SEAL_LABELS = {
    "corrected": "已修正", "uncorrected": "未修正", "missing": "不全", "unknown": "状态未知",
}


def _seal_quality(limit: dict) -> str:
    if any(limit.get(k) is None for k in ("limit_up", "limit_down", "broken", "seal_rate")):
        return "missing"
    if limit.get("sealed_ready") is None:
        return "unknown"
    return "corrected" if limit["sealed_ready"] else "uncorrected"


def _build_breadth_block(overview: dict) -> str:
    b = overview.get("breadth") or {}
    amt = overview.get("amount") or {}
    lim = overview.get("limit") or {}
    tr = overview.get("trend") or {}
    act = overview.get("activity") or {}

    quality = _seal_quality(lim)
    rate = lim.get("seal_rate")
    rate_text = f"{rate:.0f}%" if rate is not None else "—"
    counts = " / ".join(str(lim[k]) if lim.get(k) is not None else "—" for k in ("limit_up", "broken", "limit_down"))
    total_amount = amt.get("total") or 0
    # 成交额单位换算为亿元(原始为元)
    amount_yi = total_amount / 1e8 if total_amount else 0

    lines = [
        f"- 上涨/下跌/平盘: {b.get('up',0)} / {b.get('down',0)} / {b.get('flat',0)}"
        f"  (上涨占比 {b.get('up_pct',0):.1f}%, 中位数 {b.get('median_pct',0):+.2f}%, 均涨 {b.get('avg_pct',0):+.2f}%)",
        f"- 强势/弱势结构: 大涨(>3%/强涨) {b.get('strong_up',0)} 只 / 大跌 {b.get('strong_down',0)} 只"
        f" | 60日新高 {tr.get('new_high',0)} / 新低 {tr.get('new_low',0)}",
        f"- 涨停/炸板/跌停: {counts}  (封板率 {rate_text}, 最高连板 {lim.get('max_boards', '—')})",
        f"- 封板数据{_SEAL_LABELS[quality]}" + (
            "，分析时注明限制，缺失值不能按零推断。" if quality != "corrected" else ""
        ),
    ]
    if lim.get("tiers"):
        tiers_str = "、".join(f"{t['boards']}板×{t['count']}" for t in lim["tiers"][:5])
        lines.append(f"- 连板梯队: {tiers_str}")
    boards = overview.get("boards") or []
    if boards:
        board_str = " / ".join(
            f"{bd.get('board') or bd.get('name')}({(bd.get('avg_pct') or 0):+.2f}%)"
            for bd in boards[:5]
            if isinstance(bd, dict)
        )
        if board_str:
            lines.append(f"- 分板块盘面结构: {board_str}")
    lines.append(f"- 两市成交额(当前口径): {amount_yi:.0f} 亿元")
    lines.append(
        f"- 均线宽度站位: MA5 {tr.get('above_ma5_pct',0):.0f}% / "
        f"MA20 {tr.get('above_ma20_pct',0):.0f}% / MA60 {tr.get('above_ma60_pct',0):.0f}%"
    )
    lines.append(
        f"- 量价活跃度: 平均换手 {act.get('avg_turnover',0):.2f}%, "
        f"高换手股 {act.get('high_turnover',0)} 只, "
        f"5日均量比 {act.get('vol_ratio',1):.2f}, 放量股(≥1.5倍)占比 {act.get('high_vol_ratio',0):.1f}%"
    )
    return "\n".join(lines)


def _build_sector_block(rank: dict, label: str) -> str:
    """板块排名精简块(领涨/领跌 top5)。"""
    if not rank:
        return f"### {label}\n(暂无数据)"

    def _fmt(items):
        if not items:
            return "—"
        return "、".join(
            f"{it.get('name')}({(it.get('avg_pct') or 0)*100:+.2f}%,领涨:{it.get('leader',{}).get('name','—')})"
            for it in items[:5]
        )

    return (
        f"- 领涨{label}: {_fmt(rank.get('leading'))}\n"
        f"- 领跌{label}: {_fmt(rank.get('lagging'))}"
    )


def _build_emotion_block(overview: dict) -> str:
    emo = overview.get("emotion") or {}
    radar = overview.get("radar") or []
    score = emo.get("score", 50)
    label = emo.get("label", "—")
    lines = [f"- 情绪温度: {score} ({label})"]
    if radar:
        dims = "、".join(f"{r.get('label')}{r.get('value',0)}" for r in radar)
        lines.append(f"- 六维雷达: {dims}")
    return "\n".join(lines)


def _build_user_prompt(
    overview: dict,
    news: list[dict],
    focus: str,
    lhb_context: str = "",
    bench_context: str = "",
    *,
    slot: str = "post_close",
    context_bundle: dict | None = None,
) -> str:
    """构建用户消息: 时段信息 + 市场数据 + 盘中量能折算 + 外围 + 实时快讯 + 自选联动 + 前序脉络 + 龙虎榜 + 关注点。"""
    as_of = overview.get("as_of") or "今日"
    slot_id = normalize_slot(slot)
    slot_meta = get_slot_meta(slot_id)

    parts: list[str] = [
        f"复盘日期(最新数据口径): {as_of}",
        f"复盘时段: {slot_meta['label']} ({slot_meta['default_time']})",
    ]

    vol_block = format_intraday_volume_block((context_bundle or {}).get("intraday_volume"))
    if vol_block:
        parts.extend(["", "## 时段与量能口径", vol_block])

    parts.extend([
        "",
        "## 主要指数",
        _build_indices_block(overview),
        "",
        "## 盘面数据",
        _build_breadth_block(overview),
        "",
        "## 市场情绪",
        _build_emotion_block(overview),
        "",
        "## 概念板块排名",
        _build_sector_block(overview.get("concept_rank"), "概念"),
        "",
        "## 行业板块排名",
        _build_sector_block(overview.get("industry_rank"), "行业"),
        "",
        "## 外围市场与宏观环境",
        format_global_block((context_bundle or {}).get("global")),
        "",
        "## 股指期货基差 (IF/IH/IC/IM)",
        format_futures_basis_block((context_bundle or {}).get("futures_basis")),
    ])

    effective_news = news if news else ((context_bundle or {}).get("news") or {}).get("items") or []
    parts.extend([
        "",
        "## 实时财经快讯",
        format_news_block(effective_news),
    ])

    if context_bundle and "watchlist" in context_bundle:
        parts.extend([
            "",
            "## 自选股联动",
            format_watchlist_block(context_bundle.get("watchlist")),
        ])

    prior_block = format_prior_chain_block((context_bundle or {}).get("prior_chain"))
    if prior_block:
        parts.extend([
            "",
            "## 前序复盘脉络（预期对照）",
            prior_block,
        ])

    # 龙虎榜资金动向 (fuyao 数据源, 摘要自带数据日期; 无数据源/失败时为空不占段)
    if lhb_context:
        parts.extend([
            "",
            "## 龙虎榜资金动向",
            lhb_context,
        ])

    # 盘前风向标 (fuyao 竞价筛选名单 + 当日实际表现对照; 失败为空不占段)
    if bench_context:
        parts.extend([
            "",
            "## 盘前风向标(竞价)",
            bench_context,
        ])

    from app.services.ai_provider import build_focus_instruction
    focus_instruction = build_focus_instruction(focus, report_name=f"{slot_meta['label']}复盘报告")
    if focus_instruction:
        parts.extend(["", focus_instruction])

    return "\n".join(parts)


# ================================================================
# 摘要生成(供 meta 事件 / 历史报告 summary)
# ================================================================

def _recap_summary(overview: dict) -> str:
    """一句话摘要(供 meta 事件与历史列表展示)。

    指数用简称(上/深/创/科),与前端摘要条一致,避免列表里全称放不下。
    """
    indices = overview.get("indices") or []
    emo = overview.get("emotion") or {}
    lim = overview.get("limit") or {}
    amt = overview.get("amount") or {}
    total_amount = (amt.get("total") or 0) / 1e8

    idx_str = "、".join(
        f"{_INDEX_SHORT.get(i.get('name') or '', i.get('name') or '')}{(i.get('change_pct') or 0):+.2f}%"
        for i in indices[:4]
    ) or "指数缺失"
    return (
        f"{idx_str} | 情绪{emo.get('score',50)}({emo.get('label','—')}) | "
        f"涨停{lim['limit_up'] if lim.get('limit_up') is not None else '—'}"
        f"（封板数据{_SEAL_LABELS[_seal_quality(lim)]}） | 成交{total_amount:.0f}亿"
    )


# ================================================================
# 流式主入口
# ================================================================

async def recap_market_stream(
    repo,
    quote_service=None,
    depth_service=None,
    as_of: date | None = None,
    focus: str = "",
    news: list[dict] | None = None,
    *,
    slot: str = "post_close",
    watchlist_group_id: str | None = None,
    include_watchlist: bool = True,
    context_bundle: dict | None = None,
) -> AsyncIterator[str]:
    """流式大盘复盘:yield 出每个 NDJSON 事件。

    Args:
        repo: KlineRepository(必填)。
        quote_service / depth_service: 可选,数据装配依赖。
        as_of: 复盘日期,None 取最新有数据日。
        focus: 用户追加的复盘关注点。
        news: 可选预检索新闻列表; 为 None 时由 context_bundle 自动拉取实时快讯。
        slot: 复盘时段 (pre_open/morning/midday/late_session/post_close)。
        watchlist_group_id: 联动的自选分组 id (None=全部自选)。
        include_watchlist: 是否注入自选股联动上下文。
        context_bundle: 可选预装配上下文 (避免重复网络请求)。
    """
    slot_id = normalize_slot(slot)
    slot_meta = get_slot_meta(slot_id)

    # 1. 装配市场总览
    overview = build_market_overview(repo, quote_service, depth_service, as_of)
    as_of_str = overview.get("as_of")

    if not as_of_str:
        yield json.dumps({
            "type": "error",
            "message": "暂无市场数据,请先在「数据」页同步日 K 与指数后再复盘",
        }, ensure_ascii=False)
        return

    emo = overview.get("emotion") or {}
    total_amount_yuan = (overview.get("amount") or {}).get("total")

    # 2. 并行装配外围 + 实时快讯 + 自选联动 + 量能折算 + 前序脉络 (不阻塞事件循环)
    bundle = context_bundle
    if bundle is None:
        try:
            bundle = await asyncio.to_thread(
                build_recap_context_bundle,
                repo,
                quote_service,
                as_of=as_of,
                slot=slot_id,
                watchlist_group_id=watchlist_group_id,
                include_watchlist=include_watchlist,
                total_amount_yuan=total_amount_yuan,
                resolved_as_of_str=as_of_str,
            )
        except Exception as exc:  # noqa: BLE001 — 上下文增强失败降级为空, 绝不阻断主复盘
            logger.warning("装配复盘上下文失败(已降级): %s", exc)
            bundle = {
                "slot": slot_id,
                "slot_meta": slot_meta,
                "global": {"items": []},
                "news": {"items": []},
                "watchlist": {"items": [], "total": 0},
            }

    effective_news = news if news is not None else ((bundle.get("news") or {}).get("items") or [])
    global_count = len((bundle.get("global") or {}).get("items") or [])
    news_count = len(effective_news)
    watchlist_count = len((bundle.get("watchlist") or {}).get("items") or []) if include_watchlist else 0

    # 3. meta 事件(前端据此先渲染信号灯/看板与多维度标签)
    yield json.dumps({
        "type": "meta",
        "as_of": as_of_str,
        "slot": slot_id,
        "slot_label": slot_meta["label"],
        "emotion_score": emo.get("score", 50),
        "emotion_label": emo.get("label", "—"),
        "summary": _recap_summary(overview),
        "seal_quality": _seal_quality(overview.get("limit") or {}),
        "benchmark_at": next((r.get("timestamp") for r in overview.get("indices") or []
                              if r.get("symbol") == "000001.SH"), None),
        "global_count": global_count,
        "news_count": news_count,
        "watchlist_count": watchlist_count,
    }, ensure_ascii=False)

    # 4+5. 构建 prompt + 流式调用 LLM(整体 try-except,任何异常 yield error,避免前端卡死)
    try:
        # 龙虎榜摘要 / 盘前风向标 (fuyao 专有): 拉取失败/未配置 → 空串, 复盘主流程不受影响
        from app.services import auction_benchmark as auction_benchmark_svc
        from app.services import dragon_tiger as dragon_tiger_svc
        from app.services.ai_provider import stream_ai_text

        lhb_ctx = dragon_tiger_svc.build_recap_context(repo.store.data_dir)
        bench_ctx = auction_benchmark_svc.build_recap_context(repo.store.data_dir)
        user_prompt = _build_user_prompt(
            overview,
            effective_news,
            focus,
            lhb_ctx,
            bench_ctx,
            slot=slot_id,
            context_bundle=bundle,
        )
        from app.services.recap_verification import PROMPT
        user_prompt += PROMPT
        got_content = False
        async for delta in stream_ai_text(
            [
                {"role": "system", "content": effective_system_prompt(slot_id)},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.5,
            # 不限制输出(推理模型思考 token 计入预算, 见 ai_provider.stream_ai_text)
            max_tokens=None,
            prefer_final_answer=True,
        ):
            got_content = True
            yield json.dumps({"type": "delta", "content": delta}, ensure_ascii=False)

    except Exception as e:
        logger.exception("AI market recap failed for %s (%s): %s", as_of_str, slot_id, e)
        yield json.dumps({"type": "error", "message": f"AI 复盘失败: {e}"}, ensure_ascii=False)
        return

    if not got_content:
        logger.warning("AI market recap ended with empty content for %s (%s)", as_of_str, slot_id)
        yield json.dumps({"type": "error", "message": "AI 未返回正文(输出被截断), 请重试"}, ensure_ascii=False)
        return
    yield json.dumps({"type": "done"}, ensure_ascii=False)


async def recap_market_once(
    repo,
    quote_service=None,
    depth_service=None,
    as_of: date | None = None,
    focus: str = "",
    news: list[dict] | None = None,
    *,
    slot: str = "post_close",
    watchlist_group_id: str | None = None,
    include_watchlist: bool = True,
) -> tuple[str | None, dict]:
    """非流式版本(供定时任务调用):累积全部 delta,返回 (content, meta)。

    content 为完整 Markdown 文本;失败时为 None。
    meta 含 as_of / slot / slot_label / emotion_score / emotion_label / summary(即使失败也尽量回填)。
    """
    content_parts: list[str] = []
    meta: dict = {
        "as_of": as_of.isoformat() if as_of else None,
        "slot": normalize_slot(slot),
    }
    async for evt in recap_market_stream(
        repo,
        quote_service,
        depth_service,
        as_of,
        focus,
        news,
        slot=slot,
        watchlist_group_id=watchlist_group_id,
        include_watchlist=include_watchlist,
    ):
        try:
            obj = json.loads(evt)
        except Exception:  # noqa: BLE001
            continue
        t = obj.get("type")
        if t == "meta":
            meta = obj
        elif t == "delta":
            content_parts.append(obj.get("content", ""))
        elif t == "error":
            logger.warning("market recap error event: %s", obj.get("message"))
            return None, meta
    return "".join(content_parts), meta
