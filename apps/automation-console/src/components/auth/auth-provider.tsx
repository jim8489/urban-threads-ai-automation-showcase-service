
"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  apiRequest,
  type AuthResponse,
  type AuthUser,
  type CsrfResponse,
  type MeResponse,
  type OrganizationMembership,
} from "@/lib/auth-api";

type AuthContextValue = {
  user: AuthUser | null;
  memberships: OrganizationMembership[];
  csrfToken: string | null;
  loading: boolean;
  activeOrganizationId: string | null;
  activeMembership: OrganizationMembership | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshIdentity: () => Promise<void>;
  selectOrganization: (organizationId: string) => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
}: {
  children: ReactNode;
}) {
  const [user, setUser] = useState<AuthUser | null>(null);

  const [memberships, setMemberships] = useState<
    OrganizationMembership[]
  >([]);

  const [csrfToken, setCsrfToken] = useState<string | null>(null);

  const [selectedOrganizationId, setSelectedOrganizationId] =
    useState<string | null>(null);

  const [loading, setLoading] = useState(true);

  const clearIdentity = useCallback(() => {
    setUser(null);
    setMemberships([]);
    setCsrfToken(null);
    setSelectedOrganizationId(null);
  }, []);

  const applyAuthResponse = useCallback(
    (response: AuthResponse | MeResponse, csrf: string) => {
      setUser(response.user);
      setMemberships(response.memberships);
      setCsrfToken(csrf);

      setSelectedOrganizationId((current) => {
        if (
          current &&
          response.memberships.some(
            (membership) =>
              membership.organization.id === current,
          )
        ) {
          return current;
        }

        return response.memberships[0]?.organization.id ?? null;
      });
    },
    [],
  );

  const refreshIdentity = useCallback(async () => {
    try {
      const identity = await apiRequest<MeResponse>("/auth/me");

      // The CSRF token is rotated on restoration. It is held only in
      // memory and is never written to localStorage or sessionStorage.
      const csrf = await apiRequest<CsrfResponse>("/auth/csrf");

      applyAuthResponse(identity, csrf.csrf_token);
    } catch (error) {
      clearIdentity();
      throw error;
    }
  }, [applyAuthResponse, clearIdentity]);

  useEffect(() => {
    let mounted = true;

    async function restoreSession() {
      try {
        const identity = await apiRequest<MeResponse>("/auth/me");
        const csrf = await apiRequest<CsrfResponse>("/auth/csrf");

        if (mounted) {
          applyAuthResponse(identity, csrf.csrf_token);
        }
      } catch {
        if (mounted) {
          clearIdentity();
        }
      } finally {
        if (mounted) {
          setLoading(false);
        }
      }
    }

    void restoreSession();

    return () => {
      mounted = false;
    };
  }, [applyAuthResponse, clearIdentity]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const response = await apiRequest<AuthResponse>(
        "/auth/login",
        {
          method: "POST",
          body: JSON.stringify({
            email,
            password,
          }),
        },
      );

      applyAuthResponse(
        response,
        response.csrf_token,
      );
    },
    [applyAuthResponse],
  );

  const signOut = useCallback(async () => {
    try {
      if (csrfToken) {
        await apiRequest<void>("/auth/logout", {
          method: "POST",
          headers: {
            "X-CSRF-Token": csrfToken,
          },
        });
      }
    } finally {
      clearIdentity();
    }
  }, [clearIdentity, csrfToken]);

  const activeMembership = useMemo(() => {
    return (
      memberships.find(
        (membership) =>
          membership.organization.id === selectedOrganizationId,
      ) ??
      memberships[0] ??
      null
    );
  }, [memberships, selectedOrganizationId]);

  const selectOrganization = useCallback(
    (organizationId: string) => {
      const exists = memberships.some(
        (membership) =>
          membership.organization.id === organizationId,
      );

      if (exists) {
        setSelectedOrganizationId(organizationId);
      }
    },
    [memberships],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      memberships,
      csrfToken,
      loading,
      activeOrganizationId:
        activeMembership?.organization.id ?? null,
      activeMembership,
      signIn,
      signOut,
      refreshIdentity,
      selectOrganization,
    }),
    [
      user,
      memberships,
      csrfToken,
      loading,
      activeMembership,
      signIn,
      signOut,
      refreshIdentity,
      selectOrganization,
    ],
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error(
      "useAuth must be used inside AuthProvider",
    );
  }

  return context;
}
