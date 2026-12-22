# 桌宠角色设计方案

> 本文基于 [desktop-pet-design.md](desktop-pet-design.md) 的动作槽位、叠加层、`fallback` 与资产包约定，记录桌宠设计方案。桌面客户端内置花园熊猫、蝴蝶结熊猫、青铜小牦牛、镇盘虎、安娜丝塔夏、海边少女、鲸鱼女仆和龙娘。
> 文中 `pet.json` 示例是**草案**，`pet.json` 的 schema 尚未实现，字段以 M1 落地的 `PetManifest` 为准。

---

## 0. 三套方案总览

三套方案对应三种制作成本和渲染方式，可以分别验证播放器的三条路径：

| 项目 | A · 招财猫「小盘」 | B · 像素仓鼠「囤囤」 | C · K 线精灵「阿烛」 |
| :--- | :--- | :--- | :--- |
| 定位 | 官方默认皮肤，日常陪伴 | 复古像素风，常驻低占用 | 极简贴纸，零动画门槛 |
| `render_mode` | `spritesheet` | `spritesheet`（像素放大） | `sticker_rig` |
| 槽位覆盖 | Tier 1 + 2 + 3，共 14 个 | Tier 1 + 2，共 11 个 | 仅 Tier 1，5 个 |
| 单帧规格 | `256×256` 手绘 | `64×64` 原生绘制，导出放大 4 倍到 `256×256` | `256×256` 静态单帧 |
| 总帧数 | 90 帧 | 50 帧 | 5 张 |
| 图集 | 3 张分表 | 2 张分表 | 5 张独立 PNG |
| 制作周期（参考） | 手绘 5–7 天 | 像素 3–4 天 | AI 生图 + 修图 0.5–1 天 |
| 建议用途 | M1 内置默认皮肤 | M3 工坊示例包（像素路线） | M1 开发联调占位 + 工坊新手模板 |

### 通用约定（三套都遵守）

1. **红涨绿跌**：按 A 股习惯，`halo: "bull"` 渲染为红色，`halo: "bear"` 渲染为绿色。角色主体**不要大面积使用红色或绿色**，否则会和叠加层光环混淆。腮红、小配饰可以用。
2. **不画文字和数字**：`+5.2%`、`涨停`、`Zzz` 等全部交给叠加层和气泡。
3. **对齐规则**：脚底线 `y ≈ 235px`，四周留 `12%` 安全边距，外缘 `2px` 柔和描边（像素风例外，见方案 B）。
4. **窗体尺寸**：桌宠窗体按 `128×148` 设计，上方 `128×128` 是角色，下方 `20px` 给迷你行情胶囊。气泡弹出时由 `watch_fit_pet` 向上扩窗。
5. **锚点**（以 `256×256` 帧坐标表示）：
   - `bubble`：气泡尾巴指向的位置，一般在头顶正上方；
   - `badge`：状态角标位置，一般在头部右上角，不能压住眼睛；
   - `ground`：脚底中心点，用于对齐胶囊和拖拽落点。
6. **陪伴语料**（`ui.poke` 随机短句）：只讲纪律、休息和情绪陪伴，不出现任何买卖建议或收益承诺。

---

## A · 招财猫「小盘」（官方默认，完整 14 槽）

### A.1 人设

- 一只橘白相间的招财猫，脖子上挂一个小铜铃。名字取「盯盘」和「小盘股」的双关。
- 性格：乐观、稳重，涨了不飘，跌了会安慰人，偶尔提醒你按计划交易。
- 铜铃是标志道具：`alert` 时摇铃，`sleep` 时铃铛垂下。

### A.2 造型规格

| 项 | 规格 |
| :--- | :--- |
| 比例 | Q 版 2.5 头身，头部约占身高 55% |
| 识别轮廓 | 一只抬起的招财爪 + 竖起的尾巴，缩到 `62×62` 也能认出来 |
| 主色 | 奶白 `#FFF6E8`（身体）、橘斑 `#F2A65A`（耳朵、背部、尾巴） |
| 点缀色 | 铃铛金 `#E8B730`、粉色肉垫与腮红 `#F6B8B8` |
| 描边 | 暖棕 `#5A3E2B`，`2px` |
| 视角 | 正面略偏 3/4，所有动作保持同一视角 |
| 锚点 | `bubble (128, 18)`、`badge (196, 44)`、`ground (128, 235)` |

