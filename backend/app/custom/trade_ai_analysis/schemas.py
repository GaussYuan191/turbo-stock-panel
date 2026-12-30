"""Pydantic schemas for AI Trade Analysis extension."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

PrivacyMode = Literal["strict", "standard"]
PairMode = Literal["round_trip", "swing_merge"]
StrategyGenMode = Literal["optimized", "faithful"]
SampleLevel = Literal["small", "medium", "sufficient"]


class ManualTradeInput(BaseModel):
    date: str
    symbol: str
    name: str = ""
    side: Literal["buy", "sell"]
    qty: float = Field(..., gt=0)
    price: float = Field(..., gt=0)
    fees: float = Field(default=0.0, ge=0)
    note: str = ""


class ParseTradesRequest(BaseModel):
    source: Literal["csv", "closed_trades", "manual"] = "csv"
    content_text: str | None = None
    content_base64: str | None = None
    account: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    include_open_lots: bool = True
    manual_rows: list[ManualTradeInput] = Field(default_factory=list)
    pair_mode: PairMode = "round_trip"
    archive_to_closed: bool = False


class PairedTrade(BaseModel):
    id: str
    symbol: str
    name: str = ""
    account: str = ""
    buy_date: str | None = None
    sell_date: str | None = None
    buy_price: float | None = None
    sell_price: float | None = None
    qty: float
    fees: float = 0.0
    realized_pnl: float | None = None
    realized_pnl_pct: float | None = None
    hold_calendar_days: int | None = None
    hold_trading_days: int | None = None
    r_multiple: float | None = None
    source: str = "sandbox"
    note: str = ""
    # Aligned market features (populated by analyzer.py; None when missing)
    buy_change_pct: float | None = None
    buy_ma20_bias_pct: float | None = None
    buy_vol_ratio_5d: float | None = None
    buy_turnover_rate_pct: float | None = None
    buy_rsi_14: float | None = None
    buy_amplitude_pct: float | None = None
    buy_consecutive_limit_ups: int | None = None
    buy_regime_state: str | None = None
    mfe_pct: float | None = None
    mae_pct: float | None = None
    post_3d_return_pct: float | None = None
    post_5d_return_pct: float | None = None
    post_10d_return_pct: float | None = None
    price_basis_warning: str | None = None


    @model_validator(mode="after")
    def _align_net_return(self) -> PairedTrade:
        # Historical ledgers and client-side saved sessions can carry a gross
        # price change. Financial summaries must use the same net P&L as cash.
        if self.buy_price and self.buy_price > 0 and self.qty > 0:
            if self.realized_pnl is None and self.sell_price is not None:
                self.realized_pnl = round((self.sell_price - self.buy_price) * self.qty - self.fees, 2)
            if self.realized_pnl is not None:
                self.realized_pnl_pct = self.realized_pnl / (self.buy_price * self.qty) * 100.0
        return self


class OpenPositionLot(BaseModel):
    id: str
    symbol: str
    name: str = ""
    account: str = ""
    buy_date: str | None = None
    cost_price: float
    qty: float
    fees: float = 0.0


class UnmatchedSell(BaseModel):
    id: str
    symbol: str
    name: str = ""
    sell_date: str | None = None
    sell_price: float
    qty: float
    fees: float = 0.0
    reason: str = "未匹配到历史买入批次"


class IntradayT0Trade(BaseModel):
    symbol: str
    name: str = ""
    date: str
    t0_type: Literal["forward_t", "reverse_t"]
    qty: float
    buy_price: float
    sell_price: float
    t0_pnl: float
    t0_pnl_pct: float | None = None
    cost_reduction_per_share: float | None = None


class ParseTradesResponse(BaseModel):
    ok: bool = True
    source: str
    broker_hint: str = ""
    encoding: str = ""
    pair_mode: PairMode = "round_trip"
    paired_trades: list[PairedTrade] = Field(default_factory=list)
    open_lots: list[OpenPositionLot] = Field(default_factory=list)
    unmatched_sells: list[UnmatchedSell] = Field(default_factory=list)
    t0_trades: list[IntradayT0Trade] = Field(default_factory=list)
    corporate_action_warnings: list[str] = Field(default_factory=list)
    duplicate_count: int = 0
    skipped_count: int = 0
    skipped: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    raw_buy_count: int = 0
    raw_sell_count: int = 0


class TradingProfile(BaseModel):
    id: str = "pf_default"
    name: str = "默认交易画像"
    holding_style: Literal["ultra_short", "short_swing", "mid_trend", "long_term"] = "short_swing"
    boards: list[str] = Field(default_factory=lambda: ["沪主板", "深主板", "创业板"])
    exclude_st: bool = True
    exclude_new_days: int = Field(default=30, ge=0, le=365)
    price_min: float | None = Field(default=5.0, ge=0)
    price_max: float | None = Field(default=150.0, ge=0)
    amount_min: float | None = Field(default=50_000_000.0, ge=0)
    market_cap_min: float | None = Field(default=2_000_000_000.0, ge=0)
    entry_tags: list[str] = Field(default_factory=list)
    entry_notes: str = ""
    entry_fill: Literal["close_t", "open_t+1"] = "close_t"
    regime_states: list[str] = Field(default_factory=list)
    stop_loss_pct: float | None = Field(default=-7.0, le=0, gt=-100)
    take_profit_pct: float | None = Field(default=18.0, ge=0, le=1000)
    trailing_stop_pct: float | None = Field(default=8.0, ge=0, lt=100)
    trailing_tp_activate_pct: float | None = Field(default=None, ge=0, le=1000)
    trailing_tp_drawdown_pct: float | None = Field(default=None, ge=0, lt=100)
    max_hold_days: int | None = Field(default=10, ge=1, le=250)
    exit_tags: list[str] = Field(default_factory=list)
    exit_notes: str = ""
    exit_fill: Literal["close_t", "open_t+1"] = "close_t"
    max_positions: int = Field(default=4, ge=1, le=50)
    max_exposure_pct: float = Field(default=1.0, gt=0, le=1.0)
    initial_capital: float = Field(default=200_000.0, gt=0)
    optimization_goal: Literal["win_rate", "payoff_ratio", "drawdown", "sharpe_balanced"] = "sharpe_balanced"
    forbidden_rules: list[str] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def _validate_trailing_tp(self) -> TradingProfile:
        if (
            self.trailing_tp_activate_pct is not None
            and self.trailing_tp_drawdown_pct is not None
            and self.trailing_tp_drawdown_pct > self.trailing_tp_activate_pct
        ):
            raise ValueError("移动止盈回撤幅度不能大于激活涨幅")
        if self.price_min is not None and self.price_max is not None and self.price_min > self.price_max:
            raise ValueError("最低股价不能高于最高股价")
        return self


class DiagnoseRequest(BaseModel):
    paired_trades: list[PairedTrade] = Field(default_factory=list)
    open_lots: list[OpenPositionLot] = Field(default_factory=list)


class TradeAISuggestion(BaseModel):
    id: str
    priority: Literal["P0", "P1", "P2"] = "P1"
    category: str = ""
    title: str
    evidence: str = ""
    action: str = ""
    quantifiable: bool = True


class TradeAIConsistencyRow(BaseModel):
    dimension: str
    stated: str = ""
    actual: str = ""
    rating: str = "样本不足"
    impact: str = ""


class AIAnalyzeRequest(BaseModel):
    diagnosis: dict[str, Any]
    profile: TradingProfile
    privacy_mode: PrivacyMode = "strict"


class GenerateStrategyRequest(BaseModel):
    profile: TradingProfile
    diagnosis: dict[str, Any]
    accepted_suggestions: list[TradeAISuggestion] = Field(default_factory=list)
    ai_report_summary: str = ""
    mode: StrategyGenMode = "optimized"
    privacy_mode: PrivacyMode = "strict"
    strategy_id: str | None = None


class RefineStrategyRequest(BaseModel):
    strategy_id: str
    code: str
    instruction: str = Field(..., min_length=1, max_length=4000)
    history: list[dict[str, str]] = Field(default_factory=list)
    profile: TradingProfile | None = None
    mode: StrategyGenMode = "optimized"


class SaveStrategyRequest(BaseModel):
    strategy_id: str
    code: str
    name: str = ""
    description: str = ""
    mode: Literal["create", "update"] = "create"
    gen_mode: StrategyGenMode = "optimized"
    research_only: bool = True
    session_id: str | None = None
    pair_strategy_id: str | None = None


class SaveSessionRequest(BaseModel):
    id: str | None = None
    title: str = ""
    trade_summary: dict[str, Any] = Field(default_factory=dict)
    paired_trades: list[dict[str, Any]] = Field(default_factory=list)
    open_lots: list[dict[str, Any]] = Field(default_factory=list)
    unmatched_sells: list[dict[str, Any]] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)
    diagnosis: dict[str, Any] | None = None
    ai_report_markdown: str = ""
    consistency_rows: list[dict[str, Any]] = Field(default_factory=list)
    suggestions: list[dict[str, Any]] = Field(default_factory=list)
    accepted_suggestion_ids: list[str] = Field(default_factory=list)
    generated_strategies: dict[str, Any] = Field(default_factory=dict)
    saved_strategies: list[dict[str, Any]] = Field(default_factory=list)


class ABBacktestRequest(BaseModel):
    faithful_strategy_id: str = Field(..., min_length=1)
    optimized_strategy_id: str = Field(..., min_length=1)
    start: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    entry_fill: Literal["close_t", "open_t+1"] = "close_t"
    exit_fill: Literal["close_t", "open_t+1"] = "close_t"
    max_positions: int = Field(default=5, ge=1, le=50)
    initial_capital: float = Field(default=100_000.0, gt=0)


class AICritiqueABRequest(BaseModel):
    ab_result: dict[str, Any]
    profile: TradingProfile | None = None
