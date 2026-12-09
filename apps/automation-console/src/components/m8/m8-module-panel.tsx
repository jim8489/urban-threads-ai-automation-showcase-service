"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiRequest } from "@/lib/auth-api";
import { M9OperationsHealthPanel } from "@/components/m9/operations-health-panel";

type Row = Record<string, unknown>;
function asRows(value: unknown): Row[] {
  return Array.isArray(value) ? (value as Row[]) : [];
}
function when(value: unknown): string {
  if (!value) return "—";
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}
function label(value: unknown): string {
  return value == null ? "—" : String(value);
}

export function M8ModulePanel({
  section,
  organizationId,
  csrfToken,
}: {
  section: string;
  organizationId: string;
  csrfToken: string | null;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [detail, setDetail] = useState<Row | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [leadEmail, setLeadEmail] = useState("");
  const [leadName, setLeadName] = useState("");
  const [leadCompany, setLeadCompany] = useState("");
  const [leadConsent, setLeadConsent] = useState(false);
  const [workflowSlug, setWorkflowSlug] = useState("new-order-follow-up");
  const [workflowPayload, setWorkflowPayload] = useState(
    '{\n  "event_type": "order.created",\n  "order_number": "UT-261208-ABC123",\n  "total": "650.00",\n  "currency": "BDT"\n}',
  );
  const [orderNumber, setOrderNumber] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [days, setDays] = useState("30");
  const [activeAgentId, setActiveAgentId] = useState("");
  const [agentTools, setAgentTools] = useState<Row[]>([]);
  const path = `/organizations/${organizationId}`;
  const mutate = useCallback(
    async <T,>(endpoint: string, method: string, body?: unknown): Promise<T> =>
      apiRequest<T>(endpoint, {
        method,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        headers: {
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
          ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        },
      }),
    [csrfToken],
  );
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let value: unknown;
      if (section === "leads") value = await apiRequest(`${path}/leads`);
      else if (section === "documents")
        value = await apiRequest(`${path}/documents`);
      else if (section === "workflows") {
        const [definitions, runs, actions] = await Promise.all([
          apiRequest(`${path}/workflows`),
          apiRequest(`${path}/workflow-runs`),
          apiRequest(`${path}/workflow-actions`),
        ]);
        value = { definitions, runs, actions };
      } else if (section === "agents")
        value = await apiRequest(`${path}/agent-runs`);
      else if (section === "analytics")
        value = await apiRequest(`${path}/analytics/summary?days=${days}`);
      else if (section === "integrations")
        value = await apiRequest(`${path}/operations/integration-health`);
      else if (section === "shipping")
        value = await apiRequest(`${path}/shipping/shipments`);
      setRows(
        section === "workflows"
          ? asRows((value as Row).runs)
          : section === "integrations"
            ? asRows((value as Row).integrations)
            : section === "shipping"
              ? asRows((value as Row).shipments)
              : section === "analytics"
                ? []
                : asRows(value),
      );
      if (
        section === "analytics" ||
        section === "integrations" ||
        section === "workflows"
      )
        setDetail(value as Row);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Unable to load M8 data.",
      );
    } finally {
      setLoading(false);
    }
  }, [path, section, days]);
  useEffect(() => {
    // This effect starts the asynchronous API load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  async function perform(
    action: () => Promise<unknown>,
    message: string | ((result: unknown) => string),
  ) {
    setBusy(true);
    try {
      const result = await action();
      toast.success(typeof message === "function" ? message(result) : message);
      await load();
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Operation failed");
    } finally {
      setBusy(false);
    }
  }
  const title =
    section === "leads"
      ? "CRM leads"
      : section === "documents"
        ? "Invoice documents"
        : section === "workflows"
          ? "Workflow runs"
          : section === "agents"
            ? "Agent investigations"
            : section === "analytics"
              ? "Source-backed analytics"
              : section === "shipping"
                ? "Shipping & tracking"
                : "Integration monitor";
  const columns =
    section === "leads"
      ? ["full_name", "email", "company", "sync_status", "created_at"]
      : section === "documents"
        ? ["filename", "status", "erp_invoice_draft_id", "created_at"]
        : section === "workflows"
          ? ["id", "status", "attempt_count", "last_error_code", "created_at"]
          : section === "agents"
            ? ["agent_type", "status", "step_count", "error_code", "started_at"]
            : section === "shipping"
              ? [
                  "order_number",
                  "carrier",
                  "tracking_reference",
                  "status",
                  "expected_delivery_at",
                ]
              : [
                  "name",
                  "provider",
                  "status",
                  "last_checked_at",
                  "last_error_code",
                ];
  return (
    <section className="space-y-5 rounded-2xl border border-[#e9eeeb] bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-[#293a32]">{title}</h3>
          <p className="mt-1 text-[10px] text-[#8b9790]">
            Persisted tenant records · synthetic demo data only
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
      {error && (
        <p
          role="alert"
          className="rounded-lg bg-[#fff7f6] p-3 text-xs text-[#995449]"
        >
          {error}
        </p>
      )}
      {loading ? (
        <p className="py-8 text-center text-xs text-[#8a9790]">Loading…</p>
      ) : null}
      {section === "leads" && (
        <div className="grid gap-3 rounded-xl bg-[#f8faf9] p-4 sm:grid-cols-2">
          <label className="text-[11px] text-[#718078]">
            Name
            <input
              className="mt-1 w-full rounded-lg border bg-white p-2.5 text-xs"
              value={leadName}
              onChange={(e) => setLeadName(e.target.value)}
            />
          </label>
          <label className="text-[11px] text-[#718078]">
            Email
            <input
              className="mt-1 w-full rounded-lg border bg-white p-2.5 text-xs"
              value={leadEmail}
              onChange={(e) => setLeadEmail(e.target.value)}
            />
          </label>
          <label className="text-[11px] text-[#718078]">
            Company
            <input
              className="mt-1 w-full rounded-lg border bg-white p-2.5 text-xs"
              value={leadCompany}
              onChange={(e) => setLeadCompany(e.target.value)}
            />
          </label>
          <label className="flex items-center gap-2 pt-5 text-[11px] text-[#718078]">
            <input
              type="checkbox"
              checked={leadConsent}
              onChange={(e) => setLeadConsent(e.target.checked)}
            />{" "}
            Explicit consent to be contacted recorded
          </label>
          <div className="sm:col-span-2">
            <button
              type="button"
              disabled={
                busy || !leadConsent || !leadName.trim() || !leadEmail.trim()
              }
              onClick={() =>
                void perform(
                  async () => {
                    const result = await mutate<Row>(`${path}/leads`, "POST", {
                      email: leadEmail,
                      full_name: leadName,
                      company: leadCompany,
                      source: "console",
                      consent_to_contact: leadConsent,
                    });
                    setLeadEmail("");
                    setLeadName("");
                    setLeadCompany("");
                    setLeadConsent(false);
                    return result;
                  },
                  (result) =>
                    (result as Row | undefined)?.sync_status === "synced"
                      ? "Lead saved and confirmed in the CRM"
                      : "Lead captured in the platform; CRM synchronization is pending",
                )
              }
              className="rounded-lg bg-[#174d43] px-3.5 py-2.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              Capture and sync lead
            </button>
          </div>
        </div>
      )}
      {section === "documents" && (
        <div className="rounded-xl bg-[#f8faf9] p-4">
          <p className="text-xs font-semibold text-[#52625a]">
            Upload supplier invoice PDF (maximum 10 MB)
          </p>
          <input
            className="mt-3 block w-full text-xs"
            type="file"
            accept="application/pdf,.pdf"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
          <button
            type="button"
            disabled={!file || busy}
            onClick={() =>
              void perform(async () => {
                const form = new FormData();
                form.append("file", file as File);
                const base = (
                  process.env.NEXT_PUBLIC_AUTOMATION_API_BASE_URL ??
                  "http://localhost:8000"
                ).replace(/\/+$/, "");
                const response = await fetch(
                  `${base}/api/v1${path}/documents/invoices`,
                  {
                    method: "POST",
                    credentials: "include",
                    headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
                    body: form,
                  },
                );
                const result = await response.json().catch(() => null);
                if (!response.ok)
                  throw new Error(
                    typeof result?.detail === "string"
                      ? result.detail
                      : "Invoice upload failed",
                  );
                setFile(null);
              }, "Invoice document processed")
            }
            className="mt-3 rounded-lg bg-[#174d43] px-3.5 py-2.5 text-xs font-semibold text-white disabled:opacity-50"
          >
            Upload and extract
          </button>
          <p className="mt-2 text-[10px] leading-5 text-[#8c9891]">
            Digital PDF text is extracted locally; scanned PDFs use optional
            local Tesseract OCR. Missing or inconsistent fields go to manual
            review. ERP approval is a separate employee action; no invoice is
            posted automatically.
          </p>
        </div>
      )}
      {section === "workflows" && (
        <div className="rounded-xl bg-[#f8faf9] p-4">
          <p className="text-xs font-semibold text-[#52625a]">
            Run a deterministic workflow
          </p>
          <select
            className="mt-2 w-full rounded-lg border bg-white p-2.5 text-xs"
            value={workflowSlug}
            onChange={(e) => setWorkflowSlug(e.target.value)}
          >
            {[
              ["new-order-follow-up", "New order follow-up"],
              ["low-stock-alert", "Low stock alert"],
              ["delayed-shipment-escalation", "Delayed shipment escalation"],
              ["supplier-invoice-review", "Supplier invoice review"],
            ].map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
          <textarea
            className="mt-2 min-h-28 w-full rounded-lg border bg-white p-2.5 font-mono text-[11px]"
            value={workflowPayload}
            onChange={(e) => setWorkflowPayload(e.target.value)}
          />
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void perform(async () => {
                const parsed = JSON.parse(workflowPayload) as unknown;
                await mutate(`${path}/workflows/${workflowSlug}/runs`, "POST", {
                  idempotency_key: crypto.randomUUID(),
                  event_payload: parsed,
                });
              }, "Workflow run queued")
            }
            className="mt-2 rounded-lg bg-[#174d43] px-3.5 py-2.5 text-xs font-semibold text-white"
          >
            Queue workflow
          </button>
        </div>
      )}
      {section === "agents" && (
        <div className="rounded-xl bg-[#f8faf9] p-4">
          <p className="text-xs font-semibold text-[#52625a]">
            Bounded order investigation (read-only tool)
          </p>
          <input
            className="mt-2 w-full rounded-lg border bg-white p-2.5 text-xs"
            value={orderNumber}
            onChange={(e) => setOrderNumber(e.target.value)}
            placeholder="UT-YYMMDD-XXXXXX"
          />
          <button
            type="button"
            disabled={busy || !orderNumber.trim()}
            onClick={() =>
              void perform(
                () =>
                  mutate(`${path}/agents/order-investigations`, "POST", {
                    order_number: orderNumber,
                  }),
                "Agent investigation completed",
              )
            }
            className="mt-2 rounded-lg bg-[#174d43] px-3.5 py-2.5 text-xs font-semibold text-white"
          >
            Investigate order
          </button>
          <p className="mt-2 text-[10px] text-[#8c9891]">
            The agent has a fixed one-tool allowlist, three-step ceiling,
            15-second budget and no write tools. Its tool trail is persisted.
          </p>
        </div>
      )}
      {section === "analytics" && (
        <>
          <div className="flex items-center gap-2">
            <label className="text-[11px] text-[#718078]">
              Period (days)
              <select
                className="ml-2 rounded-lg border p-2 text-xs"
                value={days}
                onChange={(e) => setDays(e.target.value)}
              >
                <option>7</option>
                <option>30</option>
                <option>90</option>
                <option>180</option>
                <option>365</option>
              </select>
            </label>
          </div>
          {detail && (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {Object.entries((detail.automation as Row) ?? {}).map(
                ([key, value]) => (
                  <div
                    key={key}
                    className="rounded-xl border border-[#edf0ee] p-4"
                  >
                    <p className="text-[10px] uppercase text-[#8b9790]">
                      {key.replaceAll("_", " ")}
                    </p>
                    <p className="mt-1 text-2xl font-semibold text-[#2d3e36]">
                      {label(value)}
                    </p>
                  </div>
                ),
              )}
            </div>
          )}
          {detail && (
            <pre className="max-h-80 overflow-auto rounded-xl bg-[#f7faf8] p-3 text-[10px] text-[#52625a]">
              {JSON.stringify(
                detail.business ?? {
                  status: "unavailable",
                  explanation:
                    "No connected Business API aggregate is available; no values are estimated.",
                },
                null,
                2,
              )}
            </pre>
          )}
        </>
      )}
      {section === "workflows" && detail && (
        <div className="rounded-xl bg-[#f8faf9] p-4">
          <p className="mb-2 text-xs font-semibold text-[#52625a]">
            Persisted internal actions
          </p>
          <pre className="max-h-56 overflow-auto text-[10px] text-[#68776f]">
            {JSON.stringify(detail.actions ?? [], null, 2)}
          </pre>
          <p className="mt-2 text-[10px] text-[#8c9891]">
            These are internal records only. They do not claim email, SMS or
            third-party notifications were delivered.
          </p>
        </div>
      )}
      {section === "integrations" && detail && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl bg-[#f7faf8] p-4">
              <p className="text-xs font-semibold text-[#4c5e54]">
                Outbound deliveries
              </p>
              <p className="mt-1 text-2xl font-semibold text-[#2e4037]">
                {Array.isArray(detail.outbound_deliveries)
                  ? detail.outbound_deliveries.length
                  : 0}
              </p>
            </div>
            <div className="rounded-xl bg-[#f7faf8] p-4">
              <p className="text-xs font-semibold text-[#4c5e54]">
                Inbound events
              </p>
              <p className="mt-1 text-2xl font-semibold text-[#2e4037]">
                {Array.isArray(detail.inbound_events)
                  ? detail.inbound_events.length
                  : 0}
              </p>
            </div>
          </div>
          <p className="text-[10px] text-[#8b9790]">
            Statuses are taken from the durable webhook inbox/outbox records.
            Failed and dead-letter items need operator retry or investigation.
          </p>
        </>
      )}
      {section === "agents" && activeAgentId && (
        <div className="rounded-xl border border-[#dfe7e2] bg-[#f8faf9] p-4">
          <div className="mb-2 flex items-center justify-between">
            <p className="text-xs font-semibold text-[#46564e]">
              LangGraph tool trail · {activeAgentId.slice(0, 8)}
            </p>
            <button
              type="button"
              onClick={() => {
                setActiveAgentId("");
                setAgentTools([]);
              }}
              className="text-[10px] text-[#718078] underline"
            >
              Close
            </button>
          </div>
          <pre className="max-h-64 overflow-auto text-[10px] text-[#53635b]">
            {JSON.stringify(agentTools, null, 2)}
          </pre>
        </div>
      )}
      {!loading && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b text-[10px] uppercase tracking-wide text-[#8b9790]">
                {columns.map((column) => (
                  <th key={column} className="px-3 py-2">
                    {column.replaceAll("_", " ")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr
                  key={String(row.id ?? index)}
                  className="border-b border-[#f0f3f1] last:border-0"
                >
                  {columns.map((column) => (
                    <td
                      key={column}
                      className="max-w-[260px] truncate px-3 py-3 text-[#52625a]"
                    >
                      {when(row[column])}
                    </td>
                  ))}
                  {section === "documents" &&
                    row.status === "draft_created" && (
                      <td className="space-x-1">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void perform(
                              () =>
                                mutate(
                                  `${path}/documents/${row.id}/approve`,
                                  "POST",
                                  {},
                                ),
                              "Invoice draft approved in ERP",
                            )
                          }
                          className="rounded bg-[#174d43] px-2 py-1 text-[10px] text-white"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void perform(
                              () =>
                                mutate(
                                  `${path}/documents/${row.id}/reject`,
                                  "POST",
                                  {},
                                ),
                              "Invoice draft rejected in ERP",
                            )
                          }
                          className="rounded border px-2 py-1 text-[10px]"
                        >
                          Reject
                        </button>
                      </td>
                    )}
                  {section === "leads" && row.sync_status !== "synced" && (
                    <td>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void perform(
                            () =>
                              mutate(
                                `${path}/leads/${row.id}/sync`,
                                "POST",
                                {},
                              ),
                            "CRM sync retry submitted",
                          )
                        }
                        className="rounded border px-2 py-1 text-[10px]"
                      >
                        Retry sync
                      </button>
                    </td>
                  )}
                  {section === "agents" && (
                    <td>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setActiveAgentId(String(row.id));
                          void apiRequest<Row[]>(
                            `${path}/agent-runs/${row.id}/tools`,
                          )
                            .then(setAgentTools)
                            .catch((cause) =>
                              toast.error(
                                cause instanceof Error
                                  ? cause.message
                                  : "Unable to load tool trail",
                              ),
                            );
                        }}
                        className="rounded border px-2 py-1 text-[10px]"
                      >
                        View tool trail
                      </button>
                    </td>
                  )}
                  {section === "integrations" && (
                    <td>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void perform(
                            () =>
                              mutate(
                                `/organizations/${organizationId}/integrations/${row.id}/test`,
                                "POST",
                              ),
                            "Integration test completed; refresh for updated state",
                          )
                        }
                        className="rounded border px-2 py-1 text-[10px]"
                      >
                        Test connection
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 && (
            <p className="py-8 text-center text-xs text-[#8b9790]">
              No records have been created for this organization yet.
            </p>
          )}
        </div>
      )}
      {(section === "analytics" || section === "integrations") && (
        <M9OperationsHealthPanel
          organizationId={organizationId}
          csrfToken={csrfToken}
        />
      )}
    </section>
  );
}
