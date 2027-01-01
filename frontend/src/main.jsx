import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import './style.css'
import { CompactBarChart, WeatherIcon } from './components.jsx'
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

const DEFAULT_WHAT_IF = { rain: 60, tide: 2, blockage: 20 }
const HINDMATA_CENTER = [72.84187, 19.009285]
const ONLINE_STYLE = 'https://tiles.openfreemap.org/styles/dark'
const FALLBACK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#0b0e12' } }],
}
const AUTO_REFRESH_MS = 15 * 60 * 1000
const PLACE_COLORS = {
  hospital: '#f43f5e',
  school: '#38bdf8',
  elder_home: '#c084fc',
}
const NEAR_RISK_RADIUS_M = 100
const RF_CONFIDENCE_NOTE =
  'RF held-out test fit: R² 0.9993, MAE 1,431 m³ total (not per-road % confidence).'

function haversineM(lon1, lat1, lon2, lat2) {
  const R = 6371000
  const toRad = (d) => (d * Math.PI) / 180
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

function enrichPlaces(placesFc, roads) {
  if (!placesFc?.features) return { type: 'FeatureCollection', features: [] }
  const riskyRoads = (roads || []).filter(
    (r) => r.severity === 'High' || r.severity === 'Severe',
  )
  const features = placesFc.features.map((f) => {
    const [plon, plat] = f.geometry.coordinates
    let minD = Infinity
    let nearestRoadName = ''
    let nearestSeverity = ''
    for (const r of riskyRoads) {
      const pts = r.coords?.length ? [...r.coords, r.center] : (r.center ? [r.center] : [])
      for (const pt of pts) {
        if (!pt) continue
        const d = haversineM(plon, plat, pt[0], pt[1])
        if (d < minD) {
          minD = d
          nearestRoadName = r.name || r.id
          nearestSeverity = r.severity
        }
      }
    }
    const nearHighRisk = minD <= NEAR_RISK_RADIUS_M
    return {
      ...f,
      properties: {
        ...f.properties,
        nearHighRisk,
        nearestRoadName,
        nearestSeverity,
        distanceM: Number.isFinite(minD) ? Math.round(minD) : -1,
      },
    }
  })
  return { type: 'FeatureCollection', features }
}

function buildSimulatedAlertText({ modeLabel, criticalStreets, nearPlaces, generatedAt }) {
  const lines = []
  lines.push('[SIMULATED ALERT — ENGLISH ONLY — NO REAL MESSAGE SENT]')
  lines.push(`FloodWhy 360 | Hindmata, Dadar East, Mumbai | ${generatedAt}`)
  lines.push(`Source: ${modeLabel}`)
  if (criticalStreets.length) {
    const top = criticalStreets.slice(0, 5).map((s) => `${s.name} (${s.severity})`).join(', ')
    lines.push(`High/Severe modeled risk roads: ${top}.`)
    lines.push('Action advised: Avoid affected stretches where feasible and review stormwater drain inlets.')
  } else {
    lines.push('No High or Severe modeled overflow risk at the selected time.')
  }
  if (nearPlaces.length) {
    const pNames = nearPlaces.slice(0, 4).map((p) => `${p.properties.name} (${p.properties.category})`).join(', ')
    lines.push(`Nearby vulnerable facilities (within ${NEAR_RISK_RADIUS_M} m of High/Severe road): ${pNames}.`)
  }
  lines.push('Note: Model-estimated risk levels only; drains are assumed; not validated against live sensors.')
  return lines.join('\n')
}

function formatWhatIfDrop(val) {
  const n = Math.round(Number(val) || 0)
  if (n === 0) return '0 m³'
  return n > 0 ? `${n.toLocaleString()} m³ less` : `${Math.abs(n).toLocaleString()} m³ more`
}

function fmtTime(iso) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleTimeString('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'Asia/Kolkata',
    }) + ' IST'
  } catch {
    return String(iso)
  }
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
        isLive: Boolean(r.isLive),
        centerLon: r.center[0],
        centerLat: r.center[1],
      },
    })),
  }
}

