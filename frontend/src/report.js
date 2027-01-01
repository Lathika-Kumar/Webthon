import { jsPDF } from 'jspdf'

export const ESRI_ATTRIBUTION =
  'Powered by Esri | Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community'

export const DATA_SOURCES = [
  'OpenStreetMap road network via OSMnx — ODbL licence (48 junctions, 66 roads)',
  'FABDEM terrain (projects/sat-io/open-datasets/FABDEM) — CC BY-NC-SA 4.0, Hawker et al. (2022), DOI: 10.1088/1748-9326/ac4d4f',
  'Survey of India / PSMSL Apollo Bandar tide datum reference (MSL = CD - 2.50 m)',
  'BRIMSTOWAD design rainfall (50 mm/h, MCGM/BMC) for Rational + Manning pipe sizing',
  'OpenFreeMap dark vector basemap & 3D buildings (OpenMapTiles / OpenStreetMap)',
]

export const REQUIRED_LIMITATIONS = [
  'Model-estimated weather is not a direct weather station observation.',
  'Simulated flooding is not physically detected flooding; SWMM uses ALLOW_PONDING NO.',
  'Stormwater drains (diameters, depths, catchments, imperviousness, blockages) are ASSUMED unless verified BMC inspection data is loaded.',
  'Tide has no modeled effect at this location (FABDEM outfall N44 invert 3.23 m MSL is above the 5.0 m CD / +2.50 m MSL max tide).',
  "BMC's holding tanks and dewatering pumps (e.g., at Hindmata) are not modelled.",
  'Model results are not validated against real flood observations.',
]

