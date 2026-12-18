"use client";

import { useEffect, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

interface AnalyticsSummary {
  total_incidents: number;
  resolved_incidents: number;
  open_loops: number;
  closed_loop_rate: number;
  avg_mttr_minutes: number;
  active_patterns: number;
  decommissioned_patterns: number;
  total_deflections: number;
  total_minutes_saved: number;
  severity_breakdown: Record<string, number>;
  top_services: Array<{
    service: string;
    total: number;
    open: number;
    resolved: number;
  }>;
}

function formatMttr(minutes: number): string {
  if (minutes <= 0) return "0m";
  if (minutes < 60) return `${Math.round(minutes)}m`;
  const hrs = Math.floor(minutes / 60);
  const rem = Math.round(minutes % 60);
  return rem > 0 ? `${hrs}h ${rem}m` : `${hrs}h`;
}

export default function InsightsPage() {
  const [data, setData] = useState<AnalyticsSummary | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchSummary();
    const intervalId = window.setInterval(() => fetchSummary(true), 5000);
    return () => window.clearInterval(intervalId);
  }, []);

  async function fetchSummary(silent = false) {
    try {
      const res = await fetch(`${API_URL}/analytics/summary`);
      if (res.ok) {
        setData(await res.json());
      }
    } catch (e) {
      console.error("Failed to fetch analytics:", e);
    } finally {
      if (!silent) setLoading(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-zinc-400">Loading reliability insights...</div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="glass rounded-xl p-8 text-center text-zinc-400">
        Could not load reliability insights. Is the backend running?
      </div>
    );
  }

  const severityOrder = ["critical", "high", "medium", "low", "unspecified"];
  const severityColors: Record<string, string> = {
    critical: "bg-red-500",
    high: "bg-orange-500",
    medium: "bg-amber-400",
    low: "bg-blue-400",
    unspecified: "bg-zinc-500",
  };

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-3xl font-bold text-zinc-100">📊 Reliability Insights</h1>
        <p className="text-zinc-500">
          Mean time to root cause, loop-closure discipline, and time saved by Precedent.
        </p>
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="glass rounded-xl p-4">
          <p className="text-xs text-zinc-500 uppercase tracking-wider">Avg MTTR</p>
          <p className="text-2xl font-bold text-cyan-300 mt-1">{formatMttr(data.avg_mttr_minutes)}</p>
          <p className="text-xs text-zinc-500 mt-1">to root cause</p>
        </div>
        <div className="glass rounded-xl p-4">
          <p className="text-xs text-zinc-500 uppercase tracking-wider">Closed-Loop Rate</p>
          <p className="text-2xl font-bold text-emerald-300 mt-1">{data.closed_loop_rate}%</p>
          <p className="text-xs text-zinc-500 mt-1">{data.open_loops} open loops</p>
        </div>
        <div className="glass rounded-xl p-4">
          <p className="text-xs text-zinc-500 uppercase tracking-wider">Deflections</p>
          <p className="text-2xl font-bold text-blue-300 mt-1">{data.total_deflections}</p>
          <p className="text-xs text-zinc-500 mt-1">~{data.total_minutes_saved} mins saved</p>
        </div>
        <div className="glass rounded-xl p-4">
          <p className="text-xs text-zinc-500 uppercase tracking-wider">Decommissioned</p>
          <p className="text-2xl font-bold text-purple-300 mt-1">{data.decommissioned_patterns}</p>
          <p className="text-xs text-zinc-500 mt-1">{data.active_patterns} active patterns</p>
        </div>
      </div>

      {/* Severity breakdown */}
      <div className="glass rounded-xl p-5 space-y-4">
        <h2 className="text-base font-semibold text-zinc-200">Severity Breakdown</h2>
        <div className="space-y-3">
          {severityOrder.map((sev) => {
            const count = data.severity_breakdown[sev] || 0;
            const pct = data.total_incidents > 0 ? Math.round((count / data.total_incidents) * 100) : 0;
            if (sev === "unspecified" && count === 0) return null;
            return (
              <div key={sev} className="space-y-1">
                <div className="flex justify-between text-xs text-zinc-400">
                  <span className="uppercase tracking-wider">{sev}</span>
                  <span>
                    {count} ({pct}%)
                  </span>
                </div>
                <div className="h-2 rounded-full bg-zinc-800 overflow-hidden">
                  <div
                    className={`h-full rounded-full ${severityColors[sev] || "bg-zinc-500"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Service reliability table */}
      <div className="glass rounded-xl p-5 space-y-4">
        <h2 className="text-base font-semibold text-zinc-200">Service Reliability Breakdown</h2>
        {data.top_services.length === 0 ? (
          <p className="text-sm text-zinc-500">No service incidents recorded yet.</p>
        ) : (
          <div className="space-y-2.5">
            {data.top_services.map((srv) => (
              <div
                key={srv.service}
                className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/50 px-4 py-3"
              >
                <div>
                  <p className="text-sm font-medium text-zinc-200">{srv.service}</p>
                  <p className="text-xs text-zinc-500">
                    {srv.resolved} closed · {srv.open} open
                  </p>
                </div>
                <span className="text-sm font-semibold text-zinc-300">{srv.total} incidents</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
