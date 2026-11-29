import { describe, expect, it } from 'vitest';
import { formatLatencyMs, formatTokens, formatUsd, summarizeRuns } from './metrics';
import { sampleRunMetrics } from '../test/fixtures';

describe('metric formatting', () => {
  it('formats sub-second and multi-second latencies', () => {
    expect(formatLatencyMs(840)).toBe('840 ms');
    expect(formatLatencyMs(2480)).toBe('2.48 s');
    expect(formatLatencyMs(12_400)).toBe('12.4 s');
    expect(formatLatencyMs(Number.NaN)).toBe('—');
    expect(formatLatencyMs(-1)).toBe('—');
  });

  it('formats tokens with thousands separators', () => {
    expect(formatTokens(15320)).toBe('15,320');
    expect(formatTokens(0)).toBe('0');
    expect(formatTokens(Number.POSITIVE_INFINITY)).toBe('—');
  });

  it('renders Decimal-string costs without losing sub-cent precision', () => {
    expect(formatUsd('0.0184')).toBe('$0.0184');
    expect(formatUsd('0.000123')).toBe('$0.000123');
    expect(formatUsd('0')).toBe('$0.00');
    expect(formatUsd('1.5')).toBe('$1.5000');
    expect(formatUsd('not-a-number')).toBe('—');
  });
});

describe('summarizeRuns', () => {
  it('counts statuses and totals metrics across rows', () => {
    const totals = summarizeRuns(sampleRunMetrics);

    expect(totals).toMatchObject({
      runs: 2,
      completed: 0,
      awaitingApproval: 1,
      failed: 1,
      running: 0,
      totalTokens: 15320,
    });
    expect(totals.totalCostUsd).toBeCloseTo(0.0184);
  });

  it('returns zeroed totals for an empty history', () => {
    expect(summarizeRuns([])).toEqual({
      runs: 0,
      completed: 0,
      awaitingApproval: 0,
      failed: 0,
      running: 0,
      totalTokens: 0,
      totalCostUsd: 0,
    });
  });
});
