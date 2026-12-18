import test from 'node:test';
import assert from 'node:assert/strict';
import {
  assessComparisonOverlay,
  buildCsv,
  buildSelectionsCsv,
  filterObservations,
  groupObservations,
  periodTimestamp,
  selectHeadlineObservation,
  unitFamily,
} from './dashboard-core.mjs';

const observations = [
  { period: '2014', value: 28.1, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'TOTAL', area: 'TOTAL', age_group: 'ALL' },
  { period: '2023', value: 39.6, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'FEMALE', area: 'TOTAL', age_group: 'ALL' },
  { period: '2023', value: 34.6, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'MALE', area: 'TOTAL', age_group: 'ALL' },
  { period: '2023', value: 45.8, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'TOTAL', area: 'RURAL', age_group: 'ALL' },
  { period: '2023', value: 36.9, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'TOTAL', area: 'TOTAL', age_group: 'ALL' },
  { period: '2023', value: 37.1, unit: '%', geography: 'Namibia (national)', geography_code: 'NA', geography_type: 'national', sex: 'TOTAL', area: 'URBAN', age_group: 'ALL' },
];

test('headline unemployment selects the all-sex national total, not the last sorted subgroup', () => {
  const result = selectHeadlineObservation({ id: 'unemployment-rate', observations });
  assert.equal(result.value, 36.9);
  assert.equal(result.area, 'TOTAL');
  assert.equal(result.sex, 'TOTAL');
});

test('headline refuses to collapse dimensioned observations when no national total exists', () => {
  const result = selectHeadlineObservation({
    id: 'unemployment-rate',
    observations: observations.filter(row => row.area !== 'TOTAL' || row.sex !== 'TOTAL'),
  });
  assert.equal(result, null);
});

test('period filtering handles annual, monthly, and quarterly periods by year', () => {
  const data = [
    { period: '2024', value: 1 },
    { period: '2025-Q4', value: 2 },
    { period: '2026-01', value: 3 },
  ];
  assert.deepEqual(filterObservations(data, { fromYear: 2025, toYear: 2026 }).map(x => x.value), [2, 3]);
});

test('dimension grouping produces stable series and preserves every observation', () => {
  const grouped = groupObservations([
    { period: '2026-02', value: 2, zone: 'Zone 2' },
    { period: '2026-01', value: 1, zone: 'Zone 1' },
    { period: '2026-01', value: 3, zone: 'Zone 2' },
  ], ['zone']);
  assert.deepEqual(grouped.map(group => [group.key, group.points.map(x => x.period)]), [
    ['Zone 1', ['2026-01']],
    ['Zone 2', ['2026-01', '2026-02']],
  ]);
});

test('CSV applies current source and period filters and carries source metadata', () => {
  const csv = buildCsv([
    { id: 'gdp', name: 'GDP growth', source: 'World Bank', source_url: 'https://data.example/gdp', unit: '%', retrieved_at: '2026-12-01T08:00:00Z', observations: [{ period: '2024', value: 2.1, unit: '%' }, { period: '2025', value: 1.7, unit: '%' }] },
    { id: 'cpi', name: 'CPI', source: 'NSA', source_url: 'https://nsa.example/cpi', unit: '%', retrieved_at: '2026-12-01T08:00:00Z', observations: [{ period: '2025-10', value: 5.6, unit: '%' }, { period: '2026-10', value: 5.2, unit: '%' }] },
  ], { source: 'NSA', fromYear: 2026, toYear: 2026 });
  assert.match(csv, /CPI/);
  assert.match(csv, /2026-10/);
  assert.doesNotMatch(csv, /GDP growth|2025-10/);
});

test('current export honors catalog search, category, publisher, dates, and last-N controls', () => {
  const csv = buildCsv([
    { id: 'gdp-growth', name: 'GDP growth', source: 'World Bank', source_url: 'https://data.example/gdp', unit: '%', observations: [{ period: '2025', value: 1.7, unit: '%' }] },
    { id: 'trade-balance', name: 'Merchandise trade balance', source: 'NSA', source_url: 'https://nsa.example/trade', unit: 'N$ million', observations: [
      { period: '2026-07', value: -100, unit: 'N$ million' },
      { period: '2026-08', value: -200, unit: 'N$ million' },
      { period: '2026-09', value: -300, unit: 'N$ million' },
    ] },
    { id: 'trade-exports', name: 'Merchandise exports', source: 'NSA', source_url: 'https://nsa.example/trade', unit: 'N$ million', observations: [{ period: '2026-09', value: 400, unit: 'N$ million' }] },
  ], { source: 'NSA', category: 'trade', search: 'balance', fromYear: 2026, toYear: 2026, lastN: 1 });
  assert.match(csv, /trade-balance/);
  assert.match(csv, /2026-09/);
  assert.doesNotMatch(csv, /GDP growth|trade-exports|2026-08|2026-07/);
});