### A.3 动作表

| 槽位 | 画面描述 | 帧 / FPS / 循环 |
| :--- | :--- | :--- |
| `idle` | 端坐，尾巴左右慢摆，第 4 帧眨眼 | 6 / 6 / 循环 |
| `bullish` | 双爪举起做招财手势，眼睛弯成月牙，身体微微跳起 | 8 / 10 / 循环 |
| `bearish` | 耳朵向后压，抱住自己的尾巴，嘴型叹气 | 8 / 8 / 循环 |
| `alert` | 站起来，一只爪摇铃铛，耳朵竖直，头顶留空给气泡；末帧停住 | 6 / 12 / 不循环 |
| `sleep` | 蜷成一团，尾巴盖住鼻子，身体随呼吸起伏 | 4 / 4 / 循环 |
| `rocket` | 戴上小墨镜，双爪举元宝向上跳 | 8 / 14 / 不循环 |
| `panic` | 全身毛炸开，双爪捂眼，额头一滴汗 | 8 / 12 / 不循环 |
| `busy` | 举小望远镜左右扫视 | 6 / 8 / 循环 |
| `study` | 戴圆框眼镜，翻一本小本子，偶尔点头 | 6 / 6 / 循环 |
| `poke` | 被摸头后眯眼，耳朵压平，尾巴快速摇 | 6 / 12 / 不循环 |
| `drag` | 被拎住后颈，四爪悬空缩起，尾巴下垂轻晃 | 4 / 8 / 循环 |
| `cheer` | 原地转一圈，撒出金色纸屑（纸屑不超出安全边距） | 8 / 12 / 不循环 |
| `tea` | 双爪捧小茶杯，低头吹气 | 6 / 6 / 循环 |
| `think` | 歪头，一只爪托腮，尾尖卷成问号形状 | 6 / 6 / 循环 |

### A.4 图集排布

每张分表 8 列，每行一个动作，帧数不足 8 的行右侧留透明：

| 文件 | 内容 | 尺寸 |
| :--- | :--- | :--- |
| `sprite.png` | Tier 1：`idle` `bullish` `bearish` `alert` `sleep` | `2048×1280`（5 行） |
| `sprite_ext.png` | Tier 2：`rocket` `panic` `busy` `study` `poke` `drag` | `2048×1536`（6 行） |
| `sprite_fun.png` | Tier 3：`cheer` `tea` `think` | `2048×768`（3 行） |

三张都在 `2048×2048` 推荐上限内。

### A.5 陪伴语料（节选）

- 「按计划来，别追高喵。」
- 「止损是朋友，不是敌人。」
- 「喝口水，眼睛离开屏幕 20 秒。」
- 「今天也认真复盘了吗？」

### A.6 AI 生图提示词

```text
Character sheet of a chibi lucky cat (maneki-neko) mascot, orange and cream white fur,
small golden bell collar, 2.5 head-to-body ratio, front 3/4 view, soft cel shading,
warm brown 2px outline, consistent design across all poses,
poses: sitting idle, both paws raised happily, sad hugging own tail, standing ringing bell,
curled up sleeping, wearing tiny sunglasses jumping, fur puffed covering eyes in panic,
holding small telescope, reading notebook with round glasses, being petted with eyes closed,
lifted by the scruff with paws dangling, spinning with golden confetti, holding tea cup, tilting head thinking,
each pose in its own cell, solid pure green background (#00FF00), no text, no numbers, no glow, no halo
```

### A.7 `pet.json` 草案

