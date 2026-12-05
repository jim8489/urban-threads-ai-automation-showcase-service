
"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";

import {
  AuthCard,
  AuthError,
  AuthInput,
  AuthSuccess,
  authButtonClass,
} from "@/components/auth/auth-card";
import { apiRequest, ApiError, type ApiMessage } from "@/lib/auth-api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setSubmitting(true);
    setError("");
    setSuccess("");

    try {
      const response = await apiRequest<ApiMessage>(
        "/auth/forgot-password",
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
          : "Unable to request a password reset.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCard
      title="Reset your password"
      description="Enter your registered email address to request a password-reset link."
    >
      <form onSubmit={handleSubmit} className="space-y-5">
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
          {submitting ? "Sending request..." : "Request reset link"}
        </button>
      </form>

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
