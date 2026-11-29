/**
 * Pure formatting + summary helpers for the Run Metrics view (Sub-part 3.1.2b).
 * Deterministic and unit-tested; no fetch or DOM access.
 */

import type { AnalysisRunMetrics } from '../types';

export function formatLatencyMs(latencyMs: number): string {
  if (!Number.isFinite(latencyMs) || latencyMs < 0) return '—';
  if (latencyMs < 1000) return `${Math.round(latencyMs)} ms`;
  const seconds = latencyMs / 1000;
  return `${seconds.toFixed(seconds < 10 ? 2 : 1)} s`;
}

export function formatTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens < 0) return '—';
  return Math.round(tokens).toLocaleString('en-US');
}

/** Render a Decimal-as-string cost without losing sub-cent precision. */
export function formatUsd(value: string | number): string {
  const amount = typeof value === 'number' ? value : Number.parseFloat(value);
  if (!Number.isFinite(amount) || amount < 0) return '—';
  if (amount === 0) return '$0.00';
  return `$${amount.toFixed(amount < 0.01 ? 6 : 4)}`;
}

export interface RunTotals {
  runs: number;
  completed: number;
  awaitingApproval: number;
  failed: number;
  running: number;
  totalTokens: number;
  totalCostUsd: number;
}

/** Aggregate the rows currently displayed into a compact summary strip. */
export function summarizeRuns(runs: readonly AnalysisRunMetrics[]): RunTotals {
  const totals: RunTotals = {
    runs: runs.length,
    completed: 0,
    awaitingApproval: 0,
    failed: 0,
    running: 0,
    totalTokens: 0,
    totalCostUsd: 0,
  };
  for (const run of runs) {
    totals.totalTokens += Number.isFinite(run.total_tokens) ? run.total_tokens : 0;
    const cost = Number.parseFloat(run.estimated_cost_usd);
    if (Number.isFinite(cost)) totals.totalCostUsd += cost;
    switch (run.status) {
      case 'completed':
        totals.completed += 1;
        break;
      case 'awaiting_approval':
        totals.awaitingApproval += 1;
        break;
      case 'failed':
        totals.failed += 1;
        break;
      case 'running':
        totals.running += 1;
        break;
    }
  }
  return totals;
}
