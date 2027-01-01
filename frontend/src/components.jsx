import React from 'react'

export function WeatherIcon({ icon, size = 28 }) {
  const s = { width: size, height: size, flexShrink: 0 }
  if (icon === 'sun') {
    return (
      <svg viewBox="0 0 24 24" style={s} fill="none" stroke="#fbbf24" strokeWidth="2">
        <circle cx="12" cy="12" r="4" fill="#fbbf24" fillOpacity="0.3" />
        <path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41" />
      </svg>
    )
  }
  if (icon === 'partly-cloudy') {
    return (
      <svg viewBox="0 0 24 24" style={s} fill="none" strokeWidth="1.8">
        <circle cx="9" cy="9" r="3.2" stroke="#fbbf24" fill="#fbbf24" fillOpacity="0.25" />
        <path d="M8 18h9a3.5 3.5 0 0 0 .5-6.96A5 5 0 0 0 8 12.5 3 3 0 0 0 8 18Z" stroke="#cbd5e1" fill="#334155" fillOpacity="0.5" />
      </svg>
    )
  }
  if (icon === 'storm') {
    return (
      <svg viewBox="0 0 24 24" style={s} fill="none" strokeWidth="1.8">
        <path d="M7 15h10a3.5 3.5 0 0 0 .4-6.98A5 5 0 0 0 7.5 9.5 3 3 0 0 0 7 15Z" stroke="#94a3b8" fill="#1e293b" />
        <path d="M13 15l-2 4h3l-2 3" stroke="#facc15" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    )
  }
  if (icon === 'rain' || icon === 'rain-heavy' || icon === 'drizzle') {
    return (
      <svg viewBox="0 0 24 24" style={s} fill="none" strokeWidth="1.8">
        <path d="M7 14h10a3.5 3.5 0 0 0 .4-6.98A5 5 0 0 0 7.5 8.5 3 3 0 0 0 7 14Z" stroke="#94a3b8" fill="#1e293b" />
        <path d="M8 17l-1 3m5-3l-1 3m5-3l-1 3" stroke="#38bdf8" strokeLinecap="round" />
      </svg>
    )
  }
  return (
    <svg viewBox="0 0 24 24" style={s} fill="none" stroke="#cbd5e1" strokeWidth="1.8">
      <path d="M7 17h10a3.5 3.5 0 0 0 .4-6.98A5 5 0 0 0 7.5 11.5 3 3 0 0 0 7 17Z" fill="#334155" fillOpacity="0.45" />
    </svg>
  )
}

export function CompactBarChart({
  title,
  items = [],
  valueKey = 'value',
  labelKey = 'time',
  unit = '',
  barColor = '#38bdf8',
  peakIndex = -1,
  activeIndex = -1,
  onSelect,
  height = 56,
  emptyLabel = 'No values',
}) {
  if (!items.length) {
    return (
      <div className="chart-box">
        <div className="chart-title">{title}</div>
        <div className="note" style={{ margin: '4px 0' }}>{emptyLabel}</div>
      </div>
    )
  }
  const maxVal = Math.max(0.001, ...items.map((it) => Number(it[valueKey]) || 0))
  const allZero = items.every((it) => (Number(it[valueKey]) || 0) === 0)
  return (
    <div className="chart-box">
      <div className="chart-title">
        <span>{title}</span>
        <span className="chart-meta">
          {allZero ? `0 ${unit}` : `Peak ${maxVal.toFixed(unit === 'mm/h' ? 1 : 0)} ${unit}`}
        </span>
      </div>
      <div className="chart-bars" style={{ height }}>
        {items.map((it, idx) => {
          const val = Number(it[valueKey]) || 0
          const pct = allZero ? 4 : Math.max(4, Math.round((val / maxVal) * 100))
          const isTail = Boolean(it.is_drain_tail || it.phase === 'recovery')
          const isPeak = idx === peakIndex && val > 0
          const isActive = idx === activeIndex
          const bg = isActive
            ? '#f8fafc'
            : isPeak
              ? '#e8701a'
              : isTail
                ? 'rgba(148,163,184,0.35)'
                : barColor
          return (
            <button
              key={`${it[labelKey] || idx}-${idx}`}
              type="button"
              className={`chart-bar-btn ${isActive ? 'active' : ''}`}
              style={{ height: `${pct}%`, background: bg }}
              title={`${it[labelKey] || ''} · ${val} ${unit}${isTail ? ' (assumed recovery)' : ''}`}
              onClick={() => onSelect && onSelect(idx)}
            />
          )
        })}
      </div>
      <div className="chart-axis">
        <span>{items[0]?.[labelKey] || ''}</span>
        <span>{items[Math.floor(items.length / 2)]?.[labelKey] || ''}</span>
        <span>{items[items.length - 1]?.[labelKey] || ''}</span>
      </div>
    </div>
  )
}
