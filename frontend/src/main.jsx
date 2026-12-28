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

const SLIDERS = [
  ['rain', 'Rainfall (mm/h)', 0, 150, 5],
  ['tide', 'Tide level (m CD)', 0, 5, 0.5],
  ['blockage', 'Drain blockage (%)', 0, 100, 10],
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

function App() {
  const [s, setS] = useState({ rain: 90, tide: 2, blockage: 60 })
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const mapContainerRef = useRef(null)
  const mapRef = useRef(null)
  const popupRef = useRef(null)
  const latestDataRef = useRef(null)

  useEffect(() => {
    latestDataRef.current = data
    const map = mapRef.current
    if (map && map.getSource('flood-roads')) {
      map.getSource('flood-roads').setData(toGeoJson(data?.roads))
    }
  }, [data])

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
          'line-width': 5.5,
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
      fetch('/api/simulate?' + new URLSearchParams(s), { signal: ctl.signal })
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
  }, [s])

  const flyToRoad = (road) => {
    const map = mapRef.current
    if (!map) return
    map.flyTo({ center: road.center, zoom: 17.5, pitch: 58, duration: 900 })
    showRoadPopup(map, popupRef, road.center, {
      ...road,
      cause: road.cause || 'Normal drainage',
    })
  }

  const alerts = data
    ? data.roads.filter((r) => r.severity !== 'Low').sort((a, b) => b.volume - a.volume)
    : []

  return (
    <div className="app">
      <div ref={mapContainerRef} className="map" />

      <aside className="glass-panel controls-panel">
        <h1>FloodTwin AI</h1>
        <p className="note">
          Hindmata, Dadar East, Mumbai · Real OSMnx roads ·{' '}
          {data?.meta?.elevation_source === 'assumed_slope'
            ? 'Assumed terrain slope & assumed drains'
            : 'COPERNICUS GLO-30 DEM & assumed drains'}
        </p>

        {data?.meta?.elevation_source === 'assumed_slope' && (
          <div className="warn-note">
            ⚠ Assumed terrain slope in use (Google Earth Engine GLO30 not signed in).
          </div>
        )}

        {data?.meta && (
          <div className="datum-note">
            Datum: Tide {s.tide} m CD = <b>{data.meta.tide_msl_m} m MSL</b> (CD is 2.50 m below MSL, Apollo Bandar)
          </div>
        )}

        {SLIDERS.map(([k, label, min, max, step]) => (
          <label key={k}>
            {label}: <b>{s[k]}</b>
            <input
              type="range"
              min={min}
              max={max}
              step={step}
              value={s[k]}
              onChange={(e) => setS({ ...s, [k]: +e.target.value })}
            />
          </label>
        ))}

        {error && <p className="error">{error}</p>}
        {data && (
          <div className="metric">
            <div>Water on streets: <b>{data.total.toLocaleString()} m³</b></div>
            {data.meta?.continuity_error && (
              <div className="note" style={{ marginTop: 6, marginBottom: 0 }}>
                SWMM continuity error: Runoff {data.meta.continuity_error.runoff_pct}%, Routing {data.meta.continuity_error.routing_pct}%
              </div>
            )}
          </div>
        )}
      </aside>

      {data && (
        <aside className="glass-panel alerts-panel">
          <h2>Clean these drains first</h2>
          {data.priority.length ? (
            <ol>
              {data.priority.map((p) => (
                <li key={p.drain}>
                  <b>{p.name}</b> ({p.drain}): {p.saved.toLocaleString()} m³ less flooding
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

          <h2>Alerts ({alerts.length})</h2>
          {alerts.length ? (
            <ul className="alert-list">
              {alerts.map((r) => (
                <li key={r.id}>
                  <button type="button" className="alert-btn" onClick={() => flyToRoad(r)}>
                    <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>
                    : {r.name} · {r.volume.toLocaleString()} m³ · {r.cause}
                  </button>
                </li>
              ))}
            </ul>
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
