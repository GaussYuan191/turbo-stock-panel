# `tsp` CLI（Turbo Stock Panel 薄封装客户端）

零第三方依赖的 Python CLI，复用 TSP 开放接口网关鉴权（`TSP_BASE` + `TSP_TOKEN`）、scope 校验与限流。适合无 MCP 支持的脚本或任意 Bash / Coding Agent 直接调用。

## 配置

```bash
export TSP_BASE=http://127.0.0.1:3018
export TSP_TOKEN=tsp_xxxx
```

## 常用命令

```bash
python cli/tsp_cli.py market overview --json
python cli/tsp_cli.py search 600519 --json
python cli/tsp_cli.py kline 600519.SH --limit 30 --json
python cli/tsp_cli.py regime --json
python cli/tsp_cli.py strategies --json
python cli/tsp_cli.py screener run <strategy_id> --json
python cli/tsp_cli.py backtest run <strategy_id> --start 2025-01-01 --end 2025-12-31 --price-basis qfq --json
python cli/tsp_cli.py cockpit --json
python cli/tsp_cli.py watchlist --json
python cli/tsp_cli.py lots --json
python cli/tsp_cli.py journal --limit 10 --json
python cli/tsp_cli.py guardian --json
python cli/tsp_cli.py trade-ai sessions --limit 20 --json
python cli/tsp_cli.py memory search --regime weak --tag 追高 --json
python cli/tsp_cli.py risk --json
```