```json
{
  "id": "official-lucky-cat",
  "name": "招财猫·小盘",
  "version": "1.0.0",
  "render_mode": "spritesheet",
  "frame": { "width": 256, "height": 256 },
  "anchors": { "bubble": [128, 18], "badge": [196, 44], "ground": [128, 235] },
  "sheets": {
    "core": { "file": "sprite.png", "cols": 8 },
    "ext": { "file": "sprite_ext.png", "cols": 8 },
    "fun": { "file": "sprite_fun.png", "cols": 8 }
  },
  "actions": {
    "idle":    { "sheet": "core", "row": 0, "frames": 6, "fps": 6,  "loop": true },
    "bullish": { "sheet": "core", "row": 1, "frames": 8, "fps": 10, "loop": true },
    "bearish": { "sheet": "core", "row": 2, "frames": 8, "fps": 8,  "loop": true },
    "alert":   { "sheet": "core", "row": 3, "frames": 6, "fps": 12, "loop": false },
    "sleep":   { "sheet": "core", "row": 4, "frames": 4, "fps": 4,  "loop": true },
    "rocket":  { "sheet": "ext",  "row": 0, "frames": 8, "fps": 14, "loop": false },
    "panic":   { "sheet": "ext",  "row": 1, "frames": 8, "fps": 12, "loop": false },
    "busy":    { "sheet": "ext",  "row": 2, "frames": 6, "fps": 8,  "loop": true },
    "study":   { "sheet": "ext",  "row": 3, "frames": 6, "fps": 6,  "loop": true },
    "poke":    { "sheet": "ext",  "row": 4, "frames": 6, "fps": 12, "loop": false },
    "drag":    { "sheet": "ext",  "row": 5, "frames": 4, "fps": 8,  "loop": true },
    "cheer":   { "sheet": "fun",  "row": 0, "frames": 8, "fps": 12, "loop": false },
    "tea":     { "sheet": "fun",  "row": 1, "frames": 6, "fps": 6,  "loop": true },
    "think":   { "sheet": "fun",  "row": 2, "frames": 6, "fps": 6,  "loop": true }
  },
  "phrases": ["按计划来，别追高喵。", "止损是朋友，不是敌人。", "喝口水，眼睛离开屏幕 20 秒。"]
}
```

---

## B · 像素仓鼠「囤囤」（像素风，11 槽）

### B.1 人设

- 一只爱囤瓜子的仓鼠。「囤」对应长期持有和研究积累，和 K 线训练、研究台账的成长线契合。
- 性格：憨厚、认真，情绪全写在腮帮子上：开心时塞满瓜子，紧张时腮帮瘪下去。
- 标志道具：一颗大瓜子，可以抱着、举着、当枕头。

### B.2 造型规格

| 项 | 规格 |
| :--- | :--- |
| 原生网格 | `64×64`，角色主体约 `40×44` 像素，脚底线 `y = 59`（放大后约 `236`） |
| 调色板 | 限 16 色：浅棕 `#E0B483`、奶白 `#FFF1DC`、深棕描边 `#3B2A20`、瓜子灰 `#6B6B6B` 等 |
| 描边 | 原生 `1px` 深色外描边，放大后为 `4px`。这是像素风对「2px 描边」规则的例外，深浅背景下都清晰 |
| 导出 | 用最近邻插值放大 4 倍到 `256×256`，不能用平滑缩放 |
| 渲染要求 | 播放器需关闭图像平滑（Canvas `imageSmoothingEnabled = false`）。建议在 `pet.json` 增加 `"pixel_art": true`（新字段提案，需在 M1 契约中确认） |
| 锚点 | `bubble (128, 40)`、`badge (184, 60)`、`ground (128, 236)` |

### B.3 动作表

像素风帧数和 FPS 都比方案 A 低，常驻时 CPU 和内存占用更小。

| 槽位 | 画面描述 | 帧 / FPS / 循环 |
| :--- | :--- | :--- |
| `idle` | 坐着抱瓜子，鼻子抽动，第 3 帧眨眼 | 4 / 6 / 循环 |
| `bullish` | 把瓜子塞进腮帮，腮帮鼓起，原地小跳 | 6 / 8 / 循环 |
| `bearish` | 腮帮瘪下，瓜子掉在脚边，低头 | 6 / 6 / 循环 |
| `alert` | 后腿站立，耳朵竖起，两只前爪举过头顶 | 4 / 10 / 不循环 |
| `sleep` | 把大瓜子当枕头侧躺，肚子起伏 | 4 / 3 / 循环 |
| `rocket` | 站在大瓜子上像冲浪一样向上冲 | 6 / 12 / 不循环 |
| `panic` | 原地转圈乱跑，最后抱头缩成球 | 6 / 12 / 不循环 |
| `busy` | 快速啃瓜子，碎壳飞出 | 4 / 10 / 循环 |
| `study` | 趴在一本像素小书上，前爪翻页 | 4 / 5 / 循环 |
| `poke` | 被戳后整只弹起，落地后眯眼 | 4 / 10 / 不循环 |
| `drag` | 被拎起后四肢摆动 | 2 / 6 / 循环 |

