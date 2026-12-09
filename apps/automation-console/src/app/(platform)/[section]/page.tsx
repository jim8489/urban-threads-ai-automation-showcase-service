import { Suspense } from "react";
import { notFound } from "next/navigation";

import { M7ModulePage } from "@/components/m7/module-page";

const sections = [
  "organizations", "conversations", "assistants", "integrations", "leads",
  "knowledge", "usage", "audit-logs", "settings", "workflows", "agents",
  "documents", "analytics", "approvals", "webhooks", "shipping",
] as const;

type Props = { params: Promise<{ section: string }> };

export function generateStaticParams() {
  return sections.map((section) => ({ section }));
}

function ModuleFallback() {
  return <div className="mx-auto max-w-4xl space-y-5"><div className="h-8 w-56 animate-pulse rounded-lg bg-[#e9eeeb]"/><div className="h-64 animate-pulse rounded-2xl border border-[#e9eeeb] bg-white"/></div>;
}

async function ModuleContent({ params }: Props) {
  const { section } = await params;
  if (!sections.includes(section as (typeof sections)[number])) notFound();
  return <M7ModulePage section={section}/>;
}

export default function ModulePage({ params }: Props) {
  return <Suspense fallback={<ModuleFallback/>}><ModuleContent params={params}/></Suspense>;
}
