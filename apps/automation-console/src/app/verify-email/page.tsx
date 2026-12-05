
"use client";

import { Suspense, useState, type FormEvent } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import {
  AuthCard,
  AuthError,
  AuthInput,
  AuthSuccess,
  authButtonClass,
} from "@/components/auth/auth-card";
import { apiRequest, ApiError, type ApiMessage } from "@/lib/auth-api";

function VerifyEmailForm() {
  const searchParams = useSearchParams();

  const token = searchParams.get("token") ?? "";

  const [email, setEmail] = useState(
    searchParams.get("email") ?? "",
  );

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setSuccess("");

    try {
      const response = await apiRequest<ApiMessage>(
        "/auth/verify-email",
        {
          method: "POST",
          body: JSON.stringify({ token }),
        },
      );

      setSuccess(response.message);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to verify this email address.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function resend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setSuccess("");

    try {
      const response = await apiRequest<ApiMessage>(
        "/auth/resend-verification",
        {
          method: "POST",
          body: JSON.stringify({ email }),
        },
      );

      setSuccess(response.message);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to request another verification email.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCard
      title="Verify your email"
      description="Confirm your email address to activate sign-in for your workspace."
    >
      {token ? (
        <form onSubmit={verify} className="space-y-5">
          <p className="text-sm leading-6 text-[#65736b]">
            Your verification link is ready. Select the button below
            to complete verification.
          </p>

          <AuthError message={error} />
          <AuthSuccess message={success} />

          {success ? (
            <Link
              href="/login"
              className={`${authButtonClass} no-underline`}
            >
              Continue to sign in
            </Link>
          ) : (
            <button
              type="submit"
              disabled={submitting}
              className={authButtonClass}
            >
              {submitting ? "Verifying..." : "Verify email address"}
            </button>
          )}
        </form>
      ) : (
        <form onSubmit={resend} className="space-y-5">
          <AuthInput
            label="Email address"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />

          <AuthError message={error} />
          <AuthSuccess message={success} />

          <button
            type="submit"
            disabled={submitting}
            className={authButtonClass}
          >
            {submitting ? "Requesting..." : "Resend verification email"}
          </button>
        </form>
      )}

      <p className="mt-6 text-center text-xs text-[#829089]">
        <Link
          href="/login"
          className="font-semibold text-[#34775d] hover:underline"
        >
          Return to sign in
        </Link>
      </p>
    </AuthCard>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center text-sm text-[#829089]">
          Loading verification...
        </div>
      }
    >
      <VerifyEmailForm />
    </Suspense>
  );
}