未画的 Tier 3 槽位按设计文档自动回退：`cheer → bullish`、`tea → sleep`、`think → idle`。

### B.4 图集排布

| 文件 | 内容 | 尺寸（放大后） |
| :--- | :--- | :--- |
| `sprite.png` | Tier 1 共 5 行，每行 6 列 | `1536×1280` |
| `sprite_ext.png` | Tier 2 共 6 行，每行 6 列 | `1536×1536` |

### B.5 陪伴语料（节选）

- 「好股票要慢慢囤，好习惯也是。」
- 「先记下来，明天复盘再看。」
- 「休息一下，瓜子分你一颗。」

### B.6 制作建议

AI 生图很难保持像素网格和调色板一致。建议用 AI 只出概念图，在 Aseprite 等像素工具里按 `64×64` 网格手绘逐帧，再统一导出。

```text
Concept art of a pixel art hamster mascot, 64x64 sprite, chubby round body, light brown and cream fur,
big cheek pouches, holding an oversized sunflower seed, 16 color palette, 1px dark outline,
front view, retro game sprite style, plain white background, no text, no numbers
```

### B.7 `pet.json` 草案（节选）

```json
{
  "id": "pixel-hamster",
  "name": "像素仓鼠·囤囤",
  "version": "1.0.0",
  "render_mode": "spritesheet",
  "pixel_art": true,
  "frame": { "width": 256, "height": 256 },
  "anchors": { "bubble": [128, 40], "badge": [184, 60], "ground": [128, 236] },
  "sheets": {
    "core": { "file": "sprite.png", "cols": 6 },
    "ext": { "file": "sprite_ext.png", "cols": 6 }
  },
  "actions": {
    "idle":  { "sheet": "core", "row": 0, "frames": 4, "fps": 6, "loop": true },
    "sleep": { "sheet": "core", "row": 4, "frames": 4, "fps": 3, "loop": true },
    "drag":  { "sheet": "ext",  "row": 5, "frames": 2, "fps": 6, "loop": true }
  }
}
```

---

## C · K 线精灵「阿烛」（贴纸模式，5 张静态图）

### C.1 人设

- 一根成了精的 K 线蜡烛：身体是实体，头顶的呆毛是上影线，两只小脚是下影线。和产品主题直接对应，适合作为 TSP 的品牌形象。
- 性格：话少、冷静，像一个安静的盯盘搭档。
- **身体保持米白中性色**。涨跌的红绿全部由叠加层光环提供，角色本身只负责表情和姿态。这套皮肤用来演示「美术与业务解耦」：同一张 `bullish` 图，光环红色时是上涨，换成金色时就是策略命中。

### C.2 造型规格

| 项 | 规格 |
| :--- | :--- |
| 轮廓 | 竖长圆角矩形身体（约占帧高 60%），头顶一根细呆毛，底部两根细短腿 |
| 五官 | 两颗豆豆眼 + 一张小嘴，表情只靠眼睛和嘴变化 |
| 主色 | 米白 `#F7F3EA`、浅灰阴影 `#D9D4C7` |
| 描边 | 深灰 `#2E2E2E`，`2px` |
| 小尺寸适配 | 轮廓简单，缩到 `62×62` 仍可辨认，可选作为「经典悬浮球」模式下的图标 |
| 锚点 | `bubble (128, 30)`、`badge (176, 56)`、`ground (128, 235)` |

### C.3 五张静态图

`sticker_rig` 模式下每张图只有 1 帧，动效由播放器自动叠加。下表「自动动效」一列是对播放器的建议映射，需要在 M1 实现时确认：

| 文件 | 姿态 | 建议的自动动效 |
| :--- | :--- | :--- |
| `idle.png` | 站直，豆豆眼平视，双手自然垂下 | 缓慢呼吸缩放（约 2% 幅度，3 秒一个周期） |
| `bullish.png` | 双手举高，眼睛弯成 `^ ^`，呆毛翘起 | 上下弹跳 |
| `bearish.png` | 身体微弯，呆毛耷拉，眼睛向下 | 轻微下沉 + 压扁 |
| `alert.png` | 一只手指向头顶，眼睛睁大，呆毛竖直 | 左右快速抖动 2–3 次后停住 |
| `sleep.png` | 侧躺，眼睛闭成两条线 | 极慢呼吸，叠加层绘制 `Zzz` |

