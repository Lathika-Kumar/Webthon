import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { MapContainer, Polyline, Tooltip } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import './style.css'

const COLORS = { Low: '#2e9e5b', Moderate: '#e0a800', High: '#e8701a', Severe: '#d62828' }
const SLIDERS = [['rain', 'Rainfall (mm/h)', 0, 150, 5], ['tide', 'Tide level (m)', 0, 5, 0.5], ['blockage', 'Drain blockage (%)', 0, 100, 10]]

function App() {
  const [s, setS] = useState({ rain: 90, tide: 2, blockage: 60 })
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const ctl = new AbortController()
    const t = setTimeout(() => {
      fetch('/api/simulate?' + new URLSearchParams(s), { signal: ctl.signal })
        .then(r => { if (!r.ok) throw new Error(); return r.json() })
        .then(d => { setData(d); setError('') })
        .catch(e => e.name !== 'AbortError' && setError('Cannot reach the backend. Is it running on port 8000?'))
    }, 250)
    return () => { clearTimeout(t); ctl.abort() }
  }, [s])

  const alerts = data ? data.roads.filter(r => r.severity !== 'Low').sort((a, b) => b.volume - a.volume) : []
  return (
    <div className="app">
      <aside>
        <h1>FloodTwin AI</h1>
        <p className="note">Demo area with assumed drain data</p>
        {SLIDERS.map(([k, label, min, max, step]) => (
          <label key={k}>{label}: <b>{s[k]}</b>
            <input type="range" min={min} max={max} step={step} value={s[k]} onChange={e => setS({ ...s, [k]: +e.target.value })} />
          </label>
        ))}
        {error && <p className="error">{error}</p>}
        {data && <>
          <p>Water on streets: <b>{data.total.toLocaleString()} m³</b></p>
          <h2>Clean these drains first</h2>
          {data.priority.length ? <ol>{data.priority.map(p => <li key={p.drain}>Drain {p.drain}: {p.saved > 0 ? `${p.saved} m³ less flooding` : 'no measurable gain'}</li>)}</ol> : <p>No blockage in this scenario.</p>}
          <h2>Alerts ({alerts.length})</h2>
          <ul>{alerts.map(r => <li key={r.id}><span style={{ color: COLORS[r.severity] }}>{r.severity}</span>: road {r.id} · {r.cause}</li>)}</ul>
        </>}
      </aside>
      <MapContainer center={[19.0682, 72.8783]} zoom={16} className="map">
        {data?.roads.map(r => (
          <Polyline key={r.id} positions={r.path} pathOptions={{ color: COLORS[r.severity], weight: 9 }}>
            <Tooltip>{r.id}: {r.severity}, {r.volume} m³{r.cause && `, ${r.cause}`}</Tooltip>
          </Polyline>
        ))}
      </MapContainer>
    </div>
  )
}
createRoot(document.getElementById('root')).render(<App />)