export function buildReportData({
  mode,
  isForecast,
  s,
  data,
  plan,
  liveData,
  forecastData,
  currentFrame,
  groupedAlerts,
  mapSnapshot,
  mapView = 'default',
}) {
  const effectiveMode = mode || (isForecast ? 'forecast' : 'what_if')
  const isLive = effectiveMode === 'live'
  const isFc = effectiveMode === 'forecast'
  const generatedAt = new Date().toLocaleString()
  const isSample = isFc && forecastData?.source === 'sample'

  const roads = isLive
    ? (liveData?.simulation?.roads || [])
    : isFc
      ? (currentFrame?.roads || [])
      : (data?.roads || [])

  const severityCounts = { Low: 0, Moderate: 0, High: 0, Severe: 0 }
  for (const r of roads) {
    severityCounts[r.severity] = (severityCounts[r.severity] || 0) + 1
  }

  let modeLabel = 'What-If Simulation — Constant 2-hour rainfall (SWMM Simulated)'
  let scenarioLine = `Rainfall: ${s?.rain ?? 0} mm/h | Tide: ${s?.tide ?? 0} m CD | Blockage (all drains): ${s?.blockage ?? 0}%`
  let totalM3 = data?.total ?? 0
  let weatherSource = 'Manual user input (What-If Simulation)'
  let weatherValidAt = generatedAt
  let freshnessWarning = null
  let tideSource = 'Manual user input (What-If Simulation)'
  let drainSource = 'Manual global blockage slider (What-If Simulation)'

  if (isLive && liveData) {
    const cur = liveData.weather?.current
    const sim = liveData.simulation
    modeLabel = 'Live Monitoring — Current Weather Model Estimate + SWMM Simulated'
    weatherSource = `${liveData.weather?.provider || 'Open-Meteo'} (${liveData.weather?.data_type || 'weather_model_estimate'})`
    weatherValidAt = liveData.weather?.valid_at || generatedAt
    if (liveData.weather?.is_stale) {
      freshnessWarning = 'Weather data is stale (cached fallback) or unavailable.'
    }
    tideSource = liveData.tide?.is_assumed
      ? `Assumed tide: ${liveData.tide.current_tide_cd_m} m CD (${liveData.tide.source})`
      : `${liveData.tide?.source || 'Verified tide'}: ${liveData.tide?.current_tide_cd_m} m CD`
    drainSource = `${liveData.drains?.source_file || 'drain_conditions.json'} (avg ${liveData.drains?.avg_blockage_pct ?? 20}%, ${liveData.drains?.assumed_conditions ?? 66} assumed)`
    totalM3 = sim?.latest_interval_overflow_m3 ?? 0
    scenarioLine =
      `Current rain intensity: ${cur?.rainfall_intensity_mm_h?.toFixed?.(2) ?? 0} mm/h | ` +
      `6h history total: ${liveData.weather?.history?.total_precipitation_mm?.toFixed?.(2) ?? 0} mm | ` +
      `Tide: ${liveData.tide?.current_tide_cd_m ?? 2.0} m CD | ` +
      `Avg blockage: ${liveData.drains?.avg_blockage_pct ?? 20}% | ` +
      `Hist. cumulative overflow: ${(sim?.cumulative_history_overflow_m3 ?? 0).toLocaleString()} m³`
  } else if (isFc && forecastData) {
    modeLabel = isSample
      ? 'Forecast — Demonstration using synthetic rainfall data (INVENTED)'
      : 'Forecast — Open-Meteo 3-hour forecast + 2h recovery (SWMM Simulated)'
    weatherSource = isSample
      ? 'Synthetic sample_forecast.json (demo only — NOT live forecast)'
      : `Open-Meteo Forecast (${forecastData.temporal_resolution || 'minutely_15'})`
    weatherValidAt = forecastData.window_start && forecastData.window_end
      ? `${forecastData.window_start} → ${forecastData.window_end}`
      : (forecastData.retrieved_at || generatedAt)
    if (forecastData.is_stale) {
      freshnessWarning = 'Forecast weather data is stale (cached fallback) or unavailable.'
    }
    tideSource = forecastData.tide?.is_assumed
      ? `Assumed tide: ${forecastData.tide.current_tide_cd_m} m CD`
      : `${forecastData.tide?.source || 'Verified tide'}: ${forecastData.tide?.current_tide_cd_m} m CD`
    drainSource = `${forecastData.drains?.source_file || 'drain_conditions.json'} (avg ${forecastData.drains?.avg_blockage_pct ?? 20}%, assumed)`
    totalM3 = currentFrame?.total_m3 ?? 0
    scenarioLine = currentFrame
      ? `Time: ${currentFrame.time}${currentFrame.is_drain_tail ? ' (assumed recovery)' : ` (${currentFrame.rain_mm_h} mm/h)`} | ` +
        `Peak: ${(forecastData.peak?.total_m3 ?? 0).toLocaleString()} m³${forecastData.has_overflow ? ` at ${forecastData.peak.time}` : ' (no modeled overflow)'} | ` +
        `Max affected roads: ${forecastData.max_affected_roads ?? 0}`
      : 'Forecast frame unavailable.'
  }

  const sources = [...DATA_SOURCES]
  const imageryCredit = mapView === 'satellite' ? ESRI_ATTRIBUTION : null
  if (imageryCredit) {
    sources.push(`Esri World Imagery — ${imageryCredit}`)
  }
  if (isLive) {
    sources.push(`Weather: ${weatherSource}`)
    sources.push(`Tide: ${tideSource}`)
    sources.push(`Drains: ${drainSource}`)
  } else if (isFc) {
    sources.push(
      isSample
        ? 'Sample monsoon forecast JSON — DEMONSTRATION USING SYNTHETIC RAINFALL DATA (not live)'
        : `Weather: ${weatherSource}`,
    )
    sources.push(`Tide: ${tideSource}`)
    sources.push(`Drains: ${drainSource}`)
  }

  let cleaningSection = null
  if (!isLive && !isFc && plan && plan.steps?.length) {
    const stepSum = plan.steps.reduce((acc, st) => acc + st.saved, 0)
    cleaningSection = {
      title: '3-drain cleaning plan (Step-by-step best choice, SWMM Simulated)',
      before_total: plan.before_total,
      after_total: plan.after_total,
      total_saved: stepSum,
      steps: plan.steps.map((st) => ({
        step: st.step,
        label: `${st.name} (${st.drain})`,
        saved: st.saved,
        after_total: st.after_total,
      })),
    }
  }

  return {
    generatedAt,
    area: 'Hindmata, Dadar East, Mumbai (19.009285, 72.841870)',
    mode: effectiveMode,
    modeLabel,
    isForecast: isFc,
    isLive,
    isSample,
    weatherSource,
    weatherValidAt,
    freshnessWarning,
    tideSource,
    drainSource,
    scenarioLine,
    totalM3,
    fiveHourTotalM3: isFc ? (forecastData?.total_m3 ?? null) : null,
    peak: isFc ? (forecastData?.peak ?? null) : null,
    avoidedClearDrains: !isLive && !isFc ? (data?.avoided_clear_drains ?? 0) : null,
    severityCounts,
    alertCount: (groupedAlerts || []).length,
    criticalStreets: (groupedAlerts || []).slice(0, 8).map((r) => ({
      name: r.name || r.street,
      severity: r.severity,
      volume: r.volume ?? r.peak_volume_m3 ?? 0,
    })),
    cleaningSection,
    limitations: REQUIRED_LIMITATIONS,
    sources,
    imageryCredit,
    mapSnapshot: mapSnapshot || null,
  }
}

