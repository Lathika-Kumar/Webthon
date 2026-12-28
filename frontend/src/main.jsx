import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import './style.css'

const COLORS = {
  Low: '#2e9e5b',
  Moderate: '#e0a800',
  High: '#e8701a',
  Severe: '#d62828',
}

const SEV_RANK = { Severe: 3, High: 2, Moderate: 1, Low: 0 }

const SLIDERS = [
  ['rain', 'Rainfall (mm/h)', 0, 150, 5],
  ['tide', 'Tide level (m CD)', 0, 5, 0.5],
  ['blockage', 'Blockage (all drains) (%)', 0, 100, 10],
]

const SCENARIOS = [
  { label: 'Normal monsoon', rain: 60, tide: 2, blockage: 20 },
  { label: 'Cloudburst', rain: 120, tide: 2, blockage: 20 },
  { label: 'Blocked drains', rain: 90, tide: 2, blockage: 80 },
]

const HINDMATA_CENTER = [72.84187, 19.009285] // [lon, lat]

function toGeoJson(roads) {
  return {
    type: 'FeatureCollection',
    features: (roads || []).map((r) => ({
      type: 'Feature',
      geometry: { type: 'LineString', coordinates: r.coords },
      properties: {
        id: r.id,
        name: r.name,
        severity: r.severity,
        volume: r.volume,
        cause: r.cause || 'Normal drainage',
        centerLon: r.center[0],
        centerLat: r.center[1],
      },
    })),
  }
}

function showRoadPopup(map, popupRef, lngLat, props) {
  if (popupRef.current) popupRef.current.remove()
  const color = COLORS[props.severity] || '#edf2f7'
  const html = `
    <div style="min-width:180px">
      <div style="font-weight:700;margin-bottom:4px">${props.name}</div>
      <div>Severity: <b style="color:${color}">${props.severity}</b></div>
      <div>Water volume: <b>${Number(props.volume).toLocaleString()} m³</b></div>
      <div>Likely cause: <b>${props.cause}</b></div>
    </div>
  `
  popupRef.current = new maplibregl.Popup({ closeOnClick: true })
    .setLngLat(lngLat)
    .setHTML(html)
    .addTo(map)
}

function groupAlertsByStreet(roads) {
  const byStreet = new Map()
  for (const r of roads || []) {
    if (r.severity === 'Low') continue
    const prev = byStreet.get(r.name)
    if (!prev) {
      byStreet.set(r.name, { ...r, segments: 1 })
    } else {
      prev.segments += 1
      const better =
        SEV_RANK[r.severity] > SEV_RANK[prev.severity] ||
        (SEV_RANK[r.severity] === SEV_RANK[prev.severity] && r.volume > prev.volume)
      if (better) {
        byStreet.set(r.name, { ...r, segments: prev.segments })
      }
    }
  }
  return [...byStreet.values()].sort(
    (a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity] || b.volume - a.volume,
  )
}

