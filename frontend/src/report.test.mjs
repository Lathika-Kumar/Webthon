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
    isForecast: false,
    s: { rain: 90, tide: 2, blockage: 80 },
    data,
    plan,
    forecastData: null,
    currentFrame: null,
    groupedAlerts: data.roads,
    mapSnapshot: null,
  })

  // Current flooding and severity counts must equal the BEFORE-cleaning simulation
  assert.equal(report.totalM3, data.total)
  assert.equal(report.severityCounts.Severe, 1)
  assert.equal(report.severityCounts.High, 1)
  assert.equal(report.severityCounts.Moderate, 0)
  // After-cleaning total appears only inside cleaningSection
  assert.equal(report.cleaningSection.after_total, plan.after_total)
  assert.equal(report.cleaningSection.total_saved, 19960)

  const wa = formatWhatsAppSummary(report)
  assert.ok(wa.includes(`${(159960).toLocaleString()} m³`))
  assert.ok(wa.includes(`after cleaning: ${(140000).toLocaleString()} m³`))
  assert.ok(!wa.includes('m³/m'))
  assert.ok(wa.includes('relative modeled risk level'))
  assert.equal(report.imageryCredit, null)
  assert.ok(!report.sources.some((src) => src.includes('Esri World Imagery')))

  const satReport = buildReportData({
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
