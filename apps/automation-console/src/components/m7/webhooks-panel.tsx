"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { apiRequest } from "@/lib/auth-api";

type JsonRecord = Record<string, unknown>;

type Props = {
  organizationId: string | null;
  csrfToken: string | null;
};

function asRows(value: unknown): JsonRecord[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is JsonRecord => typeof item === "object" && item !== null,
      )
    : [];
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function date(value: unknown): string {
  if (typeof value !== "string" || !value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function DataTable({
  rows,
  columns,
}: {
  rows: JsonRecord[];
  columns: string[];
}) {
  if (!rows.length) {
    return (
      <p className="rounded-xl border border-dashed border-[#dfe7e2] px-4 py-6 text-center text-xs text-[#89958e]">
        No records yet.
      </p>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[680px] text-left text-xs">
        <thead>
          <tr className="border-b border-[#edf0ee] text-[10px] uppercase tracking-wide text-[#87938c]">
            {columns.map((column) => (
              <th key={column} className="px-3 py-2 font-semibold">
                {column.replaceAll("_", " ")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={display(row.id ?? row.provider_event_id ?? index)}
              className="border-b border-[#f0f3f1] last:border-0"
            >
              {columns.map((column) => (
                <td
                  key={column}
                  className="max-w-[300px] truncate px-3 py-3 text-[#52625a]"
                >
                  {column.endsWith("_at")
                    ? date(row[column])
                    : display(row[column])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function M7WebhooksPanel({ organizationId, csrfToken }: Props) {
  const [name, setName] = useState("Urban Threads business events");
  const [provider, setProvider] = useState("urban_threads");
  const [endpoints, setEndpoints] = useState<JsonRecord[]>([]);
  const [events, setEvents] = useState<JsonRecord[]>([]);
  const [deliveries, setDeliveries] = useState<JsonRecord[]>([]);
  const [issuedSecret, setIssuedSecret] = useState("");
  const [issuedEndpointUrl, setIssuedEndpointUrl] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const organizationPath = useMemo(
    () => `/organizations/${organizationId}`,
    [organizationId],
  );

  const mutate = useCallback(
    async <T,>(path: string, method: string, body?: unknown): Promise<T> => {
      return apiRequest<T>(path, {
        method,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        headers: {
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
          ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        },
      });
    },
    [csrfToken],
  );

  const load = useCallback(async () => {
    if (!organizationId) {
      setEndpoints([]);
      setEvents([]);
      setDeliveries([]);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const [endpointRows, eventRows, deliveryRows] = await Promise.all([
        apiRequest<unknown>(`${organizationPath}/webhooks/inbound-endpoints`),
        apiRequest<unknown>(
          `${organizationPath}/webhooks/inbound-events?limit=50`,
        ),
        apiRequest<unknown>(`${organizationPath}/webhooks/deliveries?limit=50`),
      ]);
      setEndpoints(asRows(endpointRows));
      setEvents(asRows(eventRows));
      setDeliveries(asRows(deliveryRows));
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to load webhook operations.",
      );
    } finally {
      setLoading(false);
    }
  }, [organizationId, organizationPath]);

  useEffect(() => {
    // This effect starts the asynchronous API load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function perform(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    try {
      await action();
      toast.success(success);
      await load();
    } catch (cause) {
      toast.error(
        cause instanceof Error ? cause.message : "Webhook operation failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function createEndpoint() {
    await perform(async () => {
      const created = await mutate<JsonRecord>(
        `${organizationPath}/webhooks/inbound-endpoints`,
        "POST",
        { name, provider },
      );
      const endpoint = (created.endpoint ?? {}) as JsonRecord;
      const id = display(endpoint.id);
      setIssuedSecret(String(created.signing_secret ?? ""));
      setIssuedEndpointUrl(
        `http://automation-api:8000/api/v1/webhooks/inbound/${id}`,
      );
    }, "Signed inbound endpoint created. Copy its secret now.");
  }

  async function copy(text: string, success: string) {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(success);
    } catch {
      toast.error(
        "Clipboard access was blocked. Select and copy the value manually.",
      );
    }
  }

  if (!organizationId) {
    return (
      <section className="rounded-2xl border border-[#e9eeeb] bg-white p-6 text-sm text-[#718078]">
        Select an organization to manage its webhook endpoints and event
        history.
      </section>
    );
  }

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-[#293a32]">
              Signed inbound endpoints
            </h3>
            <p className="mt-1 max-w-2xl text-[11px] leading-5 text-[#89958e]">
              Register a source system, then forward its events with the
              generated one-time signing secret. Payloads are authenticated,
              deduplicated and stored before the worker processes them.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg border border-[#dfe7e2] px-3 py-2 text-xs font-semibold text-[#53635b]"
          >
            Refresh
          </button>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_200px_auto] sm:items-end">
          <label className="block space-y-1.5 text-[11px] font-medium text-[#718078]">
            Endpoint name
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={120}
              className="w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs text-[#34443c]"
            />
          </label>
          <label className="block space-y-1.5 text-[11px] font-medium text-[#718078]">
            Provider
            <select
              value={provider}
              onChange={(event) => setProvider(event.target.value)}
              className="w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs text-[#34443c]"
            >
              <option value="urban_threads">Urban Threads</option>
              <option value="custom">Custom source</option>
            </select>
          </label>
          <button
            type="button"
            disabled={busy || name.trim().length < 2}
            onClick={() => void createEndpoint()}
            className="rounded-lg bg-[#174d43] px-3.5 py-2.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            Create endpoint
          </button>
        </div>

        {issuedSecret && (
          <div className="mt-4 rounded-xl border border-[#e8dfc8] bg-[#fffdf8] p-4">
            <p className="text-xs font-semibold text-[#80643b]">
              New signing secret — shown once
            </p>
            <p className="mt-1 text-[10px] leading-5 text-[#8c7958]">
              Store this in the Django service runtime environment. Do not paste
              it into source control or a chat message.
            </p>
            <code className="mt-3 block break-all rounded-lg bg-white p-3 text-[11px] text-[#34443c]">
              {issuedSecret}
            </code>
            <button
              type="button"
              onClick={() => void copy(issuedSecret, "Signing secret copied")}
              className="mt-2 text-[11px] font-semibold text-[#32775c] underline"
            >
              Copy signing secret
            </button>
            <p className="mt-4 text-[10px] font-semibold text-[#718078]">
              Docker-internal target URL
            </p>
            <code className="mt-1 block break-all rounded-lg bg-white p-3 text-[11px] text-[#34443c]">
              {issuedEndpointUrl}
            </code>
            <button
              type="button"
              onClick={() =>
                void copy(issuedEndpointUrl, "Webhook target URL copied")
              }
              className="mt-2 text-[11px] font-semibold text-[#32775c] underline"
            >
              Copy target URL
            </button>
            <button
              type="button"
              onClick={() => {
                setIssuedSecret("");
                setIssuedEndpointUrl("");
              }}
              className="ml-4 mt-2 text-[11px] text-[#8a6b49] underline"
            >
              Clear secret from screen
            </button>
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="mt-4 rounded-lg bg-[#fff7f6] p-3 text-xs text-[#995449]"
          >
            {error}
          </p>
        )}
        {loading ? (
          <p className="py-5 text-xs text-[#89958e]">Loading endpoints…</p>
        ) : (
          <div className="mt-5">
            <DataTable
              rows={endpoints}
              columns={["name", "provider", "status", "version", "created_at"]}
            />
          </div>
        )}
        <div className="mt-4 space-y-2">
          {endpoints.map((endpoint) => (
            <div
              key={String(endpoint.id)}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#edf0ee] p-3"
            >
              <div>
                <p className="text-xs font-semibold text-[#46564e]">
                  {display(endpoint.name)} · {display(endpoint.status)}
                </p>
                <p className="mt-1 text-[10px] text-[#89958e]">
                  {display(endpoint.provider)} · version{" "}
                  {display(endpoint.version)}
                </p>
              </div>
              {endpoint.status === "active" ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void perform(
                      () =>
                        mutate(
                          `${organizationPath}/webhooks/inbound-endpoints/${endpoint.id}/disable`,
                          "POST",
                        ),
                      "Inbound endpoint disabled",
                    )
                  }
                  className="rounded-lg border border-[#dfe7e2] px-3 py-2 text-[10px] font-semibold text-[#53635b]"
                >
                  Disable
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void perform(
                      () =>
                        mutate(
                          `${organizationPath}/webhooks/inbound-endpoints/${endpoint.id}/enable`,
                          "POST",
                        ),
                      "Inbound endpoint enabled",
                    )
                  }
                  className="rounded-lg border border-[#dfe7e2] px-3 py-2 text-[10px] font-semibold text-[#53635b]"
                >
                  Enable
                </button>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5">
        <h3 className="text-sm font-semibold text-[#293a32]">
          Inbound event inbox
        </h3>
        <p className="mb-4 mt-1 text-[11px] text-[#89958e]">
          Authenticated and deduplicated source events. Failed events can be
          replayed while their retained payload is still available.
        </p>
        <DataTable
          rows={events}
          columns={[
            "event_type",
            "provider_event_id",
            "status",
            "attempt_count",
            "last_error_code",
            "received_at",
          ]}
        />
        <div className="mt-3 flex flex-wrap gap-2">
          {events
            .filter((event) => event.status === "failed")
            .map((event) => (
              <button
                key={String(event.id)}
                type="button"
                disabled={busy}
                onClick={() =>
                  void perform(
                    () =>
                      mutate(
                        `${organizationPath}/webhooks/inbound-events/${event.id}/retry`,
                        "POST",
                      ),
                    "Inbound event queued for retry",
                  )
                }
                className="rounded-lg border border-[#dfe7e2] px-3 py-2 text-[10px] font-semibold text-[#53635b]"
              >
                Retry {String(event.event_type)}
              </button>
            ))}
        </div>
      </section>

      <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5">
        <h3 className="text-sm font-semibold text-[#293a32]">
          Outbound delivery status
        </h3>
        <p className="mb-4 mt-1 text-[11px] text-[#89958e]">
          Tenant webhook delivery attempts and dead-letter state.
        </p>
        <DataTable
          rows={deliveries}
          columns={[
            "event_type",
            "status",
            "attempt_count",
            "last_status_code",
            "last_error_code",
            "created_at",
          ]}
        />
      </section>
    </div>
  );
}