function App() {
  const [s, setS] = useState({ rain: 60, tide: 2, blockage: 20 })
  const [cleanDrain, setCleanDrain] = useState(null) // { id, name, beforeTotal }
  const [showAllAlerts, setShowAllAlerts] = useState(false)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const mapContainerRef = useRef(null)
  const mapRef = useRef(null)
  const popupRef = useRef(null)
  const latestDataRef = useRef(null)
  const cleanIdRef = useRef(null)

  useEffect(() => {
    latestDataRef.current = data
    cleanIdRef.current = cleanDrain?.id || ''
    const map = mapRef.current
    if (map && map.getSource('flood-roads')) {
      map.getSource('flood-roads').setData(toGeoJson(data?.roads))
      if (map.getLayer('flood-roads-cleaned')) {
        map.setFilter('flood-roads-cleaned', ['==', ['get', 'id'], cleanIdRef.current])
      }
    }
  }, [data, cleanDrain])

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return
    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: 'https://tiles.openfreemap.org/styles/dark',
      center: HINDMATA_CENTER,
      zoom: 16,
      pitch: 52,
      bearing: -20,
      antialias: true,
    })
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')

    map.on('load', () => {
      if (map.getSource('openmaptiles') && !map.getLayer('3d-buildings')) {
        map.addLayer({
          id: '3d-buildings',
          source: 'openmaptiles',
          'source-layer': 'building',
          type: 'fill-extrusion',
          minzoom: 14,
          paint: {
            'fill-extrusion-color': '#1e2530',
            'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 12],
            'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
            'fill-extrusion-opacity': 0.8,
          },
        })
      }

      map.addSource('flood-roads', {
        type: 'geojson',
        data: toGeoJson(latestDataRef.current?.roads),
      })

      const colorExpr = [
        'match',
        ['get', 'severity'],
        'Severe', COLORS.Severe,
        'High', COLORS.High,
        'Moderate', COLORS.Moderate,
        COLORS.Low,
      ]

      map.addLayer({
        id: 'flood-roads-glow',
        type: 'line',
        source: 'flood-roads',
        filter: ['in', ['get', 'severity'], ['literal', ['High', 'Severe']]],
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: {
          'line-color': colorExpr,
          'line-color-transition': { duration: 650, delay: 0 },
          'line-width': 15,
          'line-blur': 8,
          'line-opacity': 0.75,
        },
      })

      map.addLayer({
        id: 'flood-roads-line',
        type: 'line',
        source: 'flood-roads',
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: {
          'line-color': colorExpr,
          'line-color-transition': { duration: 650, delay: 0 },
          'line-width': 5.5,
          'line-opacity': 0.95,
        },
      })

      map.addLayer({
        id: 'flood-roads-cleaned',
        type: 'line',
        source: 'flood-roads',
        filter: ['==', ['get', 'id'], cleanIdRef.current || ''],
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: {
          'line-color': '#38bdf8',
          'line-width': 10,
          'line-opacity': 0.95,
        },
      })

      const onRoadClick = (e) => {
        if (!e.features?.length) return
        showRoadPopup(map, popupRef, e.lngLat, e.features[0].properties)
      }
      map.on('click', 'flood-roads-line', onRoadClick)
      map.on('click', 'flood-roads-glow', onRoadClick)
      map.on('mouseenter', 'flood-roads-line', () => { map.getCanvas().style.cursor = 'pointer' })
      map.on('mouseleave', 'flood-roads-line', () => { map.getCanvas().style.cursor = '' })
    })

    mapRef.current = map
    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [])

  useEffect(() => {
    const ctl = new AbortController()
    const t = setTimeout(() => {
      const params = new URLSearchParams(s)
      if (cleanDrain?.id) params.set('clean', cleanDrain.id)
      fetch('/api/simulate?' + params, { signal: ctl.signal })
        .then((r) => {
          if (!r.ok) throw new Error()
          return r.json()
        })
        .then((d) => {
          setData(d)
          setError('')
        })
        .catch((e) => e.name !== 'AbortError' && setError('Cannot reach the backend. Is it running on port 8000?'))
    }, 250)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [s, cleanDrain])

  const updateSliders = (next) => {
    setCleanDrain(null)
    setShowAllAlerts(false)
    setS(next)
  }

  const handleCleanDrain = (p) => {
    if (!data) return
    const beforeTotal = cleanDrain ? cleanDrain.beforeTotal : data.total
    setCleanDrain({ id: p.drain, name: p.name, beforeTotal })
    const road = data.roads.find((r) => r.id === p.drain)
    if (road && mapRef.current) {
      mapRef.current.flyTo({ center: road.center, zoom: 17.2, pitch: 56, duration: 800 })
    }
  }

  const flyToRoad = (road) => {
    const map = mapRef.current
    if (!map) return
    map.flyTo({ center: road.center, zoom: 17.5, pitch: 58, duration: 900 })
    showRoadPopup(map, popupRef, road.center, {
      ...road,
      cause: road.cause || 'Normal drainage',
    })
  }

  const groupedAlerts = data ? groupAlertsByStreet(data.roads) : []
  const visibleAlerts = showAllAlerts ? groupedAlerts : groupedAlerts.slice(0, 5)

  return (
    <div className="app">
      <div ref={mapContainerRef} className="map" />

      <aside className="glass-panel controls-panel">
        <h1>FloodTwin AI</h1>
        <p className="note">Hindmata, Dadar East, Mumbai · Real OSMnx roads</p>

        <div className="warn-note">
          ⚠ Assumed terrain slope &amp; assumed storm drains in use
          {data?.meta?.elevation_source === 'assumed_slope' ? ' (Earth Engine GLO30 not signed in).' : '.'}
        </div>

        <div className="scenario-row">
          {SCENARIOS.map((sc) => {
            const active = s.rain === sc.rain && s.tide === sc.tide && s.blockage === sc.blockage
            return (
              <button
                key={sc.label}
                type="button"
                className={`pill-btn ${active ? 'active' : ''}`}
                onClick={() => updateSliders({ rain: sc.rain, tide: sc.tide, blockage: sc.blockage })}
              >
                {sc.label}
              </button>
            )
          })}
        </div>

        {SLIDERS.map(([k, label, min, max, step]) => (
          <label key={k}>
            {label}: <b>{s[k]}</b>
            <input
              type="range"
              min={min}
              max={max}
              step={step}
              value={s[k]}
              onChange={(e) => updateSliders({ ...s, [k]: +e.target.value })}
            />
          </label>
        ))}

        {error && <p className="error">{error}</p>}
        {data && (
          <div className="metric">
            <div>Water on streets: <b>{data.total.toLocaleString()} m³</b></div>
          </div>
        )}

        {data?.meta && (
          <details className="model-details">
            <summary>Model details</summary>
            <div style={{ marginTop: 6, lineHeight: 1.45 }}>
              <div>Datum: Tide {s.tide} m CD = {data.meta.tide_msl_m} m MSL (CD is 2.50 m below MSL, Apollo Bandar).</div>
              <div>Elevation source: {data.meta.elevation_source} ({data.meta.elevation_datum}).</div>
              {data.meta.continuity_error && (
                <div>
                  SWMM continuity error: Runoff {data.meta.continuity_error.runoff_pct}%, Routing {data.meta.continuity_error.routing_pct}%.
                </div>
              )}
            </div>
          </details>
        )}
      </aside>

      {data && (
        <aside className="glass-panel alerts-panel">
          <h2>Clean these drains first</h2>

          {cleanDrain && (
            <div className="before-after">
              <div>
                <div>Cleaned: <b>{cleanDrain.name}</b> ({cleanDrain.id})</div>
                <div>
                  Before: <b>{cleanDrain.beforeTotal.toLocaleString()} m³</b> → After: <b>{data.total.toLocaleString()} m³</b>{' '}
                  ({cleanDrain.beforeTotal - data.total >= 0
                    ? `-${(cleanDrain.beforeTotal - data.total).toLocaleString()} m³`
                    : `+${(data.total - cleanDrain.beforeTotal).toLocaleString()} m³`})
                </div>
              </div>
              <button type="button" className="pill-btn" onClick={() => setCleanDrain(null)}>
                Undo
              </button>
            </div>
          )}

          {data.priority.length ? (
            <ol>
              {data.priority.map((p) => (
                <li key={p.drain}>
                  <div>
                    <b>{p.name}</b> ({p.drain}): {p.saved.toLocaleString()} m³ less flooding
                  </div>
                  <button type="button" className="clean-btn" onClick={() => handleCleanDrain(p)}>
                    Clean this drain
                  </button>
                </li>
              ))}
            </ol>
          ) : (
            <p className="note">No single drain cleaning reduces total flooding in this scenario.</p>
          )}

          {data.worsened?.length > 0 && (
            <p className="warn-note" style={{ marginTop: 8 }}>
              Upstream-hold effect: Cleaning{' '}
              <b>{data.worsened[0].name}</b> ({data.worsened[0].drain}) would increase downstream flooding by{' '}
              <b>{Math.abs(data.worsened[0].saved).toLocaleString()} m³</b> (water currently held upstream).
            </p>
          )}

          <h2>Alerts ({groupedAlerts.length} streets)</h2>
          {visibleAlerts.length ? (
            <>
              <ul className="alert-list">
                {visibleAlerts.map((r) => (
                  <li key={r.name}>
                    <button type="button" className="alert-btn" onClick={() => flyToRoad(r)}>
                      <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>
                      : {r.name}{r.segments > 1 ? ` (${r.segments} segs)` : ''} · {r.volume.toLocaleString()} m³ · {r.cause}
                    </button>
                  </li>
                ))}
              </ul>
              {groupedAlerts.length > 5 && (
                <button
                  type="button"
                  className="pill-btn"
                  style={{ marginTop: 6 }}
                  onClick={() => setShowAllAlerts((v) => !v)}
                >
                  {showAllAlerts ? 'Show top 5' : `Show all (${groupedAlerts.length})`}
                </button>
              )}
            </>
          ) : (
            <p className="note">All roads at Low risk.</p>
          )}
        </aside>
      )}

      <div className="glass-panel legend-panel">
        {Object.entries(COLORS).map(([sev, col]) => (
          <span key={sev} className="legend-item">
            <span
              className={`swatch ${sev === 'High' || sev === 'Severe' ? 'glow' : ''}`}
              style={{ background: col, color: col }}
            />
            {sev}
          </span>
        ))}
      </div>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
