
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
import {
  apiRequest,
  ApiError,
  type ApiMessage,
} from "@/lib/auth-api";

export default function RegisterPage() {
  const [displayName, setDisplayName] = useState("");
  const [organizationName, setOrganizationName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError("");
    setSuccess("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    if (password.length < 12) {
      setError("Your password must contain at least 12 characters.");
      return;
    }

    setSubmitting(true);

    try {
      const response = await apiRequest<ApiMessage>(
        "/auth/register",
        {
          method: "POST",
          body: JSON.stringify({
            display_name: displayName.trim(),
            organization_name: organizationName.trim(),
            email: email.trim(),
            password,
          }),
        },
      );

      setSuccess(response.message);
      setPassword("");
      setConfirmPassword("");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to create your account. Please try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthCard
      title="Create your workspace"
      description="Create your Automation OS account and register your organization."
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <AuthInput
          label="Your full name"
          type="text"
          autoComplete="name"
          minLength={2}
          maxLength={120}
          required
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
          placeholder="Your name"
          disabled={submitting || Boolean(success)}
        />

        <AuthInput
          label="Organization name"
          type="text"
          autoComplete="organization"
          minLength={2}
          maxLength={160}
          required
          value={organizationName}
          onChange={(event) => setOrganizationName(event.target.value)}
          placeholder="Your company"
          disabled={submitting || Boolean(success)}
        />

        <AuthInput
          label="Email address"
          type="email"
          autoComplete="email"
          maxLength={320}
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder="you@company.com"
          disabled={submitting || Boolean(success)}
        />

        <AuthInput
          label="Password"
          type="password"
          autoComplete="new-password"
          minLength={12}
          maxLength={128}
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          placeholder="At least 12 characters"
          disabled={submitting || Boolean(success)}
        />

        <AuthInput
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          minLength={12}
          maxLength={128}
          required
          value={confirmPassword}
          onChange={(event) => setConfirmPassword(event.target.value)}
          placeholder="Enter your password again"
          disabled={submitting || Boolean(success)}
        />

        {error && <AuthError message={error} />}

        {success && <AuthSuccess message={success} />}

        {!success && (
          <button
            type="submit"
            disabled={submitting}
            className={authButtonClass}
          >
            {submitting ? "Creating account..." : "Create account"}
          </button>
        )}

        {success && (
          <div className="rounded-lg border border-[#e3eae5] bg-[#f8faf8] p-4">
            <p className="text-xs leading-6 text-[#607068]">
              Your account has been created. Check your email for the
              verification link. You must verify your address before
              you can sign in.
            </p>

            <Link
              href="/login"
              className={`${authButtonClass} mt-4`}
            >
              Continue to sign in
            </Link>
          </div>
        )}
      </form>

      <p className="mt-6 text-center text-xs text-[#829089]">
        Already have an account?{" "}
        <Link
          href="/login"
          className="font-semibold text-[#34775d] hover:underline"
        >
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}
