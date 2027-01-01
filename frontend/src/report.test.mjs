import assert from 'node:assert/strict'
import test from 'node:test'
import { buildReportData, formatWhatsAppSummary } from './report.js'

test('report current total, risk counts, and critical streets match simulation before cleaning', () => {
  const data = {
    total: 159960,
    avoided_clear_drains: 25000,
    roads: [
      { id: 'R1', name: 'Road A', severity: 'Severe', volume: 90000 },
      { id: 'R2', name: 'Road B', severity: 'High', volume: 69960 },
    ],
  }
  const plan = {
    before_total: 159960,
    after_total: 140000,
    total_saved: 19960,
    steps: [
      { step: 1, drain: 'R1', name: 'Road A', saved: 12000, after_total: 147960 },
      { step: 2, drain: 'R2', name: 'Road B', saved: 7960, after_total: 140000 },
    ],
    roads: [
      { id: 'R1', name: 'Road A', severity: 'Moderate', volume: 70000 },
      { id: 'R2', name: 'Road B', severity: 'Moderate', volume: 70000 },
    ],
  }
  const report = buildReportData({
    mode: 'what_if',
    isForecast: false,
    s: { rain: 90, tide: 2, blockage: 80 },
    data,
    plan,
    forecastData: null,
    currentFrame: null,
    groupedAlerts: data.roads,
    mapSnapshot: null,
  })

  assert.equal(report.totalM3, data.total)
  assert.equal(report.severityCounts.Severe, 1)
  assert.equal(report.severityCounts.High, 1)
  assert.equal(report.severityCounts.Moderate, 0)
  assert.equal(report.cleaningSection.after_total, plan.after_total)
  assert.equal(report.cleaningSection.total_saved, 19960)

  const wa = formatWhatsAppSummary(report)
  assert.ok(wa.includes(`${(159960).toLocaleString()} m³`))
  assert.ok(wa.includes(`after cleaning: ${(140000).toLocaleString()} m³`))
  assert.ok(wa.includes('relative modeled risk level'))
  assert.equal(report.imageryCredit, null)

  const satReport = buildReportData({
    mode: 'what_if',
    isForecast: false,
    s: { rain: 90, tide: 2, blockage: 80 },
    data,
    plan,
    forecastData: null,
    currentFrame: null,
    groupedAlerts: data.roads,
    mapSnapshot: 'data:image/png;base64,abc',
    mapView: 'satellite',
  })
  assert.ok(satReport.imageryCredit?.includes('Powered by Esri'))
  assert.ok(satReport.sources.some((src) => src.includes('Esri World Imagery')))
})

test('live monitoring report includes weather, tide, drain sources and freshness warning', () => {
  const liveData = {
    weather: {
      provider: 'Open-Meteo',
      data_type: 'weather_model_estimate',
      valid_at: '2026-12-29T22:15:00+05:30',
      is_stale: true,
      current: { rainfall_intensity_mm_h: 0.0 },
      history: { total_precipitation_mm: 0.0 },
    },
    tide: {
      is_assumed: true,
      current_tide_cd_m: 2.0,
      source: 'Assumed constant tide',
    },
    drains: {
      source_file: 'backend/data/drain_conditions.json',
      avg_blockage_pct: 20,
      assumed_conditions: 66,
    },
    simulation: {
      latest_interval_overflow_m3: 0,
      cumulative_history_overflow_m3: 0,
      roads: [{ id: 'R1', name: 'Road A', severity: 'Low', volume: 0 }],
    },
  }
  const report = buildReportData({
    mode: 'live',
    liveData,
    groupedAlerts: [],
    mapSnapshot: null,
  })
  assert.equal(report.isLive, true)
  assert.ok(report.weatherSource.includes('Open-Meteo'))
  assert.ok(report.tideSource.includes('Assumed'))
  assert.ok(report.freshnessWarning?.includes('stale'))
  const wa = formatWhatsAppSummary(report)
  assert.ok(wa.includes('No modeled overflow'))
})
