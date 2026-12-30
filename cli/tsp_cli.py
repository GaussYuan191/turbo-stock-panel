"""Zero-dependency thin CLI wrapper for Turbo Stock Panel Open API (P1-3).

All authentication, scope checks, rate limits, and business logic stay on the
TSP backend gateway. Configure via ``TSP_BASE`` and ``TSP_TOKEN``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def _request_json(
    method: str,
    path: str,
    *,
    base: str,
    token: str,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 60.0,
) -> Any:
    if not token:
        raise RuntimeError("未设置 TSP_TOKEN（请到 TSP 设置 → 开放接口 新建 Token）")
    url = base.rstrip("/") + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"HTTP {err.code}: {detail}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"连接 TSP 失败 ({base}): {err.reason}") from err


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tsp", description="Turbo Stock Panel thin CLI")
    parser.add_argument("--base", default=os.environ.get("TSP_BASE", "http://127.0.0.1:3018"))
    parser.add_argument("--token", default=os.environ.get("TSP_TOKEN", ""))
    parser.add_argument("--json", action="store_true", help="输出原始 JSON（默认格式化 JSON）")

    sub = parser.add_subparsers(dest="command", required=True)

    market = sub.add_parser("market", help="行情与市场总览")
    msub = market.add_subparsers(dest="action", required=True)
    msub.add_parser("overview", help="获取市场总览")

    search = sub.add_parser("search", help="搜索标的")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=8)

    kline = sub.add_parser("kline", help="获取标的日 K")
    kline.add_argument("symbol")
    kline.add_argument("--limit", type=int, default=30)

    sub.add_parser("regime", help="获取最新市场环境")
    sub.add_parser("strategies", help="列出策略")

    screener = sub.add_parser("screener", help="运行选股策略")
    scsub = screener.add_subparsers(dest="action", required=True)
    scrun = scsub.add_parser("run")
    scrun.add_argument("strategy_id")

    backtest = sub.add_parser("backtest", help="运行策略回测")
    btsub = backtest.add_subparsers(dest="action", required=True)
    btrun = btsub.add_parser("run")
    btrun.add_argument("strategy_id")
    btrun.add_argument("--start", required=True)
    btrun.add_argument("--end", required=True)
    btrun.add_argument("--symbols", default="", help="逗号分隔标的代码")
    btrun.add_argument("--price-basis", default="qfq", choices=["qfq", "hfq", "dynamic"])

    sub.add_parser("cockpit", help="今日作战室快照（read:trading）")
    sub.add_parser("watchlist", help="自选列表（read:trading）")
    sub.add_parser("lots", help="持仓批次台账（read:trading）")

    journal = sub.add_parser("journal", help="复盘日志（read:trading）")
    journal.add_argument("--limit", type=int, default=10)

    sub.add_parser("guardian", help="策略守护总览（read:trading）")

    tai = sub.add_parser("trade-ai", help="AI 交割单诊断会话（read:trading）")
    taisub = tai.add_subparsers(dest="action", required=True)
    taisess = taisub.add_parser("sessions")
    taisess.add_argument("--limit", type=int, default=20)

    mem = sub.add_parser("memory", help="跨模块交易记忆检索（read:trading）")
    memsub = mem.add_subparsers(dest="action", required=True)
    memsearch = memsub.add_parser("search")
    memsearch.add_argument("--q", default="")
    memsearch.add_argument("--regime", default="")
    memsearch.add_argument("--tag", default="")
    memsearch.add_argument("--symbol", default="")
    memsearch.add_argument("--limit", type=int, default=20)

    sub.add_parser("risk", help="组合级风险诊断（read:trading）")

    return parser


def dispatch(args: argparse.Namespace) -> tuple[str, str, dict[str, Any] | None, dict[str, Any] | None]:
    cmd = args.command
    if cmd == "market" and args.action == "overview":
        return "GET", "/api/overview/market", None, None
    if cmd == "search":
        return "GET", "/api/kline/instruments/search", {"q": args.query, "limit": args.limit}, None
    if cmd == "kline":
        return "GET", "/api/kline/daily", {"symbol": args.symbol, "limit": args.limit}, None
    if cmd == "regime":
        return "GET", "/api/regime/latest", None, None
    if cmd == "strategies":
        return "GET", "/api/strategies", None, None
    if cmd == "screener" and args.action == "run":
        return "POST", "/api/screener/run", None, {"strategy_id": args.strategy_id}
    if cmd == "backtest" and args.action == "run":
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        body: dict[str, Any] = {
            "strategy_id": args.strategy_id,
            "start": args.start,
            "end": args.end,
            "price_basis": args.price_basis,
        }
        if symbols:
            body["symbols"] = symbols
        return "POST", "/api/backtest/strategy/run", None, body
    if cmd == "cockpit":
        return "GET", "/api/cockpit/snapshot", None, None
    if cmd == "watchlist":
        return "GET", "/api/watchlist", None, None
    if cmd == "lots":
        return "GET", "/api/lots", None, None
    if cmd == "journal":
        return "GET", "/api/journal/entries", {"limit": args.limit}, None
    if cmd == "guardian":
        return "GET", "/api/backtest/guardian/overview", None, None
    if cmd == "trade-ai" and args.action == "sessions":
        return "GET", "/api/custom/trade-ai-analysis/sessions", {"limit": args.limit}, None
    if cmd == "memory" and args.action == "search":
        return (
            "GET",
            "/api/cockpit/memory/search",
            {"q": args.q, "regime": args.regime, "tag": args.tag, "symbol": args.symbol, "limit": args.limit},
            None,
        )
    if cmd == "risk":
        return "GET", "/api/cockpit/portfolio-risk", None, None
    raise ValueError(f"Unsupported command: {cmd}")


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    compact_json = "--json" in raw_argv
    filtered_argv = [a for a in raw_argv if a != "--json"]
    parser = build_parser()
    args = parser.parse_args(filtered_argv)
    args.json = bool(args.json or compact_json)
    method, path, params, body = dispatch(args)
    try:
        result = _request_json(method, path, base=args.base, token=args.token, params=params, body=body)
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
