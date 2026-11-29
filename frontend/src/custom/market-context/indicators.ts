import { chanDrawings } from '@/lib/chan-indicator'
import type { OHLC } from '@/lib/chart-types'
import type { ChartIndicatorDefinition, IndicatorDrawing, IndicatorResult } from '@/lib/custom-chart-indicators'

export const MAIN_INDICATORS = ['MA', 'EMA', 'BOLL', 'SAR', '缠论'] as const
export const SUB_INDICATORS = ['VOL', 'MACD', 'KDJ', 'RSI', 'RSI14', 'WR', 'BIAS', 'CCI', 'DMI', 'OBV',
  'ROC', 'MTM', 'PSY', 'VR', 'TRIX', 'BRAR', 'WAD'] as const

export type MainIndicator = typeof MAIN_INDICATORS[number]
export type SubIndicator = typeof SUB_INDICATORS[number]

const FORMULAS: Partial<Record<MainIndicator | SubIndicator, string>> = {
  EMA: 'EMA5:EMA(C,5),COLORGRAY; EMA10:EMA(C,10),COLORYELLOW; EMA20:EMA(C,20),COLORMAGENTA; EMA60:EMA(C,60),COLORBLUE;',
  RSI14: 'LC:=REF(C,1); RSI14:SMA(MAX(C-LC,0),14,1)/SMA(ABS(C-LC),14,1)*100,COLORYELLOW;',
  WR: 'WR10:(HHV(H,10)-C)/(HHV(H,10)-LLV(L,10))*100,COLORYELLOW; WR6:(HHV(H,6)-C)/(HHV(H,6)-LLV(L,6))*100,COLORBLUE;',
  BIAS: 'BIAS6:(C/MA(C,6)-1)*100,COLORYELLOW; BIAS12:(C/MA(C,12)-1)*100,COLORBLUE; BIAS24:(C/MA(C,24)-1)*100,COLORMAGENTA;',
  CCI: 'TYP:=(H+L+C)/3; CCI:(TYP-MA(TYP,14))/(0.015*AVEDEV(TYP,14)),COLORYELLOW;',
  DMI: 'LC:=REF(C,1); TR0:=MAX(H-L,MAX(ABS(H-LC),ABS(L-LC))); MTR:=SUM(TR0,14); HD:=H-REF(H,1); LD:=REF(L,1)-L; PDI:SUM(IF(HD>0 AND HD>LD,HD,0),14)/MTR*100,COLORYELLOW; MDI:SUM(IF(LD>0 AND LD>HD,LD,0),14)/MTR*100,COLORBLUE; ADX:MA(ABS(PDI-MDI)/(PDI+MDI)*100,6),COLORMAGENTA; ADXR:(ADX+REF(ADX,6))/2,COLORGRAY;',
  OBV: 'LC:=REF(C,1); OBV:SUM(IF(C>LC,V,IF(C<LC,-V,0)),0),COLORYELLOW; MAOBV:MA(OBV,30),COLORBLUE;',
  ROC: 'ROC:(C/REF(C,12)-1)*100,COLORYELLOW; MAROC:MA(ROC,6),COLORBLUE;',
  MTM: 'MTM:C-REF(C,12),COLORYELLOW; MAMTM:MA(MTM,6),COLORBLUE;',
  PSY: 'PSY:COUNT(C>REF(C,1),12)/12*100,COLORYELLOW; PSYMA:MA(PSY,6),COLORBLUE;',
  VR: 'LC:=REF(C,1); UPV:=SUM(IF(C>LC,V,0),26); DNV:=SUM(IF(C<LC,V,0),26); FLATV:=SUM(IF(C=LC,V,0),26); VR:(UPV+FLATV/2)/(DNV+FLATV/2)*100,COLORYELLOW; MAVR:MA(VR,6),COLORBLUE;',
  TRIX: 'TR:=EMA(EMA(EMA(C,12),12),12); TRIX:(TR/REF(TR,1)-1)*100,COLORYELLOW; MATRIX:MA(TRIX,20),COLORBLUE;',
  BRAR: 'LC:=REF(C,1); BR:SUM(MAX(0,H-LC),26)/SUM(MAX(0,LC-L),26)*100,COLORYELLOW; AR:SUM(H-O,26)/SUM(O-L,26)*100,COLORBLUE;',
  WAD: 'LC:=REF(C,1); WAD:SUM(IF(C>LC,C-MIN(L,LC),IF(C<LC,C-MAX(H,LC),0)),0),COLORYELLOW; MAWAD:MA(WAD,30),COLORBLUE;',
}

export function formula(name: MainIndicator | SubIndicator): ChartIndicatorDefinition | undefined {
  const source = FORMULAS[name]
  if (!source) return undefined
  return { id: `market-${name.toLowerCase()}`, name, pane: name === 'EMA' ? 'main' : 'sub',
    format: name === 'EMA' ? 'price' : 'number', precision: 2, reset_daily: false, syntax: 'tdx',
    source, parameters: [], outputs: [] }
}

function sar(rows: OHLC[]): IndicatorDrawing[] {
  if (rows.length < 2) return []
  let rising = rows[1].close >= rows[0].close
  let value = rising ? Math.min(rows[0].low, rows[1].low) : Math.max(rows[0].high, rows[1].high)
  let extreme = rising ? Math.max(rows[0].high, rows[1].high) : Math.min(rows[0].low, rows[1].low)
  let acceleration = 0.02
  const points: IndicatorDrawing['points'] = [{ time: rows[1].date, value, color: rising ? '#ef4444' : '#16a34a' }]
  for (let i = 2; i < rows.length; i++) {
    const bar = rows[i], previous = rows[i - 1], older = rows[i - 2]
    value += acceleration * (extreme - value)
    value = rising ? Math.min(value, previous.low, older.low) : Math.max(value, previous.high, older.high)
    if (rising ? bar.low < value : bar.high > value) {
      rising = !rising
      value = rising ? Math.min(extreme, bar.low) : Math.max(extreme, bar.high)
      extreme = rising ? bar.high : bar.low
      acceleration = 0.02
    } else if (rising ? bar.high > extreme : bar.low < extreme) {
      extreme = rising ? bar.high : bar.low
      acceleration = Math.min(0.20, acceleration + 0.02)
    }
    points.push({ time: bar.date, value, color: rising ? '#ef4444' : '#16a34a' })
  }
  return [{ kind: 'circles', color: '#3b82f6', points }]
}

export function overlays(name: MainIndicator, rows: OHLC[]): IndicatorResult[] {
  if (name !== 'SAR' && name !== '缠论') return []
  return [{ id: name === 'SAR' ? 'market-sar' : 'market-chan', name, pane: 'main', format: 'price',
    precision: 2, reset_daily: false, outputs: [], drawings: name === 'SAR' ? sar(rows) : chanDrawings(rows) }]
}
