---
name: tsp-cli
description: Query Turbo Stock Panel market data, strategies, backtests, and read-only trading context via the thin tsp CLI.
---

# Using `tsp` CLI

Set `TSP_BASE` (default `http://127.0.0.1:3018`) and `TSP_TOKEN` (created in Settings → Open API).
Always append `--json` for machine-readable compact output.

## Read-only scopes
- `read:market`: `market overview`, `search <q>`, `kline <symbol> --limit 30`
- `read:analysis`: `regime`, `strategies`
- `read:trading`: `cockpit`, `watchlist`, `lots`, `journal --limit 10`, `guardian`, `trade-ai sessions`, `memory search [--q ...] [--regime ...] [--tag ...] [--symbol ...]`, `risk`

## Compute scope
- `run:backtest`: `screener run <strategy_id>`, `backtest run <strategy_id> --start YYYY-MM-DD --end YYYY-MM-DD --price-basis qfq`

Never fabricate missing fields when a command returns HTTP 401/403/404 or null values.
