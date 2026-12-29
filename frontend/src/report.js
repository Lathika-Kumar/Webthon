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
  'Stormwater drains (diameters, depths, catchments, imperviousness) are ASSUMED, not surveyed BMC GIS data.',
  'Tide has no modeled effect at this location (FABDEM outfall N44 invert 3.23 m MSL is above the 5.0 m CD / +2.50 m MSL max tide).',
  "BMC's holding tanks and dewatering pumps (e.g., at Hindmata) are not modelled.",
  'Model results are not validated against real flood observations.',
]

export function buildReportData({
  isForecast,
  s,
  data,
  plan,
  forecastData,
  currentFrame,
  groupedAlerts,
  mapSnapshot,
  mapView = 'default',
}) {
  const generatedAt = new Date().toLocaleString()
  const isSample = isForecast && forecastData?.source === 'sample'
  // Always use the scenario BEFORE cleaning for current flooding, risk counts, and critical streets
  const roads = isForecast ? (currentFrame?.roads || []) : (data?.roads || [])
  const severityCounts = { Low: 0, Moderate: 0, High: 0, Severe: 0 }
  for (const r of roads) {
    severityCounts[r.severity] = (severityCounts[r.severity] || 0) + 1
  }

  const modeLabel = isForecast
    ? (isSample
        ? 'Forecast — Sample monsoon forecast (INVENTED SAMPLE DATA, modeled)'
        : 'Forecast — Open-Meteo 3-hour forecast (modeled)')
    : 'Manual — Constant 2-hour rainfall (SWMM verified)'

  const scenarioLine = isForecast && currentFrame && forecastData
    ? `Time: ${currentFrame.time}${currentFrame.is_drain_tail ? ' (drain-out)' : ` (${currentFrame.rain_mm_h} mm/h)`} | Peak: ${forecastData.peak.total_m3.toLocaleString()} m³ at ${forecastData.peak.time} | Tide: ${s.tide} m CD | Blockage: ${s.blockage}%`
    : `Rainfall: ${s.rain} mm/h | Tide: ${s.tide} m CD | Blockage (all drains): ${s.blockage}%`

  const totalM3 = isForecast && currentFrame
    ? currentFrame.total_m3
    : (data?.total ?? 0)

  const sources = [...DATA_SOURCES]
  const imageryCredit = mapView === 'satellite' ? ESRI_ATTRIBUTION : null
  if (imageryCredit) {
    sources.push(`Esri World Imagery — ${imageryCredit}`)
  }
  if (isForecast) {
    sources.push(
      isSample
        ? 'Sample monsoon forecast JSON — INVENTED SAMPLE DATA (not a live forecast)'
        : 'Open-Meteo Weather API — forecast-based 3-hour rainfall',
    )
  }

  let cleaningSection = null
  if (!isForecast && plan && plan.steps?.length) {
    const stepSum = plan.steps.reduce((acc, st) => acc + st.saved, 0)
    cleaningSection = {
      title: '3-drain cleaning plan (Step-by-step best choice, SWMM)',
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
    modeLabel,
    isForecast,
    isSample,
    scenarioLine,
    totalM3,
    fiveHourTotalM3: isForecast ? (forecastData?.total_m3 ?? null) : null,
    peak: isForecast ? (forecastData?.peak ?? null) : null,
    avoidedClearDrains: !isForecast ? (data?.avoided_clear_drains ?? 0) : null,
    severityCounts,
    alertCount: groupedAlerts.length,
    criticalStreets: groupedAlerts.slice(0, 8).map((r) => ({
      name: r.name,
      severity: r.severity,
      volume: r.volume,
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
  lines.push(`*FloodTwin AI — Hindmata, Dadar East, Mumbai*`)
  lines.push(`Generated: ${report.generatedAt}`)
  if (report.isSample) lines.push(`⚠️ *INVENTED SAMPLE FORECAST DATA* (not live)`)
  lines.push('')
  lines.push(`*What:* ${report.modeLabel}`)
  lines.push(`${report.scenarioLine}`)
  lines.push(`Current modeled flooding: *${report.totalM3.toLocaleString()} m³* (${report.severityCounts.Severe} Severe, ${report.severityCounts.High} High, ${report.severityCounts.Moderate} Moderate road segments — relative modeled risk level)`)
  if (report.criticalStreets.length) {
    const topNames = report.criticalStreets.slice(0, 3).map((st) => `${st.name} (${st.severity}, ${st.volume.toLocaleString()} m³)`).join('; ')
    lines.push(`*Where:* ${topNames}`)
  } else {
    lines.push(`*Where:* All roads at Low modeled risk.`)
  }
  if (report.cleaningSection?.steps?.length) {
    const actionText = report.cleaningSection.steps.slice(0, 3).map((st) => `${st.step}. ${st.label}`).join(', ')
    lines.push(`*Action:* Clean ${actionText}`)
    lines.push(`*Expected reduction:* ${report.cleaningSection.total_saved.toLocaleString()} m³ less modeled flooding (after cleaning: ${report.cleaningSection.after_total.toLocaleString()} m³)`)
  } else if (report.isForecast) {
    lines.push(`*Action:* Switch to Manual mode to run the SWMM drain cleaning plan.`)
  } else {
    lines.push(`*Action:* No single drain cleaning reduces total flooding in this scenario.`)
  }
  lines.push('')
  lines.push(`_Note: Drains are assumed; tide has no modeled effect here (N44 invert 3.23 m MSL > 2.50 m MSL max tide); BMC pumps/tanks not modelled; not validated against real floods._`)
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

  writeWrapped('FloodTwin AI — Flood Scenario Report', 15, true, 6)
  writeWrapped(`Area: ${report.area}`, 9.5, false, 4.5)
  writeWrapped(`Generated: ${report.generatedAt}`, 9.5, false, 4.5)
  writeWrapped(`Mode: ${report.modeLabel}`, 9.5, true, 4.5)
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

  writeWrapped('Flood Summary (Current Scenario, Before Cleaning)', 11.5, true, 5)
  writeWrapped(
    `Current modeled flooding: ${report.totalM3.toLocaleString()} m³ | Relative modeled risk level — Severe: ${report.severityCounts.Severe}, High: ${report.severityCounts.High}, Moderate: ${report.severityCounts.Moderate}, Low: ${report.severityCounts.Low}`,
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
    writeWrapped('All roads at Low relative modeled risk level.', 9, false, 4.2)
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

  doc.save('floodtwin-report.pdf')
}