test('CSV scopes the current chart to its selected dimension', () => {
  const csv = buildCsv([{
    id: 'gdp-sector-share', name: 'GDP by industry', source: 'NSA', source_url: 'https://nsa.example/gdp', unit: '% of GDP', retrieved_at: '2026-12-01T08:00:00Z',
    observations: [
      { period: '2026-Q2', value: 6.2, unit: '% of GDP', sector: 'Mining and quarrying' },
      { period: '2026-Q2', value: 12.1, unit: '% of GDP', sector: 'Wholesale and retail trade' },
    ],
  }], { indicatorId: 'gdp-sector-share', dimensions: { sector: 'Mining and quarrying' } });
  assert.match(csv, /Mining and quarrying/);
  assert.doesNotMatch(csv, /Wholesale and retail trade/);
});

test('CSV protects spreadsheet cells from formula injection while retaining numeric negatives', () => {
  const csv = buildCsv([{
    id: 'test', name: '=HYPERLINK("https://evil.example")', source: 'NSA', source_url: 'https://nsa.example/x', unit: '%', retrieved_at: '2026-12-01T08:00:00Z',
    observations: [{ period: '2026-01', value: -2.5, unit: '%', source_note: '=1+1' }],
  }]);
  assert.match(csv, /'=HYPERLINK/);
  assert.match(csv, /,-2\.5,/);
  assert.match(csv, /'=1\+1/);
});

test('CSV keeps publisher status, cache state, release date, and source errors distinct', () => {
  const csv = buildCsv([{
    id: 'trade-balance', name: 'Merchandise trade balance', source: 'NSA', source_url: 'https://nsa.example/trade',
    download_url: 'https://nsa.example/trade.xlsx', release_url: 'https://nsa.example/release', release_date: '2026-11-11',
    reference_period: '2026-09', frequency: 'monthly', status: 'verified', source_state: 'stale',
    source_error: 'Source refresh failed', methodology: 'NSA Table 9', comparability_note: 'N$ million',
    retrieved_at: '2026-12-01T08:00:00Z',
    observations: [{ period: '2026-09', value: -4670.5, unit: 'N$ million', source_status: 'revised', revision: 'Latest bulletin revision', source_note: 'Table 1' }],
  }]);
  for (const value of ['trade', 'revised', 'stale', 'Source refresh failed', '2026-11-11', '2026-09', 'monthly', 'NSA Table 9', 'Latest bulletin revision']) {
    assert.ok(csv.includes(value), `CSV should include ${value}`);
  }
  assert.match(csv, /,-4670\.5,/);
});

test('periodTimestamp orders monthly, quarterly, and annual periods chronologically in calendar time', () => {
  assert.ok(periodTimestamp('2025-01') < periodTimestamp('2025-Q1'));
  assert.ok(periodTimestamp('2025-Q1') < periodTimestamp('2025'));
  assert.ok(periodTimestamp('2025') < periodTimestamp('2025-12'));
  assert.ok(periodTimestamp('2025-12') < periodTimestamp('2026-01'));
  assert.equal(periodTimestamp('2025-13'), null);
  assert.equal(periodTimestamp('bad'), null);
});

test('assessComparisonOverlay allows shared units, dual-axis for two mixed units, and rejects three mixed units', () => {
  assert.equal(unitFamily('% per annum'), 'percent_rate');
  assert.equal(unitFamily('% of GDP'), 'percent_gdp');
  assert.equal(
    assessComparisonOverlay([
      { unit: '%' },
      { unit: '% per annum' },
      { unit: '%' },
    ]).mode,
    'shared',
  );
  assert.equal(
    assessComparisonOverlay([
      { unit: '%' },
      { unit: 'N$ million' },
    ]).mode,
    'dual',
  );
  assert.equal(
    assessComparisonOverlay([
      { unit: '%' },
      { unit: 'N$ million' },
      { unit: '% of GDP' },
    ]).supported,
    false,
  );
});

test('buildSelectionsCsv exports multiple compared series with each series dimensions and filters', () => {
  const sectorIndicator = {
    id: 'gdp-sector-share', name: 'GDP by industry', source: 'NSA', source_url: 'https://nsa.example/gdp', unit: '% of GDP',
    observations: [
      { period: '2025-Q4', value: 6.1, unit: '% of GDP', sector: 'Mining and quarrying' },
      { period: '2026-Q1', value: 6.4, unit: '% of GDP', sector: 'Mining and quarrying' },
      { period: '2026-Q1', value: 11.9, unit: '% of GDP', sector: 'Wholesale and retail trade' },
    ],
  };
  const cpiIndicator = {
    id: 'ncpi-annual-inflation', name: 'Annual CPI', source: 'NSA', source_url: 'https://nsa.example/cpi', unit: '%',
    observations: [
      { period: '2025-12', value: 4.8, unit: '%' },
      { period: '2026-01', value: 5.1, unit: '%' },
    ],
  };
  const csv = buildSelectionsCsv([
    { indicator: sectorIndicator, dimensions: { sector: 'Mining and quarrying' } },
    { indicator: cpiIndicator, dimensions: {} },
  ], { fromYear: 2026, toYear: 2026 });
  assert.match(csv, /Mining and quarrying/);
  assert.match(csv, /2026-01/);
  assert.doesNotMatch(csv, /Wholesale and retail trade|2025-Q4|2025-12/);
});

