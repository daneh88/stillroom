export interface DayIndex {
  date: string;
  ids: number[];
}
export interface TimelineIndex {
  days: DayIndex[];
  stacks: Record<number, number[]>;
  total: number;
}
export interface TimelineRule {
  personIds: number[];
  peopleMode: 'any' | 'all';
  tags: string[];
  dateFrom: string;
  dateTo: string;
}
export function emptyRule(): TimelineRule {
  return { personIds: [], peopleMode: 'any', tags: [], dateFrom: '', dateTo: '' };
}
export function ruleCount(r: TimelineRule) {
  return r.personIds.length + r.tags.length + Number(!!r.dateFrom) + Number(!!r.dateTo);
}
export interface GridPrefs {
  size: 'small' | 'medium' | 'large';
  grouped: boolean;
  stacks: boolean;
}
const defaults: GridPrefs = { size: 'medium', grouped: false, stacks: false };
export function readGrid(): GridPrefs {
  try {
    const v = JSON.parse(localStorage.getItem('stillroom.timeline.grid') || 'null');
    if (v && ['small', 'medium', 'large'].includes(v.size))
      return { size: v.size, grouped: v.grouped === true, stacks: v.stacks === true };
  } catch {
    /* Preferences are optional when web storage is unavailable. */
  }
  return { ...defaults };
}
export function saveGrid(prefs: GridPrefs) {
  try {
    localStorage.setItem('stillroom.timeline.grid', JSON.stringify(prefs));
  } catch {
    /* Keep the current view. */
  }
}

export interface GridRow {
  top: number;
  date: string;
  ids: number[];
  heading: boolean;
}
export interface Month {
  key: string;
  top: number;
}
export function layout(days: DayIndex[], width: number, prefs: GridPrefs) {
  const gap = 3;
  const columns = Math.max(
    1,
    Math.floor((width + gap) / ({ small: 112, medium: 184, large: 250 }[prefs.size] + gap)),
  );
  const side = Math.max(1, (width - (columns - 1) * gap) / columns);
  const rows: GridRow[] = [],
    months: Month[] = [];
  let top = 0,
    row: GridRow | undefined;
  for (const day of days) {
    const month = day.date.slice(0, 7);
    if (months.at(-1)?.key !== month)
      months.push({
        key: month,
        top: !prefs.grouped && row && row.ids.length < columns ? row.top : top,
      });
    if (prefs.grouped) {
      row = undefined;
      rows.push({ top, date: day.date, ids: [], heading: true });
      top += 58;
    }
    for (const id of day.ids) {
      if (!row || row.ids.length === columns) {
        row = { top, date: day.date, ids: [], heading: false };
        rows.push(row);
        top += side + gap;
      }
      row.ids.push(id);
    }
  }
  return { columns, side, rows, months, height: top };
}
export function rowAt<T extends { top: number }>(rows: T[], y: number) {
  let lo = 0,
    hi = rows.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (rows[mid].top <= y) lo = mid + 1;
    else hi = mid;
  }
  return Math.max(0, lo - 1);
}
export function monthLabel(key: string) {
  const date = new Date(key + '-01T12:00:00');
  return Number.isNaN(date.getTime())
    ? 'Unknown date'
    : date.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
}
