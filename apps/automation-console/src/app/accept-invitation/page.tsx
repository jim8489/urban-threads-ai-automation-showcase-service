
"use client";

import {
  Suspense,
  useState,
} from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";

import { useAuth } from "@/components/auth/auth-provider";
import {
  AuthCard,
  AuthError,
  AuthSuccess,
  authButtonClass,
} from "@/components/auth/auth-card";
import { apiRequest, ApiError, type ApiMessage } from "@/lib/auth-api";

function AcceptInvitationForm() {
  const searchParams = useSearchParams();
  const router = useRouter();

  const token = searchParams.get("token") ?? "";

  const { user, csrfToken, loading, refreshIdentity } = useAuth();

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function acceptInvitation() {
    setError("");
    setSuccess("");

    if (!token) {
      setError("The invitation token is missing.");
      return;
    }

    if (!csrfToken) {
      setError("Your session is not ready. Please sign in again.");
      return;
    }

    setSubmitting(true);

    try {
      const response = await apiRequest<ApiMessage>(
        "/invitations/accept",
        {
          method: "POST",
          headers: {
            "X-CSRF-Token": csrfToken,
          },
          body: JSON.stringify({ token }),
        },
      );

      await refreshIdentity();

      setSuccess(response.message);
      router.replace("/overview");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to accept this invitation.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <AuthCard
        title="Accept invitation"
        description="Checking your account."
      >
        <p className="text-sm text-[#829089]">
          Restoring your session...
        </p>
      </AuthCard>
    );
  }

  if (!user) {
    const next = encodeURIComponent(
      `/accept-invitation?token=${encodeURIComponent(token)}`,
    );

    return (
      <AuthCard
        title="Sign in to accept"
        description="Accepting an organization invitation requires a verified account with the invited email address."
      >
        <p className="text-sm leading-6 text-[#65736b]">
          Sign in or create an account using the same email address
          that received the invitation.
        </p>

        <div className="mt-5 space-y-3">
          <Link
            href={`/login?next=${next}`}
            className={authButtonClass}
          >
            Sign in
          </Link>

          <Link
            href="/register"
            className="inline-flex h-11 w-full items-center justify-center rounded-lg border border-[#e3eae5] text-sm font-semibold text-[#397b5d] hover:bg-[#f6faf7]"
          >
            Create account
          </Link>
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Join an organization"
      description={`You are signed in as ${user.email}. Accept the invitation to add this workspace to your account.`}
    >
      <div className="space-y-5">
        <AuthError message={error} />
        <AuthSuccess message={success} />

        <button
          type="button"
          onClick={() => void acceptInvitation()}
          disabled={submitting || !token}
          className={authButtonClass}
        >
          {submitting ? "Accepting..." : "Accept invitation"}
        </button>
      </div>
    </AuthCard>
  );
}

export default function AcceptInvitationPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center text-sm text-[#829089]">
          Loading invitation...
        </div>
      }
    >
      <AcceptInvitationForm />
    </Suspense>
  );
}
