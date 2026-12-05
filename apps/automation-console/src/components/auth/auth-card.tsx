
import Link from "next/link";
import type { ReactNode, InputHTMLAttributes,
} from "react";


export function AuthCard({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#f7f8f9] px-5 py-12">
      <section className="w-full max-w-md rounded-2xl border border-[#e6ece8] bg-white p-7 shadow-[0_12px_45px_rgba(25,55,40,0.05)] sm:p-9">
        <Link href="/login" className="inline-flex items-center gap-2">
          <span className="flex size-9 items-center justify-center rounded-xl bg-[#123f3a] text-sm font-bold text-white">
            A
          </span>
          <span className="text-sm font-bold tracking-tight text-[#26372f]">
            Automation OS
          </span>
        </Link>

        <div className="mt-8">
          <h1 className="text-2xl font-semibold tracking-tight text-[#26372f]">
            {title}
          </h1>

          <p className="mt-2 text-sm leading-6 text-[#84918a]">
            {description}
          </p>
        </div>

        <div className="mt-7">{children}</div>

        <p className="mt-8 text-center text-[11px] leading-5 text-[#9aa49e]">
          Secure workspace access · Urban Threads Automation Platform
        </p>
      </section>
    </main>
  );
}

export function AuthInput({
    label,
    ...props
  }: InputHTMLAttributes<HTMLInputElement> & {
    label: string;
  }) {
  return (
    <label className="block space-y-2">
      <span className="text-xs font-semibold text-[#526159]">
        {label}
      </span>

      <input
        {...props}
        className="h-11 w-full rounded-lg border border-[#e3eae5] bg-white px-3.5 text-sm text-[#293a32] outline-none transition focus:border-[#4b9276] focus:ring-2 focus:ring-[#4b9276]/15 disabled:cursor-not-allowed disabled:bg-[#f7f9f7]"
      />
    </label>
  );
}

export function AuthError({
  message,
}: {
  message: string;
}) {
  if (!message) {
    return null;
  }

  return (
    <div
      role="alert"
      className="rounded-lg border border-red-100 bg-red-50 px-3.5 py-3 text-xs leading-5 text-red-700"
    >
      {message}
    </div>
  );
}

export function AuthSuccess({
  message,
}: {
  message: string;
}) {
  if (!message) {
    return null;
  }

  return (
    <div
      role="status"
      className="rounded-lg border border-[#dcebe1] bg-[#f1f8f3] px-3.5 py-3 text-xs leading-5 text-[#347154]"
    >
      {message}
    </div>
  );
}

export const authButtonClass =
  "inline-flex h-11 w-full items-center justify-center rounded-lg bg-[#194f40] px-4 text-sm font-semibold text-white transition hover:bg-[#123e32] disabled:cursor-not-allowed disabled:opacity-60";
