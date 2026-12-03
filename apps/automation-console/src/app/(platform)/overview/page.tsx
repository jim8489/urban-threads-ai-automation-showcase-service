
import type { Metadata } from "next";
import { OverviewDashboard } from "@/components/dashboard/overview-dashboard";

export const metadata: Metadata = {
  title: "Overview",
  description: "Urban Threads AI automation platform overview.",
};

export default function OverviewPage() {
  return <OverviewDashboard />;
}