export function formatWhatsAppSummary(report) {
  const lines = []
  lines.push(`*FloodWhy 360 — Hindmata, Dadar East, Mumbai*`)
  lines.push(`Generated: ${report.generatedAt}`)
  if (report.isSample) lines.push(`⚠️ *DEMONSTRATION USING SYNTHETIC RAINFALL DATA* (not live)`)
  if (report.freshnessWarning) lines.push(`⚠️ ${report.freshnessWarning}`)
  lines.push('')
  lines.push(`*Mode:* ${report.modeLabel}`)
  lines.push(`*Weather source:* ${report.weatherSource}`)
  lines.push(`*Tide source:* ${report.tideSource}`)
  lines.push(`*Drain conditions:* ${report.drainSource}`)
  lines.push(`${report.scenarioLine}`)
  lines.push(`Modeled overflow: *${report.totalM3.toLocaleString()} m³* (${report.severityCounts.Severe} Severe, ${report.severityCounts.High} High, ${report.severityCounts.Moderate} Moderate road segments — relative modeled risk level)`)
  if (report.criticalStreets.length) {
    const topNames = report.criticalStreets.slice(0, 3).map((st) => `${st.name} (${st.severity}, ${st.volume.toLocaleString()} m³)`).join('; ')
    lines.push(`*Where:* ${topNames}`)
  } else {
    lines.push(`*Where:* No modeled overflow under the current input conditions (all roads Low relative modeled risk).`)
  }
  if (report.cleaningSection?.steps?.length) {
    const actionText = report.cleaningSection.steps.slice(0, 3).map((st) => `${st.step}. ${st.label}`).join(', ')
    lines.push(`*Action:* Clean ${actionText}`)
    lines.push(`*Expected reduction:* ${report.cleaningSection.total_saved.toLocaleString()} m³ less modeled flooding (after cleaning: ${report.cleaningSection.after_total.toLocaleString()} m³)`)
  } else if (report.isForecast || report.isLive) {
    lines.push(`*Action:* Switch to What-If Simulation mode to test drain cleaning scenarios.`)
  } else {
    lines.push(`*Action:* No single drain cleaning reduces total flooding in this scenario.`)
  }
  lines.push('')
  lines.push(`_Note: Weather is model-estimated; drains are assumed; tide is fallback/assumed unless verified; BMC pumps/tanks not modelled; not validated against real floods._`)
  return lines.join('\n')
}

