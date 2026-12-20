import { selectableStrategies, strategyChoiceGroups, strategyOptionLabel, type StrategyChoice } from '@/lib/strategyLibrary'

/** 原生选择框共用分组与归档规则, 不改变各页面已有的策略兼容性筛选。 */
export function StrategyOptions({ strategies, selected = [] }: {
  strategies: readonly StrategyChoice[]
  selected?: readonly string[]
}) {
  const groups = strategyChoiceGroups(selectableStrategies(strategies, selected))
  const optionText = (item: StrategyChoice) =>
    `${strategyOptionLabel(item)}${item.regime_label ? ` · ${item.regime_label}` : ''}`
  return <>{groups.map(group => group.id
    ? <optgroup key={group.id} label={group.name}>{group.items.map(item => (
        <option key={item.id} value={item.id}>{optionText(item)}</option>
      ))}</optgroup>
    : group.items.map(item => <option key={item.id} value={item.id}>{optionText(item)}</option>))}</>
}
