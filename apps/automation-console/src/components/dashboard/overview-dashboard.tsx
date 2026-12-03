
"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowUpRight,
  Bot,
  Building2,
  CheckCircle2,
  Clock3,
  Download,
  FileText,
  MessageSquare,
  MoreHorizontal,
  Package,
  PlugZap,
  ShoppingBag,
  AlertCircle,
  type LucideIcon,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { toast } from "sonner";

type Period = "7D" | "30D" | "90D";

type ChartPoint = {
  label: string;
  conversations: number;
  workflowRuns: number;
};

const chartDataByPeriod: Record<Period, ChartPoint[]> = {
  "7D": [
    { label: "Mon", conversations: 42, workflowRuns: 82 },
    { label: "Tue", conversations: 56, workflowRuns: 96 },
    { label: "Wed", conversations: 49, workflowRuns: 88 },
    { label: "Thu", conversations: 73, workflowRuns: 105 },
    { label: "Fri", conversations: 68, workflowRuns: 117 },
    { label: "Sat", conversations: 85, workflowRuns: 126 },
    { label: "Sun", conversations: 78, workflowRuns: 120 },
  ],
  "30D": [
    { label: "Week 1", conversations: 310, workflowRuns: 580 },
    { label: "Week 2", conversations: 390, workflowRuns: 650 },
    { label: "Week 3", conversations: 360, workflowRuns: 710 },
    { label: "Week 4", conversations: 485, workflowRuns: 840 },
  ],
  "90D": [
    { label: "Month 1", conversations: 920, workflowRuns: 1640 },
    { label: "Month 2", conversations: 1080, workflowRuns: 1980 },
    { label: "Month 3", conversations: 1284, workflowRuns: 2340 },
  ],
};

type Metric = {
  label: string;
  value: string;
  change: string;
  description: string;
  icon: LucideIcon;
  tone: "teal" | "blue" | "violet" | "amber";
};

const metrics: Metric[] = [
  {
    label: "Client workspaces",
    value: "03",
    change: "+1",
    description: "Demo organizations",
    icon: Building2,
    tone: "teal",
  },
  {
    label: "Active AI assistants",
    value: "08",
    change: "+2",
    description: "Across demo workspaces",
    icon: Bot,
    tone: "blue",
  },
  {
    label: "Conversations",
    value: "1,284",
    change: "+12.8%",
    description: "Sample interaction volume",
    icon: MessageSquare,
    tone: "violet",
  },
  {
    label: "Workflow success",
    value: "98.6%",
    change: "+2.4%",
    description: "Sample execution rate",
    icon: CheckCircle2,
    tone: "amber",
  },
];

const integrations = [
  {
    name: "E-commerce",
    provider: "Urban Threads commerce simulator",
    icon: ShoppingBag,
    state: "Operational",
    color: "green",
  },
  {
    name: "CRM",
    provider: "Urban Threads CRM simulator",
    icon: Building2,
    state: "Operational",
    color: "green",
  },
  {
    name: "ERP",
    provider: "Urban Threads ERP simulator",
    icon: Package,
    state: "Operational",
    color: "green",
  },
  {
    name: "Shipping",
    provider: "Shipping events simulator",
    icon: PlugZap,
    state: "Sandbox",
    color: "amber",
  },
] as const;

const executions = [
  {
    id: "RUN-1082",
    name: "Order confirmation",
    source: "E-commerce",
    time: "2 min ago",
    duration: "1.8s",
    status: "Success",
  },
  {
    id: "RUN-1081",
    name: "Supplier invoice extraction",
    source: "Documents",
    time: "12 min ago",
    duration: "4.2s",
    status: "Needs review",
  },
  {
    id: "RUN-1080",
    name: "Lead qualification",
    source: "CRM",
    time: "26 min ago",
    duration: "2.1s",
    status: "Success",
  },
  {
    id: "RUN-1079",
    name: "Shipment status sync",
    source: "Shipping",
    time: "34 min ago",
    duration: "0.9s",
    status: "Queued",
  },
] as const;

