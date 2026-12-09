"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth/auth-provider";
import { apiRequest } from "@/lib/auth-api";
import { M7WebhooksPanel } from "@/components/m7/webhooks-panel";
import { M8ModulePanel } from "@/components/m8/m8-module-panel";

type Section =
  | "organizations"
  | "conversations"
  | "assistants"
  | "integrations"
  | "leads"
  | "knowledge"
  | "usage"
  | "audit-logs"
  | "settings"
  | "workflows"
  | "agents"
  | "documents"
  | "analytics"
  | "approvals"
  | "webhooks"
  | "shipping";
type AnyRecord = Record<string, unknown>;

const config: Record<Section, { title: string; description: string }> = {
  organizations: {
    title: "Organizations",
    description: "Organization membership and workspace access.",
  },
  conversations: {
    title: "Support inbox",
    description:
      "Review customer conversations, assign an owner, reply, add private notes and resolve handovers.",
  },
  assistants: {
    title: "AI assistant",
    description:
      "Configure the tenant assistant and install the customer-facing widget.",
  },
  integrations: {
    title: "Integrations",
    description:
      "Review tenant connections and run a real connection health check.",
  },
  leads: {
    title: "CRM leads",
    description:
      "Capture consented sales leads and monitor CRM synchronization.",
  },
  knowledge: {
    title: "Knowledge base",
    description:
      "Manage tenant-scoped approved knowledge sources used by the assistant.",
  },
  usage: {
    title: "Usage and limits",
    description:
      "Subscription entitlements and metered usage from persisted billing records.",
  },
  "audit-logs": {
    title: "Audit logs",
    description:
      "Review organization-scoped security and administrative events.",
  },
  settings: {
    title: "Workspace settings",
    description: "Workspace identity and AI safety configuration.",
  },
  workflows: {
    title: "Workflows",
    description:
      "Deterministic business workflow definitions and execution history.",
  },
  agents: {
    title: "AI agents",
    description:
      "Bounded investigations, tool trails and human approval checkpoints.",
  },
  documents: {
    title: "Document intelligence",
    description: "Invoice extraction, validation and ERP draft review.",
  },
  analytics: {
    title: "Analytics",
    description: "Metrics computed from persisted tenant and business records.",
  },
  approvals: {
    title: "Approvals",
    description:
      "Review pending AI-proposed support actions and make an explicit, audited decision.",
  },
  webhooks: {
    title: "Webhooks",
    description:
      "Provision signed inbound event sources and monitor event processing and deliveries.",
  },
  shipping: {
    title: "Shipping & tracking",
    description:
      "Inspect authoritative shipment state and carrier tracking events from the Urban Threads Business API.",
  },
};

function object(value: unknown): AnyRecord {
  return value && typeof value === "object" ? (value as AnyRecord) : {};
}
function textValue(value: unknown): string {
  return value == null
    ? "—"
    : typeof value === "string"
      ? value
      : String(value);
}
function dateValue(value: unknown): string {
  if (!value) return "—";
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}
function getError(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "The request could not be completed.";
}
function normalizePlainOrigin(value: string, label: string): string {
  let parsed: URL;

  try {
    parsed = new URL(value.trim());
  } catch {
    throw new Error(`${label} must be a valid HTTP(S) origin.`);
  }

  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    !parsed.hostname ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error(`${label} must contain only a valid HTTP(S) origin.`);
  }

  return parsed.origin;
}

