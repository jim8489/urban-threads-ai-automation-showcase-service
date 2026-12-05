
"use client";

import { useEffect, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";

import { useAuth } from "@/components/auth/auth-provider";

export function AuthGuard({
  children,
}: {
  children: ReactNode;
}) {
  const { user, loading } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) {
      const next = encodeURIComponent(pathname);
      router.replace(`/login?next=${next}`);
    }
  }, [loading, user, pathname, router]);

  if (loading || !user) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#f7f8f9] px-6">
        <div className="w-full max-w-sm rounded-2xl border border-[#e9eeeb] bg-white p-7 text-center shadow-sm">
          <div className="mx-auto size-8 animate-spin rounded-full border-2 border-[#d9e7de] border-t-[#287c62]" />

          <p className="mt-4 text-sm font-semibold text-[#304038]">
            Restoring your workspace
          </p>

          <p className="mt-1 text-xs text-[#89958e]">
            Checking your authentication session.
          </p>
        </div>
      </main>
    );
  }

  return children;
}
