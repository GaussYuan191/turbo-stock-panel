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

## 3. 【独立专题 / 内置教程核心参考】目前桌宠系统可用信号与美术动作对照表

> **说明**：本节内容将直接作为工作台内置 **「桌宠工坊制作教程」** 的官方参考章节，供画师、AI 生图创作者和开发者在制作美术素材前精确对齐“系统能触发哪些信号 → 美术要画哪些动作 → 哪些效果由代码叠加”。

### 3.1 系统全部可用信号全景表（Signal → 动作 + 叠加层 + 气泡路由）

以下信号全部基于本项目已存在的后端接口与 SSE 事件整理：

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

---

### 3.2 给美术/AI 生图用户的「动作素材制作清单」（教程直接内嵌此表）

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

## 4. 形象自定义与「桌宠工坊」内置教程设计

在「设置 / 外观 → 桌宠工坊」中嵌入交互式教程与本地打包工作流，降低创作门槛：

### 4.1 资产包标准结构（`.zip` 或 `data/desktop_pets/<pet_id>/`）

```text
my-pet-pack.zip
├── pet.json           # 清单：网格宽高、render_mode、actions 映射（支持分表 sheet）、锚点与语料
├── sprite.png         # 核心动作图集（RGBA 透明底）；追加 Tier 2/3 时可独立放 rocket.png 等分表
├── avatar.png         # 128×128 皮肤封面图
└── README.md          # 可选：作者、版本与素材声明
```

### 4.2 工作台内置教程页面（4 步闭环）

1. **Step 1 · 看懂信号与动作清单**：页内直接展示 **第 3 节「可用信号表」与「Tier 1–3 美术清单」**，支持勾选自己准备画的动作（最少 5 个），实时预览该皮肤能响应哪些工作台事件。
2. **Step 2 · 下载模板与复制 AI Prompt**：
   - 一键下载带脚底基准线、中心十字线与安全框的 `256×256` 网格参考图（SVG / PNG）；
   - 一键复制针对主流 AI 生图工具的**「同一角色多动作四视图/序列帧提示词模板」**（约束正面/微侧视角、纯绿/纯白易抠背景、Q 版/像素风一致造型）。
3. **Step 3 · 本地画布试穿与自动校准**（纯前端 Canvas 完成，不上传外部服务器）：
   - 拖入 PNG → 自动按 `rows × cols` 切分预览；
   - 提供「纯白 / 深灰 / 桌面壁纸」三种背景切换，检验抠图边缘白边；
   - 内置简易容差去纯色背景（一键抠除白/绿底）与单帧 `offsetX / offsetY` 居中对齐按钮；
   - 可点击「动作测试台」直接模拟触发 `quote.limit_up` / `alert.strategy_entry` / `session.lunch_break` 等真实信号，现场验证动作 + Overlay + 气泡效果。
4. **Step 4 · 自动体检并导入工作台**：
   - 检查单图尺寸上限（推荐 `<= 2048×2048`，硬上限 `4096×4096`）、Alpha 通道完整性、`idle` 根兜底与 `fallback` 无环；
   - 通过后点击「导出 .zip」或「直接安装到本地」，通过 [import_center.py](../backend/app/api/import_center.py#L36-L185) 落盘至 `data/desktop_pets/<pet_id>/`。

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

#### M3 · 桌宠工坊（内置制作教程 + 校准打包 + 皮肤导入）（预估 3–5 天）

- **目标**：让用户能够对照文档教程在工作台内自主制作、预览、校准并导入自定义桌宠 `.zip`。
- **核心任务**：
  1. 后端新建 `backend/app/custom/desktop_pets/`：
     - 扫描内置皮肤与 `data/desktop_pets/` 已安装皮肤；
     - 提供 `/api/custom/desktop-pets`（列表/启用/卸载）与静态资源安全读取路由（严格防范路径穿越）；
     - 扩展 [import_center.py](../backend/app/api/import_center.py) 支持识别与导入 `desktop_pet` `.zip` 资源包，校验清单 schema、贴图尺寸与扩展名白名单，并编写后端 pytest 测试。
  2. 前端新建「桌宠工坊」页面（从「设置 → 外观 / 桌宠」进入）：
     - 内置第 3 节的**可用信号全景表**与**Tier 1–3 美术动作对照表**；
     - 提供网格参考图下载与可复制 AI 生图提示词；
     - 提供本地 Canvas 试穿编辑器（三色背景预览、简易抠图去底、网格偏移微调、全信号动作测试台、一键导出规范 `.zip` 或本地直装）。
- **验收标准**：用户按工坊教程拖入 5 张静态 PNG 或一张 Spritesheet PNG，经测试台逐动作试播后，可一键打包并切换生效，重启应用后皮肤持久化保留。

#### M4 · 研究纪律成长激励与网页端可选复用（可选，预估 2–3 天）

- **目标**：增强长期使用粘性与跨端体验。
- **核心任务**：
  1. 订阅 `/api/custom/kline-training`、`/api/custom/stock-research` 与每日复盘完成事件，在本地记录轻量研究经验并解锁桌宠小挂件（由 `Overlay` 绘制）；
  2. 在主工作台布局层新增可选「网页右下角迷你桌宠开关」，允许纯浏览器用户（非 Windows 桌面打包运行）同样复用同一套 `PetRenderer + SignalHub` 组件。
- **验收标准**：完成一轮 K 线训练后桌宠触发 `cheer` 祝贺并记录本地成长；浏览器模式可按需开启/收起右下角伴随组件，不影响主界面性能。