其余 9 个槽位全部按设计文档的 `fallback` 回退到这 5 张图。

### C.4 AI 生图提示词

```text
Cute minimalist mascot of a candlestick chart candle character, tall rounded rectangle body,
off-white color with light gray shading, a thin antenna hair on top like a wick,
two tiny thin legs at the bottom, simple dot eyes and small mouth, 2px dark gray outline,
flat vector sticker style, front view, single pose: [standing calmly / both arms raised happily /
drooping sad / pointing upward surprised / lying down sleeping],
solid pure white background, no red, no green, no text, no numbers, no glow
```

每次只生成一个姿态，并固定种子或使用参考图，保证 5 张图的造型一致。

### C.5 `pet.json` 草案

```json
{
  "id": "kline-candle",
  "name": "K线精灵·阿烛",
  "version": "1.0.0",
  "render_mode": "sticker_rig",
  "frame": { "width": 256, "height": 256 },
  "anchors": { "bubble": [128, 30], "badge": [176, 56], "ground": [128, 235] },
  "actions": {
    "idle":    { "file": "idle.png",    "frames": 1 },
    "bullish": { "file": "bullish.png", "frames": 1 },
    "bearish": { "file": "bearish.png", "frames": 1 },
    "alert":   { "file": "alert.png",   "frames": 1 },
    "sleep":   { "file": "sleep.png",   "frames": 1 }
  },
  "phrases": ["看到了。", "按计划。", "该休息了。"]
}
```

---

## 4. 落地顺序建议

1. **M1 开发联调先用 C**：5 张静态图半天到一天就能出齐，可以先打通 `sticker_rig`、叠加层光环、角标锚点和气泡定位，不必等美术。
2. **M1 默认皮肤用 A**：先交付 Tier 1 的 5 个动作，再补 `rocket`、`panic`、`drag` 这三个最常被触发的 Tier 2 动作，其余按 `fallback` 先回退，后续迭代补齐。
3. **M3 工坊示例包用 B**：演示像素路线和只画部分槽位时的回退效果。开工前需要先确认播放器是否支持 `pixel_art`（关闭平滑缩放）。

### 需要在 M1 契约中确认的点

- `pet.json` 中 `sheets`、`anchors`、`phrases` 的字段命名与结构；
- 是否增加 `pixel_art` 字段；
- `sticker_rig` 各槽位对应的自动动效（呼吸、弹跳、下沉、抖动）。

---

## D · 青铜小牦牛

奶白色圆身、墨蓝短角、哑金铃铛。正面略偏三分之四侧，粗轮廓缩到 64 px 仍能辨认。角色用偏暖的中性色，红绿光环留给行情。

| 动作 | 表现 |
| --- | --- |
| 待机 | 站稳、轻眨眼，铃铛微晃 |
| 偏强 | 抬头踏一下，红色光环轻亮 |
| 偏弱 | 低头站稳，绿色光环缓慢淡入 |
| 告警 | 耳朵竖起，摇铃一次，配琥珀角标 |
| 休市 | 卧下闭眼，铃铛停止摆动 |

守线的内置皮肤使用六格透明 PNG，包含五种盯盘姿态和双击眨眼。急涨急跌复用核心姿态，气泡和行情胶囊由工作台绘制。

## E · 银蓝翠鸟「听汐」

银蓝羽冠、米白胸羽和短银色栖架，强调喙和羽冠的剪影。整体偏冷，在深浅桌面都能辨认。角色动作集中在头部和翅膀，站位稳定，适合多屏盯盘。

| 动作 | 表现 |
| --- | --- |
| 待机 | 栖在原位，偶尔小幅转头 |
| 偏强 | 微抬翼尖，随红光环提示 |
| 偏弱 | 收翼贴稳，随绿光环提示 |
| 告警 | 快速侧头，用琥珀角标提示到价或策略命中 |
| 休市 | 缩颈收翼，保持静态 |

适合长时常驻和复盘。默认安静，日程和复盘使用时钟或书页角标。首版同样可由五张透明 PNG 开始，测试约 128 px 常用体积下的可读性。角色图中不画文字、数值或市场图例。

## F · 镇盘虎

柿橙色虎纹、奶白腮毛和墨蓝绳结。待机时抱臂半眯眼，偏强时抬头，偏弱时蹲稳，收到告警时竖耳，休市后蜷睡，双击时眨眼。

