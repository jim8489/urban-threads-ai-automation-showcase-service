
import Link from "next/link";

export default function HomePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#f7f8f9] px-6">
      <div className="text-center">
        <h1 className="text-xl font-semibold tracking-tight text-[#26372f]">
          Automation Console
        </h1>

        <p className="mt-2 text-sm text-[#829089]">
          Opening your workspace...
        </p>

        <Link
          href="/overview"
          className="mt-5 inline-flex items-center rounded-lg bg-[#194f40] px-4 py-2.5 text-sm font-medium text-white hover:bg-[#123e32]"
        >
          Continue to dashboard
        </Link>
      </div>
    </main>
  );
}
