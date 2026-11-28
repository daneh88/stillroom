import { afterEach, describe, expect, it, vi } from 'vitest';
import { countLabel, dayLabel, fileName, formatBytes, throttle, today } from './api';

describe('formatBytes', () => {
  it.each([
    [0, '0 B'],
    [999, '999 B'],
    [1000, '1 kB'],
    [1536, '1.5 kB'],
    [2_500_000, '2.5 MB'],
    [7_340_032_000, '7.3 GB'],
  ])('%d bytes reads as %s', (bytes, label) => {
    expect(formatBytes(bytes)).toBe(label);
  });
});

describe('labels', () => {
  it('takes the last part of Windows and forward-slash paths', () => {
    expect(fileName('C:\\Photos\\2024\\beach.jpg')).toBe('beach.jpg');
    expect(fileName('D:/Famille été/家.heic')).toBe('家.heic');
    expect(fileName('C:\\Photos\\')).toBe('Photos');
  });
  it('uses the singular only for one', () => {
    expect(countLabel(1, 'photo')).toBe('1 photo');
    expect(countLabel(0, 'photo')).toBe('0 photos');
    expect(countLabel(1200, 'person', 'people')).toBe('1,200 people');
  });
  it('formats a capture day and survives a missing date', () => {
    expect(dayLabel('2023-11-27T08:15:00')).toBe('27 November 2023');
    expect(dayLabel('')).toBe('Unknown date');
  });
});

describe('today', () => {
  afterEach(() => {
    delete (window as unknown as { __stillroomToday?: string }).__stillroomToday;
    vi.useRealTimers();
  });
  it('uses the local calendar day with zero padding', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2024, 1, 9, 23, 30));
    expect(today()).toBe('2024-02-09');
  });
  it('lets tests pin the day', () => {
    (window as unknown as { __stillroomToday?: string }).__stillroomToday = '2020-02-29';
    expect(today()).toBe('2020-02-29');
  });
});

describe('throttle', () => {
  afterEach(() => vi.useRealTimers());

  it('collapses a burst of changes into one trailing run per interval', () => {
    vi.useFakeTimers();
    const run = vi.fn();
    const loader = throttle(run, 15000);
    loader.request();
    vi.advanceTimersByTime(0);
    expect(run).toHaveBeenCalledTimes(1);
    for (let i = 0; i < 30; i++) {
      vi.advanceTimersByTime(400);
      loader.request();
    }
    expect(run).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(3000);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('runs straight away for the person’s own change', () => {
    vi.useFakeTimers();
    const run = vi.fn();
    const loader = throttle(run, 15000);
    loader.request();
    vi.advanceTimersByTime(0);
    loader.request(true);
    vi.advanceTimersByTime(0);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('never runs after cancel', () => {
    vi.useFakeTimers();
    const run = vi.fn();
    const loader = throttle(run, 15000);
    loader.request();
    loader.cancel();
    vi.advanceTimersByTime(60000);
    expect(run).not.toHaveBeenCalled();
  });
});
