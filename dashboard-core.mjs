const DIMENSION_FIELDS = [
  'geography_code', 'geography', 'geography_type', 'zone', 'sex', 'area',
  'age_group', 'sector', 'component',
];
const CSV_COLUMNS = [
  'indicator_id', 'indicator', 'category', 'value', 'unit', 'observation_period', 'frequency',
  'source', 'source_status', 'source_state', 'source_error', 'source_url', 'download_url',
  'release_url', 'release_date', 'reference_period', 'retrieved_at', 'description', 'methodology',
  'comparability_note', 'revision_note', 'geography', 'geography_code', 'geography_type',
  'zone', 'sex', 'area', 'age_group', 'sector', 'component', 'observation_note', 'approved_on',
];

function categoryFor(id) {
  if (id === 'gdp-growth' || id.startsWith('gdp-')) return 'gdp';
  if (id.startsWith('ncpi')) return 'prices';
  if (id.startsWith('unemployment')) return 'labour';
  if (id.startsWith('trade-')) return 'trade';
  if (id.startsWith('bon-')) return 'monetary';
  return 'other';
}

function numericValue(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

function periodYear(period) {
  const match = /^(\d{4})(?:-\d{2}|-Q[1-4])?$/.exec(String(period ?? ''));
  return match ? Number(match[1]) : null;
}

export function periodTimestamp(period) {
  const text = String(period ?? '');
  let match = /^(\d{4})-(\d{2})$/.exec(text);
  if (match) {
    const month = Number(match[2]);
    if (month < 1 || month > 12) return null;
    return Date.UTC(Number(match[1]), month - 1, 15);
  }
  match = /^(\d{4})-Q([1-4])$/.exec(text);
  if (match) return Date.UTC(Number(match[1]), (Number(match[2]) - 1) * 3 + 1, 15);
  match = /^(\d{4})$/.exec(text);
  return match ? Date.UTC(Number(match[1]), 6, 1) : null;
}

export function unitFamily(unit) {
  const text = String(unit ?? '').trim().toLowerCase();
  if (text === '%' || text === '% per annum' || text === '% p.a.') return 'percent_rate';
  if (text === '% of gdp') return 'percent_gdp';
  if (text === 'n$ million' || text === 'nad million') return 'nad_million';
  return text || 'unknown';
}

export function assessComparisonOverlay(seriesList = []) {
  const items = Array.isArray(seriesList) ? seriesList.filter(Boolean) : [];
  if (items.length <= 1) return { supported: true, mode: 'single', reason: '' };
  const families = [];
  for (const item of items) {
    const family = unitFamily(item.unit);
    if (!families.some(entry => entry.family === family)) {
      families.push({ family, unit: item.unit ?? '' });
    }
  }
  if (families.length === 1) {
    return { supported: true, mode: 'shared', unitLabel: families[0].unit, reason: '' };
  }
  if (items.length === 2 && families.length === 2) {
    return {
      supported: true,
      mode: 'dual',
      leftUnit: items[0].unit ?? '',
      rightUnit: items[1].unit ?? '',
      reason: 'Dual-axis overlay: left axis uses the first series scale, right axis uses the second.',
    };
  }
  return {
    supported: false,
    mode: 'incompatible',
    reason: 'Overlay supports matching units, or up to 2 series on dual axes. Use Aligned panels for 3+ mixed-unit series.',
  };
}

function hasDimension(row, fields = DIMENSION_FIELDS) {
  return fields.some(field => row[field] !== null && row[field] !== undefined && row[field] !== '');
}

export function filterObservations(observations = [], { fromYear = '', toYear = '', lastN = 0, dimensions = {} } = {}) {
  const start = fromYear === '' || fromYear === null ? null : Number(fromYear);
  const end = toYear === '' || toYear === null ? null : Number(toYear);
  if ((start !== null && !Number.isInteger(start)) || (end !== null && !Number.isInteger(end))) return [];
  if (start !== null && end !== null && start > end) return [];

  let filtered = observations.filter(row => {
    if (!row || !numericValue(row.value)) return false;
    const year = periodYear(row.period);
    const periodMatches = year !== null && (start === null || year >= start) && (end === null || year <= end);
    const dimensionsMatch = Object.entries(dimensions ?? {}).every(([field, value]) => String(row[field] ?? '') === String(value));
    return periodMatches && dimensionsMatch;
  });
  if (Number.isInteger(lastN) && lastN > 0) {
    const fields = DIMENSION_FIELDS.filter(field => filtered.some(row => hasDimension(row, [field])));
    const groups = groupObservations(filtered, fields);
    filtered = groups.flatMap(group => group.points.slice(-lastN));
  }
  return filtered.slice().sort((a, b) => String(a.period).localeCompare(String(b.period)));
}

export function groupObservations(observations = [], dimensions = []) {
  const fields = Array.isArray(dimensions) ? dimensions : [];
  const groups = new Map();
  for (const row of observations) {
    const values = fields.map(field => row[field] ?? '');
    const identity = JSON.stringify(values);
    if (!groups.has(identity)) {
      const nonEmpty = values.filter(value => value !== '');
      const key = nonEmpty.length ? (fields.length === 1 ? String(nonEmpty[0]) : nonEmpty.join(' · ')) : 'All observations';
      groups.set(identity, { key, dimensions: Object.fromEntries(fields.map((field, index) => [field, values[index]])), points: [] });
    }
    groups.get(identity).points.push(row);
  }
  return [...groups.values()]
    .map(group => ({ ...group, points: group.points.slice().sort((a, b) => String(a.period).localeCompare(String(b.period))) }))
    .sort((a, b) => a.key.localeCompare(b.key, undefined, { numeric: true }));
}

export function selectHeadlineObservation(indicator) {
  const observations = (indicator?.observations ?? []).filter(row => row && numericValue(row.value));
  if (!observations.length) return null;
  if (indicator.id === 'unemployment-rate') {
    return observations
      .filter(row => row.geography_code === 'NA'
        && row.sex === 'TOTAL' && row.area === 'TOTAL' && row.age_group === 'ALL')
      .sort((a, b) => String(a.period).localeCompare(String(b.period)))
      .at(-1) ?? null;
  }
  if (observations.some(row => hasDimension(row))) return null;
  return observations.slice().sort((a, b) => String(a.period).localeCompare(String(b.period))).at(-1) ?? null;
}

function safeCsvCell(value) {
  if (value === null || value === undefined) return '""';
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  const text = String(value);
  const safe = /^[\s]*[=+@\-\t\r]/.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

function csvRow(indicator, observation) {
  const values = {
    indicator_id: indicator.id,
    indicator: indicator.name,
    category: categoryFor(indicator.id),
    value: observation.value,
    unit: observation.unit ?? indicator.unit,
    observation_period: observation.period,
    frequency: indicator.frequency,
    source: indicator.source,
    source_status: observation.source_status ?? indicator.status ?? 'unknown',
    source_state: indicator.source_state ?? 'unknown',
    source_error: indicator.source_error,
    source_url: indicator.source_url,
    download_url: indicator.download_url,
    release_url: indicator.release_url,
    release_date: indicator.release_date,
    reference_period: indicator.reference_period,
    retrieved_at: indicator.retrieved_at,
    description: indicator.description,
    methodology: indicator.methodology,
    comparability_note: indicator.comparability_note,
    revision_note: observation.revision ?? indicator.revision_note,
    ...Object.fromEntries(DIMENSION_FIELDS.map(field => [field, observation[field]])),
    observation_note: observation.source_note,
    approved_on: observation.approved_on,
  };
  return CSV_COLUMNS.map(column => values[column]);
}

function serializeCsvRows(rows) {
  return rows.map(row => row.map(safeCsvCell).join(',')).join('\r\n') + '\r\n';
}

export function buildCsv(indicators = [], filters = {}) {
  const applyFilters = filters.scope !== 'all';
  const query = String(filters.search ?? '').trim().toLowerCase();
  const rows = [CSV_COLUMNS];
  for (const indicator of indicators) {
    if (applyFilters && filters.source && filters.source !== 'all' && indicator.source !== filters.source) continue;
    if (applyFilters && filters.indicatorId && indicator.id !== filters.indicatorId) continue;
    if (applyFilters && filters.category && filters.category !== 'all' && categoryFor(indicator.id) !== filters.category) continue;
    const searchText = `${indicator.id} ${indicator.name} ${indicator.source} ${indicator.description ?? ''}`.toLowerCase();
    if (applyFilters && query && !searchText.includes(query)) continue;
    const selectedDimensions = applyFilters
      && (!filters.dimensionIndicatorId || filters.dimensionIndicatorId === indicator.id)
      ? (filters.dimensions ?? {})
      : {};
    const observations = filterObservations(indicator.observations ?? [], {
      fromYear: applyFilters ? (filters.fromYear ?? '') : '',
      toYear: applyFilters ? (filters.toYear ?? '') : '',
      lastN: applyFilters ? Number(filters.lastN ?? 0) : 0,
      dimensions: selectedDimensions,
    });
    for (const observation of observations) {
      rows.push(csvRow(indicator, observation));
    }
  }
  return serializeCsvRows(rows);
}

export function buildSelectionsCsv(selections = [], filters = {}) {
  const rows = [CSV_COLUMNS];
  for (const selection of selections) {
    const indicator = selection?.indicator;
    if (!indicator) continue;
    const observations = filterObservations(indicator.observations ?? [], {
      fromYear: filters.fromYear ?? '',
      toYear: filters.toYear ?? '',
      lastN: Number(filters.lastN ?? 0),
      dimensions: selection.dimensions ?? {},
    });
    for (const observation of observations) {
      rows.push(csvRow(indicator, observation));
    }
  }
  return serializeCsvRows(rows);
}

export function normalizeDashboardPayload(payload) {
  if (!payload || !Array.isArray(payload.indicators) || !payload.sources || typeof payload.sources !== 'object') {
    throw new TypeError('Dashboard API returned an invalid payload.');
  }
  const indicators = payload.indicators.map(indicator => {
    if (!indicator || typeof indicator.id !== 'string' || !Array.isArray(indicator.observations)) {
      throw new TypeError('Dashboard API contains an invalid indicator.');
    }
    return {
      ...indicator,
      observations: indicator.observations.filter(row => row && numericValue(row.value) && periodYear(row.period) !== null),
    };
  });
  return {
    indicators,
    sources: payload.sources,
    errors: Array.isArray(payload.errors) ? payload.errors : [],
    events: Array.isArray(payload.events) ? payload.events : [],
    actualReleases: Array.isArray(payload.actual_releases) ? payload.actual_releases : [],
    retrievedAt: payload.retrieved_at ?? null,
    calendarSourceUrl: payload.calendar_source_url ?? null,
  };
}

export { categoryFor, CSV_COLUMNS, DIMENSION_FIELDS, periodYear };
