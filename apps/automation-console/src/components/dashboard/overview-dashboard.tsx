"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  CircleAlert,
  MessageSquare,
  PlugZap,
  ShieldCheck,
} from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { apiRequest } from "@/lib/auth-api";

type Summary = {
  conversations_total: number;
  conversations_open: number;
  conversations_handed_off: number;
  knowledge_sources: number;
  integrations_total: number;
  integrations_connected: number;
  pending_approvals: number;
  failed_webhook_deliveries: number;
  generated_at: string;
};

function Metric({
  label,
  value,
  detail,
  icon: Icon,
  href,
}: {
  label: string;
  value: string | number;
  detail: string;
  icon: typeof Activity;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="rounded-2xl border border-[#e9eeeb] bg-white p-5 transition-shadow hover:shadow-md"
    >
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-medium text-[#829089]">{label}</p>
          <p className="mt-3 text-3xl font-semibold tracking-[-0.05em] text-[#26372f]">
            {value}
          </p>
        </div>
        <span className="flex size-10 items-center justify-center rounded-xl bg-[#edf5ef] text-[#347b5d]">
          <Icon size={18} />
        </span>
      </div>
      <p className="mt-4 text-[10px] text-[#929e97]">{detail}</p>
      <span className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-[#32785f]">
        Open module <ArrowUpRight size={12} />
      </span>
    </Link>
  );
}

export function OverviewDashboard() {
  const { activeOrganizationId, activeMembership } = useAuth();
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    if (!activeOrganizationId) {
      setSummary(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setSummary(
        await apiRequest<Summary>(
          `/organizations/${activeOrganizationId}/console/summary`,
        ),
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to load workspace metrics.",
      );
    } finally {
      setLoading(false);
    }
  }, [activeOrganizationId]);
  useEffect(() => {
    // This effect starts the asynchronous API load.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  return (
    <div className="mx-auto max-w-[1500px] space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#8a9890]">
            Workspace overview
          </p>
          <h2 className="mt-1 text-2xl font-semibold tracking-[-0.04em] text-[#26372f]">
            {activeMembership?.organization.name ?? "Your workspace"}
          </h2>
          <p className="mt-1 text-xs text-[#849189]">
            Operational metrics from persisted tenant records.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-lg border border-[#dfe7e2] bg-white px-3.5 py-2.5 text-xs font-semibold text-[#53635b]"
        >
          Refresh metrics
        </button>
      </div>
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#f0d8d5] bg-white p-4 text-xs text-[#9b554c]"
        >
          {error}
        </div>
      )}
      {!activeOrganizationId && (
        <div className="rounded-2xl border border-[#e9eeeb] bg-white p-7 text-sm text-[#718078]">
          Choose or create an organization to see its workspace metrics.
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {loading ? (
          Array.from({ length: 4 }, (_, i) => (
            <div
              key={i}
              className="h-40 animate-pulse rounded-2xl border border-[#e9eeeb] bg-white"
            />
          ))
        ) : summary ? (
          <>
            <Metric
              label="Conversations"
              value={summary.conversations_total}
              detail={`${summary.conversations_open} open · ${summary.conversations_handed_off} handed off`}
              icon={MessageSquare}
              href="/conversations"
            />
            <Metric
              label="Connected integrations"
              value={`${summary.integrations_connected}/${summary.integrations_total}`}
              detail="Live connection state from the integration registry"
              icon={PlugZap}
              href="/integrations"
            />
            <Metric
              label="Knowledge sources"
              value={summary.knowledge_sources}
              detail="Persisted, tenant-scoped sources"
              icon={BookOpen}
              href="/knowledge"
            />
            <Metric
              label="Pending approvals"
              value={summary.pending_approvals}
              detail={`${summary.failed_webhook_deliveries} dead-letter webhook deliveries`}
              icon={ShieldCheck}
              href="/agents"
            />
          </>
        ) : null}
      </div>
      {summary && (
        <div className="grid gap-5 xl:grid-cols-[1.2fr_0.8fr]">
          <section className="rounded-2xl border border-[#e9eeeb] bg-white p-6">
            <div className="flex items-center gap-2">
              <Activity size={17} className="text-[#347b5d]" />
              <h3 className="text-sm font-semibold text-[#293a32]">
                Operational state
              </h3>
            </div>
            <div className="mt-5 grid gap-4 sm:grid-cols-2">
              <div className="rounded-xl bg-[#f7faf8] p-4">
                <div className="flex items-center gap-2 text-[#397b5d]">
                  <CheckCircle2 size={15} />
                  <span className="text-xs font-semibold">
                    {summary.integrations_connected} connected
                  </span>
                </div>
                <p className="mt-1 text-[10px] text-[#88958d]">
                  of {summary.integrations_total} configured integrations
                </p>
              </div>
              <div className="rounded-xl bg-[#fbf7f0] p-4">
                <div className="flex items-center gap-2 text-[#a77b3e]">
                  <CircleAlert size={15} />
                  <span className="text-xs font-semibold">
                    {summary.failed_webhook_deliveries} dead-letter events
                  </span>
                </div>
                <p className="mt-1 text-[10px] text-[#88958d]">
                  Require operator investigation
                </p>
              </div>
            </div>
            <p className="mt-5 text-[10px] text-[#9aa49e]">
              Updated {new Date(summary.generated_at).toLocaleString()}
            </p>
          </section>
          <section className="rounded-2xl border border-[#e9eeeb] bg-white p-6">
            <h3 className="text-sm font-semibold text-[#293a32]">
              Quick actions
            </h3>
            <div className="mt-4 grid gap-2">
              <Link
                className="rounded-lg border border-[#edf0ee] px-3 py-3 text-xs font-medium text-[#4d5d55] hover:bg-[#f7faf8]"
                href="/conversations"
              >
                Open customer inbox{" "}
                <ArrowUpRight className="inline" size={13} />
              </Link>
              <Link
                className="rounded-lg border border-[#edf0ee] px-3 py-3 text-xs font-medium text-[#4d5d55] hover:bg-[#f7faf8]"
                href="/assistants"
              >
                Configure assistant and widget{" "}
                <ArrowUpRight className="inline" size={13} />
              </Link>
              <Link
                className="rounded-lg border border-[#edf0ee] px-3 py-3 text-xs font-medium text-[#4d5d55] hover:bg-[#f7faf8]"
                href="/audit-logs"
              >
                Review audit activity{" "}
                <ArrowUpRight className="inline" size={13} />
              </Link>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
