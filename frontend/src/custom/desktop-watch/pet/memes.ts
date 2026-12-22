import { CLASSIC_MEMES, GARDEN_ROUTINE_ACTIONS, GARDEN_STOCK_ACTIONS, RALLY_MEMES, TRADING_MEMES,
  type MemeActionSlot, type PetActionSlot, type PetManifest } from './contracts'
import { GARDEN_IDLE_LABELS } from './gardenIdleActions'

export const GARDEN_ROUTINE_GROUP = '花园日常'

export function routineGroupLabel(id: string | undefined) {
  return id === 'tsp-garden-panda' ? GARDEN_ROUTINE_GROUP : '日常待机'
}

export const MEME_GROUPS = [
  { label: '经典梗', slots: CLASSIC_MEMES },
  { label: '盯盘百态', slots: TRADING_MEMES },
  { label: '大涨庆祝', slots: RALLY_MEMES },
  { label: GARDEN_ROUTINE_GROUP, slots: GARDEN_ROUTINE_ACTIONS },
  { label: '2026 A 股梗', slots: GARDEN_STOCK_ACTIONS },
]

export const MEME_LABELS: Record<MemeActionSlot, string> = {
  noodles: '关灯吃面', rooftop: '天台排队', catch_knife: '接飞刀', bicycle: '奥迪变单车',
  breakeven: '回本就销户', icu: '进ICU了', defend_3000: '3000点保卫战', chives: '割不完的韭菜',
  thigh_slap: '拍断大腿', zen: '看破红尘', double_down: '疯狂加仓', missed_rocket: '踏空了！',
  long_wait: '等解套…', forced_hold: '被迫捂股', eat_dirt: '吃土中', find_good_news: '找利好',
  bull_ride: '牛回速归！', count_cash: '数钱数到手抽筋', boss_chair: '格局打开', feast: '今晚加餐',
  stock_god: '股神附体', shopping: '我要消费！', rocket_rise: '火箭起飞！', seaview: '别墅靠海',
}

export const MEME_CAPTIONS: Partial<Record<PetActionSlot, readonly [string, string]>> = {
  thigh_slap: ['卖飞了！', 'Sold too early!'],
  zen: ['功德+1 · 求解套', 'Zen trading'],
  double_down: ['加！加！加！', 'Double Down!'],
  missed_rocket: ['等等我！', 'Wait for me!'],
  long_wait: ['等解套…', 'Old age waiting to break even'],
  forced_hold: ['被迫捂股', 'Forced long-term investor'],
  eat_dirt: ['吃土中', 'Eating dirt'],
  find_good_news: ['找利好', 'Searching for good news'],
  bull_ride: ['牛回速归！', 'The Bull is back!'],
  count_cash: ['数钱数到手抽筋', 'Counting cash'],
  boss_chair: ['格局打开', 'Pattern opened'],
  feast: ['今晚加餐', 'Feast tonight!'],
  stock_god: ['股神附体', 'Stock God'],
  shopping: ['我要消费！', 'Shopping spree!'],
  rocket_rise: ['火箭起飞！ · 涨涨涨！', 'To the moon!'],
  seaview: ['别墅靠海', 'Seaview villa'],
}

const CHARACTER_LABELS: Record<string, Partial<Record<PetActionSlot, string>>> = {
  'tsp-anastasia-ice': { garden_flower: '扶稳冰晶冠', garden_tea: '捧杯喝茶', garden_nap: '抱月枕打盹' },
  'tsp-seaside-sunhat': { garden_flower: '扶好草帽', garden_leaf: '接住海风里的叶子' },
  'tsp-whale-maid': { garden_flower: '理一理蕾丝头饰', garden_clean: '擦亮行情屏' },
  'tsp-lavender-dragon': { garden_flower: '扶好龙角发饰', garden_nap: '抱月枕打盹' },
  'tsp-zhenpan-tiger': {
    opening_watch: '伏击开盘', broken_board: '炸板竖毛', defend_3000: '猫爪守线', noodles: '关灯吃面',
    missed_rocket: '踏空扑影', boss_chair: '涨停盖章', bull_ride: '虎啸翻红', feast: '今晚加餐',
    thigh_slap: '拍断虎腿', stock_god: '虎神附体',
    garden_flower: '巡岗竖耳', garden_water: '尾巴扫落叶', garden_tea: '捧杯闻茶',
    garden_leaf: '拨一拨松果', garden_clean: '拨算盘复盘', garden_nap: '枕尾打盹',
  },
  'tsp-bow-panda': {
    opening_watch: '捧竹等开盘', broken_board: '炸板捂眼', forced_hold: '捂股织围巾', noodles: '关灯吃笋',
    missed_rocket: '眼看它飞', breakeven: '回本松绑', bull_ride: '红盘撒花', feast: '今晚加笋',
    garden_flower: '扶正蝴蝶结', garden_water: '给竹枝打包', garden_tea: '喝桂花竹叶茶',
    garden_leaf: '接住飘带', garden_clean: '合上复盘手账', garden_nap: '抱竹盖毯',
  },
  'tsp-bronze-yak': {
    opening_watch: '踩蹄等开盘', broken_board: '炸板急刹', defend_3000: '牛角守线', noodles: '收盘啃草',
    missed_rocket: '踏空追箭', breakeven: '回本抖灰', bull_ride: '牛回冲锋', feast: '红盘摇铃',
    catch_knife: '牛角拨飞刀', bicycle: '豪车变滑板车', thigh_slap: '卖飞气得跺蹄', eat_dirt: '啃土中',
    garden_flower: '轻晃金铃', garden_water: '把草推进槽', garden_tea: '慢慢嚼草',
    garden_leaf: '尾尖赶蒲公英', garden_clean: '用鼻尖拨算珠', garden_nap: '窝进草垫',
  },
}

export function characterActionLabel(id: string | undefined, slot: PetActionSlot) {
  return id ? CHARACTER_LABELS[id]?.[slot] : undefined
}

export function actionCaption(manifest: PetManifest | undefined, slot: PetActionSlot): readonly [string, string?] | undefined {
  if (GARDEN_ROUTINE_ACTIONS.some(action => action === slot)) return
  const idleMeme = GARDEN_STOCK_ACTIONS.find(action => action === slot)
  if (idleMeme) return [GARDEN_IDLE_LABELS[idleMeme]]
  const label = characterActionLabel(manifest?.id, slot)
  if (label) return [label, MEME_CAPTIONS[slot]?.[1]]
  const caption = MEME_CAPTIONS[slot]
  if (!caption && manifest && Object.hasOwn(CHARACTER_LABELS, manifest.id) && Object.hasOwn(MEME_LABELS, slot)) {
    return [MEME_LABELS[slot as MemeActionSlot]]
  }
  return caption
}

export function usesMarketMemes(manifest: PetManifest | undefined) {
  return Boolean(manifest?.actions.noodles && (manifest.id === 'tsp-garden-panda' || Object.hasOwn(CHARACTER_LABELS, manifest.id)))
}

const RALLY_SEQUENCES = [
  ['bull_ride', 'count_cash'],
  ['boss_chair', 'feast'],
  ['stock_god', 'shopping'],
  ['rocket_rise', 'seaview'],
] as const

export function rallySequence(shanghaiDate: string) {
  const day = Date.parse(`${shanghaiDate}T00:00:00Z`) / 86_400_000
  return RALLY_SEQUENCES[day % RALLY_SEQUENCES.length] ?? RALLY_SEQUENCES[0]
}
