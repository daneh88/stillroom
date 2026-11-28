import { afterEach, describe, expect, it } from 'vitest';
import {
  emptyRule,
  layout,
  monthLabel,
  readGrid,
  rowAt,
  ruleCount,
  saveGrid,
  type DayIndex,
  type GridPrefs,
} from './timeline';

const flat: GridPrefs = { size: 'medium', grouped: false, stacks: false };
const days: DayIndex[] = [
  { date: '2024-05-02', ids: [1, 2, 3, 4, 5] },
  { date: '2024-05-01', ids: [6, 7] },
  { date: '2024-04-30', ids: [8] },
];

describe('layout', () => {
  it('fits square tiles to the width with 3 px gaps', () => {
    // medium tiles are 184 px: (1000 + 3) / 187 gives 5 columns.
    const grid = layout(days, 1000, flat);
    expect(grid.columns).toBe(5);
    expect(grid.side).toBeCloseTo((1000 - 4 * 3) / 5);
  });

  it('flows days together in the continuous layout', () => {
    const grid = layout(days, 1000, flat);
    expect(grid.rows.map((r) => r.ids)).toEqual([
      [1, 2, 3, 4, 5],
      [6, 7, 8],
    ]);
    expect(grid.height).toBeCloseTo(2 * (grid.side + 3));
  });

  it('starts a month marker on the row where its first photo appears', () => {
    const grid = layout(days, 1000, flat);
    expect(grid.months).toEqual([
      { key: '2024-05', top: 0 },
      { key: '2024-04', top: grid.rows[1].top },
    ]);
  });

  it('gives each day a heading row in the day layout', () => {
    const grid = layout(days, 1000, { ...flat, grouped: true });
    expect(grid.rows.filter((r) => r.heading).map((r) => r.date)).toEqual([
      '2024-05-02',
      '2024-05-01',
      '2024-04-30',
    ]);
    expect(grid.rows.filter((r) => !r.heading).map((r) => r.ids)).toEqual([
      [1, 2, 3, 4, 5],
      [6, 7],
      [8],
    ]);
  });

  it('keeps at least one column in a very narrow window', () => {
    const grid = layout(days, 40, { ...flat, size: 'large' });
    expect(grid.columns).toBe(1);
    expect(grid.rows).toHaveLength(8);
  });

  it('handles an empty library', () => {
    expect(layout([], 1000, flat)).toMatchObject({ rows: [], months: [], height: 0 });
  });
});

describe('rowAt', () => {
  const rows = [{ top: 0 }, { top: 100 }, { top: 200 }];
  it.each([
    [-50, 0],
    [0, 0],
    [99, 0],
    [100, 1],
    [250, 2],
    [10_000, 2],
  ])('scroll position %d is in row %d', (y, index) => {
    expect(rowAt(rows, y)).toBe(index);
  });
  it('returns the first row when there are none', () => {
    expect(rowAt([], 50)).toBe(0);
  });
});

describe('filters and preferences', () => {
  afterEach(() => localStorage.clear());

  it('counts each active filter', () => {
    expect(ruleCount(emptyRule())).toBe(0);
    expect(
      ruleCount({ ...emptyRule(), personIds: [1, 2], tags: ['beach'], dateFrom: '2020-01-01' }),
    ).toBe(4);
  });

  it('round-trips grid preferences', () => {
    saveGrid({ size: 'large', grouped: true, stacks: true });
    expect(readGrid()).toEqual({ size: 'large', grouped: true, stacks: true });
  });

  it.each(['not json', '{"size":"huge"}', 'null'])(
    'falls back to defaults for stored value %s',
    (stored) => {
      localStorage.setItem('stillroom.timeline.grid', stored);
      expect(readGrid()).toEqual({ size: 'medium', grouped: false, stacks: false });
    },
  );

  it('names months and survives a bad key', () => {
    expect(monthLabel('2024-02')).toBe('February 2024');
    expect(monthLabel('unknown')).toBe('Unknown date');
  });
});
