import React from 'react'

function fmtTime(ts) {
  if (!ts) return ''
  const s = String(ts)
  return s.includes('T') ? s.split('T')[1].slice(0, 5) : s.slice(0, 5)
}

export function BarSparkChart({
  title,
  items,
  valueKey,
  unit,
  color = '#38bdf8',
  activeIndex = null,
  peakIndex = null,
  onSelect = null,
  height = 54,
  emptyText = 'No data available',
}) {
  if (!items || !items.length) {
    return (
      <div className="chart-box">
        <div className="chart-title">{title}</div>
        <div className="note" style={{ margin: '4px 0 0' }}>{emptyText}</div>
      </div>
    )
  }

  const maxVal = Math.max(...items.map((d) => Number(d[valueKey] || 0)), 0)
  const safeMax = maxVal > 0 ? maxVal : 1
  const firstLabel = fmtTime(items[0].timestamp || items[0].time)
  const lastLabel = fmtTime(items[items.length - 1].timestamp || items[items.length - 1].time)

  return (
    <div className="chart-box">
      <div className="chart-header">
        <span className="chart-title">{title}</span>
        <span className="chart-meta">
          max {maxVal.toLocaleString(undefined, { maximumFractionDigits: 1 })} {unit}
        </span>
      </div>
      <div className="forecast-bars" style={{ height }}>
        {items.map((item, idx) => {
          const val = Number(item[valueKey] || 0)
          const h = maxVal > 0 ? Math.max(4, Math.round((val / safeMax) * 100)) : 3
          const isTail = Boolean(item.is_drain_tail || item.phase === 'recovery')
          const isHist = Boolean(item.phase === 'history')
          const isPeak = peakIndex !== null && idx === peakIndex && val > 0
          const isActive = activeIndex !== null && idx === activeIndex
          const tLabel = fmtTime(item.timestamp || item.time)
          let bg = color
          if (isHist) bg = 'rgba(148, 163, 184, 0.55)'
          if (isTail) bg = 'rgba(100, 116, 139, 0.38)'
          if (isPeak) bg = '#e8701a'
          if (isActive) bg = isPeak ? '#fb923c' : '#38bdf8'

          return (
            <button
              key={idx}
              type="button"
              className={`forecast-bar ${isActive ? 'active' : ''}`}
              style={{ height: `${h}%`, background: bg, cursor: onSelect ? 'pointer' : 'default' }}
              title={`${tLabel} IST: ${val.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${unit}${isTail ? ' (assumed recovery)' : isHist ? ' (history)' : ''}`}
              onClick={() => onSelect && onSelect(idx)}
            />
          )
        })}
      </div>
      <div className="chart-axis">
        <span>{firstLabel} IST</span>
        <span>{lastLabel} IST</span>
      </div>
    </div>
  )
}
