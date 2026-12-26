import { describe, expect, it } from 'vitest'
import { alertSignals, quantToPetSignal } from './signalHub'
import { getWebPetState, resetWebPetState, updateWebPetState } from './webPetStore'

describe('quantToPetSignal & alertSignals(source=quant)', () => {
  it('maps strong buy signal to rocket + bull halo + positive bubble', () => {
    const now = Date.now()
    const sig = quantToPetSignal({
      symbol: '600519.SH',
      name: '贵州茅台',
      action: 'buy',
      strength: 86,
      title: '量化平台放量突破',
      reason: '10日箱体收敛后放量突破前高',
      signalId: 'signal_qw_box_breakout',
    }, now)
    expect(sig.decision.slot).toBe('rocket')
    expect(sig.decision.overlay.halo).toBe('bull')
    expect(sig.decision.overlay.badge).toBe('flame')
    expect(sig.decision.bubble?.level).toBe('positive')
    expect(sig.decision.bubble?.route).toEqual({ kind: 'stock', symbol: '600519.SH' })
    expect(sig.priority).toBe(92)
  })

  it('prioritizes held risk_warn above regular buy signals', () => {
    const now = Date.now()
    const risk = quantToPetSignal({
      symbol: '300750.SZ',
      name: '宁德时代',
      action: 'risk_warn',
      strength: 92,
      held: true,
      title: '高位放量派发预警',
    }, now)
    const buy = quantToPetSignal({
      symbol: '000001.SZ',
      action: 'buy',
      strength: 88,
    }, now)
    expect(risk.decision.slot).toBe('panic')
    expect(risk.decision.overlay.halo).toBe('warn')
    expect(risk.decision.bubble?.level).toBe('danger')
    expect(risk.priority).toBeGreaterThan(buy.priority)
  })

  it('parses source=quant alerts inside alertSignals', () => {
    const now = Date.now()
    const payload = JSON.stringify({
      alerts: [
        {
          source: 'quant',
          type: 'buy',
          symbol: '002594.SZ',
          name: '比亚迪',
          title: '量化活跃缩量回踩',
          message: '近60日涨停3次，守住MA20',
          strength: 82,
          signals: ['signal_qw_active_pullback'],
        },
      ],
    })
    const out = alertSignals(payload, null, now)
    expect(out).toHaveLength(1)
    expect(out[0].decision.slot).toBe('rocket')
    expect(out[0].decision.bubble?.title).toBe('量化活跃缩量回踩')
  })

  it('updates webPetStore state cleanly', () => {
    resetWebPetState()
    expect(getWebPetState().enabled).toBe(true)
    updateWebPetState({ skinId: 'tsp-zhenpan-tiger', globalResident: true, minStrength: 75 })
    expect(getWebPetState().skinId).toBe('tsp-zhenpan-tiger')
    expect(getWebPetState().globalResident).toBe(true)
    expect(getWebPetState().minStrength).toBe(75)
    resetWebPetState()
  })
})