export function downloadReportPdf(report) {
  const doc = new jsPDF({ unit: 'mm', format: 'a4' })
  const margin = 14
  let y = 16
  const maxW = 210 - margin * 2

  const checkPage = (needed = 10) => {
    if (y + needed > 282) {
      doc.addPage()
      y = 16
    }
  }

  const writeWrapped = (text, size = 9.5, bold = false, gap = 4.5) => {
    doc.setFontSize(size)
    doc.setFont('helvetica', bold ? 'bold' : 'normal')
    const lines = doc.splitTextToSize(text, maxW)
    checkPage(lines.length * gap + 2)
    doc.text(lines, margin, y)
    y += lines.length * gap + 1.5
  }

  writeWrapped('FloodWhy 360 — Flood Monitoring & Scenario Report', 15, true, 6)
  writeWrapped(`Area: ${report.area}`, 9.5, false, 4.5)
  writeWrapped(`Generated: ${report.generatedAt}`, 9.5, false, 4.5)
  writeWrapped(`Mode: ${report.modeLabel}`, 9.5, true, 4.5)
  writeWrapped(`Weather: ${report.weatherSource} (Valid: ${report.weatherValidAt})`, 8.8, false, 4.2)
  writeWrapped(`Tide: ${report.tideSource}`, 8.8, false, 4.2)
  writeWrapped(`Drains: ${report.drainSource}`, 8.8, false, 4.2)
  if (report.freshnessWarning) {
    writeWrapped(`Data Freshness Warning: ${report.freshnessWarning}`, 8.8, true, 4.2)
  }
  writeWrapped(report.scenarioLine, 9, false, 4.2)

  if (report.mapSnapshot) {
    checkPage(report.imageryCredit ? 87 : 82)
    doc.addImage(report.mapSnapshot, 'PNG', margin, y, maxW, 78)
    y += 81
    if (report.imageryCredit) {
      writeWrapped(report.imageryCredit, 7.5, false, 3.4)
    } else {
      y += 2
    }
  }

  writeWrapped('Modeled Flood Summary', 11.5, true, 5)
  writeWrapped(
    `Modeled overflow: ${report.totalM3.toLocaleString()} m³ | Relative modeled risk level — Severe: ${report.severityCounts.Severe}, High: ${report.severityCounts.High}, Moderate: ${report.severityCounts.Moderate}, Low: ${report.severityCounts.Low}`,
    9.2,
    false,
    4.5,
  )
  if (report.avoidedClearDrains > 0) {
    writeWrapped(`With all drains clear (SWMM): ${report.avoidedClearDrains.toLocaleString()} m³ avoided.`, 9.2, false, 4.5)
  }

  writeWrapped(`Critical Streets (${report.alertCount} alerted streets)`, 11.5, true, 5)
  if (report.criticalStreets.length) {
    for (const st of report.criticalStreets) {
      writeWrapped(`- ${st.name}: ${st.severity} (${st.volume.toLocaleString()} m³)`, 9, false, 4.2)
    }
  } else {
    writeWrapped('No modeled overflow under the current input conditions.', 9, false, 4.2)
  }

  if (report.cleaningSection) {
    writeWrapped(report.cleaningSection.title, 11.5, true, 5)
    if (report.cleaningSection.after_total !== null) {
      writeWrapped(
        `Before cleaning: ${report.cleaningSection.before_total.toLocaleString()} m³ -> After cleaning: ${report.cleaningSection.after_total.toLocaleString()} m³ (-${report.cleaningSection.total_saved.toLocaleString()} m³)`,
        9.2,
        false,
        4.5,
      )
    }
    for (const st of report.cleaningSection.steps) {
      writeWrapped(`${st.step}. ${st.label}: -${st.saved.toLocaleString()} m³ modeled`, 9, false, 4.2)
    }
  }

  writeWrapped('Assumptions & Limitations', 11.5, true, 5)
  for (const lim of report.limitations) {
    writeWrapped(`- ${lim}`, 8.8, false, 4)
  }

  writeWrapped('Data Sources & Licences', 11.5, true, 5)
  for (const src of report.sources) {
    writeWrapped(`- ${src}`, 8.5, false, 3.8)
  }

  doc.save('floodwhy360-report.pdf')
}
