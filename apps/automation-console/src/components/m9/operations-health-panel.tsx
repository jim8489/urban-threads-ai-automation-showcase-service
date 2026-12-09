"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiRequest } from "@/lib/auth-api";

type Row = Record<string, unknown>;

function dateLabel(value: unknown): string {
  if (!value) return "—";
  const parsed = new Date(String(value));
  return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString();
}

function textValue(value: unknown): string {
  return value == null ? "—" : String(value);
}

export function M9OperationsHealthPanel({
  organizationId,
  csrfToken,
}: {
  organizationId: string;
  csrfToken: string | null;
}) {
  const [alerts, setAlerts] = useState<Row[]>([]);
  const [integrations, setIntegrations] = useState<Row[]>([]);
  const [history, setHistory] = useState<Row[]>([]);
  const [overview, setOverview] = useState<Row | null>(null);
  const [selectedIntegration, setSelectedIntegration] = useState("");
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const base = `/organizations/${organizationId}/operations`;

  const load = useCallback(async () => {
    try {
      const [openAlerts, acknowledgedAlerts, health, summary] = await Promise.all([
        apiRequest<Row[]>(`${base}/alerts?status=open`),
        apiRequest<Row[]>(`${base}/alerts?status=acknowledged`),
        apiRequest<Row>(`/organizations/${organizationId}/operations/integration-health`),
        apiRequest<Row>(`${base}/overview`),
      ]);
      setError(null);
      setAlerts([
        ...(Array.isArray(openAlerts) ? openAlerts : []),
        ...(Array.isArray(acknowledgedAlerts) ? acknowledgedAlerts : []),
      ]);
      setIntegrations(Array.isArray(health.integrations) ? health.integrations : []);
      setOverview(summary);
      setSelectedIntegration((current) => {
        if (current && (health.integrations as Row[] | undefined)?.some((row) => String(row.id) === current)) {
          return current;
        }
        return String((health.integrations as Row[] | undefined)?.[0]?.id ?? "");
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load operations health.");
    }
  }, [base, organizationId]);

  const loadHistory = useCallback(async (integrationId: string) => {
    if (!integrationId) {
      await Promise.resolve();
      setHistory([]);
      return;
    }
    try {
      const rows = await apiRequest<Row[]>(
        `${base}/integrations/${integrationId}/health-history?limit=20`,
      );
      setHistory(Array.isArray(rows) ? rows : []);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Unable to load health history");
    }
  }, [base]);

  useEffect(() => {
    let cancelled = false;

    Promise.all([
      apiRequest<Row[]>(`${base}/alerts?status=open`),
      apiRequest<Row[]>(`${base}/alerts?status=acknowledged`),
      apiRequest<Row>(`/organizations/${organizationId}/operations/integration-health`),
      apiRequest<Row>(`${base}/overview`),
    ])
      .then(([openAlerts, acknowledgedAlerts, health, summary]) => {
        if (cancelled) return;

        const available = Array.isArray(health.integrations)
          ? (health.integrations as Row[])
          : [];

        setError(null);
        setAlerts([
          ...(Array.isArray(openAlerts) ? openAlerts : []),
          ...(Array.isArray(acknowledgedAlerts) ? acknowledgedAlerts : []),
        ]);
        setIntegrations(available);
        setOverview(summary);
        setSelectedIntegration((current) => {
          if (current && available.some((row) => String(row.id) === current)) {
            return current;
          }
          return String(available[0]?.id ?? "");
        });
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "Unable to load operations health.",
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [base, organizationId]);

  useEffect(() => {
    if (!selectedIntegration) return;

    let cancelled = false;

    apiRequest<Row[]>(
      `${base}/integrations/${selectedIntegration}/health-history?limit=20`,
    )
      .then((rows) => {
        if (!cancelled) {
          setHistory(Array.isArray(rows) ? rows : []);
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          toast.error(
            cause instanceof Error
              ? cause.message
              : "Unable to load health history",
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [base, selectedIntegration]);

  async function mutateAlert(alertId: string, action: "acknowledge" | "resolve") {
    setBusyId(alertId);
    try {
      await apiRequest(`${base}/alerts/${alertId}/${action}`, {
        method: "POST",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
      });
      toast.success(action === "acknowledge" ? "Alert acknowledged" : "Alert resolved");
      await load();
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Alert update failed");
    } finally {
      setBusyId("");
    }
  }

  async function runCheck() {
    if (!selectedIntegration) return;
    setBusyId(selectedIntegration);
    try {
      const result = await apiRequest<Row>(
        `${base}/integrations/${selectedIntegration}/check`,
        {
          method: "POST",
          headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        },
      );
      toast.success(`Health check: ${textValue(result.status)}`);
      await load();
      await loadHistory(selectedIntegration);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Health check failed");
    } finally {
      setBusyId("");
    }
  }

  return (
    <section className="space-y-4 rounded-xl border border-[#e5ebe7] bg-[#fbfcfb] p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-sm font-semibold text-[#304138]">Operations health & alerts</h4>
          <p className="mt-1 text-[10px] text-[#87938c]">
            Persisted connector probes, quota snapshots and queue failures · tenant scoped
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-lg border border-[#dce5df] px-3 py-2 text-xs font-medium text-[#52645a]"
        >
          Refresh
        </button>
      </div>

      {overview && (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {[
            ["Open alerts", overview.open_alerts],
            ["Critical alerts", overview.critical_alerts],
            ["Connected integrations", `${textValue(overview.integrations_connected)} / ${textValue(overview.integrations_configured)}`],
            ["Pending webhooks", overview.pending_webhook_deliveries],
            ["Queued workflows", overview.queued_workflow_runs],
            ["Failed inbound events", overview.failed_inbound_events],
            ["Healthy checks · 24h", overview.healthy_checks_24h],
            ["Unhealthy checks · 24h", overview.unhealthy_checks_24h],
          ].map(([name, value]) => (
            <div key={String(name)} className="rounded-lg border border-[#edf1ee] bg-white p-3">
              <p className="text-[10px] text-[#8a9690]">{String(name)}</p>
              <p className="mt-1 text-lg font-semibold text-[#35483e]">{textValue(value)}</p>
            </div>
          ))}
        </div>
      )}

      {error && <p role="alert" className="rounded-lg bg-[#fff5f3] p-3 text-xs text-[#9c5145]">{error}</p>}

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h5 className="text-xs font-semibold text-[#4b5b52]">Active alerts</h5>
          <span className="text-[10px] text-[#8b9790]">{alerts.length} active</span>
        </div>
        {alerts.length === 0 ? (
          <p className="rounded-lg border border-dashed border-[#dfe7e2] bg-white p-4 text-xs text-[#7d8a82]">
            No open operations alerts for this organization.
          </p>
        ) : alerts.map((alert) => (
          <article key={String(alert.id)} className="rounded-lg border border-[#e8eeea] bg-white p-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="text-xs font-semibold text-[#35463d]">{textValue(alert.title)}</p>
                <p className="mt-1 text-[10px] leading-5 text-[#748179]">{textValue(alert.message)}</p>
                <p className="mt-1 text-[10px] text-[#929d96]">
                  {textValue(alert.severity)} · {textValue(alert.category)} · {textValue(alert.status)} · last seen {dateLabel(alert.last_seen_at)}
                </p>
              </div>
              <div className="flex gap-2">
                {alert.status === "open" && (
                  <button
                    type="button"
                    disabled={busyId === String(alert.id)}
                    onClick={() => void mutateAlert(String(alert.id), "acknowledge")}
                    className="rounded-md border border-[#dfe7e2] px-2.5 py-1.5 text-[10px] text-[#52635a] disabled:opacity-50"
                  >
                    Acknowledge
                  </button>
                )}
                <button
                  type="button"
                  disabled={busyId === String(alert.id)}
                  onClick={() => void mutateAlert(String(alert.id), "resolve")}
                  className="rounded-md bg-[#234c40] px-2.5 py-1.5 text-[10px] text-white disabled:opacity-50"
                >
                  Resolve
                </button>
              </div>
            </div>
          </article>
        ))}
      </div>

      <div className="space-y-2 border-t border-[#e8eeea] pt-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <label className="min-w-[220px] flex-1 text-[10px] text-[#7b8981]">
            Connector health history
            <select
              value={selectedIntegration}
              onChange={(event) => {
                  setSelectedIntegration(event.target.value);
                  setHistory([]);
                }}
              className="mt-1 block w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2 text-xs text-[#43544a]"
            >
              <option value="">No integration selected</option>
              {integrations.map((integration) => (
                <option key={String(integration.id)} value={String(integration.id)}>
                  {textValue(integration.name)} · {textValue(integration.status)}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            disabled={!selectedIntegration || busyId === selectedIntegration}
            onClick={() => void runCheck()}
            className="rounded-lg bg-[#234c40] px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            Run health check
          </button>
        </div>
        <div className="overflow-x-auto rounded-lg border border-[#e8eeea] bg-white">
          <table className="w-full text-left text-[10px]">
            <thead className="bg-[#f6f8f6] text-[#86928b]">
              <tr>
                <th className="px-3 py-2">Checked at</th>
                <th className="px-3 py-2">Result</th>
                <th className="px-3 py-2">Duration</th>
                <th className="px-3 py-2">Error code</th>
              </tr>
            </thead>
            <tbody>
              {history.map((item) => (
                <tr key={String(item.id)} className="border-t border-[#eff2f0] text-[#58685e]">
                  <td className="px-3 py-2">{dateLabel(item.checked_at)}</td>
                  <td className="px-3 py-2">{textValue(item.status)}</td>
                  <td className="px-3 py-2">{textValue(item.duration_ms)} ms</td>
                  <td className="px-3 py-2">{textValue(item.error_code)}</td>
                </tr>
              ))}
              {history.length === 0 && (
                <tr><td colSpan={4} className="px-3 py-4 text-center text-[#8b9790]">No health-check history recorded yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="text-[10px] leading-5 text-[#8b9790]">
          Scheduled checks run through the optional integration-monitor worker. Manual checks require an organization administrator.
          Metrics are process-local and are not a substitute for an external metrics backend.
          An alert can re-open while its underlying source condition remains active.
        </p>
      </div>
    </section>
  );
}