守线和镇盘的内置透明贴图由各自概念稿生成。红涨、绿跌和琥珀色预警由应用按信号叠加。

## G · 花园熊猫

嫩芽、粉色小花和细长的奶白肚皮构成角色轮廓。待机时坐在小凳上托腮，偏强时举爪轻跳，偏弱时抱住小铲，提醒时手持郁金香指向一旁，休市时抱着叶枕睡觉，双击时合爪眯眼笑。

在「桌宠工坊 → 切换桌宠」试穿花园熊猫，在「动作预览 → 常用」可播放待机、喝杯竹叶茶和关灯吃面。三个动作各有四帧，使用同一套角色比例、木凳、花饰和接地基准。关灯吃面用拉绳、面碗和筷子表现情节，角色在画面中保持与待机时相同的尺寸。[三动作样片图集](../backend/app/custom/desktop_pets/builtins/tsp-garden-panda/garden-panda-sample-v1.png)

其余 43 个动作采用同一版角色造型，按基础动作、经典梗、盯盘百态、大涨庆祝、股市日常和花园日常整理为 v2 图集。每帧为 256 × 256 px，脚、坐凳或轮胎落在距格顶约 239 px 的同一条接地线上。车、椅子和手持道具按动作需求变化。打开工坊的「全部」可以查看完整的 46 个动作。[花园熊猫皮肤清单](../backend/app/custom/desktop_pets/builtins/tsp-garden-panda/pet.json)

「动作预览 → 行情表情」提供跳水、砸盘、炸板、回封、V 回来、尾盘翻红、山顶站岗和卖飞。每段四帧，台词由播放器绘制成气泡。加上这八段，花园熊猫共有 54 个动作。[监控联动说明](desktop-pet-design.md#花园熊猫行情表情)

样片由内置 ImageGen 生成。输入依次为原待机图集、花园日常图集和经典梗图集。成品将前三行动作按每帧 256 × 256 px 打包。

<details>
<summary>样片生成提示词</summary>

```text
Use case: identity-preserve. Create one production sprite atlas for the original Flower Garden Panda in the desktop pet workshop. Transparent RGBA square canvas. Image 1 is the identity and drawing reference: top-left panda seated on a small golden wood stool is the precise master. Image 2 top row and Image 3 top row are action references only, for sipping tea and switching the light off to eat noodles.

Exactly 16 evenly centered cells on an invisible 4-column by 4-row grid, with generous transparent gutters and no separator lines. Every cell uses the same stool contact line, character centerline, viewpoint, and character size. Maintain the master's slender seated torso, dark cocoa arms and legs, cream belly, asymmetric dark eye patches, warm pink cheeks, two leaves plus pink five-petal blossom at the same spot, thin hand-drawn cocoa contour and subtle warm paper texture. Keep the same face shape, eye spacing, head scale, stool and paws throughout. Full-body character in every cell. Keep each sprite within the inner 80% of its own cell, especially bowls and steam. No text, outlines around the cells, floor or background, scenery or lighting vignette.

Row 1 left to right: four very similar idle frames on the stool, both paws cupping the cheeks, eyes open, half blink, blink, eyes open. Row 2: same panda on the same stool, both paws holding a small pale green teacup, lift it to the nose, close eyes and sip, lower the cup with a small curl of steam. Row 3: same seated panda with round cream noodle bowl and chopsticks, reaching one paw toward a tiny hanging pull switch just beside its head, then lifting noodles, eating with a small tear, and slurping with eyes closed. Imply the light switch with a tiny pull-cord and restrained localized glow in the first cell. Keep the panda as large as in idle, and leave out the desk, monitor and room. Row 4 is a repeat of the quiet idle on the identical stool in four cells, to keep the atlas balanced. Clear alpha between characters and props. Deliver the image only.
```

</details>

## H · 蝴蝶结熊猫

奶油白与可可棕配色，左耳戴粉色蝴蝶结，右爪持一节系粉带的绿色竹枝。六个透明贴图对应待机、行情偏强、行情偏弱、告警、休市和双击摸头，使用既有播放器和信号联动。

在 Windows 客户端打开「桌宠工坊 → 切换桌宠」，找到「蝴蝶结熊猫」并点击「切换」。点「试穿」可预览角色和模拟信号。
