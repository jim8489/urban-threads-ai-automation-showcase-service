
import { Suspense } from "react";
import Link from "next/link";
import { notFound } from "next/navigation";
import {
  ArrowLeft,
  ArrowUpRight,
  CheckCircle2,
  Clock3,
} from "lucide-react";

const moduleInformation = {
  organizations: {
    title: "Organizations",
    description:
      "Manage client workspaces, their configuration and isolated business environments.",
  },
  conversations: {
    title: "Conversations",
    description:
      "Review customer conversations, manage human handovers and monitor support activity.",
  },
  assistants: {
    title: "AI Assistants",
    description:
      "Configure customer-facing assistants, knowledge sources and approved capabilities.",
  },
  workflows: {
    title: "Workflows",
    description:
      "Create, configure and monitor automated business processes.",
  },
  agents: {
    title: "AI Agents",
    description:
      "Manage controlled AI agent execution, tools and approval requirements.",
  },
  knowledge: {
    title: "Knowledge Bases",
    description:
      "Manage business documents, indexing and permission-aware knowledge retrieval.",
  },
  documents: {
    title: "Document Intelligence",
    description:
      "Process invoices, purchase documents and structured business information.",
  },
  integrations: {
    title: "Integrations",
    description:
      "Manage e-commerce, CRM, ERP and shipping system connections.",
  },
  analytics: {
    title: "Analytics",
    description:
      "Monitor conversations, automation performance and business intelligence.",
  },
  usage: {
    title: "Usage & Costs",
    description:
      "Monitor AI model usage, token consumption and platform resource costs.",
  },
  "audit-logs": {
    title: "Audit Logs",
    description:
      "Review security events and important platform activities.",
  },
  settings: {
    title: "Platform Settings",
    description:
      "Configure platform preferences and administrative settings.",
  },
} as const;

type ModulePageProps = {
  params: Promise<{
    section: string;
  }>;
};

/**
 * Generate all known module routes at build time.
 * This avoids unnecessary runtime URL access for known modules.
 */
export function generateStaticParams() {
  return Object.keys(moduleInformation).map((section) => ({
    section,
  }));
}
// export const dynamicParams = false;

function ModuleFallback() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="h-4 w-36 animate-pulse rounded bg-[#e9eeeb]" />
      <div className="h-9 w-64 animate-pulse rounded bg-[#e9eeeb]" />
      <div className="h-64 animate-pulse rounded-2xl bg-white" />
    </div>
  );
}

async function ModuleContent({
  params,
}: ModulePageProps) {
  const { section } = await params;

  const sectionConfig =
    moduleInformation[section as keyof typeof moduleInformation];

  if (!sectionConfig) {
    notFound();
  }

  return (
    <div className="mx-auto max-w-4xl space-y-7">
      <Link
        href="/overview"
        className="inline-flex items-center gap-2 text-[12px] font-medium text-[#718078] transition-colors hover:text-[#286b53]"
      >
        <ArrowLeft size={15} />
        Back to overview
      </Link>

      <section>
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-[#e9eeeb] bg-white px-3 py-1.5">
          <span className="size-1.5 rounded-full bg-[#d29d52]" />
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-[#8c7958]">
            Development module
          </span>
        </div>

        <h2 className="text-3xl font-semibold tracking-[-0.05em] text-[#26372f]">
          {sectionConfig.title}
        </h2>

        <p className="mt-2 max-w-xl text-sm leading-7 text-[#829089]">
          {sectionConfig.description}
        </p>
      </section>

      <section className="rounded-2xl border border-[#e9eeeb] bg-white p-6 shadow-[0_1px_2px_rgba(16,24,40,0.025)] sm:p-8">
        <div className="flex size-11 items-center justify-center rounded-xl bg-[#edf5ef] text-[#397b5d]">
          <Clock3 size={21} />
        </div>

        <h3 className="mt-5 text-base font-semibold text-[#304038]">
          This module is scheduled for implementation
        </h3>

        <p className="mt-2 max-w-lg text-[12px] leading-6 text-[#89958e]">
          The navigation and application structure are in place.
          Its functional interface, backend services and database
          operations will be implemented in its dedicated milestone.
        </p>

        <div className="mt-6 flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-[#f5f7f5] px-3 py-1.5 text-[10px] font-medium text-[#7d8982]">
            <CheckCircle2 size={12} />
            Navigation available
          </span>

          <span className="inline-flex items-center gap-1.5 rounded-full bg-[#fdf4e9] px-3 py-1.5 text-[10px] font-medium text-[#a77a43]">
            <Clock3 size={12} />
            Functionality in development
          </span>
        </div>
      </section>

      <Link
        href="/overview"
        className="inline-flex items-center gap-2 text-[12px] font-semibold text-[#34775d] hover:underline"
      >
        Return to dashboard
        <ArrowUpRight size={14} />
      </Link>
    </div>
  );
}

export default function ModulePage({
  params,
}: ModulePageProps) {
  return (
    <Suspense fallback={<ModuleFallback />}>
      <ModuleContent params={params} />
    </Suspense>
  );
}