function Panel({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5 shadow-[0_1px_2px_rgba(16,24,40,0.025)]">
      <h3 className="mb-4 text-sm font-semibold text-[#293a32]">{title}</h3>
      {children}
    </section>
  );
}
function Field({
  label,
  value,
  onChange,
  multiline = false,
  placeholder = "",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  placeholder?: string;
}) {
  const cls =
    "w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs text-[#33443c] outline-none focus:border-[#75a994] focus:ring-2 focus:ring-[#75a994]/15";
  return (
    <label className="block space-y-1.5">
      <span className="text-[11px] font-medium text-[#718078]">{label}</span>
      {multiline ? (
        <textarea
          className={`${cls} min-h-24`}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
        />
      ) : (
        <input
          className={cls}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
        />
      )}
    </label>
  );
}
function Button({
  children,
  onClick,
  disabled = false,
  secondary = false,
}: {
  children: React.ReactNode;
  onClick: () => void;
  disabled?: boolean;
  secondary?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`rounded-lg px-3.5 py-2.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${secondary ? "border border-[#dfe7e2] bg-white text-[#53635b] hover:bg-[#f7faf8]" : "bg-[#174d43] text-white hover:bg-[#236456]"}`}
    >
      {children}
    </button>
  );
}
function Empty({ children = "No records found." }: { children?: string }) {
  return (
    <p className="rounded-xl border border-dashed border-[#dfe7e2] px-4 py-7 text-center text-xs text-[#8a9790]">
      {children}
    </p>
  );
}
function Table({ rows, columns }: { rows: AnyRecord[]; columns: string[] }) {
  if (!rows.length) return <Empty />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs">
        <thead>
          <tr className="border-b border-[#edf0ee] text-[10px] uppercase tracking-wide text-[#8b9790]">
            {columns.map((key) => (
              <th key={key} className="px-3 py-2 font-semibold">
                {key.replaceAll("_", " ")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr
              key={String(row.id ?? row.conversation_id ?? row.invoice_id ?? i)}
              className="border-b border-[#f0f3f1] last:border-0"
            >
              <>
                {columns.map((key) => (
                  <td
                    key={key}
                    className="max-w-[260px] truncate px-3 py-3 text-[#52625a]"
                  >
                    {dateValue(row[key])}
                  </td>
                ))}
              </>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function M7ModulePage({ section: sectionParam }: { section: string }) {
  const section = (
    sectionParam in config ? sectionParam : "settings"
  ) as Section;
  const title = config[section].title;
  const { activeOrganizationId, activeMembership, csrfToken, user } = useAuth();
  const [refreshKey, setRefreshKey] = useState(0);
  const [data, setData] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [selectedConversation, setSelectedConversation] = useState<string>("");
  const [members, setMembers] = useState<AnyRecord[]>([]);
  const [handoffTickets, setHandoffTickets] = useState<AnyRecord[]>([]);
  const [assigneeUserId, setAssigneeUserId] = useState("");
  const [assignment, setAssignment] = useState<AnyRecord | null>(null);
  const [messages, setMessages] = useState<AnyRecord[]>([]);
  const [notes, setNotes] = useState<AnyRecord[]>([]);
  const [draft, setDraft] = useState("");
  const [noteDraft, setNoteDraft] = useState("");
  const [assistantName, setAssistantName] = useState("Urban Threads Assistant");
  const [assistantIntegrationId, setAssistantIntegrationId] = useState("");
  const [assistantIntegrations, setAssistantIntegrations] = useState<
    AnyRecord[]
  >([]);
  const [welcome, setWelcome] = useState("Hi! How can I help you today?");
  const [instructions, setInstructions] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [knowledgeTitle, setKnowledgeTitle] = useState("");
  const [knowledgeContent, setKnowledgeContent] = useState("");
  const [widgetName, setWidgetName] = useState("Urban Threads Storefront");
  const [widgetOrigin, setWidgetOrigin] = useState(
    "http://localhost:3001",
  );

  const [widgetFrameOrigin, setWidgetFrameOrigin] = useState(
    "http://localhost:5173",
  );
  const [issuedPublicKey, setIssuedPublicKey] = useState("");
  const [integrationName, setIntegrationName] = useState(
    "Urban Threads Business API",
  );
  const [integrationBaseUrl, setIntegrationBaseUrl] = useState(
    "http://urban-threads-api:8001",
  );
  const [integrationToken, setIntegrationToken] = useState("");

  const orgPath = useMemo(
    () => `/organizations/${activeOrganizationId}`,
    [activeOrganizationId],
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
    if (!activeOrganizationId) {
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      let result: unknown;
      if (section === "conversations") {
        const [items, team, tickets] = await Promise.all([
          apiRequest<AnyRecord[]>(
            `${orgPath}/ai/conversations?limit=100&offset=0`,
          ),
          apiRequest<AnyRecord[]>(`${orgPath}/console/members`),
          apiRequest<AnyRecord[]>(
            `${orgPath}/ai/handoff-tickets?limit=100&offset=0`,
          ),
        ]);
        setMembers(team);
        setHandoffTickets(tickets);
        result = items;
      } else if (section === "assistants") {
        const [settings, widgets, integrations] = await Promise.all([
          apiRequest(`${orgPath}/ai/settings`),
          apiRequest(`${orgPath}/ai/widget-keys`),
          apiRequest<AnyRecord[]>(`${orgPath}/integrations`),
        ]);
        result = { settings, widgets, integrations };
        setAssistantIntegrations(
          Array.isArray(integrations) ? integrations : [],
        );
        const s = object(settings);
        setAssistantName(
          textValue(s.assistant_name) === "—"
            ? "Urban Threads Assistant"
            : String(s.assistant_name),
        );
        setWelcome(
          String(s.welcome_message ?? "Hi! How can I help you today?"),
        );
        setInstructions(String(s.system_instructions ?? ""));
        setEnabled(Boolean(s.is_enabled));
        setAssistantIntegrationId(String(s.integration_id ?? ""));
      } else if (section === "knowledge")
        result = await apiRequest(`${orgPath}/ai/knowledge-documents`);
      else if (section === "integrations")
        result = await apiRequest(`${orgPath}/integrations`);
      else if (section === "usage")
        result = await apiRequest(`${orgPath}/usage`);
      else if (section === "audit-logs")
        result = await apiRequest(`${orgPath}/audit-logs?limit=100`);
      else if (section === "approvals")
        result = await apiRequest(
          `${orgPath}/ai/approvals?status=pending&limit=100`,
        );
      else if (section === "organizations")
        result = await apiRequest(`${orgPath}/console/members`);
      else if (section === "settings")
        result = await apiRequest(`${orgPath}/console/summary`);
      else
        result = {
          message:
            "This M8 API surface will be installed by the M8 release script.",
        };
      setData(result);
    } catch (caught) {
      setError(getError(caught));
    } finally {
      setLoading(false);
    }
  }, [activeOrganizationId, orgPath, section]);

  useEffect(() => {
    // This effect starts the asynchronous API load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, refreshKey]);

  const run = useCallback(
    async (action: () => Promise<unknown>, successMessage: string) => {
      setBusy(true);
      try {
        await action();
        toast.success(successMessage);
        setRefreshKey((value) => value + 1);
      } catch (caught) {
        toast.error(getError(caught));
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (
      section !== "conversations" ||
      !selectedConversation ||
      !activeOrganizationId
    )
      return;
    let cancelled = false;
    void Promise.all([
      apiRequest<AnyRecord[]>(
        `${orgPath}/ai/conversations/${selectedConversation}/messages`,
      ),
      apiRequest<AnyRecord[]>(
        `${orgPath}/ai/conversations/${selectedConversation}/private-notes`,
      ),
      apiRequest<AnyRecord | null>(
        `${orgPath}/ai/conversations/${selectedConversation}/assignment`,
      ),
    ])
      .then(([messageRows, noteRows, currentAssignment]) => {
        if (!cancelled) {
          setMessages(messageRows);
          setNotes(noteRows);
          setAssignment(currentAssignment);
          setAssigneeUserId(
            String(currentAssignment?.assigned_user_id ?? user?.id ?? ""),
          );
        }
      })
      .catch((caught) => {
        if (!cancelled) toast.error(getError(caught));
      });
    return () => {
      cancelled = true;
    };
  }, [
    section,
    selectedConversation,
    orgPath,
    activeOrganizationId,
    refreshKey,
    user?.id,
  ]);

  if (!activeOrganizationId)
    return (
      <div className="rounded-2xl border border-[#e9eeeb] bg-white p-8 text-sm text-[#718078]">
        Choose or create an organization before managing its services.
      </div>
    );

  const rows = Array.isArray(data) ? data.map(object) : [];
  const root = object(data);
  const conversationRows = rows;

  return (
    <div className="mx-auto max-w-[1400px] space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#8a9890]">
            {activeMembership?.organization.name ?? "Workspace"}
          </p>
          <h2 className="mt-1 text-2xl font-semibold tracking-[-0.04em] text-[#26372f]">
            {title}
          </h2>
          <p className="mt-1 max-w-2xl text-xs leading-6 text-[#849189]">
            {config[section].description}
          </p>
        </div>
        <Button secondary onClick={() => setRefreshKey((value) => value + 1)}>
          Refresh data
        </Button>
      </div>
      {loading ? (
        <div className="rounded-2xl border border-[#e9eeeb] bg-white p-8 text-xs text-[#89958e]">
          Loading organization data…
        </div>
      ) : error ? (
        <div
          role="alert"
          className="rounded-xl border border-[#f0d8d5] bg-[#fffafa] p-4 text-xs text-[#9b554c]"
        >
          {error}
        </div>
      ) : null}

      {!loading && !error && section === "conversations" && (
        <div className="grid gap-5 xl:grid-cols-[minmax(340px,0.9fr)_minmax(500px,1.4fr)]">
          <div className="space-y-5">
          <Panel title={`Conversations (${conversationRows.length})`}>
            <div className="max-h-[680px] space-y-2 overflow-y-auto">
              {conversationRows.length ? (
                conversationRows.map((row) => (
                  <button
                    key={String(row.id)}
                    type="button"
                    onClick={() => setSelectedConversation(String(row.id))}
                    className={`w-full rounded-xl border p-3 text-left ${selectedConversation === row.id ? "border-[#88b49f] bg-[#f3f8f5]" : "border-[#edf0ee] hover:bg-[#fafcfb]"}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-[#35463e]">
                        {String(row.channel ?? "widget")} ·{" "}
                        {String(row.id).slice(0, 8)}
                      </span>
                      <span className="text-[10px] text-[#75847b]">
                        {String(row.status)}
                      </span>
                    </div>
                    <p className="mt-1 text-[10px] text-[#97a19b]">
                      {dateValue(row.last_message_at)} ·{" "}
                      {textValue(row.message_count)} messages
                    </p>
                  </button>
                ))
              ) : (
                <Empty>
                  There are no conversations for this organization yet.
                </Empty>
              )}
            </div>
          </Panel>
          <Panel title={`Human handover tickets (${handoffTickets.length})`}>
            <div className="max-h-[420px] space-y-2 overflow-y-auto">
              {handoffTickets.length ? (
                handoffTickets.map((ticket) => (
                  <button
                    key={String(ticket.id)}
                    type="button"
                    onClick={() =>
                      setSelectedConversation(String(ticket.conversation_id))
                    }
                    className="w-full rounded-xl border border-[#edf0ee] p-3 text-left hover:bg-[#fafcfb]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-[#35463e]">
                        Ticket · {String(ticket.id).slice(0, 8)}
                      </span>
                      <span className="text-[10px] text-[#75847b]">
                        {String(ticket.status)}
                      </span>
                    </div>
                    <p className="mt-1 text-[10px] text-[#89958e]">
                      {ticket.reason === "customer_requested_human"
                        ? "Customer requested a human agent"
                        : "Staff initiated the handover"}
                    </p>
                    <p className="mt-1 text-[10px] text-[#97a19b]">
                      Conversation · {String(ticket.conversation_id).slice(0, 8)}
                    </p>
                  </button>
                ))
              ) : (
                <Empty>No human handover tickets yet.</Empty>
              )}
            </div>
          </Panel>
          </div>
          <div className="space-y-5">
            <Panel title="Conversation transcript">
              {selectedConversation ? (
                <>
                  <div className="max-h-[300px] space-y-2 overflow-y-auto">
                    {messages.map((m) => (
                      <div
                        key={String(m.id)}
                        className={`rounded-xl p-3 ${m.role === "user" ? "bg-[#f4f6f5]" : "bg-[#eef6f1]"}`}
                      >
                        <p className="text-[10px] font-bold uppercase tracking-wide text-[#819087]">
                          {String(m.role)}
                        </p>
                        <p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-[#43534b]">
                          {String(m.content)}
                        </p>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 space-y-2">
                    <Field
                      label="Staff reply"
                      value={draft}
                      onChange={setDraft}
                      multiline
                      placeholder="Write a customer-facing reply…"
                    />
                    <Button
                      disabled={busy || !draft.trim()}
                      onClick={() =>
                        void run(async () => {
                          await mutate(
                            `${orgPath}/ai/conversations/${selectedConversation}/messages`,
                            "POST",
                            { message: draft },
                          );
                          setDraft("");
                        }, "Reply sent")
                      }
                    >
                      Send reply
                    </Button>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        secondary
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () =>
                              mutate(
                                `${orgPath}/ai/conversations/${selectedConversation}/handoff`,
                                "POST",
                              ),
                            "Conversation handed off",
                          )
                        }
                      >
                        Hand off
                      </Button>
                      <Button
                        secondary
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () =>
                              mutate(
                                `${orgPath}/ai/conversations/${selectedConversation}/resolve`,
                                "POST",
                              ),
                            "Conversation resolved",
                          )
                        }
                      >
                        Resolve
                      </Button>
                    </div>
                  </div>
                </>
              ) : (
                <Empty>Select a conversation to inspect its transcript.</Empty>
              )}
            </Panel>
            <Panel title="Assignment and internal notes">
              {selectedConversation ? (
                <>
                  <p className="mb-3 text-[11px] text-[#819087]">
                    Choose an active support-capable teammate.{" "}
                    {assignment
                      ? `Currently assigned to ${String(assignment.assigned_user_id).slice(0, 8)}…`
                      : "This conversation is currently unassigned."}
                  </p>
                  <select
                    aria-label="Conversation assignee"
                    value={assigneeUserId}
                    onChange={(event) => setAssigneeUserId(event.target.value)}
                    className="mb-2 w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs text-[#46564e]"
                  >
                    <option value="">Choose a teammate</option>
                    {members
                      .filter((member) =>
                        ["owner", "admin", "manager", "agent"].includes(
                          String(member.role),
                        ),
                      )
                      .map((member) => (
                        <option
                          key={String(member.user_id)}
                          value={String(member.user_id)}
                        >
                          {String(member.display_name)} · {String(member.role)}
                        </option>
                      ))}
                  </select>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      secondary
                      disabled={busy || !assigneeUserId}
                      onClick={() =>
                        void run(
                          () =>
                            mutate(
                              `${orgPath}/ai/conversations/${selectedConversation}/assignment`,
                              "PUT",
                              { assignee_user_id: assigneeUserId },
                            ),
                          "Conversation assignment saved",
                        )
                      }
                    >
                      Save assignment
                    </Button>
                    <Button
                      secondary
                      disabled={busy || !assignment}
                      onClick={() =>
                        void run(
                          () =>
                            mutate(
                              `${orgPath}/ai/conversations/${selectedConversation}/assignment`,
                              "DELETE",
                            ),
                          "Conversation unassigned",
                        )
                      }
                    >
                      Unassign
                    </Button>
                  </div>
                  <div className="mt-4 space-y-2">
                    <Field
                      label="Private note (not visible to customer)"
                      value={noteDraft}
                      onChange={setNoteDraft}
                      multiline
                      placeholder="Internal context or next steps…"
                    />
                    <Button
                      disabled={busy || !noteDraft.trim()}
                      onClick={() =>
                        void run(async () => {
                          await mutate(
                            `${orgPath}/ai/conversations/${selectedConversation}/private-notes`,
                            "POST",
                            { body: noteDraft },
                          );
                          setNoteDraft("");
                        }, "Private note added")
                      }
                    >
                      Add private note
                    </Button>
                  </div>
                  <div className="mt-4 space-y-2">
                    {notes.map((n) => (
                      <div
                        key={String(n.id)}
                        className="rounded-lg border border-[#edf0ee] p-3"
                      >
                        <p className="whitespace-pre-wrap text-xs text-[#46564e]">
                          {String(n.body)}
                        </p>
                        <p className="mt-1 text-[10px] text-[#98a39d]">
                          {dateValue(n.created_at)}
                        </p>
                      </div>
                    ))}
                    {!notes.length && <Empty>No internal notes yet.</Empty>}
                  </div>
                </>
              ) : (
                <Empty>Select a conversation first.</Empty>
              )}
            </Panel>
          </div>
        </div>
      )}

      {!loading && !error && section === "assistants" && (
        <div className="grid gap-5 xl:grid-cols-2">
          <Panel title="Assistant configuration">
            <div className="space-y-4">
              <Field
                label="Assistant name"
                value={assistantName}
                onChange={setAssistantName}
              />
              <Field
                label="Welcome message"
                value={welcome}
                onChange={setWelcome}
              />
              <Field
                label="System instructions"
                value={instructions}
                onChange={setInstructions}
                multiline
              />
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#718078]">
                  Business API connection
                </span>
                <select
                  className="w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs"
                  value={assistantIntegrationId}
                  onChange={(e) => setAssistantIntegrationId(e.target.value)}
                >
                  <option value="">No commerce connector selected</option>
                  {assistantIntegrations
                    .filter(
                      (item) =>
                        item.provider === "urban_threads" &&
                        item.status === "connected",
                    )
                    .map((item) => (
                      <option key={String(item.id)} value={String(item.id)}>
                        {String(item.name)}
                      </option>
                    ))}
                </select>
              </label>
              <label className="flex items-center gap-2 text-xs text-[#5e6d65]">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                />{" "}
                Enable AI responses for this organization
              </label>
              <Button
                disabled={busy}
                onClick={() =>
                  void run(
                    () =>
                      mutate(`${orgPath}/ai/settings`, "PUT", {
                        assistant_name: assistantName,
                        welcome_message: welcome,
                        system_instructions: instructions,
                        is_enabled: enabled,
                        integration_id: assistantIntegrationId || null,
                      }),
                    "Assistant settings saved",
                  )
                }
              >
                Save assistant settings
              </Button>
            </div>
          </Panel>
          <Panel title="Widget installations">
            <div className="space-y-3">
            <Field
  label="Installation name"
  value={widgetName}
  onChange={setWidgetName}
/>

<Field
  label="Allowed storefront origin"
  value={widgetOrigin}
  onChange={setWidgetOrigin}
  placeholder="https://store.example.com"
/>

<Field
  label="Chat widget iframe origin"
  value={widgetFrameOrigin}
  onChange={setWidgetFrameOrigin}
  placeholder="https://widget.example.com"
/>

<p className="text-[10px] leading-5 text-[#819087]">
  Both origins are required. The storefront origin identifies
  the embedding website; the iframe origin identifies the
  separately hosted chat widget.
</p>

<Button
  disabled={
    busy ||
    !widgetName.trim() ||
    !widgetOrigin.trim() ||
    !widgetFrameOrigin.trim()
  }
  onClick={() =>
    void run(async () => {
      const storefrontOrigin = normalizePlainOrigin(
        widgetOrigin,
        "Storefront origin",
      );

      const iframeOrigin = normalizePlainOrigin(
        widgetFrameOrigin,
        "Chat widget iframe origin",
      );

      if (storefrontOrigin === iframeOrigin) {
        throw new Error(
          "The storefront and iframe origins must be different.",
        );
      }

      const result = await mutate<AnyRecord>(
        `${orgPath}/ai/widget-keys`,
        "POST",
        {
          name: widgetName.trim(),
          allowed_origins: [
            storefrontOrigin,
            iframeOrigin,
          ],
        },
      );

      setIssuedPublicKey(String(result.public_key ?? ""));
    }, "Widget key created — copy it now")
  }
>
  Create public widget key
</Button>
              {issuedPublicKey && (
                <div className="rounded-xl border border-[#dce9e1] bg-[#f4faf6] p-3">
                  <p className="text-[10px] font-semibold text-[#3c785d]">
                    New public key — shown once
                  </p>
                  <code className="mt-2 block break-all text-[11px] text-[#344b40]">
                    {issuedPublicKey}
                  </code>
                  <button
                    type="button"
                    className="mt-2 text-[11px] font-semibold text-[#32775c] underline"
                    onClick={() => {
                      void navigator.clipboard.writeText(issuedPublicKey);
                      toast.success("Public key copied");
                    }}
                  >
                    Copy key
                  </button>
                </div>
              )}
              <Table
                rows={(Array.isArray(root.widgets) ? root.widgets : []).map(
                  object,
                )}
                columns={["name", "key_hint", "is_active", "created_at"]}
              />
            </div>
          </Panel>
        </div>
      )}

      {!loading && !error && section === "knowledge" && (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(340px,0.8fr)]">
          <Panel title="Approved knowledge sources">
            <Table
              rows={rows}
              columns={["title", "chunk_count", "created_at"]}
            />
            {rows.map((row) => (
              <div key={String(row.id)} className="mt-2 flex justify-end">
                <Button
                  secondary
                  disabled={busy}
                  onClick={() =>
                    void run(
                      () =>
                        mutate(
                          `${orgPath}/ai/knowledge-documents/${row.id}`,
                          "DELETE",
                        ),
                      "Knowledge source deleted",
                    )
                  }
                >
                  Delete {String(row.title)}
                </Button>
              </div>
            ))}
          </Panel>
          <Panel title="Add a text knowledge source">
            <div className="space-y-3">
              <Field
                label="Source title"
                value={knowledgeTitle}
                onChange={setKnowledgeTitle}
              />
              <Field
                label="Source content"
                value={knowledgeContent}
                onChange={setKnowledgeContent}
                multiline
                placeholder="Paste approved policy or FAQ content…"
              />
              <Button
                disabled={
                  busy ||
                  knowledgeTitle.trim().length < 2 ||
                  knowledgeContent.trim().length < 20
                }
                onClick={() =>
                  void run(async () => {
                    await mutate(`${orgPath}/ai/knowledge-documents`, "POST", {
                      title: knowledgeTitle,
                      content: knowledgeContent,
                    });
                    setKnowledgeTitle("");
                    setKnowledgeContent("");
                  }, "Knowledge source indexed")
                }
              >
                Add knowledge source
              </Button>
              <p className="text-[10px] leading-5 text-[#94a098]">
                This form adds an approved text source to the existing
                tenant-scoped M5 retrieval pipeline. Document upload and invoice
                extraction are provided in M8.
              </p>
            </div>
          </Panel>
        </div>
      )}

      {!loading && !error && section === "integrations" && (
        <div className="space-y-5">
          <Panel title="Connect Urban Threads Business API">
            <div className="grid gap-3 md:grid-cols-2">
              <Field
                label="Connection name"
                value={integrationName}
                onChange={setIntegrationName}
              />
              <Field
                label="Internal API base URL"
                value={integrationBaseUrl}
                onChange={setIntegrationBaseUrl}
              />
              <label className="block space-y-1.5 md:col-span-2">
                <span className="text-[11px] font-medium text-[#718078]">
                  Django service token (stored encrypted; never displayed again)
                </span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={integrationToken}
                  onChange={(event) => setIntegrationToken(event.target.value)}
                  className="w-full rounded-lg border border-[#dfe7e2] bg-white px-3 py-2.5 text-xs"
                  placeholder="Paste the backend-to-backend service token"
                />
              </label>
              <div className="md:col-span-2">
                <Button
                  disabled={
                    busy ||
                    integrationName.trim().length < 2 ||
                    !integrationBaseUrl.startsWith("http") ||
                    integrationToken.length < 16
                  }
                  onClick={() =>
                    void run(async () => {
                      await mutate(`${orgPath}/integrations`, "POST", {
                        provider: "urban_threads",
                        name: integrationName,
                        base_url: integrationBaseUrl,
                        config: {},
                        credentials: { service_token: integrationToken },
                      });
                      setIntegrationToken("");
                    }, "Urban Threads integration saved")
                  }
                >
                  Create encrypted integration
                </Button>
              </div>
            </div>
            <p className="mt-3 text-[10px] leading-5 text-[#8b9790]">
              For Docker-to-Docker traffic use http://urban-threads-api:8001.
              The service token is sent only to the Automation API over the
              authenticated Console session; it is encrypted before persistence
              and never returned by list APIs.
            </p>
          </Panel>
          <Panel title="Connected services">
            <Table
              rows={rows}
              columns={[
                "name",
                "provider",
                "status",
                "credentials_configured",
                "last_checked_at",
                "last_error_code",
              ]}
            />
            <div className="mt-4 space-y-3">
              {rows.map((row) => (
                <div
                  key={String(row.id)}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#edf0ee] p-3"
                >
                  <div>
                    <p className="text-xs font-semibold text-[#43534b]">
                      {String(row.name)} · {String(row.status)}
                    </p>
                    <p className="mt-1 text-[10px] text-[#8b9790]">
                      Last checked: {dateValue(row.last_checked_at)} ·{" "}
                      {String(row.last_error_code ?? "no recorded error")}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      secondary
                      disabled={busy}
                      onClick={() =>
                        void run(
                          () =>
                            mutate(
                              `${orgPath}/integrations/${row.id}/test`,
                              "POST",
                            ),
                          "Integration test completed",
                        )
                      }
                    >
                      Test
                    </Button>
                    {row.status === "disabled" ? (
                      <Button
                        secondary
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () =>
                              mutate(
                                `${orgPath}/integrations/${row.id}/enable`,
                                "POST",
                              ),
                            "Integration enabled",
                          )
                        }
                      >
                        Enable
                      </Button>
                    ) : (
                      <Button
                        secondary
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () =>
                              mutate(
                                `${orgPath}/integrations/${row.id}/disable`,
                                "POST",
                              ),
                            "Integration disabled",
                          )
                        }
                      >
                        Disable
                      </Button>
                    )}
                    <Button
                      secondary
                      disabled={busy || integrationToken.length < 16}
                      onClick={() =>
                        void run(async () => {
                          await mutate(
                            `${orgPath}/integrations/${row.id}/credentials`,
                            "PUT",
                            {
                              credentials: { service_token: integrationToken },
                            },
                          );
                          setIntegrationToken("");
                        }, "Integration credentials rotated")
                      }
                    >
                      Rotate token
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </Panel>
        </div>
      )}
      {!loading && !error && section === "usage" && (
        <div className="space-y-5">
          <Panel title="Subscription and entitlement summary">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <p className="text-[10px] text-[#89968f]">Plan</p>
                <p className="mt-1 text-sm font-semibold text-[#34443c]">
                  {textValue(object(root.subscription).plan_name)}
                </p>
              </div>
              <div>
                <p className="text-[10px] text-[#89968f]">Status</p>
                <p className="mt-1 text-sm font-semibold text-[#34443c]">
                  {textValue(object(root.subscription).status)}
                </p>
              </div>
              <div>
                <p className="text-[10px] text-[#89968f]">
                  Current period ends
                </p>
                <p className="mt-1 text-sm font-semibold text-[#34443c]">
                  {dateValue(object(root.subscription).current_period_end)}
                </p>
              </div>
            </div>
          </Panel>
          <Panel title="Metered counters">
            <Table
              rows={(Array.isArray(root.counters) ? root.counters : []).map(
                object,
              )}
              columns={[
                "entitlement_key",
                "quantity",
                "limit_snapshot",
                "period_start",
                "period_end",
              ]}
            />
          </Panel>
        </div>
      )}
      {!loading && !error && section === "audit-logs" && (
        <Panel title="Recent audit activity">
          <Table
            rows={rows}
            columns={["action", "resource_type", "resource_id", "created_at"]}
          />
        </Panel>
      )}
      {!loading && !error && section === "approvals" && (
        <Panel title="Pending AI action approvals">
          <p className="mb-3 text-[10px] leading-5 text-[#89958e]">
            Approving authorizes only the allowlisted backend action. Every
            decision is tenant-scoped and audited.
          </p>
          <div className="space-y-3">
            {rows.map((row) => (
              <div
                key={String(row.id)}
                className="rounded-xl border border-[#edf0ee] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-[#34443c]">
                    {String(row.action_type)} · {String(row.status)}
                  </p>
                  <span className="text-[10px] text-[#89958e]">
                    {dateValue(row.created_at)}
                  </span>
                </div>
                <pre className="mt-2 max-h-32 overflow-auto rounded-lg bg-[#f7faf8] p-2 text-[10px] text-[#53635b]">
                  {JSON.stringify(row.action_payload ?? {}, null, 2)}
                </pre>
                <div className="mt-3 flex gap-2">
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () =>
                          mutate(
                            `${orgPath}/ai/approvals/${row.id}/approve`,
                            "POST",
                          ),
                        "AI action approved",
                      )
                    }
                  >
                    Approve action
                  </Button>
                  <Button
                    secondary
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () =>
                          mutate(
                            `${orgPath}/ai/approvals/${row.id}/reject`,
                            "POST",
                            { reason: "Rejected after administrator review" },
                          ),
                        "AI action rejected",
                      )
                    }
                  >
                    Reject
                  </Button>
                </div>
              </div>
            ))}
            {!rows.length && <Empty>No pending AI action approvals.</Empty>}
          </div>
        </Panel>
      )}
      {!loading && !error && section === "webhooks" && (
        <M7WebhooksPanel
          organizationId={activeOrganizationId}
          csrfToken={csrfToken}
        />
      )}
      {!loading && !error && section === "shipping" && (
        <M8ModulePanel
          section="shipping"
          organizationId={activeOrganizationId}
          csrfToken={csrfToken}
        />
      )}
      {!loading && !error && section === "organizations" && (
        <Panel title="Active organization members">
          <Table
            rows={rows}
            columns={["display_name", "email", "role", "status"]}
          />
        </Panel>
      )}
      {!loading && !error && section === "settings" && (
        <Panel title="Workspace health">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ["Conversations", root.conversations_total],
              ["Open", root.conversations_open],
              [
                "Connected integrations",
                `${textValue(root.integrations_connected)} / ${textValue(root.integrations_total)}`,
              ],
              ["Pending approvals", root.pending_approvals],
              ["Knowledge sources", root.knowledge_sources],
              ["Dead-letter deliveries", root.failed_webhook_deliveries],
            ].map(([label, value]) => (
              <div
                key={String(label)}
                className="rounded-xl border border-[#edf0ee] p-4"
              >
                <p className="text-[10px] text-[#89968f]">{String(label)}</p>
                <p className="mt-2 text-xl font-semibold text-[#2b3c34]">
                  {textValue(value)}
                </p>
              </div>
            ))}
          </div>
          <p className="mt-4 text-[10px] text-[#8c9891]">
            Counts are queried from this organization’s persisted records, not
            seeded dashboard figures.
          </p>
        </Panel>
      )}
      {!loading &&
        !error &&
        ["workflows", "agents", "documents", "analytics", "leads"].includes(
          section,
        ) && (
          <M8ModulePanel
            section={section}
            organizationId={activeOrganizationId}
            csrfToken={csrfToken}
          />
        )}
      {!loading && !error && section === "integrations" && (
        <M8ModulePanel
          section="integrations"
          organizationId={activeOrganizationId}
          csrfToken={csrfToken}
        />
      )}
    </div>
  );
}