const activities = [
  {
    title: "Customer inquiry resolved",
    detail: "AI Support · Product availability",
    time: "5 minutes ago",
    icon: MessageSquare,
    tone: "green",
  },
  {
    title: "Invoice submitted for review",
    detail: "Document Intelligence · INV-2048",
    time: "12 minutes ago",
    icon: FileText,
    tone: "amber",
  },
  {
    title: "New lead qualified",
    detail: "Sales Automation · CRM",
    time: "26 minutes ago",
    icon: Bot,
    tone: "blue",
  },
] as const;

function MetricCard({ metric }: { metric: Metric }) {
  const Icon = metric.icon;

  const iconStyles = {
    teal: "bg-[#e9f4ef] text-[#328065]",
    blue: "bg-[#edf2fb] text-[#5576b8]",
    violet: "bg-[#f1edfa] text-[#8068b4]",
    amber: "bg-[#fbf2e7] text-[#b28346]",
  };

  return (
    <article className="rounded-2xl border border-[#e9eeeb] bg-white p-5 shadow-[0_1px_2px_rgba(16,24,40,0.025)] transition-shadow hover:shadow-[0_5px_20px_rgba(16,24,40,0.045)]">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-[12px] font-medium text-[#829089]">
            {metric.label}
          </p>
          <p className="mt-3 text-[29px] font-semibold tracking-[-0.055em] text-[#24342d]">
            {metric.value}
          </p>
        </div>

        <div className={`flex size-10 items-center justify-center rounded-xl ${iconStyles[metric.tone]}`}>
          <Icon size={19} strokeWidth={1.8} />
        </div>
      </div>

      <div className="mt-4 flex items-center gap-2">
        <span className="inline-flex items-center gap-1 rounded-md bg-[#edf6f0] px-1.5 py-1 text-[10px] font-semibold text-[#34805c]">
          <ArrowUpRight size={12} />
          {metric.change}
        </span>
        <span className="text-[10px] text-[#98a39d]">
          {metric.description}
        </span>
      </div>
    </article>
  );
}

function IntegrationStatus() {
  return (
    <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5 shadow-[0_1px_2px_rgba(16,24,40,0.025)]">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-[14px] font-semibold text-[#293a32]">
            Business integrations
          </h2>
          <p className="mt-1 text-[11px] text-[#929e97]">
            Simulated client connections
          </p>
        </div>
        <Link
          href="/integrations"
          className="text-[11px] font-semibold text-[#32785f] hover:underline"
        >
          View all
        </Link>
      </div>

      <div className="mt-4 space-y-4">
        {integrations.map((integration) => {
          const Icon = integration.icon;

          return (
            <div
              key={integration.name}
              className="flex items-center gap-3"
            >
              <div className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-[#edf0ee] bg-[#fafbfa] text-[#66766e]">
                <Icon size={16} />
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-[12px] font-semibold text-[#36463e]">
                  {integration.name}
                </p>
                <p className="truncate text-[10px] text-[#98a29c]">
                  {integration.provider}
                </p>
              </div>

              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-[9px] font-semibold ${
                  integration.color === "green"
                    ? "bg-[#edf6f0] text-[#347b59]"
                    : "bg-[#fbf3e7] text-[#a77b3e]"
                }`}
              >
                <span
                  className={`size-1.5 rounded-full ${
                    integration.color === "green"
                      ? "bg-[#43a477]"
                      : "bg-[#cf9b4e]"
                  }`}
                />
                {integration.state}
              </span>
            </div>
          );
        })}
      </div>

      <div className="mt-5 rounded-xl bg-[#f7faf8] p-3">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-medium text-[#728078]">
            Demo connections ready
          </span>
          <span className="text-[11px] font-semibold text-[#347b59]">
            4 / 4
          </span>
        </div>

        <div className="mt-2 flex h-1.5 gap-1 overflow-hidden rounded-full bg-[#e8eeeb]">
          <span className="w-1/4 rounded-full bg-[#559b7c]" />
          <span className="w-1/4 rounded-full bg-[#559b7c]" />
          <span className="w-1/4 rounded-full bg-[#559b7c]" />
          <span className="w-1/4 rounded-full bg-[#d3a04e]" />
        </div>
      </div>
    </section>
  );
}

function ExecutionStatus({ status }: { status: string }) {
  const styles: Record<string, string> = {
    Success: "bg-[#edf6f0] text-[#347b59]",
    "Needs review": "bg-[#fbf3e7] text-[#a77b3e]",
    Queued: "bg-[#edf2f8] text-[#5376a4]",
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-semibold ${styles[status] ?? "bg-[#f1f2f2] text-[#68736d]"}`}
    >
      {status === "Success" ? (
        <CheckCircle2 size={12} />
      ) : status === "Needs review" ? (
        <AlertCircle size={12} />
      ) : (
        <Clock3 size={12} />
      )}
      {status}
    </span>
  );
}

function RecentExecutions() {
  return (
    <section className="overflow-hidden rounded-2xl border border-[#e9eeeb] bg-white shadow-[0_1px_2px_rgba(16,24,40,0.025)]">
      <div className="flex items-center justify-between border-b border-[#edf0ee] px-5 py-4">
        <div>
          <h2 className="text-[14px] font-semibold text-[#293a32]">
            Recent workflow executions
          </h2>
          <p className="mt-1 text-[11px] text-[#929e97]">
            Sample automation activity
          </p>
        </div>
        <Link
          href="/workflows"
          className="text-[11px] font-semibold text-[#32785f] hover:underline"
        >
          View workflows
        </Link>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[610px] text-left">
          <thead>
            <tr className="border-b border-[#edf0ee] bg-[#fbfcfb]">
              <th className="px-5 py-3 text-[10px] font-semibold uppercase tracking-[0.07em] text-[#9aa49e]">
                Workflow
              </th>
              <th className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.07em] text-[#9aa49e]">
                Source
              </th>
              <th className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.07em] text-[#9aa49e]">
                Last run
              </th>
              <th className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.07em] text-[#9aa49e]">
                Duration
              </th>
              <th className="px-5 py-3 text-[10px] font-semibold uppercase tracking-[0.07em] text-[#9aa49e]">
                Status
              </th>
            </tr>
          </thead>

          <tbody>
            {executions.map((execution) => (
              <tr
                key={execution.id}
                className="border-b border-[#f0f2f1] last:border-b-0 hover:bg-[#fcfdfc]"
              >
                <td className="px-5 py-4">
                  <p className="text-[11px] font-semibold text-[#3a4941]">
                    {execution.name}
                  </p>
                  <p className="mt-1 text-[10px] text-[#a0aaa4]">
                    {execution.id}
                  </p>
                </td>
                <td className="px-4 py-4 text-[11px] text-[#728078]">
                  {execution.source}
                </td>
                <td className="px-4 py-4 text-[11px] text-[#829089]">
                  {execution.time}
                </td>
                <td className="px-4 py-4 font-mono text-[10px] text-[#829089]">
                  {execution.duration}
                </td>
                <td className="px-5 py-4">
                  <ExecutionStatus status={execution.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function RecentActivity() {
  return (
    <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5 shadow-[0_1px_2px_rgba(16,24,40,0.025)]">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-[14px] font-semibold text-[#293a32]">
            Recent activity
          </h2>
          <p className="mt-1 text-[11px] text-[#929e97]">
            Latest platform events
          </p>
        </div>
        <button
          type="button"
          aria-label="More activity options"
          onClick={() => toast.info("Showing the latest sample activity.")}
          className="rounded-lg p-1.5 text-[#87938c] hover:bg-[#f4f7f5]"
        >
          <MoreHorizontal size={17} />
        </button>
      </div>

      <div className="mt-5 space-y-5">
        {activities.map((activity, index) => {
          const Icon = activity.icon;

          return (
            <div key={activity.title} className="flex gap-3">
              <div className="relative">
                <div
                  className={`flex size-8 shrink-0 items-center justify-center rounded-lg ${
                    activity.tone === "green"
                      ? "bg-[#edf5ef] text-[#448567]"
                      : activity.tone === "amber"
                        ? "bg-[#faf2e8] text-[#b38246]"
                        : "bg-[#edf2fa] text-[#587ab2]"
                  }`}
                >
                  <Icon size={15} />
                </div>

                {index < activities.length - 1 && (
                  <span className="absolute left-4 top-9 h-7 w-px bg-[#edf0ee]" />
                )}
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-semibold text-[#435149]">
                  {activity.title}
                </p>
                <p className="mt-1 text-[10px] text-[#909c95]">
                  {activity.detail}
                </p>
                <p className="mt-1.5 text-[9px] text-[#a7b0aa]">
                  {activity.time}
                </p>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function PerformanceChart({
  period,
  onPeriodChange,
}: {
  period: Period;
  onPeriodChange: (period: Period) => void;
}) {
  const data = useMemo(
    () => chartDataByPeriod[period],
    [period]
  );

  return (
    <section className="rounded-2xl border border-[#e9eeeb] bg-white p-5 shadow-[0_1px_2px_rgba(16,24,40,0.025)] sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-[14px] font-semibold text-[#293a32]">
            Platform activity
          </h2>
          <p className="mt-1 text-[11px] text-[#929e97]">
            Conversations and automation executions
          </p>
        </div>

        <div className="flex items-center rounded-lg border border-[#e9eeeb] bg-[#fafbfa] p-0.5">
          {(["7D", "30D", "90D"] as const).map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => onPeriodChange(item)}
              aria-pressed={period === item}
              className={`rounded-md px-3 py-1.5 text-[10px] font-semibold transition-colors ${
                period === item
                  ? "bg-white text-[#315e4c] shadow-sm"
                  : "text-[#8d9992] hover:text-[#3b5146]"
              }`}
            >
              {item}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-5">
        <div className="flex items-center gap-2">
          <span className="size-2 rounded-full bg-[#3f9075]" />
          <span className="text-[10px] text-[#7f8d85]">Conversations</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="size-2 rounded-full bg-[#a9b7d5]" />
          <span className="text-[10px] text-[#7f8d85]">
            Workflow executions
          </span>
        </div>
      </div>

      <div className="mt-4 h-[250px] w-full">
        <ResponsiveContainer   width="100%"
             height="100%"
             minWidth={0}
             initialDimension={{
             width: 640,
             height: 250,
            }}>
          <AreaChart
            data={data}
            margin={{ top: 10, right: 8, bottom: 0, left: -22 }}
          >
            <defs>
              <linearGradient id="conversationGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#4a997d" stopOpacity={0.19} />
                <stop offset="95%" stopColor="#4a997d" stopOpacity={0.01} />
              </linearGradient>
              <linearGradient id="workflowGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#a8b7d5" stopOpacity={0.18} />
                <stop offset="95%" stopColor="#a8b7d5" stopOpacity={0.01} />
              </linearGradient>
            </defs>

            <CartesianGrid
              stroke="#edf1ee"
              strokeDasharray="3 5"
              vertical={false}
            />

            <XAxis
              dataKey="label"
              axisLine={false}
              tickLine={false}
              tick={{ fill: "#929e97", fontSize: 10 }}
              dy={10}
            />

            <YAxis
              axisLine={false}
              tickLine={false}
              tick={{ fill: "#929e97", fontSize: 10 }}
            />

            <Tooltip
              cursor={{ stroke: "#d9e5de", strokeDasharray: "4 4" }}
              contentStyle={{
                border: "1px solid #e8eeeb",
                borderRadius: "12px",
                fontSize: "11px",
                boxShadow: "0 8px 30px rgba(20, 40, 30, 0.08)",
              }}
            />

            <Area
              type="monotone"
              dataKey="workflowRuns"
              name="Workflow executions"
              stroke="#a0b2d2"
              strokeWidth={2}
              fill="url(#workflowGradient)"
              activeDot={{ r: 4, strokeWidth: 0 }}
            />

            <Area
              type="monotone"
              dataKey="conversations"
              name="Conversations"
              stroke="#3c8c70"
              strokeWidth={2.5}
              fill="url(#conversationGradient)"
              activeDot={{ r: 5, strokeWidth: 0 }}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>

      <p className="mt-4 text-[10px] text-[#a1aaa5]">
        Chart values are synthetic demonstration data.
      </p>
    </section>
  );
}

export function OverviewDashboard() {
  const [period, setPeriod] = useState<Period>("7D");

  const handleExport = () => {
    const rows = [
      ["Metric", "Sample value"],
      ["Client workspaces", "3"],
      ["Active AI assistants", "8"],
      ["Conversations", "1284"],
      ["Workflow success rate", "98.6%"],
      ["Data source", "Urban Threads demonstration fixtures"],
    ];

    const csv = rows
      .map((row) =>
        row.map((cell) => `"${cell.replaceAll('"', '""')}"`).join(",")
      )
      .join("\n");

    const blob = new Blob(["\uFEFF", csv], {
      type: "text/csv;charset=utf-8;",
    });

    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");

    anchor.href = url;
    anchor.download = "urban-threads-demo-report.csv";

    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();

    URL.revokeObjectURL(url);

    toast.success("Demo report exported successfully.");
  };

  return (
    <div className="space-y-7">
      <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-[#e5eee8] bg-[#f0f7f2] px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.1em] text-[#478064]">
              Urban Threads
            </span>
            <span className="text-[10px] text-[#9aa49e]">
              Demonstration workspace
            </span>
          </div>

          <h2 className="text-[26px] font-semibold tracking-[-0.055em] text-[#26372f] sm:text-[30px]">
            Platform overview
          </h2>

          <p className="mt-1.5 text-[12px] leading-relaxed text-[#89958e]">
            Monitor AI activity, integrations and business automations.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <span className="hidden rounded-lg border border-[#e9eeeb] bg-white px-3 py-2 text-[10px] font-medium text-[#75847b] sm:inline-flex">
            <Activity size={13} className="mr-2" />
            Synthetic demo data
          </span>

          <button
            type="button"
            onClick={handleExport}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-[#194f40] px-3.5 text-[11px] font-semibold text-white shadow-sm transition-colors hover:bg-[#123e32] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#367e64] focus-visible:ring-offset-2"
          >
            <Download size={14} />
            Export report
          </button>
        </div>
      </section>

      <section
        aria-label="Platform metrics"
        className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        {metrics.map((metric) => (
          <MetricCard key={metric.label} metric={metric} />
        ))}
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.65fr)_minmax(300px,0.85fr)]">
        <PerformanceChart
          period={period}
          onPeriodChange={setPeriod}
        />

        <IntegrationStatus />
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(300px,0.85fr)]">
        <RecentExecutions />
        <RecentActivity />
      </section>

      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e9eeeb] pt-4">
        <p className="text-[10px] text-[#a1aaa5]">
          Urban Threads AI Automation Platform · Development environment
        </p>

        <p className="flex items-center gap-1.5 text-[10px] text-[#a1aaa5]">
          <span className="size-1.5 rounded-full bg-[#4a9b77]" />
          Synthetic data · No production connections
        </p>
      </footer>
    </div>
  );
}
