
import type { ReactNode } from "react";
import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { AuthGuard } from "@/components/auth/auth-guard";

function PlatformFallback() {
  return (
    <div className="min-h-screen bg-[#f7f8f9] lg:pl-[258px]">
      <header className="h-[76px] border-b border-[#e9eeeb] bg-white" />

      <main className="mx-auto max-w-[1600px] space-y-6 px-6 py-9">
        <div className="h-8 w-48 animate-pulse rounded-lg bg-[#e7ece8]" />

        <div className="h-5 w-80 max-w-full animate-pulse rounded bg-[#edf0ee]" />

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }, (_, index) => (
            <div
              key={index}
              className="h-36 animate-pulse rounded-2xl border border-[#e9eeeb] bg-white"
            />
          ))}
        </div>

        <div className="h-80 animate-pulse rounded-2xl border border-[#e9eeeb] bg-white" />
      </main>
    </div>
  );
}

export default function PlatformLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <Suspense fallback={<PlatformFallback />}>
      <AuthGuard>
        <AppShell>{children}</AppShell>
      </AuthGuard>
    </Suspense>
  );
}
