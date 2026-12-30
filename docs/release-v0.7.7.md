# v0.7.7：AI 交易研究与开放 API

交割单可在本地沙盒导入与配对，再诊断、按选中的建议生成策略，并将研究草稿存入库中进行 A/B 回测。导入不写实盘台账；收益率按交易扣费后盈亏除以买入名义本金；日线首尾日的高低点只是区间边界，不是成交时刻。卖后涨跌以卖出日收盘价为基准。回测结果不是未来收益保证。

## 开放契约变更（Tier A）

新授权的 **read:trading** 专用权限允许以下精确 GET 路径；原有行情或分析令牌不会自动获得访问权。此权限涉及真实个人交易记录，仅交给可信调用方。不授权写持仓、下单、修改自选、导出日志或获取完整的交割单诊断会话。桌面界面仍能打开本地的完整会话。

- `GET /api/backtest/guardian/overview`
- `GET /api/cockpit/memory/search`
- `GET /api/cockpit/portfolio-risk`
- `GET /api/cockpit/snapshot`
- `GET /api/cockpit/trader-profile`
- `GET /api/custom/trade-ai-analysis/global-profile`
- `GET /api/custom/trade-ai-analysis/sessions`
- `GET /api/journal/entries`
- `GET /api/journal/stats`
- `GET /api/lots`
- `GET /api/lots/closed`
- `GET /api/watchlist`
- `GET /api/watchlist/groups`

外部调用诊断会话列表只返回创建/更新时间、已配对笔数、胜率和盈亏比，不返回手写标题、内部 ID、原始交易或报告。新增接口不继承上层路径的权限，未知子路径默认不向令牌开放。
