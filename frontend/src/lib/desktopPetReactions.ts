export const GARDEN_REACTIONS = {
  garden_dive: { label: '跳水', line: '哎，又跳水了。' },
  garden_selloff: { label: '砸盘', line: '这波卖单来得够猛。' },
  garden_board_break: { label: '炸板', line: '炸了！刚还封着呢。' },
  garden_board_reseal: { label: '回封', line: '嘿，又封回去了。' },
  garden_v_rebound: { label: 'V 回来', line: '这都能 V 回来？' },
  garden_late_red: { label: '尾盘翻红', line: '赶在收盘前翻红了。' },
  garden_peak_hold: { label: '山顶站岗', line: '山顶风大，我再站会儿。' },
  garden_sold_early: { label: '卖飞', line: '刚卖，它就飞了。' },
} as const

export type GardenReaction = keyof typeof GARDEN_REACTIONS
export const GARDEN_REACTION_SLOTS = Object.keys(GARDEN_REACTIONS) as GardenReaction[]

export function isGardenReaction(value: unknown): value is GardenReaction {
  return typeof value === 'string' && Object.hasOwn(GARDEN_REACTIONS, value)
}
