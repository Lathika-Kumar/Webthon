import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import './style.css'
import { buildReportData, downloadReportPdf, formatWhatsAppSummary } from './report.js'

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
const ONLINE_STYLE = 'https://tiles.openfreemap.org/styles/dark'
const FALLBACK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#0b0e12' } }],
}

function formatWhatIfDrop(val) {
  const n = Math.round(Number(val) || 0)
  if (n === 0) return '0 m³'
  return n > 0 ? `${n.toLocaleString()} m³ less` : `${Math.abs(n).toLocaleString()} m³ more`
}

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
        m3PerM: r.m3_per_m ?? 0,
        diamM: r.diam_m ?? 0,
        clearDrainsDrop: r.what_if?.clear_drains_drop ?? 0,
        zeroTideDrop: r.what_if?.zero_tide_drop ?? 0,
        rain25Drop: r.what_if?.rain_25_drop ?? 0,
        hasWhatIf: Boolean(r.what_if),
        isForecast: Boolean(r.isForecast),
        centerLon: r.center[0],
        centerLat: r.center[1],
      },
    })),
  }
}

function showRoadPopup(map, popupRef, lngLat, props) {
  if (popupRef.current) popupRef.current.remove()
  const color = COLORS[props.severity] || '#edf2f7'
  const clearDrop = props.clearDrainsDrop ?? props.what_if?.clear_drains_drop ?? 0
  const tideDrop = props.zeroTideDrop ?? props.what_if?.zero_tide_drop ?? 0
  const rainDrop = props.rain25Drop ?? props.what_if?.rain_25_drop ?? 0
  const hasWhatIf = props.hasWhatIf !== false && (props.hasWhatIf || Boolean(props.what_if))
  const whatIfHtml = hasWhatIf
    ? `
      <div style="font-size:11.5px;color:#94a3b8;border-top:1px solid rgba(255,255,255,0.12);padding-top:5px">
        <div style="font-weight:600;color:#cbd5e1;margin-bottom:2px">Separate what-if tests:</div>
        <div>• Clear drains: <b>${formatWhatIfDrop(clearDrop)}</b></div>
        <div>• Tide 0 m CD: <b>${formatWhatIfDrop(tideDrop)}</b></div>
        <div>• Rain 25 mm/h: <b>${formatWhatIfDrop(rainDrop)}</b></div>
      </div>`
    : props.isForecast
      ? `<div style="font-size:11.5px;color:#bae6fd">Forecast-based modeled flooding for this 15-min step.</div>`
      : `<div style="font-size:11.5px;color:#cbd5e1">AI estimate — waiting for SWMM verification…</div>`
  const html = `
    <div style="min-width:210px">
      <div style="font-weight:700;margin-bottom:4px">${props.name}</div>
      <div>Relative modeled risk: <b style="color:${color}">${props.severity}</b></div>
      <div style="margin-bottom:6px">Water volume: <b>${Number(props.volume).toLocaleString()} m³</b>${props.diamM || props.diam_m ? ` · Drain Ø ${(props.diamM ?? props.diam_m).toFixed(2)} m` : ''}</div>
      ${whatIfHtml}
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

function addFloodLayers(map, latestRoadsRef, highlightedIdsRef, popupRef, mapViewRef) {
  const isSat = mapViewRef?.current === 'satellite'

  if (!map.getSource('esri-satellite')) {
    map.addSource('esri-satellite', {
      type: 'raster',
      tiles: [
        'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      ],
      tileSize: 256,
      maxzoom: 19,
      attribution:
        'Powered by Esri | Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community',
    })
  }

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
        'fill-extrusion-opacity': isSat ? 0.32 : 0.8,
      },
    })
  }

  if (!map.getLayer('esri-satellite-layer')) {
    const beforeId = map.getLayer('3d-buildings') ? '3d-buildings' : undefined
    map.addLayer(
      {
        id: 'esri-satellite-layer',
        type: 'raster',
        source: 'esri-satellite',
        layout: { visibility: isSat ? 'visible' : 'none' },
      },
      beforeId,
    )
  }

  if (!map.getSource('flood-roads')) {
    map.addSource('flood-roads', {
      type: 'geojson',
      data: toGeoJson(latestRoadsRef.current),
    })
  }

  const colorExpr = [
    'match',
    ['get', 'severity'],
    'Severe', COLORS.Severe,
    'High', COLORS.High,
    'Moderate', COLORS.Moderate,
    COLORS.Low,
  ]

  if (!map.getLayer('flood-roads-glow')) {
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
  }

  if (!map.getLayer('flood-roads-outline')) {
    map.addLayer({
      id: 'flood-roads-outline',
      type: 'line',
      source: 'flood-roads',
      layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: {
        'line-color': '#0b0e12',
        'line-width': 9.5,
        'line-opacity': isSat ? 0.9 : 0,
      },
    })
  }

  if (!map.getLayer('flood-roads-line')) {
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
  }

  if (!map.getLayer('flood-roads-cleaned')) {
    map.addLayer({
      id: 'flood-roads-cleaned',
      type: 'line',
      source: 'flood-roads',
      filter: ['in', ['get', 'id'], ['literal', highlightedIdsRef.current || []]],
      layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: {
        'line-color': '#38bdf8',
        'line-width': 10,
        'line-opacity': 0.95,
      },
    })
  }

  if (!map.__floodHandlersBound) {
    map.__floodHandlersBound = true
    const onRoadClick = (e) => {
      if (!e.features?.length) return
      showRoadPopup(map, popupRef, e.lngLat, e.features[0].properties)
    }
    map.on('click', 'flood-roads-line', onRoadClick)
    map.on('click', 'flood-roads-glow', onRoadClick)
    map.on('mouseenter', 'flood-roads-line', () => { map.getCanvas().style.cursor = 'pointer' })
    map.on('mouseleave', 'flood-roads-line', () => { map.getCanvas().style.cursor = '' })
  }
}

function App() {
  const [mode, setMode] = useState('manual') // 'manual' | 'forecast'
  const [s, setS] = useState({ rain: 60, tide: 2, blockage: 20 })
  const [useSampleForecast, setUseSampleForecast] = useState(false)
  const [forecastData, setForecastData] = useState(null)
  const [forecastLoading, setForecastLoading] = useState(false)
  const [frameIdx, setFrameIdx] = useState(0)
  const [cleanDrain, setCleanDrain] = useState(null) // { id, name, beforeTotal }
  const [showAllAlerts, setShowAllAlerts] = useState(false)
  const [loading, setLoading] = useState(true)
  const [mapView, setMapView] = useState('default') // 'default' | 'satellite'
  const [satError, setSatError] = useState(false)
  const [mapFallback, setMapFallback] = useState(false)
  const [fastEstimate, setFastEstimate] = useState(null)
  const [data, setData] = useState(null)
  const [plan, setPlan] = useState(null)
  const [planLoading, setPlanLoading] = useState(false)
  const [compareOpen, setCompareOpen] = useState(false)
  const [compareData, setCompareData] = useState(null)
  const [compareLoading, setCompareLoading] = useState(false)
  const [report, setReport] = useState(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [copiedSummary, setCopiedSummary] = useState(false)
  const [error, setError] = useState('')
  const mapContainerRef = useRef(null)
  const mapRef = useRef(null)
  const popupRef = useRef(null)
  const latestRoadsRef = useRef(null)
  const mapViewRef = useRef('default')
  const highlightedIdsRef = useRef([])
  const planMarkersRef = useRef([])
  const planCacheRef = useRef(new Map())

  const isForecast = mode === 'forecast'
  const currentFrame = isForecast && forecastData?.frames?.length
    ? forecastData.frames[Math.min(frameIdx, forecastData.frames.length - 1)]
    : null

  const activeRoadsRaw = isForecast
    ? currentFrame?.roads?.map((r) => ({ ...r, isForecast: true }))
    : (plan?.roads || fastEstimate?.roads || data?.roads)
  const activeRoads = activeRoadsRaw
  const activeTotal = isForecast
    ? currentFrame?.total_m3
    : (plan ? plan.after_total : (fastEstimate ? fastEstimate.total : data?.total))
  const isAiEstimate = !isForecast && Boolean(fastEstimate) && !plan

  useEffect(() => {
    latestRoadsRef.current = activeRoads
    const ids = isForecast
      ? []
      : plan
        ? plan.steps.map((st) => st.drain)
        : cleanDrain?.id
          ? [cleanDrain.id]
          : []
    highlightedIdsRef.current = ids
    const map = mapRef.current
    if (map && map.getSource('flood-roads')) {
      map.getSource('flood-roads').setData(toGeoJson(activeRoads))
      if (map.getLayer('flood-roads-cleaned')) {
        map.setFilter('flood-roads-cleaned', ['in', ['get', 'id'], ['literal', ids]])
      }
    }

    // Update numbered 1, 2, 3 markers for the 3-drain cleaning plan (Manual mode only)
    planMarkersRef.current.forEach((m) => m.remove())
    planMarkersRef.current = []
    if (map && !isForecast && plan?.steps?.length) {
      for (const st of plan.steps) {
        const el = document.createElement('div')
        el.className = 'plan-marker'
        el.textContent = String(st.step)
        el.title = `Step ${st.step}: ${st.name} (-${st.saved} m³)`
        const marker = new maplibregl.Marker({ element: el }).setLngLat(st.center).addTo(map)
        planMarkersRef.current.push(marker)
      }
    }
  }, [activeRoads, cleanDrain, plan, isForecast])

  useEffect(() => {
    mapViewRef.current = mapView
    const map = mapRef.current
    if (!map) return
    const isSat = mapView === 'satellite'
    if (map.getLayer('esri-satellite-layer')) {
      map.setLayoutProperty('esri-satellite-layer', 'visibility', isSat ? 'visible' : 'none')
    }
    if (map.getLayer('3d-buildings')) {
      map.setPaintProperty('3d-buildings', 'fill-extrusion-opacity', isSat ? 0.32 : 0.8)
    }
    if (map.getLayer('flood-roads-outline')) {
      map.setPaintProperty('flood-roads-outline', 'line-opacity', isSat ? 0.9 : 0)
    }
  }, [mapView])

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return
    let styleLoaded = false
    let fallbackUsed = false

    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: ONLINE_STYLE,
      center: HINDMATA_CENTER,
      zoom: 16,
      pitch: 52,
      bearing: -20,
      antialias: true,
      canvasContextAttributes: { preserveDrawingBuffer: true },
    })
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')

    const activateFallback = () => {
      if (fallbackUsed || styleLoaded) return
      fallbackUsed = true
      setMapFallback(true)
      map.setStyle(FALLBACK_STYLE)
    }

    const timeoutId = setTimeout(activateFallback, 5000)

    map.on('style.load', () => {
      if (!fallbackUsed) {
        styleLoaded = true
        clearTimeout(timeoutId)
      }
      addFloodLayers(map, latestRoadsRef, highlightedIdsRef, popupRef, mapViewRef)
    })

    map.on('error', (e) => {
      if (e?.sourceId === 'esri-satellite' && mapViewRef.current === 'satellite') {
        setSatError(true)
        setMapView('default')
        return
      }
      if (!styleLoaded) activateFallback()
    })

    mapRef.current = map
    return () => {
      clearTimeout(timeoutId)
      map.remove()
      mapRef.current = null
    }
  }, [])

  useEffect(() => {
    if (mode !== 'manual') return
    const ctl = new AbortController()
    let swmmDone = false
    setLoading(true)

    // Immediate ML surrogate estimate while slider moves (when not cleaning a single drain)
    if (!cleanDrain?.id) {
      fetch('/api/predict?' + new URLSearchParams(s), { signal: ctl.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((pred) => {
          if (!swmmDone && pred?.available) setFastEstimate(pred)
        })
        .catch(() => {})
    }

    const t = setTimeout(() => {
      const params = new URLSearchParams(s)
      if (cleanDrain?.id) params.set('clean', cleanDrain.id)
      fetch('/api/simulate?' + params, { signal: ctl.signal })
        .then((r) => {
          if (!r.ok) throw new Error()
          return r.json()
        })
        .then((d) => {
          swmmDone = true
          setData(d)
          setFastEstimate(null)
          setError('')
          setLoading(false)
        })
        .catch((e) => {
          if (e.name !== 'AbortError') {
            setError('Cannot reach the backend. Is it running on port 8000?')
            setLoading(false)
          }
        })
    }, 250)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [mode, s, cleanDrain])

  useEffect(() => {
    if (mode !== 'forecast') return
    const ctl = new AbortController()
    setFastEstimate(null)
    setForecastLoading(true)
    const t = setTimeout(() => {
      const params = new URLSearchParams({
        tide: s.tide,
        blockage: s.blockage,
        sample: useSampleForecast ? 'true' : 'false',
      })
      fetch('/api/forecast?' + params, { signal: ctl.signal })
        .then((r) => {
          if (!r.ok) throw new Error()
          return r.json()
        })
        .then((res) => {
          setForecastData(res)
          setFrameIdx((prev) => (prev < res.frames.length ? prev : res.peak.index))
          setError('')
          setForecastLoading(false)
        })
        .catch((e) => {
          if (e.name !== 'AbortError') {
            setError('Could not run forecast-based SWMM simulation.')
            setForecastLoading(false)
          }
        })
    }, 150)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [mode, s.tide, s.blockage, useSampleForecast])

  const updateSliders = (next) => {
    setCleanDrain(null)
    setPlan(null)
    setShowAllAlerts(false)
    setS(next)
  }

  const handleCleanDrain = (p) => {
    if (!data || loading || planLoading) return
    setPlan(null)
    const beforeTotal = cleanDrain ? cleanDrain.beforeTotal : data.total
    setCleanDrain({ id: p.drain, name: p.name, beforeTotal })
    const road = data.roads.find((r) => r.id === p.drain)
    if (road && mapRef.current) {
      mapRef.current.flyTo({ center: road.center, zoom: 17.2, pitch: 56, duration: 800 })
    }
  }

  const handleRunPlan = () => {
    if (!data || loading || planLoading) return
    setCleanDrain(null)
    const key = `${s.rain}|${s.tide}|${s.blockage}`
    const cached = planCacheRef.current.get(key)
    if (cached) {
      setPlan(cached)
      return
    }
    setPlanLoading(true)
    fetch('/api/plan?' + new URLSearchParams(s))
      .then((r) => {
        if (!r.ok) throw new Error()
        return r.json()
      })
      .then((res) => {
        planCacheRef.current.set(key, res)
        setPlan(res)
        setPlanLoading(false)
      })
      .catch(() => {
        setError('Could not compute 3-drain plan.')
        setPlanLoading(false)
      })
  }

  const handleToggleCompare = () => {
    const next = !compareOpen
    setCompareOpen(next)
    if (next && !compareData && !compareLoading) {
      setCompareLoading(true)
      fetch('/api/compare')
        .then((r) => {
          if (!r.ok) throw new Error()
          return r.json()
        })
        .then((rows) => {
          setCompareData(rows)
          setCompareLoading(false)
        })
        .catch(() => {
          setError('Could not load scenario comparison.')
          setCompareLoading(false)
        })
    }
  }

  const captureMapSnapshot = () =>
    new Promise((resolve) => {
      const map = mapRef.current
      if (!map) return resolve(null)
      let done = false
      const finish = () => {
        if (done) return
        done = true
        try {
          const canvas = map.getCanvas()
          // Verify non-empty pixels before accepting the snapshot
          const probe = document.createElement('canvas')
          probe.width = 32
          probe.height = 32
          const ctx = probe.getContext('2d')
          ctx.drawImage(canvas, 0, 0, 32, 32)
          const pixels = ctx.getImageData(0, 0, 32, 32).data
          let nonEmpty = false
          const r0 = pixels[0]
          const g0 = pixels[1]
          const b0 = pixels[2]
          for (let i = 0; i < pixels.length; i += 4) {
            if (pixels[i + 3] > 0 && (pixels[i] !== r0 || pixels[i + 1] !== g0 || pixels[i + 2] !== b0)) {
              nonEmpty = true
              break
            }
          }
          resolve(nonEmpty ? canvas.toDataURL('image/png') : null)
        } catch {
          resolve(null)
        }
      }
      map.once('render', finish)
      map.triggerRepaint()
      setTimeout(finish, 800)
    })

  const handleGenerateReport = async () => {
    setReportLoading(true)
    let reportPlan = plan
    if (!isForecast && s.blockage > 0 && !reportPlan) {
      const key = `${s.rain}|${s.tide}|${s.blockage}`
      const cached = planCacheRef.current.get(key)
      if (cached) {
        reportPlan = cached
        setPlan(cached)
      } else {
        try {
          const resp = await fetch('/api/plan?' + new URLSearchParams(s))
          if (resp.ok) {
            reportPlan = await resp.json()
            planCacheRef.current.set(key, reportPlan)
            setPlan(reportPlan)
          }
        } catch {
          // Proceed without plan if backend call fails
        }
      }
    }
    const mapSnapshot = await captureMapSnapshot()
    const r = buildReportData({
      isForecast,
      s,
      data,
      plan: reportPlan,
      forecastData,
      currentFrame,
      groupedAlerts,
      mapSnapshot,
      mapView,
    })
    setCopiedSummary(false)
    setReport(r)
    setReportLoading(false)
  }

  const handleCopySummary = () => {
    if (!report) return
    const text = formatWhatsAppSummary(report)
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedSummary(true)
      setTimeout(() => setCopiedSummary(false), 2000)
    }).catch(() => {})
  }

  const flyToRoad = (road) => {
    const map = mapRef.current
    if (!map) return
    map.flyTo({ center: road.center, zoom: 17.5, pitch: 58, duration: 900 })
    showRoadPopup(map, popupRef, road.center, isForecast ? { ...road, isForecast: true } : road)
  }

  const groupedAlerts = isForecast
    ? (currentFrame ? groupAlertsByStreet(currentFrame.roads) : [])
    : (data ? groupAlertsByStreet(data.roads) : [])
  const visibleAlerts = showAllAlerts ? groupedAlerts : groupedAlerts.slice(0, 5)
  const cleanResultReady = cleanDrain && !loading && data && data.cleaned === cleanDrain.id
  const peakMaxM3 = forecastData?.peak?.total_m3 || 1
  const metaToShow = isForecast ? forecastData?.meta : data?.meta

  return (
    <div className="app">
      <div ref={mapContainerRef} className="map" />

      <div className="glass-panel map-view-switch">
        <button
          type="button"
          className={`pill-btn ${mapView === 'default' ? 'active' : ''}`}
          onClick={() => {
            setSatError(false)
            setMapView('default')
          }}
        >
          Default
        </button>
        <button
          type="button"
          className={`pill-btn ${mapView === 'satellite' ? 'active' : ''}`}
          onClick={() => {
            setSatError(false)
            setMapView('satellite')
          }}
        >
          Satellite
        </button>
      </div>

      <aside className="glass-panel controls-panel">
        <h1>FloodTwin AI</h1>
        <p className="note">Hindmata, Dadar East, Mumbai · Real OSMnx roads</p>

        <div className="mode-switch">
          <button
            type="button"
            className={`pill-btn ${!isForecast ? 'active' : ''}`}
            onClick={() => {
              setMode('manual')
              setShowAllAlerts(false)
            }}
          >
            Manual
          </button>
          <button
            type="button"
            className={`pill-btn ${isForecast ? 'active' : ''}`}
            onClick={() => {
              setMode('forecast')
              setFastEstimate(null)
              setCleanDrain(null)
              setPlan(null)
              setCompareOpen(false)
              setShowAllAlerts(false)
            }}
          >
            Forecast
          </button>
        </div>

        <div className="warn-note">
          {metaToShow?.elevation_source && metaToShow.elevation_source !== 'assumed_slope' ? (
            <>
              ⚠ <b>Assumed storm drains</b> in use · Terrain: {metaToShow.elevation_source} (Hawker et al. 2022).
            </>
          ) : (
            <>
              ⚠ Assumed terrain slope &amp; assumed storm drains in use (Earth Engine not signed in).
            </>
          )}
        </div>

        {mapFallback && (
          <div className="warn-note">
            Offline map fallback active (basemap style unavailable).
          </div>
        )}

        {satError && (
          <div className="warn-note">
            Satellite imagery failed to load; returned to Default view.
          </div>
        )}

        {!isForecast ? (
          <>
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
              <button
                type="button"
                className={`pill-btn ${compareOpen ? 'active' : ''}`}
                onClick={handleToggleCompare}
              >
                Compare scenarios
              </button>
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

            {loading && <div className="loading-pill">Running SWMM simulation…</div>}
            {error && <p className="error">{error}</p>}

            {activeTotal !== undefined && (
              <div className="metric">
                <div>
                  Water on streets: <b>{activeTotal.toLocaleString()} m³</b>
                  <span className={`source-badge ${isAiEstimate ? 'ai' : 'swmm'}`}>
                    {isAiEstimate ? 'AI estimate' : 'SWMM verified'}
                  </span>
                </div>
                {!isAiEstimate && data?.avoided_clear_drains > 0 && (
                  <div className="lead-avoided">
                    With clear drains: <b>{data.avoided_clear_drains.toLocaleString()} m³</b> of this flooding is avoided.
                  </div>
                )}
              </div>
            )}
          </>
        ) : (
          <>
            <div className="scenario-row">
              <button
                type="button"
                className={`pill-btn ${!useSampleForecast ? 'active' : ''}`}
                onClick={() => setUseSampleForecast(false)}
              >
                Open-Meteo (3h)
              </button>
              <button
                type="button"
                className={`pill-btn ${useSampleForecast ? 'active' : ''}`}
                onClick={() => setUseSampleForecast(true)}
              >
                Sample monsoon forecast
              </button>
            </div>

            {forecastData?.source === 'sample' && (
              <div className="warn-note">
                {forecastData.used_fallback
                  ? forecastData.fallback_reason
                  : 'Using Sample monsoon forecast (invented sample data — not a live forecast).'}
              </div>
            )}

            <label>
              Tide level (m CD, manual): <b>{s.tide}</b>
              <input
                type="range"
                min={0}
                max={5}
                step={0.5}
                value={s.tide}
                onChange={(e) => setS({ ...s, tide: +e.target.value })}
              />
            </label>

            <label>
              Blockage (all drains) (%): <b>{s.blockage}</b>
              <input
                type="range"
                min={0}
                max={100}
                step={10}
                value={s.blockage}
                onChange={(e) => setS({ ...s, blockage: +e.target.value })}
              />
            </label>

            {forecastLoading && <div className="loading-pill">Running forecast-based SWMM simulation…</div>}
            {error && <p className="error">{error}</p>}

            {forecastData && currentFrame && (
              <div className="metric">
                <div style={{ marginBottom: 4 }}>
                  <span className="source-badge forecast" style={{ marginLeft: 0 }}>
                    {forecastData.source === 'open_meteo' ? 'Forecast-based (modeled)' : 'Sample forecast (modeled)'}
                  </span>
                </div>
                <div style={{ fontSize: 12.5, marginBottom: 4 }}>
                  Peak modeled flooding: <b>{forecastData.peak.total_m3.toLocaleString()} m³</b> at{' '}
                  <b>{forecastData.peak.time}</b>{' '}
                  <button
                    type="button"
                    className="clean-btn"
                    style={{ marginLeft: 4 }}
                    onClick={() => setFrameIdx(forecastData.peak.index)}
                  >
                    Jump to peak
                  </button>
                </div>

                <label style={{ marginTop: 8, marginBottom: 2 }}>
                  Time: <b>{currentFrame.time}</b>{' '}
                  {currentFrame.is_drain_tail ? '(drain-out)' : `· ${currentFrame.rain_mm_h} mm/h`}
                  <input
                    type="range"
                    min={0}
                    max={forecastData.frames.length - 1}
                    step={1}
                    value={Math.min(frameIdx, forecastData.frames.length - 1)}
                    onChange={(e) => setFrameIdx(+e.target.value)}
                  />
                </label>

                <div className="forecast-bars" title="Modeled flooding per 15-min interval (orange = peak, gray = drain-out)">
                  {forecastData.frames.map((fr) => {
                    const h = Math.max(4, Math.round((fr.total_m3 / peakMaxM3) * 100))
                    const cls = [
                      'forecast-bar',
                      fr.is_drain_tail ? 'tail' : '',
                      fr.index === forecastData.peak.index ? 'peak' : '',
                      fr.index === currentFrame.index ? 'active' : '',
                    ].filter(Boolean).join(' ')
                    return (
                      <button
                        key={fr.index}
                        type="button"
                        className={cls}
                        style={{ height: `${h}%` }}
                        title={`${fr.time}: ${fr.rain_mm_h} mm/h, ${fr.total_m3.toLocaleString()} m³ modeled`}
                        onClick={() => setFrameIdx(fr.index)}
                      />
                    )
                  })}
                </div>

                <div style={{ fontSize: 13 }}>
                  Modeled at {currentFrame.time}: <b>{currentFrame.total_m3.toLocaleString()} m³</b>
                </div>
                <div className="note" style={{ marginTop: 2, marginBottom: 0 }}>
                  5-hour total ({forecastData.rain_hours}h rain + {forecastData.drain_hours}h drain-out):{' '}
                  {forecastData.total_m3.toLocaleString()} m³
                </div>
              </div>
            )}
          </>
        )}

        {metaToShow && (
          <div style={{ marginTop: 10 }}>
            <button
              type="button"
              className="pill-btn active"
              style={{ width: '100%' }}
              disabled={reportLoading || (isForecast ? forecastLoading : loading)}
              onClick={handleGenerateReport}
            >
              {reportLoading ? 'Preparing report (SWMM)…' : 'Generate report'}
            </button>
          </div>
        )}

        {metaToShow && (
          <details className="model-details">
            <summary>Model details</summary>
            <div style={{ marginTop: 6, lineHeight: 1.45 }}>
              <div>Datum: Tide {s.tide} m CD = {metaToShow.tide_msl_m} m MSL (CD is 2.50 m below MSL, Apollo Bandar).</div>
              <div>Elevation source: {metaToShow.elevation_source} ({metaToShow.elevation_datum}).</div>
              {metaToShow.continuity_error && (
                <div>
                  SWMM continuity error: Runoff {metaToShow.continuity_error.runoff_pct}%, Routing {metaToShow.continuity_error.routing_pct}%.
                </div>
              )}
              {metaToShow.design_rainfall_mm_h && (
                <div>
                  Drain sizing: Rational + Manning at {metaToShow.design_rainfall_mm_h} mm/h (BRIMSTOWAD, MCGM/BMC). Outfall Ø {metaToShow.outfall_diam_m} m.
                </div>
              )}
              <div>
                Risk labels represent a relative modeled risk level normalized by road length.
              </div>
              <div>Note: BMC&apos;s holding tanks and dewatering pumps are not modelled.</div>
            </div>
          </details>
        )}
      </aside>

      {!isForecast && data && (
        <aside className={`glass-panel alerts-panel ${isAiEstimate ? 'is-updating' : ''}`}>
          {isAiEstimate && <div className="updating-label">Updating with SWMM</div>}
          <h2>Clean these drains first (SWMM)</h2>

          <div style={{ marginBottom: 8 }}>
            <button
              type="button"
              className={`pill-btn ${plan ? 'active' : ''}`}
              disabled={loading || planLoading || s.blockage === 0}
              onClick={handleRunPlan}
            >
              {planLoading ? 'Computing 3-drain plan…' : 'Plan: clean 3 drains'}
            </button>
          </div>

          {planLoading && <div className="loading-pill">Running step-by-step SWMM plan…</div>}

          {plan && (
            <div className="plan-card">
              <div className="plan-header">
                <b>Step-by-step best choice</b>
                <button type="button" className="pill-btn" onClick={() => setPlan(null)}>
                  Clear
                </button>
              </div>
              <div style={{ marginBottom: 6 }}>
                Before: <b>{plan.before_total.toLocaleString()} m³</b> → After: <b>{plan.after_total.toLocaleString()} m³</b>{' '}
                (<b>-{plan.total_saved.toLocaleString()} m³</b>)
              </div>
              {plan.steps.length ? (
                <ol style={{ marginBottom: 0 }}>
                  {plan.steps.map((st) => (
                    <li key={st.drain} style={{ marginBottom: 4 }}>
                      <b>{st.name}</b> ({st.drain}): <b>-{st.saved.toLocaleString()} m³</b> (after: {st.after_total.toLocaleString()} m³)
                    </li>
                  ))}
                </ol>
              ) : (
                <div className="note" style={{ margin: 0 }}>No drain cleaning reduces flooding in this scenario.</div>
              )}
              {plan.steps.length > 0 && plan.steps.length < 3 && (
                <div className="note" style={{ marginTop: 4, marginBottom: 0 }}>
                  Stopped after {plan.steps.length} drain(s) because no further drain reduces flooding.
                </div>
              )}
            </div>
          )}

          {cleanDrain && (
            <div className="before-after">
              <div>
                <div>Cleaned: <b>{cleanDrain.name}</b> ({cleanDrain.id})</div>
                {cleanResultReady ? (
                  <div>
                    Before: <b>{cleanDrain.beforeTotal.toLocaleString()} m³</b> → After: <b>{data.total.toLocaleString()} m³</b>{' '}
                    ({cleanDrain.beforeTotal - data.total >= 0
                      ? `-${(cleanDrain.beforeTotal - data.total).toLocaleString()} m³`
                      : `+${(data.total - cleanDrain.beforeTotal).toLocaleString()} m³`})
                  </div>
                ) : (
                  <div className="note" style={{ margin: '2px 0 0' }}>Running SWMM for cleaned drain…</div>
                )}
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
                  <button
                    type="button"
                    className="clean-btn"
                    disabled={loading}
                    onClick={() => handleCleanDrain(p)}
                  >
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
                      <div>
                        <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>
                        : {r.name}{r.segments > 1 ? ` (${r.segments} segs)` : ''} · {r.volume.toLocaleString()} m³
                      </div>
                      <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
                        Clear drains: {formatWhatIfDrop(r.what_if.clear_drains_drop)} · Tide 0: {formatWhatIfDrop(r.what_if.zero_tide_drop)} · Rain 25: {formatWhatIfDrop(r.what_if.rain_25_drop)}
                      </div>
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

      {isForecast && currentFrame && (
        <aside className="glass-panel alerts-panel">
          <h2>Forecast alerts · {currentFrame.time}</h2>
          <p className="note" style={{ marginTop: 0 }}>
            {forecastData.source === 'open_meteo'
              ? 'Forecast-based modeled street flooding.'
              : 'Invented sample forecast (modeled).'}
          </p>
          {visibleAlerts.length ? (
            <>
              <ul className="alert-list">
                {visibleAlerts.map((r) => (
                  <li key={r.name}>
                    <button type="button" className="alert-btn" onClick={() => flyToRoad(r)}>
                      <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>
                      : {r.name}{r.segments > 1 ? ` (${r.segments} segs)` : ''} · {r.volume.toLocaleString()} m³ modeled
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
            <p className="note">All roads at Low modeled risk at {currentFrame.time}.</p>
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

      {compareOpen && (
        <div className="glass-panel compare-modal">
          <div className="plan-header">
            <b>Compare scenarios (SWMM)</b>
            <button type="button" className="pill-btn" onClick={() => setCompareOpen(false)}>
              Close
            </button>
          </div>
          {compareLoading && <div className="loading-pill">Running SWMM for all 3 scenarios…</div>}
          {compareData && (
            <div className="compare-grid">
              {compareData.map((row) => (
                <div key={row.label} className="compare-col">
                  <div style={{ fontWeight: 700, marginBottom: 4 }}>{row.label}</div>
                  <div className="note" style={{ margin: '0 0 6px' }}>
                    Rain {row.rain} mm/h · Tide {row.tide} m · Block {row.blockage}%
                  </div>
                  <div>Total water: <b>{row.total.toLocaleString()} m³</b></div>
                  <div>
                    High: <b style={{ color: COLORS.High }}>{row.high_roads}</b> · Severe:{' '}
                    <b style={{ color: COLORS.Severe }}>{row.severe_roads}</b>
                  </div>
                  <div style={{ marginTop: 4 }}>
                    Top drain:{' '}
                    {row.top_drain ? (
                      <b>{row.top_drain.name} ({row.top_drain.drain}, -{row.top_drain.saved} m³)</b>
                    ) : (
                      'None'
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {report && (
        <div className="glass-panel report-modal">
          <div className="plan-header">
            <div>
              <b style={{ fontSize: 15 }}>FloodTwin AI — Scenario Report</b>
              <div className="note" style={{ margin: '2px 0 0' }}>Generated: {report.generatedAt}</div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button type="button" className="pill-btn" onClick={handleCopySummary}>
                {copiedSummary ? 'Copied!' : 'Copy summary'}
              </button>
              <button type="button" className="pill-btn active" onClick={() => downloadReportPdf(report)}>
                Download PDF
              </button>
              <button type="button" className="pill-btn" onClick={() => setReport(null)}>
                Close
              </button>
            </div>
          </div>

          <div style={{ marginTop: 6 }}><b>Mode:</b> {report.modeLabel}</div>
          <div className="note" style={{ margin: '2px 0 6px' }}>{report.scenarioLine}</div>

          {report.mapSnapshot && (
            <>
              <img src={report.mapSnapshot} alt="Map snapshot" className="report-snapshot" />
              {report.imageryCredit && (
                <div className="note" style={{ marginTop: -4, marginBottom: 8, fontSize: 10.5 }}>
                  {report.imageryCredit}
                </div>
              )}
            </>
          )}

          <h2>Flood Summary (Before Cleaning)</h2>
          <div>
            Current modeled flooding: <b>{report.totalM3.toLocaleString()} m³</b> · Relative modeled risk level —{' '}
            Severe: <b style={{ color: COLORS.Severe }}>{report.severityCounts.Severe}</b>,{' '}
            High: <b style={{ color: COLORS.High }}>{report.severityCounts.High}</b>,{' '}
            Moderate: <b style={{ color: COLORS.Moderate }}>{report.severityCounts.Moderate}</b>,{' '}
            Low: <b style={{ color: COLORS.Low }}>{report.severityCounts.Low}</b>
          </div>

          <h2>Critical Streets ({report.alertCount} alerted streets)</h2>
          {report.criticalStreets.length ? (
            <ul>
              {report.criticalStreets.map((st) => (
                <li key={st.name}>
                  <span style={{ color: COLORS[st.severity], fontWeight: 700 }}>{st.severity}</span>: {st.name} ·{' '}
                  {st.volume.toLocaleString()} m³
                </li>
              ))}
            </ul>
          ) : (
            <div className="note">All roads at Low relative modeled risk level.</div>
          )}

          {report.cleaningSection && (
            <>
              <h2>{report.cleaningSection.title}</h2>
              {report.cleaningSection.after_total !== null && (
                <div style={{ marginBottom: 4 }}>
                  Before cleaning: <b>{report.cleaningSection.before_total.toLocaleString()} m³</b> → After cleaning:{' '}
                  <b>{report.cleaningSection.after_total.toLocaleString()} m³</b>{' '}
                  (<b>-{report.cleaningSection.total_saved.toLocaleString()} m³</b>)
                </div>
              )}
              <ol>
                {report.cleaningSection.steps.map((st) => (
                  <li key={st.step}>
                    {st.label}: <b>-{st.saved.toLocaleString()} m³</b> modeled
                  </li>
                ))}
              </ol>
            </>
          )}

          <h2>Assumptions &amp; Limitations</h2>
          <ul>
            {report.limitations.map((lim) => (
              <li key={lim}>{lim}</li>
            ))}
          </ul>

          <h2>Data Sources &amp; Licences</h2>
          <ul>
            {report.sources.map((src) => (
              <li key={src}>{src}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
