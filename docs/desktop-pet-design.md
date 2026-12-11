# 桌面盯盘桌宠系统架构、可用信号规范与开发计划

> 本文档为 **Turbo Stock Panel（TSP）** 桌面盯盘模块（`desktop-watch`）演进为「可陪伴、可联动、可自定义扩展的量化桌宠系统」的完整架构与实施指南。**仅包含系统设计、可用信号对照、美术制作教程参考及分期开发计划**，不含实现代码。

---

## 1. 现状底座与升级可行性

当前项目已经在 Windows 桌面端打通了悬浮盯盘窗口最核心的底层能力，替换为桌宠的改造成本可控：

| 现有能力 | 源码位置 | 桌宠改造要点 |
| :--- | :--- | :--- |
| 独立透明置顶子窗 | [desktop_watch.py](../backend/app/desktop_watch.py#L501-L561) | 当前 `_MODES["ball"] = (62, 62)`，桌宠模式需扩展为可配置画布（如 `128×148`），弹出气泡时按需动态扩缩窗体。 |
| DWM 透明通道合成 | [desktop_watch_win.py](../backend/app/desktop_watch_win.py#L185-L203) | `prepare_surface()` 已通过 `DwmExtendFrameIntoClientArea` + `Color.Transparent` 实现 Alpha 真透明，可直接承载不规则角色轮廓。 |
| 窗口区域裁切 | [desktop_watch_win.py](../backend/app/desktop_watch_win.py#L218-L225) | `shape(form, circle=True)` 用 `CreateEllipticRgn` 把收起态裁成圆形；桌宠在 `composited == True` 时应取消区域硬裁切，否则耳朵/尾巴会被切掉。 |
| 托盘、穿透与多屏 | [desktop_watch.py](../backend/app/desktop_watch.py#L126-L171) | 已自带 `NotifyIcon` 托盘菜单、`Ctrl+Shift+B` 老板键、多屏 DPI 锚点记忆及 `RecoveryButton` 取消穿透浮标，全部可直接复用。 |
| 实时行情与跳转桥 | [desktop_watch.py](../backend/app/desktop_watch.py#L598-L704) | 已有 `watch_open_stock(symbol)` 唤起主窗口跳转个股详情，桌宠气泡需在此基础上补齐 `watch_open_route(route)` 直达页面能力。 |
| 前端悬浮球容器 | [DesktopWatch.tsx](../frontend/src/custom/desktop-watch/DesktopWatch.tsx#L101-L141) | 已接入 `/api/intraday/stream` SSE；保留单击展开 `336px` 自选列表面板、拖动移动与透明度配置。 |

### 核心产品原则

1. **双模式共存不硬砍**：保留「经典极简悬浮球 / 桌宠模式」切换（`ball_style: "ball" | "pet"`），满足上班摸鱼极简场景与日常陪伴场景的一键切换。
2. **渲染与原生宿主解耦**：状态机、播放器与信号总线沉淀在前端模块，既可运行在 Windows `pywebview` 独立透明窗 `/desktop-watch`，未来也可复用为浏览器右下角浮层。
3. **美术与业务解耦**：美术素材只画纯粹的角色动作与神态，**数字、光环、角标、气泡与跳转全部交由前端叠加层动态渲染**，这样系统升级新指标或新信号时，老皮肤无需重画。

---

## 2. 核心开发主链路：信号 → 动作槽位 + 叠加层 + 气泡与点击路由

整个桌宠系统严格采用单向事件驱动主链路，避免把量化逻辑写死在 UI 组件或美术资源里：

```text
行情 / 业务 / 时段 / 交互信号 (Signal)
   ↓  规则匹配 + 优先级仲裁 + 迟滞防抖 (FSM)
三路并行输出：
   ├── 1. 动作槽位 (Action Slot，含 fallback 优雅降级)
   ├── 2. 轻量叠加层 (Overlay：情绪光环 / 状态角标 / 徽章粒子)
   └── 3. 气泡与点击路由 (Bubble + Click Route：文案 + 目标页面/个股)
```

### 2.1 数据流向架构图

```mermaid
flowchart LR
    S["信号采集层 Signal Hub<br/>SSE行情 / 告警 / 异动 / 市场阶段 / 模拟盘 / 日历 / 训练 / 交互"] --> N["规则归一化与滞回调度<br/>Priority + Cooldown + Hysteresis FSM"]
    N --> A["1. 动作槽位 Action Slot<br/>核心5槽 + 扩展槽 + fallback回退"]
    N --> O["2. 轻量叠加层 Overlay<br/>外发光环 / 告警角标 / Zzz或星标"]
    N --> B["3. 气泡与路由 Bubble & Route<br/>摘要文案 + 单击跳转个股或页面"]
    A --> P["Canvas / CSS 限帧播放器"]
    O --> P
    B --> W["watch_open_stock / watch_open_route<br/>唤起主工作台直达现场"]
```

### 2.2 统一 TypeScript 数据契约（建议落地口径）

```ts
export type PetActionSlot =
  // Tier 1：必选核心槽位
  | 'idle' | 'bullish' | 'bearish' | 'alert' | 'sleep'
  // Tier 2：推荐扩展槽位
  | 'rocket' | 'panic' | 'busy' | 'study' | 'poke' | 'drag'
  // Tier 3：可选趣味彩蛋槽位
  | 'cheer' | 'tea' | 'think'

export type PetOverlayHalo = 'none' | 'bull' | 'bear' | 'warn' | 'calm' | 'gold'
export type PetOverlayBadge = 'none' | 'alert_dot' | 'flame' | 'ice' | 'clock' | 'book' | 'zzz' | 'wifi_off'

export type PetRouteTarget =
  | { kind: 'stock'; symbol: string }
  | { kind: 'page'; path: '/monitor' | '/abnormal' | '/regime' | '/paper' | '/event-calendar' | '/kline-training' | '/review' | '/stock-analysis' | '/watchlist'; query?: Record<string, string> }
  | { kind: 'expand_panel' }

export interface PetSignal {
  id: string                  // 如 "alert.strategy_entry"、"quote.surge"
  category: 'quote' | 'alert' | 'abnormal' | 'regime' | 'paper' | 'calendar' | 'training' | 'session' | 'ui'
  priority: number            // 0~100，用于抢占裁决
  cooldownMs?: number
  symbol?: string
  name?: string
  title?: string
  detail?: string
  metricValue?: number        // 如涨幅 0.052、接近度 0.85
  route?: PetRouteTarget
  ts: number
}

export interface PetDecision {
  slot: PetActionSlot
  overlay: {
    halo: PetOverlayHalo
    badge: PetOverlayBadge
    badgeText?: string        // 如 "+5.2%"、"3项到期"
  }
  bubble?: {
    level: 'info' | 'warn' | 'danger' | 'positive'
    title: string
    body: string
    ttlMs: number
    route?: PetRouteTarget
  }
}
```

> **设计收益**：当以后需要接入新指标（例如行业轮动切线、策略回测完成通知）时，只需新增一种 `PetSignal` 映射规则，复用现有 `Action Slot + Overlay + Bubble` 即可上线，无需修改播放器或重做美术图集。

---

## 3. 桌宠信号与动作对照

工坊可以播放角色已有的动作。桌面客户端根据行情、监控规则、交易时段等事件触发动作、光环和气泡。动作表现会随皮肤和桌宠设置变化。

### 3.1 桌面客户端常见信号

下表中的气泡文案和阈值为说明示例。实际行为取决于桌宠设置、数据范围及交易时段。

#### A. 行情与自选组信号（来源：`/api/intraday/stream` 的 `quotes_updated` + `/api/watchlist/quotes`）

| 信号 ID | 触发条件（默认阈值，用户可调） | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `quote.limit_up` | 重点/关注自选标的涨停或涨幅 `>= +9.8%` | `rocket` (→ `bullish`) | `halo: "bull"` + `badge: "flame"` | `{name} 逼近/封住涨停 {pct}` → 跳个股详情 (`watch_open_stock`) |
| `quote.surge` | 当前自选分组均值或领涨股涨幅 `>= +3.0%` | `bullish` | `halo: "bull"` + `badge: "none"` | 仅更新底部行情胶囊，不打扰弹泡（可选开启播报） |
| `quote.flat` | 自选整体窄幅震荡（`-1.5% < 均值 < +1.5%`） | `idle` | `halo: "none"` | 无气泡，平稳待机 |
| `quote.plunge` | 当前自选分组均值或持仓关注股跌幅 `<= -3.0%` | `bearish` | `halo: "bear"` + `badge: "ice"` | 胶囊高亮提示跌幅 → 单击展开自选面板 |
| `quote.limit_down` | 关注自选股跌停或跌幅 `<= -9.5%` | `panic` (→ `bearish`) | `halo: "warn"` + `badge: "ice"` | `风险提示：{name} 触及大跌/跌停 {pct}` → 跳个股详情 |
| `quote.stale` | `quote_freshness.state` 为 `stale` / `missing` 或断线 | `think` (→ `idle`) | `halo: "calm"` + `badge: "wifi_off"` | `行情连接延迟/已断开，点击检查数据源` → 跳 `/watchlist` |

#### B. 策略、价格与盘中异动信号（来源：`strategy_alert` SSE、`/api/alerts`、`/api/abnormal/intraday`、`/api/abnormal/overview`）

| 信号 ID | 触发条件 | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `alert.strategy_entry` | `source="strategy"` 且 `type="new_entry"`（策略新入选） | `alert` | `halo: "gold"` + `badge: "alert_dot"` | `策略命中：{message}` → 若单只跳个股详情，批量跳 `/monitor` |
| `alert.strategy_drop` | `source="strategy"` 且 `type="dropped"`（策略移出） | `bearish` | `halo: "warn"` + `badge: "alert_dot"` | `策略移出：{message}` → 跳 `/monitor` |
| `alert.price_hit` | `source="price"`（价格/指标触发告警） | `alert` | `halo: "warn"` + `badge: "alert_dot"` | `到价提醒：{name} {message}` → 跳个股详情 (`watch_open_stock`) |
| `alert.signal_hit` | `source="signal"`（如 MA 金叉、放量突破） | `alert` | `halo: "bull"` + `badge: "alert_dot"` | `信号触发：{name} {message}` → 跳个股详情 |
| `alert.market_limit` | `source="market"` 含 `signal_limit_up` | `rocket` (→ `alert`) | `halo: "bull"` + `badge: "flame"` | `封板/连板异动：{name} {price}` → 跳个股详情 |
| `alert.broken_limit` | `source="market"` 含 `signal_broken_limit_up`（炸板） | `panic` (→ `alert`) | `halo: "warn"` + `badge: "alert_dot"` | `炸板提醒：{name} 注意换手与承接` → 跳个股详情 |
| `abnormal.intraday_move` | `/api/abnormal/intraday` 命中自选股快速拉升/放量/新高新低 | `alert` | `halo: "gold"` + `badge: "flame"` | `盘中异动：{name} {signalLabel}` → 跳 `/abnormal` 或个股 |
| `abnormal.deviation_edge` | `/api/abnormal/overview` 中 `closeness >= 0.7`（边缘）或 `>= 1.0`（触发交易所偏离阈值） | `panic` (→ `alert`) | `halo: "warn"` + `badge: "alert_dot"` | `异动偏离 {closeness*100}%：{name} 接近交易所波动阈值` → 跳 `/abnormal` |

#### C. 市场环境与模拟盘信号（来源：`/api/regime/latest`、`/api/regime/mainline`、`/api/paper/overview`、`/api/paper/positions`）

| 信号 ID | 触发条件 | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `regime.strong` | 市场环境状态切换为 `strong` / `lean_strong` | `bullish` | `halo: "bull"` + `badge: "none"` | `市场环境转偏强，点击查看主线轮动` → 跳 `/regime` |
| `regime.weak` | 市场环境状态切换为 `weak` / `lean_weak` | `bearish` | `halo: "calm"` + `badge: "none"` | `市场环境偏弱，建议控制总体仓位节奏` → 跳 `/regime` |
| `regime.mainline_shift` | `/api/regime/mainline` 监测到主线板块发生切换 | `think` (→ `alert`) | `halo: "gold"` + `badge: "book"` | `主线线索更新：{topSector}` → 跳 `/regime` |
| `paper.pnl_high` | 启用“盯模拟盘”口径，模拟账户日收益/净值创新高 | `cheer` (→ `bullish`) | `halo: "gold"` + `badge: "flame"` | `模拟盘净值新高：当日 {dailyPnl}` → 跳 `/paper` |
| `paper.drawdown_warn` | 模拟账户回撤触发风控警示线 | `panic` (→ `bearish`) | `halo: "warn"` + `badge: "ice"` | `模拟盘回撤扩大，点击核对持仓与止损` → 跳 `/paper` |

#### D. 日程、研究台账与复盘信号（来源：`/api/custom/event-calendar`、`/api/custom/stock-research`、`review_progress` SSE）

| 信号 ID | 触发条件 | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `calendar.upcoming_event` | 未来 1–3 日内自选股存在 `disclosure`（财报）/ `lockup`（解禁）/ `dividend`（分红） | `study` (→ `alert`) | `halo: "calm"` + `badge: "clock"` | `日程提醒：{name} 明日财报披露 / 解禁` → 跳 `/event-calendar` |
| `calendar.verdict_due` | 个人「我的论点与判据」中有 `criterion` / `review` 今日到期未裁决 | `think` (→ `alert`) | `halo: "gold"` + `badge: "clock"` | `判据到期：有 {count} 条研究论点待复核` → 跳 `/stock-analysis` |
| `review.generating` | 收到 `review_progress` SSE 正在生成每日复盘 | `busy` (→ `study`) | `halo: "calm"` + `badge: "book"` | `正在生成今日自动复盘…` → 跳 `/review` |
| `review.done` | `review_progress` 完成每日盘后复盘 | `cheer` (→ `study`) | `halo: "gold"` + `badge: "book"` | `今日复盘报告已就绪，点击查看` → 跳 `/review` |

#### E. 纪律训练与研究成长信号（来源：`/api/custom/kline-training`、`/api/custom/stock-research`）

| 信号 ID | 触发条件 | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `training.round_done` | 在 `/kline-training` 完成一轮 K 线盲盒训练并提交复盘 | `cheer` (→ `bullish`) | `halo: "gold"` + `badge: "none"` | `完成一轮 K 线训练！执行纪律 +1` → 跳 `/kline-training` |
| `research.journal_logged` | 新增研究论点或完成事件回看快照 | `study` (→ `cheer`) | `halo: "calm"` + `badge: "book"` | `已记录 1 条个股研究台账` → 跳 `/stock-analysis` |

#### F. 交易时段与桌宠原生交互信号（来源：北京时间时钟 + 鼠标/拖拽事件）

| 信号 ID | 触发条件 | 动作槽位 | 轻量叠加层（Overlay） | 气泡文案示例 & 点击路由 |
| :--- | :--- | :--- | :--- | :--- |
| `session.pre_auction` | 北京时间交易日 `09:15–09:25` 集合竞价 | `busy` (→ `idle`) | `halo: "calm"` + `badge: "clock"` | `早盘集合竞价时段，点击查看自选竞价情况` → 展开面板 |
| `session.lunch_break` | 北京时间交易日 `11:30–13:00` 午间休市 | `tea` (→ `sleep`) | `halo: "calm"` + `badge: "zzz"` | `午间休市，休息片刻准备下午盘` |
| `session.closed` | `15:15` 后（非复盘生成中）或周末/节假日休市 | `sleep` | `halo: "none"` + `badge: "zzz"` | `已休市（低功耗打盹中）` |
| `ui.drag` | 用户按住桌宠拖拽移动位置 | `drag` (→ `idle`) | `halo: "none"` | 无 |
| `ui.poke` | 用户双击/摸头互动（区分单击展开面板） | `poke` (→ `cheer`) | `halo: "gold"` | 随机一句纪律/陪伴短语（可关闭） |

#### G. 分钟监控、登记持仓与股民梗

| 来源 | 事件 | 动作示例 |
| --- | --- | --- |
| 分钟监控规则 | 快速拉升、快速下跌、回落、反弹、均价穿越、量比触发 | 火箭起飞、接飞刀、拍断大腿、牛回速归、找利好、数钱 |
| 个股实时异动 | 自选或登记持仓股涨停、跌停、炸板、放量上涨 | 涨停按持仓状态选择庆祝动作，持仓跌停可播放「进 ICU 了」 |
| 登记持仓 | 跌破登记成本、持仓股快速回落、收盘盈亏达到设定条件 | 偏弱、找利好、收盘大涨或大跌动作 |
| 市场联动 | 上证目标点位反复拉锯、市场普涨或普跌、上证上涨但登记持仓走弱 | 3000 点保卫战、牛回速归、天台排队、赚了指数不赚钱后喝茶 |
| 时段与待机 | 集合竞价问候、盘中或休市时的定时陪伴 | 等待开盘、浇水、喝茶、抱叶枕打盹 |

对应规则见[信号映射](../frontend/src/custom/desktop-watch/pet/signalHub.ts)、[股民梗与持仓信号](../frontend/src/custom/desktop-watch/pet/gardenSignals.ts)和[收盘盈亏信号](../frontend/src/custom/desktop-watch/pet/portfolioSignals.ts)。

#### 花园熊猫行情表情

在「监控中心 → 新建／编辑分时预警」勾选「桌宠」，再选择「花园熊猫表情」，可把任意一个行情表情绑定到该规则。规则命中后，气泡保留指标名、标的和实测值，并显示角色台词。选项随规则保存，触发记录保留当时选择。

「按指标自动选择」会把快速下跌配为「跳水」，探底回升配为「V 回来」。14:45 后的分钟事件可在有效昨收参考价上确认由绿转红时播放「尾盘翻红」。既有炸板事件播放「炸板」，同一标的随后收到同日涨停事件时播放「回封」。已有的持仓跌破登记成本联动播放「山顶站岗」。「砸盘」和「卖飞」可在规则里指定为台词演出。规则范围、渠道开关与事件去重沿用监控中心的设置。

---

### 3.2 给美术和 AI 生图用户的动作素材清单

制作一套桌宠无需一次性画完所有动作，可按 **Tier 1 → Tier 2 → Tier 3** 渐进补齐，系统会自动按 `fallback` 兼容：

#### Tier 1：必画核心动作（仅需 5 个动作即可上线使用）

| 槽位 ID | 角色神态与肢体表现建议 | 推荐帧数 | FPS | 循环 | 对应信号摘要 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`idle`** | 平静站立、轻微呼吸、眨眼、尾巴轻晃 | 4–6 帧 | 6 | 是 | 平盘震荡、常规待机、所有未实现扩展动作的最终兜底 |
| **`bullish`** | 开心微笑、微微跃起或比赞/抱元宝、眼神发光 | 6–8 帧 | 10 | 是 | 自选翻红走强、市场偏强、收益向好 |
| **`bearish`** | 耷拉耳朵、皱眉、抱紧自己或轻轻叹气 | 6–8 帧 | 8 | 是 | 自选回落走弱、市场偏弱 |
| **`alert`** | 竖起耳朵、举小旗子/敲小锣/指向上方（给头顶气泡让出位置） | 4–6 帧 | 12 | 否 | 策略入选、到价提醒、盘中异动、重要日程到期 |
| **`sleep`** | 闭眼趴窝、打盹轻呼吸（`Zzz` 符号由叠加层绘制，也可画在角色旁） | 4 帧 | 4 | 是 | 休市打盹、深夜休息、极低功耗省电态 |

#### Tier 2：推荐扩展动作（补齐后表现力大幅提升，约 6 个）

| 槽位 ID | 角色神态与肢体表现建议 | 推荐帧数 | FPS | 循环 | 缺失回退 | 对应信号摘要 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`rocket`** | 戴墨镜欢呼、踩火箭/举牌起飞、激动跳跃 | 6–8 帧 | 14 | 否 | `bullish` | 涨停封板、大涨冲刺、连板异动 |
| **`panic`** | 惊慌流汗、捂头蹲下、扶额看盘 | 6–8 帧 | 12 | 否 | `bearish` | 跌停、炸板、回撤预警、触及交易所异动阈值 |
| **`busy`** | 举望远镜看盘、翻小本本、认真忙碌 | 4–6 帧 | 8 | 是 | `idle` | 09:15–09:25 集合竞价、盘后复盘生成中、数据同步 |
| **`study`** | 戴小眼镜看 K 线书本、拿笔做笔记 | 4–6 帧 | 6 | 是 | `idle` | 个股研究、判据核对、复盘准备中 |
| **`poke`** | 被戳头/摸头时的害羞、开心眯眼摇尾巴 | 4–6 帧 | 12 | 否 | `cheer` / `idle` | 双击抚摸互动 |
| **`drag`** | 被拎起后颈或双手悬空晃脚的可爱姿态 | 2–4 帧 | 8 | 是 | `idle` | 鼠标拖拽桌宠移动位置期间 |

#### Tier 3：进阶彩蛋动作（按需随时追加，约 3 个）

| 槽位 ID | 角色神态与肢体表现建议 | 推荐帧数 | FPS | 循环 | 缺失回退 | 对应信号摘要 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`cheer`** | 撒花/举奖杯/开心转圈庆祝 | 6–8 帧 | 12 | 否 | `bullish` | 模拟盘净值新高、K 线训练通关、复盘完成 |
| **`tea`** | 端茶杯/吃小鱼干/喝咖啡 | 4–6 帧 | 6 | 是 | `sleep` | 11:30–13:00 午间休市陪伴 |
| **`think`** | 歪头思考、扶下巴、观察信号 | 4–6 帧 | 6 | 是 | `idle` | 论点到期思考、行情断线重连中、主线切换观察 |

#### 美术制作避坑 4 条规则（教程必读）

1. **不要在图片里画死任何文字、数字或 `%`**：如 `+5.2%`、`涨停!`、`报警` 一律由前端「轻量叠加层 / 气泡」动态渲染，否则不同股票或字号下会糊掉且无法点击。
2. **尽量不要画外圈大光环**：红/绿/金光环由前端 CSS/Canvas `Overlay` 根据行情强弱动态调节颜色和透明度，角色主体保持干净轮廓即可。
3. **统一脚底对齐线 + RGBA 透明底 + `2px` 描边**：单帧推荐 `256×256`（展示 `128×128`），脚底对齐线固定在每帧底边上约 `8%`（`y ≈ 235px`），角色四周留 `12%` 安全边距避免跳跃裁切；外缘加 `2px` 柔和描边确保在纯白/纯黑桌面壁纸下都有清晰边界。
4. **零动画基础也可先做「贴图模式」**：仅导出 Tier 1 的 5 张单帧静态 PNG（`frames: 1`），`pet.json` 设 `"render_mode": "sticker_rig"`，播放器会自动赋予呼吸、弹跳与抖动效果。

---

## 4. 皮肤包与动作预览

「系统与工具 → 桌宠工坊」提供角色试穿、动作预览和 ZIP 导入。

### 4.1 皮肤 ZIP 结构

```text
my-pet-pack.zip
├── pet.json           # 清单：render_mode、sheets 网格、actions 和 fallback
├── sprite.png         # 核心动作图集（RGBA 透明底）；追加 Tier 2/3 时可独立放 rocket.png 等分表
├── avatar.png         # 128×128 皮肤封面图
└── README.md          # 可选：作者、版本与素材声明
```

### 4.2 准备并导入皮肤

1. 参照第 3 节在绘图工具里准备透明 PNG，并编写 `pet.json`。皮肤至少提供待机、偏强、偏弱、告警、休市五个核心动作。PNG 单边不超过 4096 px，尺寸应能被声明的图集行列整除。
2. 将清单和 PNG 放在 ZIP 根目录。可参考已使用的[花园熊猫清单](../backend/app/custom/desktop_pets/builtins/tsp-garden-panda/pet.json)。
3. 在桌宠工坊点「导入桌宠 ZIP」。导入后通过动作卡试播，用背景和大小选项检查轮廓、透明边缘及切换时的站位。桌面客户端可以将试穿角色应用到桌面。

---

## 5. 开源桌宠项目参考与借鉴矩阵

| 开源项目 | 技术栈 | 核心特点 | 本项目直接借鉴的设计 | 不建议照搬的部分 |
| :--- | :--- | :--- | :--- | :--- |
| **[VPet (虚拟桌宠模拟器)](https://github.com/LorisYounger/VPet)** | C# / WPF | 动画分阶段、丰富角色状态与创意工坊 Mod 生态 | **动作阶段拆分**（切入/循环/退出）、标准 Mod 清单与本地资源校验规范。 | 繁重的饥饿/打工养成数值（会抢占盯盘注意力）。 |
| **[BongoCat](https://github.com/ayangweb/BongoCat)** | Tauri + Rust + Vue/TS | 透明置顶极简桌宠，支持导入自定义模型与多预设 | **紧凑热区、自定义皮肤一键切换**、长时常驻低占用调优思路。 | OS 级全局键盘/鼠标 Hook（易引起杀毒软件误报且与看盘无关）。 |
| **[vscode-pets](https://github.com/tonybaloney/vscode-pets)** | TypeScript / Webview | 在 Webview 中用 Canvas 渲染，事件流驱动动作 | **纯前端 `Signal → FSM → SpriteRenderer` 解耦架构**，与本项目 React + WebView2 完美契合。 | 满屏乱跑与球类物理碰撞（易遮挡多屏 K 线图）。 |
| **[Shijima-Qt (Shimeji)](https://github.com/pixelomer/Shijima-Qt)** | C++ / Qt | XML 配置文件声明动作跳转与概率权重 | **行为逻辑与渲染器解耦**，靠配置扩动作而不改播放器代码。 | 爬窗口边框、分身复制、扔窗口等高干扰桌面动画。 |
| **[DyberPet](https://github.com/ChaozhongLiu/DyberPet)** | Python / PySide6 | 模块化 MOD 目录、桌面提示气泡与外部信息流联动 | **社区友好的目录清单风格与桌面通知气泡交互方式**。 | 再引入 PySide6 运行时（继续复用现有 `pywebview` + React 最轻）。 |
| **[CodePet](https://github.com/jnMetaCode/codepet)** | Node.js / JS | 绑定开发者真实 Git/任务事件驱动宠物成长与挂件 | **以正向工作流驱动轻度成长**（本项目映射为 K 线训练、研究台账与复盘）。 | 强绑定终端命令行状态的统计方式。 |

---

## 6. 性能红线与可执行开发计划（WBS）

### 6.1 常驻性能红线

- **动态限帧阶梯**：休市或窗体隐藏 `0–1fps` → 静止 `idle` `6fps` → 行情/告警动作 `10–14fps`；响应 `prefers-reduced-motion` 自动停用逐帧播放。
- **零新增高频轮询**：行情与策略告警完全复用现有 `/api/intraday/stream` SSE；市场环境、模拟盘、日程等低频数据仅在连接建立、定时间隔（如 60s）或对应事件到来时拉取。
- **单图纹理上限**：建议单张 Spritesheet 不超过 `2048×2048`，硬限制 `4096×4096`，避免 WebView2 常驻内存持续膨胀。

---

### 6.2 分阶段开发实施计划（M0 – M4）

#### M0 · 契约定义与 Windows 透明窗底座改造（预估 1–2 天）

- **目标**：在不破坏现有悬浮球的基础上，完成原生窗体无裁切透明合成、动态尺寸缩放与页面直达桥接。
- **核心任务**：
  1. 修改 [desktop_watch.py](../backend/app/desktop_watch.py)：
     - 持久化字段新增 `ball_style: "ball" | "pet"`、`pet_id: str`、`pet_scale: float`、`show_quote_pill: bool`、`pet_dnd: bool`（勿打扰）；
     - `_place()` 在 `overlay.mode == "ball"` 且处于桌宠态 + `overlay.composited == True` 时跳过圆形区域裁切；仅在 `composited == False` 降级环境保留圆角矩形；
     - `OverlayBridge` 新增 `watch_fit_pet(width, height)`（气泡展开/收起时平滑调窗）与 `watch_open_route(path, query)`（校验路由白名单后唤起主窗口并导航至 `/monitor`、`/abnormal`、`/event-calendar`、`/paper`、`/kline-training`、`/review`、`/stock-analysis`）。
  2. 修改 [desktop_watch_win.py](../backend/app/desktop_watch_win.py)：确保透明窗体缩放期间重绘不闪烁，正确同步 `RecoveryButton` 位置。
  3. 同步更新 [desktopWatchBridge.ts](../frontend/src/lib/desktopWatchBridge.ts) 类型声明，并补充 [test_desktop_watch.py](../backend/tests/test_desktop_watch.py) 单元测试。
- **验收标准**：桌宠模式窗体可无裁切显示不规则透明内容；`watch_open_route` 与 `watch_open_stock` 均能正常唤起并跳转主界面；老悬浮球功能 100% 回归通过。

#### M1 · 播放器、三路状态机与首套默认桌宠 MVP（预估 3–4 天）

- **目标**：跑通 `Signal → Action Slot + Overlay + Bubble` 架构，上线可替代悬浮球的默认桌宠（支持 Tier 1 全部 5 个核心动作）。
- **核心任务**：
  1. 新建 `frontend/src/custom/desktop-watch/pet/contracts.ts`：定义本文第 2.2 节的 `PetSignal`、`PetActionSlot`、`PetOverlaySpec`、`PetBubbleSpec`、`PetDecision` 与 `PetManifest` Zod/TS 校验。
  2. 新建 `frontend/src/custom/desktop-watch/pet/petStateMachine.ts`：实现优先级仲裁、冷却时间、迟滞防抖（如进入 `bullish` 与退出 `bullish` 阈值错开）及 `fallback` 槽位解析链。
  3. 新建 `frontend/src/custom/desktop-watch/pet/PetRenderer.tsx`：实现 Canvas Spritesheet 限帧播放器，并兼容 `sticker_rig` 静态贴图呼吸/弹跳动效。
  4. 新建 `frontend/src/custom/desktop-watch/pet/PetOverlay.tsx` 与 `PetBubble.tsx`：绘制透明光环、状态角标、脚下迷你自选轮播胶囊与可点击气泡。
  5. 内置 1 套轻量官方默认皮肤（Tier 1 完整 + 常见 Tier 2 槽位），并在 [DesktopWatch.tsx](../frontend/src/custom/desktop-watch/DesktopWatch.tsx) 展开面板顶部提供「悬浮球 / 桌宠」切换开关。
  6. 补充纯前端 Vitest 单测：覆盖状态机优先抢占、迟滞防抖、`fallback` 降级与点击气泡路由构建。
- **验收标准**：开启桌宠模式后，自选涨跌/休市/断线切换动作流畅不抽搐；单击桌宠正常展开 `336px` 自选列表；拖动、透明度、鼠标穿透及托盘开关一切正常。

#### M2 · 量化信号总线全模块联动与规则配置（预估 3–4 天）

- **目标**：接入第 3.1 节全部量化信号源，让桌宠成为真正的桌面信号哨兵。
- **核心任务**：
  1. 新建 `frontend/src/custom/desktop-watch/pet/signalHub.ts`：
     - 复用 SSE `/api/intraday/stream` 消费 `quotes_updated`、`strategy_alert`、`review_progress`；
     - 低频订阅 `/api/abnormal/intraday`、`/api/abnormal/overview`、`/api/regime/latest`、`/api/regime/mainline`、`/api/paper/overview`、`/api/custom/event-calendar`。
  2. 在桌宠展开面板增加「盯盘联动配置」子面板：
     - 切换观察口径（自选组均值 / 重点个股 / 模拟盘账户）；
     - 自定义 `surge / plunge` 涨跌阈值、是否播报全市场异动还是仅自选、以及「专注静默（免气泡）」开关；
     - 配置持久化到桌面偏好或工作区设置。
  3. 打通点击路由闭环：告警/异动/判据到期气泡点击后直达个股详情或对应模块（`/monitor`、`/abnormal`、`/event-calendar`、`/paper`、`/review`）。
- **验收标准**：触发 `/api/alerts/seed` 测试告警后，桌宠在 1 秒内切至 `alert` 并弹出对应气泡，点击气泡能精确拉起主窗口并打开对应股票或监控页。

#### M3 · 桌宠工坊

- **目标**：浏览现有皮肤、逐个试播动作并导入已打包的 ZIP。
- **验收标准**：导入兼容的皮肤包后，工坊显示该角色拥有的动作，支持播放和重播。桌面客户端应用所选角色后，重启可恢复选择。

#### M4 · 研究纪律成长激励与网页端可选复用（可选，预估 2–3 天）

- **目标**：增强长期使用粘性与跨端体验。
- **核心任务**：
  1. 订阅 `/api/custom/kline-training`、`/api/custom/stock-research` 与每日复盘完成事件，在本地记录轻量研究经验并解锁桌宠小挂件（由 `Overlay` 绘制）；
  2. 在主工作台布局层新增可选「网页右下角迷你桌宠开关」，允许纯浏览器用户（非 Windows 桌面打包运行）同样复用同一套 `PetRenderer + SignalHub` 组件。
- **验收标准**：完成一轮 K 线训练后桌宠触发 `cheer` 祝贺并记录本地成长；浏览器模式可按需开启/收起右下角伴随组件，不影响主界面性能。