function showRoadPopup(map, popupRef, lngLat, props) {
  if (popupRef.current) popupRef.current.remove()
  const color = COLORS[props.severity] || '#edf2f7'
  const hasWhatIf = props.hasWhatIf !== false && (props.hasWhatIf || Boolean(props.what_if))
  const clearDrop = props.clearDrainsDrop ?? props.what_if?.clear_drains_drop ?? 0
  const tideDrop = props.zeroTideDrop ?? props.what_if?.zero_tide_drop ?? 0
  const rainDrop = props.rain25Drop ?? props.what_if?.rain_25_drop ?? 0
  const whatIfHtml = hasWhatIf
    ? `
      <div style="font-size:11.5px;color:#94a3b8;border-top:1px solid rgba(255,255,255,0.12);padding-top:5px">
        <div style="font-weight:600;color:#cbd5e1;margin-bottom:2px">Separate what-if tests:</div>
        <div>• Clear drains: <b>${formatWhatIfDrop(clearDrop)}</b></div>
        <div>• Tide 0 m CD: <b>${formatWhatIfDrop(tideDrop)}</b></div>
        <div>• Rain 25 mm/h: <b>${formatWhatIfDrop(rainDrop)}</b></div>
      </div>`
    : props.isLive
      ? `<div style="font-size:11.5px;color:#bae6fd">SWMM simulated overflow from latest weather model estimate &amp; assumed drains.</div>`
      : props.isForecast
        ? `<div style="font-size:11.5px;color:#bae6fd">Forecast-based modeled overflow for this 15-min interval.</div>`
        : `<div style="font-size:11.5px;color:#cbd5e1">AI estimate — waiting for SWMM simulation…</div>`
  const html = `
    <div style="min-width:210px">
      <div style="font-weight:700;margin-bottom:4px">${props.name}</div>
      <div>Relative modeled risk: <b style="color:${color}">${props.severity}</b></div>
      <div style="margin-bottom:6px">Modeled overflow: <b>${Number(props.volume).toLocaleString()} m³</b>${props.diamM || props.diam_m ? ` · Drain Ø ${(props.diamM ?? props.diam_m).toFixed(2)} m` : ''}</div>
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

  if (!map.getSource('vulnerable-places')) {
    map.addSource('vulnerable-places', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
    })
  }

  if (!map.getLayer('vulnerable-places-ring')) {
    map.addLayer({
      id: 'vulnerable-places-ring',
      type: 'circle',
      source: 'vulnerable-places',
      filter: ['==', ['get', 'nearHighRisk'], true],
      paint: {
        'circle-radius': 13,
        'circle-color': 'rgba(244, 63, 94, 0.25)',
        'circle-stroke-color': '#fb7185',
        'circle-stroke-width': 2.5,
      },
    })
  }

  if (!map.getLayer('vulnerable-places-dot')) {
    map.addLayer({
      id: 'vulnerable-places-dot',
      type: 'circle',
      source: 'vulnerable-places',
      paint: {
        'circle-radius': 6.5,
        'circle-color': [
          'match',
          ['get', 'category'],
          'hospital', PLACE_COLORS.hospital,
          'school', PLACE_COLORS.school,
          'elder_home', PLACE_COLORS.elder_home,
          '#cbd5e1',
        ],
        'circle-stroke-color': '#0b0e12',
        'circle-stroke-width': 1.8,
      },
    })
  }

  if (!map.__floodHandlersBound) {
    map.__floodHandlersBound = true
    const onRoadClick = (e) => {
      if (!e.features?.length) return
      showRoadPopup(map, popupRef, e.lngLat, e.features[0].properties)
    }
    const onPlaceClick = (e) => {
      if (!e.features?.length) return
      const p = e.features[0].properties
      if (popupRef.current) popupRef.current.remove()
      const badge = p.nearHighRisk
        ? `<div style="color:#fb7185;font-weight:700;margin-top:4px">Near ${p.nearestSeverity} road: ${p.nearestRoadName} (~${p.distanceM} m)</div>`
        : `<div style="color:#94a3b8;margin-top:4px">Not within ${NEAR_RISK_RADIUS_M} m of a High/Severe modeled road.</div>`
      popupRef.current = new maplibregl.Popup({ closeOnClick: true })
        .setLngLat(e.lngLat)
        .setHTML(
          `<div style="min-width:190px">` +
            `<div style="font-weight:700">${p.name}</div>` +
            `<div style="font-size:11.5px;color:#cbd5e1">Category: ${p.category} · Source: OpenStreetMap</div>` +
            badge +
          `</div>`,
        )
        .addTo(map)
    }
    map.on('click', 'flood-roads-line', onRoadClick)
    map.on('click', 'flood-roads-glow', onRoadClick)
    map.on('click', 'vulnerable-places-dot', onPlaceClick)
    map.on('mouseenter', 'flood-roads-line', () => { map.getCanvas().style.cursor = 'pointer' })
    map.on('mouseleave', 'flood-roads-line', () => { map.getCanvas().style.cursor = '' })
    map.on('mouseenter', 'vulnerable-places-dot', () => { map.getCanvas().style.cursor = 'pointer' })
    map.on('mouseleave', 'vulnerable-places-dot', () => { map.getCanvas().style.cursor = '' })
  }
}

function App() {
  const [mode, setMode] = useState('live') // 'live' | 'forecast' | 'what_if'
  const [s, setS] = useState(DEFAULT_WHAT_IF)

  // Live Monitoring state
  const [liveData, setLiveData] = useState(null)
  const [liveLoading, setLiveLoading] = useState(true)
  const [liveStateLabel, setLiveStateLabel] = useState('Fetching weather')

  // Forecast state
  const [useSampleForecast, setUseSampleForecast] = useState(false)
  const [forecastData, setForecastData] = useState(null)
  const [forecastLoading, setForecastLoading] = useState(false)
  const [frameIdx, setFrameIdx] = useState(0)
  const [isPlaying, setIsPlaying] = useState(false)
  const [playSpeed, setPlaySpeed] = useState(1)

  // What-If Simulation state (preserved)
  const [cleanDrain, setCleanDrain] = useState(null)
  const [showAllAlerts, setShowAllAlerts] = useState(false)
  const [loading, setLoading] = useState(false)
  const [fastEstimate, setFastEstimate] = useState(null)
  const [data, setData] = useState(null)
  const [plan, setPlan] = useState(null)
  const [planLoading, setPlanLoading] = useState(false)
  const [compareOpen, setCompareOpen] = useState(false)
  const [compareData, setCompareData] = useState(null)
  const [compareLoading, setCompareLoading] = useState(false)

  // Shared UI state
  const [placesFc, setPlacesFc] = useState(null)
  const [alertModalOpen, setAlertModalOpen] = useState(false)
  const [alertApproved, setAlertApproved] = useState(false)
  const [alertDispatchedAt, setAlertDispatchedAt] = useState(null)
  const [mapView, setMapView] = useState('default')
  const [satError, setSatError] = useState(false)
  const [mapFallback, setMapFallback] = useState(false)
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

  const isLive = mode === 'live'
  const isForecast = mode === 'forecast'
  const isWhatIf = mode === 'what_if'

  const currentFrame = isForecast && forecastData?.frames?.length
    ? forecastData.frames[Math.min(frameIdx, forecastData.frames.length - 1)]
    : null

  const activeRoads = isLive
    ? liveData?.simulation?.roads?.map((r) => ({ ...r, isLive: true }))
    : isForecast
      ? currentFrame?.roads?.map((r) => ({ ...r, isForecast: true }))
      : (plan?.roads || fastEstimate?.roads || data?.roads)

  const activeTotal = isLive
    ? liveData?.simulation?.latest_interval_overflow_m3
    : isForecast
      ? currentFrame?.total_m3
      : (plan ? plan.after_total : (fastEstimate ? fastEstimate.total : data?.total))

  const isAiEstimate = isWhatIf && Boolean(fastEstimate) && !plan
  const enrichedPlaces = enrichPlaces(placesFc, activeRoads)
  const nearRiskPlaces = enrichedPlaces.features.filter((f) => f.properties.nearHighRisk)
  const placeCounts = enrichedPlaces.features.reduce(
    (acc, f) => {
      const cat = f.properties.category
      acc[cat] = (acc[cat] || 0) + 1
      return acc
    },
    { hospital: 0, school: 0, elder_home: 0 },
  )

  // Fetch real OSM vulnerable places once on mount
  useEffect(() => {
    fetch('/api/places')
      .then((r) => (r.ok ? r.json() : null))
      .then((fc) => {
        if (fc?.features) setPlacesFc(fc)
      })
      .catch(() => {})
  }, [])

  // Sync vulnerable places layer
  useEffect(() => {
    const map = mapRef.current
    if (map && map.getSource('vulnerable-places')) {
      map.getSource('vulnerable-places').setData(enrichedPlaces)
    }
  }, [placesFc, activeRoads])

  // Map data & markers sync
  useEffect(() => {
    latestRoadsRef.current = activeRoads
    const ids = isWhatIf
      ? (plan ? plan.steps.map((st) => st.drain) : (cleanDrain?.id ? [cleanDrain.id] : []))
      : []
    highlightedIdsRef.current = ids
    const map = mapRef.current
    if (map && map.getSource('flood-roads')) {
      map.getSource('flood-roads').setData(toGeoJson(activeRoads))
      if (map.getLayer('flood-roads-cleaned')) {
        map.setFilter('flood-roads-cleaned', ['in', ['get', 'id'], ['literal', ids]])
      }
    }
    planMarkersRef.current.forEach((m) => m.remove())
    planMarkersRef.current = []
    if (map && isWhatIf && plan?.steps?.length) {
      for (const st of plan.steps) {
        const el = document.createElement('div')
        el.className = 'plan-marker'
        el.textContent = String(st.step)
        el.title = `Step ${st.step}: ${st.name} (-${st.saved} m³)`
        const marker = new maplibregl.Marker({ element: el }).setLngLat(st.center).addTo(map)
        planMarkersRef.current.push(marker)
      }
    }
  }, [activeRoads, cleanDrain, plan, isWhatIf])

  // Satellite toggle sync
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

  // Initialize MapLibre 3D map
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

  // Fetch Live Monitoring (initial load + auto-refresh every 15 minutes)
  const fetchLive = async (forceRefresh = false) => {
    setLiveLoading(true)
    setLiveStateLabel(forceRefresh ? 'Fetching weather' : 'Simulating hydraulic conditions')
    try {
      const url = '/api/live' + (forceRefresh ? '?refresh=true' : '')
      const r = await fetch(url)
      if (!r.ok) throw new Error('HTTP ' + r.status)
      const res = await r.json()
      setLiveData(res)
      if (res.status === 'unavailable') {
        setLiveStateLabel('Weather unavailable')
      } else if (res.weather?.is_stale) {
        setLiveStateLabel('Stale data')
      } else if (res.weather?.cache_status === 'hit') {
        setLiveStateLabel('Cached data')
      } else {
        setLiveStateLabel('Model results available')
      }
      setError('')
    } catch {
      setLiveStateLabel('Weather unavailable')
      setError('Could not reach the server. Please try Refresh in a moment.')
    } finally {
      setLiveLoading(false)
    }
  }

  useEffect(() => {
    fetchLive(false)
    const id = setInterval(() => fetchLive(true), AUTO_REFRESH_MS)
    return () => clearInterval(id)
  }, [])

  // Fetch Forecast automatically when in Forecast mode
  const fetchForecast = async (sample = useSampleForecast, forceRefresh = false) => {
    setForecastLoading(true)
    setIsPlaying(false)
    try {
      const params = new URLSearchParams({
        sample: sample ? 'true' : 'false',
        refresh: forceRefresh ? 'true' : 'false',
      })
      const r = await fetch('/api/forecast?' + params)
      if (!r.ok) throw new Error('HTTP ' + r.status)
      const res = await r.json()
      setForecastData(res)
      if (res.frames?.length) {
        setFrameIdx(res.has_overflow ? res.peak.index : 0)
      } else {
        setFrameIdx(0)
      }
      setError('')
    } catch {
      setError('Could not run forecast-based SWMM simulation.')
    } finally {
      setForecastLoading(false)
    }
  }

  useEffect(() => {
    if (mode !== 'forecast') {
      setIsPlaying(false)
      return
    }
    fetchForecast(useSampleForecast, false)
  }, [mode, useSampleForecast])

  // Forecast timeline playback timer
  useEffect(() => {
    if (!isPlaying || !isForecast || !forecastData?.frames?.length) return
    const totalFrames = forecastData.frames.length
    const delayMs = Math.round(900 / playSpeed)
    const id = setInterval(() => {
      setFrameIdx((prev) => {
        if (prev + 1 >= totalFrames) {
          setIsPlaying(false)
          return prev
        }
        return prev + 1
      })
    }, delayMs)
    return () => clearInterval(id)
  }, [isPlaying, isForecast, forecastData, playSpeed])

  // What-If Simulation (manual sliders + AI surrogate + SWMM)
  useEffect(() => {
    if (mode !== 'what_if') return
    const ctl = new AbortController()
    let swmmDone = false
    setLoading(true)

    if (!cleanDrain?.id) {
      fetch('/api/predict?' + new URLSearchParams(s), { signal: ctl.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((pred) => {
          if (!swmmDone && pred?.available) setFastEstimate(pred)
        })
        .catch(() => {})
    }

    const runSim = (attempt) => {
      const params = new URLSearchParams(s)
      if (cleanDrain?.id) params.set('clean', cleanDrain.id)
      fetch('/api/simulate?' + params, { signal: ctl.signal })
        .then((r) => {
          if (!r.ok) throw new Error('HTTP ' + r.status)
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
          if (e.name === 'AbortError') return
          if (attempt < 1) {
            setError('Server is busy running SWMM — retrying automatically…')
            retryTimer = setTimeout(() => runSim(attempt + 1), 2000)
          } else {
            setError('Simulation timed out or failed on the server. Please wait a moment and click a preset or move a slider to retry.')
            setLoading(false)
          }
        })
    }

    let retryTimer = null
    setError('')
    const t = setTimeout(() => runSim(0), 250)
    return () => {
      clearTimeout(t)
      if (retryTimer) clearTimeout(retryTimer)
      ctl.abort()
    }
  }, [mode, s, cleanDrain])

  const updateSliders = (next) => {
    setCleanDrain(null)
    setPlan(null)
    setShowAllAlerts(false)
    setS(next)
  }

  const handleInitFromLatestWeather = () => {
    const curRain = Math.round((liveData?.weather?.current?.rainfall_intensity_mm_h || 0) / 5) * 5
    const curTide = Math.round((liveData?.tide?.current_tide_cd_m ?? 2.0) * 2) / 2
    const curBlock = Math.round((liveData?.drains?.avg_blockage_pct ?? 20) / 10) * 10
    updateSliders({
      rain: Math.max(0, Math.min(150, curRain)),
      tide: Math.max(0, Math.min(5, curTide)),
      blockage: Math.max(0, Math.min(100, curBlock)),
    })
  }

  const handleRefresh = () => {
    if (isLive) fetchLive(true)
    else if (isForecast) fetchForecast(useSampleForecast, true)
    else {
      fetchLive(true)
    }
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
          resolve(map.getCanvas().toDataURL('image/png'))
        } catch {
          resolve(null)
        }
      }
      map.once('render', finish)
      map.triggerRepaint()
      setTimeout(finish, 600)
    })

  const groupedAlerts = isLive
    ? (liveData?.simulation?.roads ? groupAlertsByStreet(liveData.simulation.roads) : [])
    : isForecast
      ? (currentFrame ? groupAlertsByStreet(currentFrame.roads) : [])
      : (data ? groupAlertsByStreet(data.roads) : [])

  const handleGenerateReport = async () => {
    setReportLoading(true)
    const mapSnapshot = await captureMapSnapshot()
    const r = buildReportData({
      mode,
      isForecast,
      s,
      data,
      plan,
      liveData,
      forecastData,
      currentFrame,
      groupedAlerts: isForecast && forecastData?.alerts?.length ? forecastData.alerts : groupedAlerts,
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
    if (!map || !road?.center) return
    map.flyTo({ center: road.center, zoom: 17.5, pitch: 58, duration: 900 })
    if (road.id) {
      showRoadPopup(
        map,
        popupRef,
        road.center,
        isLive ? { ...road, isLive: true } : isForecast ? { ...road, isForecast: true } : road,
      )
    }
  }

  const visibleAlerts = showAllAlerts ? groupedAlerts : groupedAlerts.slice(0, 5)
  const cleanResultReady = cleanDrain && !loading && data && data.cleaned === cleanDrain.id
  const lastUpdatedText = fmtTime(
    isForecast && forecastData?.retrieved_at
      ? forecastData.retrieved_at
      : liveData?.weather?.retrieved_at,
  )
  const curW = liveData?.weather?.current
  const weatherDot = liveLoading
    ? 'busy'
    : liveData?.status === 'unavailable'
      ? 'err'
      : liveData?.weather?.is_stale
        ? 'warn'
        : 'ok'
  const metaToShow = isLive ? liveData?.meta : isForecast ? forecastData?.meta : data?.meta

  return (
    <div className="app">
      <div ref={mapContainerRef} className="map" />

      {/* Top Navigation Bar */}
      <header className="glass-panel top-nav">
        <div className="nav-brand">
          <span className="nav-logo">FloodWhy 360</span>
          <span className="nav-loc">Hindmata, Dadar East, Mumbai</span>
        </div>

        <nav className="nav-modes">
          <button
            type="button"
            className={`pill-btn ${isLive ? 'active' : ''}`}
            onClick={() => { setMode('live'); setCompareOpen(false); setShowAllAlerts(false) }}
          >
            Live Monitoring
          </button>
          <button
            type="button"
            className={`pill-btn ${isForecast ? 'active' : ''}`}
            onClick={() => { setMode('forecast'); setCompareOpen(false); setShowAllAlerts(false) }}
          >
            Forecast
          </button>
          <button
            type="button"
            className={`pill-btn ${isWhatIf ? 'active' : ''}`}
            onClick={() => { setMode('what_if'); setIsPlaying(false); setShowAllAlerts(false) }}
          >
            What-If Simulation
          </button>
          <button
            type="button"
            className="pill-btn"
            onClick={() => {
              setAlertApproved(false)
              setAlertDispatchedAt(null)
              setAlertModalOpen(true)
            }}
          >
            Alert Preview
          </button>
          <button
            type="button"
            className="pill-btn"
            disabled={reportLoading}
            onClick={handleGenerateReport}
          >
            {reportLoading ? 'Preparing…' : 'Reports'}
          </button>
        </nav>

        <div className="nav-actions">
          <span className="nav-ts">Updated: {lastUpdatedText}</span>
          <button
            type="button"
            className="pill-btn active"
            disabled={liveLoading || forecastLoading}
            onClick={handleRefresh}
          >
            Refresh
          </button>
        </div>
      </header>

      {/* Basemap Toggle */}
      <div className="glass-panel map-view-switch">
        <button
          type="button"
          className={`pill-btn ${mapView === 'default' ? 'active' : ''}`}
          onClick={() => { setSatError(false); setMapView('default') }}
        >
          3D Map
        </button>
        <button
          type="button"
          className={`pill-btn ${mapView === 'satellite' ? 'active' : ''}`}
          onClick={() => { setSatError(false); setMapView('satellite') }}
        >
          Satellite
        </button>
      </div>

      {/* LEFT PANEL */}
      <aside className="glass-panel controls-panel">
        {isLive && (
          <>
            <h2 style={{ marginTop: 0 }}>Weather Intelligence</h2>
            <div className="source-badge forecast" style={{ marginLeft: 0, marginBottom: 6 }}>
              {liveStateLabel} · Model Estimate
            </div>

            {liveLoading && <div className="loading-pill">Fetching weather &amp; simulating SWMM…</div>}
            {error && <p className="error">{error}</p>}

            {liveData?.status === 'unavailable' && (
              <div className="warn-note">
                Weather unavailable. No invented weather data is shown. Retry with Refresh.
              </div>
            )}

            {liveData?.weather?.is_stale && (
              <div className="warn-note">
                Stale data warning: showing last valid cached weather snapshot.
              </div>
            )}

            {curW && (
              <>
                <div className="weather-hero">
                  <WeatherIcon icon={curW.weather_icon} size={36} />
                  <div>
                    <div className="weather-temp">
                      {curW.temperature_c != null ? `${curW.temperature_c}°C` : '—'}
                    </div>
                    <div className="weather-desc">{curW.weather_description || '—'}</div>
                  </div>
                </div>

                <div className="stat-grid">
                  <div className="stat-card">
                    <div className="stat-label">Rainfall intensity</div>
                    <div className="stat-value">
                      {curW.rainfall_intensity_mm_h != null ? `${curW.rainfall_intensity_mm_h.toFixed(1)} mm/h` : '—'}
                    </div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">6h recent rainfall</div>
                    <div className="stat-value">
                      {liveData.weather.history?.total_precipitation_mm != null
                        ? `${liveData.weather.history.total_precipitation_mm.toFixed(1)} mm`
                        : '—'}
                    </div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Humidity</div>
                    <div className="stat-value">{curW.relative_humidity_pct ?? '—'}%</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Wind speed</div>
                    <div className="stat-value">{curW.wind_speed_kmh ?? '—'} km/h</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Cloud cover</div>
                    <div className="stat-value">{curW.cloud_cover_pct ?? '—'}%</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">
                      Tide {liveData.tide?.is_assumed ? '(assumed)' : ''}
                    </div>
                    <div className="stat-value">
                      {liveData.tide?.current_tide_cd_m != null ? `${liveData.tide.current_tide_cd_m.toFixed(2)} m CD` : '—'}
                    </div>
                  </div>
                </div>

                <CompactBarChart
                  title="Recent Rainfall History (6h)"
                  items={(liveData.weather.history?.intervals || []).map((it) => ({
                    time: it.time_ist,
                    value: it.intensity_mm_h ?? 0,
                  }))}
                  unit="mm/h"
                  barColor="#38bdf8"
                  height={54}
                  emptyLabel="Historical rainfall unavailable"
                />

                <div className="note" style={{ marginTop: 8 }}>
                  Source: {liveData.weather.provider} ({liveData.weather.data_type}) · Valid: {fmtTime(liveData.weather.valid_at)} · Auto-refresh: every {liveData.weather.refresh_interval_minutes} min
                </div>
              </>
            )}
          </>
        )}

        {isForecast && (
          <>
            <h2 style={{ marginTop: 0 }}>3-Hour Forecast + 2h Recovery</h2>

            <div className="scenario-row">
              <button
                type="button"
                className={`pill-btn ${!useSampleForecast ? 'active' : ''}`}
                onClick={() => setUseSampleForecast(false)}
              >
                Open-Meteo Forecast
              </button>
              <button
                type="button"
                className={`pill-btn ${useSampleForecast ? 'active' : ''}`}
                onClick={() => setUseSampleForecast(true)}
              >
                Run Demo Monsoon Scenario
              </button>
            </div>

            {forecastData?.source === 'sample' && (
              <div className="warn-note">
                Demonstration using synthetic rainfall data. Not live or observed rainfall.
              </div>
            )}

            {forecastData?.status === 'unavailable' && (
              <div className="warn-note">
                Forecast weather unavailable. No invented data is loaded automatically. Use &ldquo;Run Demo Monsoon Scenario&rdquo; for a synthetic demo.
              </div>
            )}

            {forecastLoading && <div className="loading-pill">Running forecast-based SWMM simulation…</div>}
            {error && <p className="error">{error}</p>}

            {forecastData && currentFrame && (
              <>
                <div className="stat-grid">
                  <div className="stat-card">
                    <div className="stat-label">Peak forecast rain</div>
                    <div className="stat-value">{forecastData.peak_rain_mm_h} mm/h</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Max affected roads</div>
                    <div className="stat-value">{forecastData.max_affected_roads}</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">First overflow</div>
                    <div className="stat-value">{forecastData.first_overflow_time || 'None'}</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Peak overflow</div>
                    <div className="stat-value">
                      {forecastData.has_overflow ? forecastData.peak.time : 'None'}
                    </div>
                  </div>
                </div>

                <div className="note" style={{ margin: '4px 0' }}>
                  Valid: {fmtTime(forecastData.window_start)} → {fmtTime(forecastData.window_end)} ·
                  Tide: {forecastData.tide?.current_tide_cd_m?.toFixed?.(2) ?? 2.0} m CD ({forecastData.tide?.is_assumed ? 'assumed' : 'verified'}) ·
                  Drains: avg {forecastData.drains?.avg_blockage_pct ?? 20}% (assumed)
                </div>

                {/* Timeline & Playback Controls */}
                <label style={{ marginTop: 6, marginBottom: 2 }}>
                  Interval: <b>{currentFrame.time}</b>{' '}
                  {currentFrame.is_drain_tail
                    ? '(assumed recovery)'
                    : `· ${currentFrame.rain_mm_h} mm/h${currentFrame.precipitation_probability_pct != null ? ` · ${currentFrame.precipitation_probability_pct}% prob` : ''}`}
                  <input
                    type="range"
                    min={0}
                    max={forecastData.frames.length - 1}
                    step={1}
                    value={Math.min(frameIdx, forecastData.frames.length - 1)}
                    onChange={(e) => { setIsPlaying(false); setFrameIdx(+e.target.value) }}
                  />
                </label>

                <div className="playback-row">
                  <button
                    type="button"
                    className="pill-btn active"
                    onClick={() => setIsPlaying((v) => !v)}
                  >
                    {isPlaying ? 'Pause' : 'Play'}
                  </button>
                  <button
                    type="button"
                    className="pill-btn"
                    onClick={() => { setIsPlaying(false); setFrameIdx(0) }}
                  >
                    Restart
                  </button>
                  <button
                    type="button"
                    className="pill-btn"
                    onClick={() => { setIsPlaying(false); setFrameIdx((i) => Math.max(0, i - 1)) }}
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    className="pill-btn"
                    onClick={() => { setIsPlaying(false); setFrameIdx((i) => Math.min(forecastData.frames.length - 1, i + 1)) }}
                  >
                    Next
                  </button>
                  {forecastData.has_overflow && (
                    <button
                      type="button"
                      className="pill-btn"
                      onClick={() => { setIsPlaying(false); setFrameIdx(forecastData.peak.index) }}
                    >
                      Peak
                    </button>
                  )}
                  {[1, 2, 4].map((spd) => (
                    <button
                      key={spd}
                      type="button"
                      className={`pill-btn ${playSpeed === spd ? 'active' : ''}`}
                      onClick={() => setPlaySpeed(spd)}
                    >
                      {spd}x
                    </button>
                  ))}
                </div>

                <CompactBarChart
                  title="Rainfall Forecast & Recovery"
                  items={forecastData.frames}
                  valueKey="rain_mm_h"
                  unit="mm/h"
                  barColor="#38bdf8"
                  activeIndex={currentFrame.index}
                  onSelect={(i) => { setIsPlaying(false); setFrameIdx(i) }}
                  height={48}
                />

                <CompactBarChart
                  title="Modeled Overflow Volume"
                  items={forecastData.frames}
                  valueKey="total_m3"
                  unit="m³"
                  barColor="#f59e0b"
                  peakIndex={forecastData.has_overflow ? forecastData.peak.index : -1}
                  activeIndex={currentFrame.index}
                  onSelect={(i) => { setIsPlaying(false); setFrameIdx(i) }}
                  height={48}
                />

                <div className="note" style={{ marginTop: 6 }}>
                  Gray bars: <b>{forecastData.recovery_label}</b>
                  {forecastData.recovery_time ? ` Estimated recovery: ${forecastData.recovery_time}.` : ''}
                </div>
              </>
            )}
          </>
        )}

        {isWhatIf && (
          <>
            <h2 style={{ marginTop: 0 }}>What-If Simulation</h2>
            <p className="note" style={{ marginTop: 0 }}>
              Manual sliders are isolated here and never overwrite Live Monitoring or Forecast data.
            </p>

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
                className="pill-btn"
                onClick={handleInitFromLatestWeather}
              >
                Use latest weather
              </button>
              <button
                type="button"
                className="pill-btn"
                onClick={() => updateSliders(DEFAULT_WHAT_IF)}
              >
                Reset scenario
              </button>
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
                  Modeled overflow: <b>{activeTotal.toLocaleString()} m³</b>
                  <span className={`source-badge ${isAiEstimate ? 'ai' : 'swmm'}`}>
                    {isAiEstimate ? 'AI Estimate' : 'SWMM Simulated'}
                  </span>
                </div>
                {isAiEstimate && (
                  <div className="note" style={{ margin: '4px 0 0' }}>{RF_CONFIDENCE_NOTE}</div>
                )}
                {!isAiEstimate && data?.avoided_clear_drains > 0 && (
                  <div className="lead-avoided">
                    With clear drains: <b>{data.avoided_clear_drains.toLocaleString()} m³</b> avoided.
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {mapFallback && (
          <div className="warn-note" style={{ marginTop: 8 }}>
            Offline map fallback active (basemap style unavailable).
          </div>
        )}
        {satError && (
          <div className="warn-note" style={{ marginTop: 8 }}>
            Satellite imagery failed to load; returned to 3D Map view.
          </div>
        )}

        {metaToShow && (
          <details className="model-details">
            <summary>Model assumptions &amp; details</summary>
            <div style={{ marginTop: 6, lineHeight: 1.45 }}>
              <div>Elevation: {metaToShow.elevation_source} ({metaToShow.elevation_datum}).</div>
              <div>Datum: Tide MSL = CD {metaToShow.cd_to_msl_offset_m} m (Apollo Bandar).</div>
              {metaToShow.continuity_error && (
                <div>
                  SWMM continuity: Runoff {metaToShow.continuity_error.runoff_pct}%, Routing {metaToShow.continuity_error.routing_pct}%.
                </div>
              )}
              <div>Drain sizing: Rational + Manning at {metaToShow.design_rainfall_mm_h} mm/h (Outfall Ø {metaToShow.outfall_diam_m} m).</div>
              <div>SWMM ALLOW_PONDING NO — overflow volume ≠ surface water depth.</div>
              <div>BMC holding tanks and dewatering pumps are not modeled.</div>
            </div>
          </details>
        )}
      </aside>

      {/* RIGHT PANEL */}
      {isLive && liveData && (
        <aside className="glass-panel alerts-panel">
          <h2 style={{ marginTop: 0 }}>Flood Intelligence</h2>
          <div className="stat-grid">
            <div className="stat-card">
              <div className="stat-label">Overall modeled risk</div>
              <div className="stat-value" style={{ color: COLORS[liveData.simulation.overall_risk] || '#edf2f7' }}>
                {liveData.simulation.overall_risk}
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Latest interval overflow</div>
              <div className="stat-value">
                {(liveData.simulation.latest_interval_overflow_m3 ?? 0).toLocaleString()} m³
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Affected roads</div>
              <div className="stat-value">{liveData.simulation.affected_roads} / 66</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Overflowing junctions</div>
              <div className="stat-value">{liveData.simulation.overflowing_junctions} / 48</div>
            </div>
          </div>

          <div className="note">
            Cumulative 6h warm-up overflow: <b>{(liveData.simulation.cumulative_history_overflow_m3 ?? 0).toLocaleString()} m³</b>
          </div>

          {liveData.simulation.empty_state_message && (
            <div className="empty-state">
              {liveData.simulation.empty_state_message}
            </div>
          )}

          <div className="vp-card">
            <div style={{ fontWeight: 700, marginBottom: 2 }}>
              Vulnerable Places (OpenStreetMap)
            </div>
            <div>
              Near High/Severe roads (≤{NEAR_RISK_RADIUS_M} m):{' '}
              <b style={{ color: nearRiskPlaces.length ? '#fb7185' : '#94a3b8' }}>
                {nearRiskPlaces.length} / {enrichedPlaces.features.length}
              </b>
            </div>
            <div className="note" style={{ margin: '2px 0 0' }}>
              Hospitals: {placeCounts.hospital} · Schools: {placeCounts.school} · Elder homes: {placeCounts.elder_home} (mapped in OSM)
            </div>
          </div>

          <h2>Drain Conditions</h2>
          <div className="stat-card" style={{ marginBottom: 8 }}>
            <div style={{ fontSize: 12 }}>
              <b>{liveData.drains.total_drains}</b> modeled drains · Avg blockage: <b>{liveData.drains.avg_blockage_pct}%</b>
            </div>
            <div className="note" style={{ margin: '3px 0 0' }}>
              Known: {liveData.drains.known_conditions} · Assumed: {liveData.drains.assumed_conditions}.{' '}
              {liveData.drains.transparency_message}
            </div>
          </div>

          <h2>Alerts ({groupedAlerts.length} streets)</h2>
          {visibleAlerts.length ? (
            <ul className="alert-list">
              {visibleAlerts.map((r) => (
                <li key={r.name}>
                  <button type="button" className="alert-btn" onClick={() => flyToRoad(r)}>
                    <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>: {r.name} · {r.volume.toLocaleString()} m³
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="note">No Moderate, High, or Severe modeled alerts right now.</p>
          )}
        </aside>
      )}

      {isForecast && forecastData && currentFrame && (
        <aside className="glass-panel alerts-panel">
          <h2 style={{ marginTop: 0 }}>Forecast Flood Intelligence · {currentFrame.time}</h2>
          <div className="stat-grid">
            <div className="stat-card">
              <div className="stat-label">Interval overflow</div>
              <div className="stat-value">{currentFrame.total_m3.toLocaleString()} m³</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Affected roads</div>
              <div className="stat-value">{currentFrame.affected_roads} / 66</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Forecast total (3h+2h)</div>
              <div className="stat-value">{forecastData.total_m3.toLocaleString()} m³</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">History warm-up total</div>
              <div className="stat-value">{forecastData.history_cumulative_m3.toLocaleString()} m³</div>
            </div>
          </div>

          {!forecastData.has_overflow && (
            <div className="empty-state">
              No modeled overflow under the forecast rainfall conditions.
            </div>
          )}

          <div className="vp-card" style={{ marginBottom: 8 }}>
            <div style={{ fontWeight: 700, marginBottom: 2 }}>
              Vulnerable Places (OpenStreetMap)
            </div>
            <div>
              Near High/Severe roads (≤{NEAR_RISK_RADIUS_M} m):{' '}
              <b style={{ color: nearRiskPlaces.length ? '#fb7185' : '#94a3b8' }}>
                {nearRiskPlaces.length} / {enrichedPlaces.features.length}
              </b>
            </div>
            <div className="note" style={{ margin: '2px 0 0' }}>
              Hospitals: {placeCounts.hospital} · Schools: {placeCounts.school} · Elder homes: {placeCounts.elder_home} (mapped in OSM)
            </div>
          </div>

          <CompactBarChart
            title="Affected Roads vs Time"
            items={forecastData.frames}
            valueKey="affected_roads"
            unit="roads"
            barColor="#e8701a"
            activeIndex={currentFrame.index}
            onSelect={(i) => { setIsPlaying(false); setFrameIdx(i) }}
            height={44}
          />

          {forecastData.stagnant_roads?.length > 0 && (
            <div className="vp-card" style={{ marginTop: 8 }}>
              <div style={{ fontWeight: 700, marginBottom: 4 }}>
                <span className="stagnant-badge">Possible stagnant water (model estimate)</span>
              </div>
              <ul className="alert-list" style={{ marginTop: 4 }}>
                {forecastData.stagnant_roads.slice(0, 5).map((sr) => (
                  <li key={sr.id}>
                    <button
                      type="button"
                      className="alert-btn"
                      onClick={() => flyToRoad({ center: sr.center, name: sr.name })}
                    >
                      <b>{sr.name}</b> ({sr.id}) · {sr.recovery_intervals_wet}/{sr.recovery_intervals_total} tail intervals wet
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <h2>Forecast Alerts ({forecastData.alerts?.length || 0} streets)</h2>
          {forecastData.alerts?.length ? (
            <ul className="alert-list">
              {forecastData.alerts.slice(0, 6).map((a) => (
                <li key={a.street}>
                  <button type="button" className="alert-btn" onClick={() => flyToRoad({ center: a.center, name: a.street })}>
                    <div style={{ fontWeight: 700, color: COLORS[a.severity] }}>
                      {a.severity}: {a.street} ({a.window})
                    </div>
                    <div style={{ fontSize: 11, color: '#cbd5e1', marginTop: 2 }}>{a.message}</div>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="note">No Moderate, High, or Severe forecast alerts.</p>
          )}
        </aside>
      )}

      {isWhatIf && data && (
        <aside className={`glass-panel alerts-panel ${isAiEstimate ? 'is-updating' : ''}`}>
          {isAiEstimate && <div className="updating-label">Updating with SWMM</div>}
          <h2 style={{ marginTop: 0 }}>Drain Cleaning Priority (SWMM)</h2>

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

          {plan && (
            <div className="plan-card">
              <div className="plan-header">
                <b>Step-by-step best choice</b>
                <button type="button" className="pill-btn" onClick={() => setPlan(null)}>Clear</button>
              </div>
              <div style={{ marginBottom: 6 }}>
                Before: <b>{plan.before_total.toLocaleString()} m³</b> → After: <b>{plan.after_total.toLocaleString()} m³</b>{' '}
                (<b>-{plan.total_saved.toLocaleString()} m³</b>)
              </div>
              <ol style={{ marginBottom: 0 }}>
                {plan.steps.map((st) => (
                  <li key={st.drain} style={{ marginBottom: 4 }}>
                    <b>{st.name}</b> ({st.drain}): <b>-{st.saved.toLocaleString()} m³</b>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {cleanDrain && (
            <div className="before-after">
              <div>
                <div>Cleaned: <b>{cleanDrain.name}</b> ({cleanDrain.id})</div>
                {cleanResultReady ? (
                  <div>
                    Before: <b>{cleanDrain.beforeTotal.toLocaleString()} m³</b> → After: <b>{data.total.toLocaleString()} m³</b>
                  </div>
                ) : (
                  <div className="note" style={{ margin: '2px 0 0' }}>Running SWMM…</div>
                )}
              </div>
              <button type="button" className="pill-btn" onClick={() => setCleanDrain(null)}>Undo</button>
            </div>
          )}

          {data.priority.length ? (
            <ol>
              {data.priority.map((p) => (
                <li key={p.drain}>
                  <div><b>{p.name}</b> ({p.drain}): {p.saved.toLocaleString()} m³ less</div>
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
              Upstream-hold effect: Cleaning <b>{data.worsened[0].name}</b> ({data.worsened[0].drain}) would increase downstream flooding by{' '}
              <b>{Math.abs(data.worsened[0].saved).toLocaleString()} m³</b>.
            </p>
          )}

          <div className="vp-card">
            <div style={{ fontWeight: 700, marginBottom: 2 }}>
              Vulnerable Places (OpenStreetMap)
            </div>
            <div>
              Near High/Severe roads (≤{NEAR_RISK_RADIUS_M} m):{' '}
              <b style={{ color: nearRiskPlaces.length ? '#fb7185' : '#94a3b8' }}>
                {nearRiskPlaces.length} / {enrichedPlaces.features.length}
              </b>
            </div>
            <div className="note" style={{ margin: '2px 0 0' }}>
              Hospitals: {placeCounts.hospital} · Schools: {placeCounts.school} · Elder homes: {placeCounts.elder_home} (mapped in OSM)
            </div>
          </div>

          {data.repair_ranking?.length > 0 && (
            <div className="vp-card" style={{ marginBottom: 8 }}>
              <div style={{ fontWeight: 700, marginBottom: 4 }}>
                Repair Value Ranking <span className="note">(cost assumed: ₹250/m)</span>
              </div>
              <ol style={{ margin: 0, paddingLeft: 18 }}>
                {data.repair_ranking.map((r) => (
                  <li key={r.drain} style={{ marginBottom: 3, fontSize: 12 }}>
                    <b>{r.name}</b> ({r.drain}): <b>{r.m3_per_1000_inr}</b> m³/₹1,000
                    <span className="note"> · assumed cost ₹{Math.round(r.assumed_cost_inr).toLocaleString()}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}

          <h2>Alerts ({groupedAlerts.length} streets)</h2>
          {visibleAlerts.length ? (
            <>
              <ul className="alert-list">
                {visibleAlerts.map((r) => (
                  <li key={r.name}>
                    <button type="button" className="alert-btn" onClick={() => flyToRoad(r)}>
                      <div>
                        <span style={{ color: COLORS[r.severity], fontWeight: 700 }}>{r.severity}</span>: {r.name} · {r.volume.toLocaleString()} m³
                      </div>
                      <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
                        Clear: {formatWhatIfDrop(r.what_if?.clear_drains_drop)} · Tide 0: {formatWhatIfDrop(r.what_if?.zero_tide_drop)} · Rain 25: {formatWhatIfDrop(r.what_if?.rain_25_drop)}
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
            <p className="note">All roads at Low modeled risk.</p>
          )}
        </aside>
      )}

      {/* Legend */}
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
        <span className="legend-item">
          <span className="swatch" style={{ background: PLACE_COLORS.hospital, borderRadius: '50%' }} />
          Hospital
        </span>
        <span className="legend-item">
          <span className="swatch" style={{ background: PLACE_COLORS.school, borderRadius: '50%' }} />
          School
        </span>
      </div>

      {/* Bottom Status Bar */}
      <footer className="glass-panel bottom-status">
        <span>
          <span className={`status-dot ${weatherDot}`} />
          Weather: <b>{liveData?.weather?.provider || 'Open-Meteo'}</b> ({liveStateLabel})
        </span>
        <span>
          <span className={`status-dot ${liveData?.tide?.is_assumed ? 'warn' : 'ok'}`} />
          Tide: <b>{liveData?.tide?.is_assumed ? `Assumed (${liveData.tide.current_tide_cd_m} m CD)` : 'Verified'}</b>
        </span>
        <span>
          <span className="status-dot warn" />
          Drains: <b>Assumed ({liveData?.drains?.avg_blockage_pct ?? 20}% avg)</b>
        </span>
        <span>
          <span className={`status-dot ${liveLoading || forecastLoading || loading ? 'busy' : 'ok'}`} />
          SWMM: <b>{liveLoading || forecastLoading || loading ? 'Simulating' : 'Ready'}</b>
        </span>
        <span>Last update: <b>{lastUpdatedText}</b></span>
      </footer>

      {/* Scenario Comparison Modal */}
      {compareOpen && (
        <div className="glass-panel compare-modal">
          <div className="plan-header">
            <b>Compare scenarios (SWMM)</b>
            <button type="button" className="pill-btn" onClick={() => setCompareOpen(false)}>Close</button>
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
                  <div>Total overflow: <b>{row.total.toLocaleString()} m³</b></div>
                  <div>
                    High: <b style={{ color: COLORS.High }}>{row.high_roads}</b> · Severe: <b style={{ color: COLORS.Severe }}>{row.severe_roads}</b>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Simulated English Alert Preview Modal */}
      {alertModalOpen && (
        <div className="glass-panel report-modal">
          <div className="plan-header">
            <div>
              <b style={{ fontSize: 15 }}>English Alert Preview — Simulated</b>
              <div className="note" style={{ margin: '2px 0 0' }}>
                Simulated only — no real SMS, voice call, or WhatsApp message is sent.
              </div>
            </div>
            <button type="button" className="pill-btn" onClick={() => setAlertModalOpen(false)}>Close</button>
          </div>
          <div className="alert-preview-box">
            {buildSimulatedAlertText({
              modeLabel: isLive
                ? 'Live Monitoring (model-estimated weather + SWMM)'
                : isForecast
                  ? (forecastData?.source === 'sample'
                    ? 'Forecast (synthetic demo rainfall)'
                    : 'Forecast (Open-Meteo + SWMM)')
                  : `What-If Simulation (rain ${s.rain} mm/h, tide ${s.tide} m CD, blockage ${s.blockage}%)`,
              criticalStreets: groupedAlerts.filter((r) => r.severity === 'High' || r.severity === 'Severe'),
              nearPlaces: nearRiskPlaces,
              generatedAt: new Date().toLocaleString(),
            })}
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 12.5 }}>
            <input
              type="checkbox"
              checked={alertApproved}
              onChange={(e) => setAlertApproved(e.target.checked)}
              style={{ width: 'auto', margin: 0 }}
            />
            Official review: I approve this simulated English alert preview.
          </label>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 10 }}>
            <button
              type="button"
              className="pill-btn active"
              disabled={!alertApproved || Boolean(alertDispatchedAt)}
              onClick={() => setAlertDispatchedAt(new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST')}
            >
              {alertDispatchedAt ? 'Simulated Dispatch Recorded' : 'Approve & Simulate Dispatch'}
            </button>
            {alertDispatchedAt && (
              <span className="note" style={{ margin: 0 }}>
                Simulated only at {alertDispatchedAt} — zero real messages sent.
              </span>
            )}
          </div>
        </div>
      )}

      {/* Report Modal */}
      {report && (
        <div className="glass-panel report-modal">
          <div className="plan-header">
            <div>
              <b style={{ fontSize: 15 }}>FloodWhy 360 — Report</b>
              <div className="note" style={{ margin: '2px 0 0' }}>Generated: {report.generatedAt}</div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button type="button" className="pill-btn" onClick={handleCopySummary}>
                {copiedSummary ? 'Copied!' : 'Copy summary'}
              </button>
              <button type="button" className="pill-btn active" onClick={() => downloadReportPdf(report)}>
                Download PDF
              </button>
              <button type="button" className="pill-btn" onClick={() => setReport(null)}>Close</button>
            </div>
          </div>

          <div style={{ marginTop: 6 }}><b>Mode:</b> {report.modeLabel}</div>
          <div className="note" style={{ margin: '2px 0 4px' }}><b>Weather:</b> {report.weatherSource} (Valid: {report.weatherValidAt})</div>
          <div className="note" style={{ margin: '2px 0 4px' }}><b>Tide:</b> {report.tideSource} · <b>Drains:</b> {report.drainSource}</div>
          <div className="note" style={{ margin: '2px 0 6px' }}>{report.scenarioLine}</div>
          {report.freshnessWarning && <div className="warn-note">{report.freshnessWarning}</div>}

          {report.mapSnapshot && (
            <>
              <img src={report.mapSnapshot} alt="Map snapshot" className="report-snapshot" />
              {report.imageryCredit && (
                <div className="note" style={{ marginTop: -4, marginBottom: 8, fontSize: 10.5 }}>{report.imageryCredit}</div>
              )}
            </>
          )}

          <h2>Modeled Flood Summary</h2>
          <div>
            Modeled overflow: <b>{report.totalM3.toLocaleString()} m³</b> · Severe: <b style={{ color: COLORS.Severe }}>{report.severityCounts.Severe}</b>, High: <b style={{ color: COLORS.High }}>{report.severityCounts.High}</b>, Moderate: <b style={{ color: COLORS.Moderate }}>{report.severityCounts.Moderate}</b>, Low: <b style={{ color: COLORS.Low }}>{report.severityCounts.Low}</b>
          </div>

          <h2>Critical Streets ({report.alertCount})</h2>
          {report.criticalStreets.length ? (
            <ul>
              {report.criticalStreets.map((st) => (
                <li key={st.name}>
                  <span style={{ color: COLORS[st.severity], fontWeight: 700 }}>{st.severity}</span>: {st.name} · {st.volume.toLocaleString()} m³
                </li>
              ))}
            </ul>
          ) : (
            <div className="note">No modeled overflow under the current input conditions.</div>
          )}

          <h2>Assumptions &amp; Limitations</h2>
          <ul>{report.limitations.map((lim) => <li key={lim}>{lim}</li>)}</ul>

          <h2>Data Sources &amp; Licences</h2>
          <ul>{report.sources.map((src) => <li key={src}>{src}</li>)}</ul>
        </div>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
