
"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Users,
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  Building2,
  ChevronRight,
  CircleDollarSign,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  PlugZap,
  Package,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import { Toaster } from "sonner";

import { useAuth } from "@/components/auth/auth-provider";

type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  count?: string;
};

type NavGroup = {
  label: string;
  items: NavItem[];
};

const navigationGroups: NavGroup[] = [
  {
    label: "WORKSPACE",
    items: [
      {
        label: "Overview",
        href: "/overview",
        icon: LayoutDashboard,
      },
      {
        label: "Organizations",
        href: "/organizations",
        icon: Building2,
        count: "03",
      },
      {
        label: "Conversations",
        href: "/conversations",
        icon: MessageSquare,
      },
      {
        label: "CRM leads",
        href: "/leads",
        icon: Users,
      },
      {
        label: "AI assistants",
        href: "/assistants",
        icon: Bot,
      },
    ],
  },
  {
    label: "AUTOMATION",
    items: [
      {
        label: "Workflows",
        href: "/workflows",
        icon: Workflow,
      },
      {
        label: "AI agents",
        href: "/agents",
        icon: Sparkles,
      },
      {
        label: "Approvals",
        href: "/approvals",
        icon: ShieldCheck,
      },
      {
        label: "Knowledge bases",
        href: "/knowledge",
        icon: BookOpen,
      },
      {
        label: "Documents",
        href: "/documents",
        icon: FileText,
      },
    ],
  },
  {
    label: "OPERATIONS",
    items: [
      {
        label: "Integrations",
        href: "/integrations",
        icon: PlugZap,
      },
      {
        label: "Shipping",
        href: "/shipping",
        icon: Package,
      },
      {
        label: "Webhooks",
        href: "/webhooks",
        icon: PlugZap,
      },
      {
        label: "Analytics",
        href: "/analytics",
        icon: BarChart3,
      },
      {
        label: "Usage & costs",
        href: "/usage",
        icon: CircleDollarSign,
      },
      {
        label: "Audit logs",
        href: "/audit-logs",
        icon: ShieldCheck,
      },
    ],
  },
];

const searchableItems = navigationGroups.flatMap(
  (group) => group.items
);

function BrandMark() {
  return (
    <div className="flex size-9 items-center justify-center rounded-xl bg-[#123f3a] text-white shadow-sm shadow-[#123f3a]/15">
      <Activity size={19} strokeWidth={2.2} />
    </div>
  );
}

function formatRole(role: string | undefined): string {
  if (!role) {
    return "Member";
  }

  return role.charAt(0).toUpperCase() + role.slice(1);
}

function SidebarContent({
  onNavigate,
}: {
  onNavigate?: () => void;
}) {
  const pathname = usePathname();

  const {
    memberships,
    activeOrganizationId,
    activeMembership,
    selectOrganization,
  } = useAuth();

  const activeOrganization = activeMembership?.organization;

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-[76px] items-center gap-3 px-5">
        <BrandMark />

        <div className="min-w-0">
          <p className="text-[14px] font-bold tracking-[-0.035em] text-[#182522]">
            Automation OS
          </p>
          <p className="text-[10px] font-medium uppercase tracking-[0.13em] text-[#87938e]">
            Intelligence platform
          </p>
        </div>
      </div>

      <div className="mx-4 mb-5 flex items-center justify-between rounded-lg border border-[#e8eeeb] bg-[#f7faf8] px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="size-2 rounded-full bg-[#279c75]" />
          <span className="text-[11px] font-semibold text-[#45605a]">
            Workspace console
          </span>
        </div>

        <span className="rounded bg-[#e7f3ed] px-1.5 py-0.5 text-[9px] font-bold tracking-wide text-[#277755]">
          DEV
        </span>
      </div>

      <nav
        aria-label="Main navigation"
        className="flex-1 space-y-7 overflow-y-auto px-3 pb-5"
      >
        {navigationGroups.map((group) => (
          <div key={group.label}>
            <p className="mb-2 px-3 text-[10px] font-bold tracking-[0.13em] text-[#98a19d]">
              {group.label}
            </p>

            <div className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon;

                const active =
                  pathname === item.href ||
                  pathname.startsWith(`${item.href}/`);

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={`group flex min-h-10 items-center gap-3 rounded-lg px-3 text-[13px] font-medium transition-colors ${
                      active
                        ? "bg-[#eaf3ef] text-[#175e4b]"
                        : "text-[#64716c] hover:bg-[#f5f7f6] hover:text-[#1f302b]"
                    }`}
                  >
                    <Icon
                      size={17}
                      strokeWidth={active ? 2.2 : 1.8}
                      className={
                        active
                          ? "text-[#287c62]"
                          : "text-[#8a9691] group-hover:text-[#52645d]"
                      }
                    />

                    <span className="flex-1">{item.label}</span>

                    {item.count && (
                      <span className="text-[10px] font-semibold text-[#9aa39f]">
                        {item.count}
                      </span>
                    )}

                    {active && (
                      <span className="size-1.5 rounded-full bg-[#287c62]" />
                    )}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="border-t border-[#edf0ee] p-3">
        <Link
          href="/settings"
          onClick={onNavigate}
          className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-[13px] font-medium transition-colors ${
            pathname === "/settings"
              ? "bg-[#eaf3ef] text-[#175e4b]"
              : "text-[#64716c] hover:bg-[#f5f7f6]"
          }`}
        >
          <Settings2 size={17} />
          Platform settings
        </Link>

        <div className="mt-3 rounded-xl border border-[#e8eeeb] bg-[#f8faf9] p-3">
          <div className="mb-3 flex items-center gap-2">
            <div className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-[#e6f0eb] text-[#346c59]">
              <Building2 size={14} />
            </div>

            <div className="min-w-0 flex-1">
              <p className="truncate text-[11px] font-semibold text-[#34463f]">
                {activeOrganization?.name ?? "No organization"}
              </p>

              <p className="text-[10px] text-[#89958f]">
                {activeMembership
                  ? `${formatRole(activeMembership.role)} member`
                  : "No active membership"}
              </p>
            </div>
          </div>

          {memberships.length > 1 && (
            <div className="mb-3">
              <label
                htmlFor="organization-switcher"
                className="mb-1.5 block text-[10px] font-medium text-[#84918a]"
              >
                Switch organization
              </label>

              <select
                id="organization-switcher"
                value={activeOrganizationId ?? ""}
                onChange={(event) => {
                  selectOrganization(event.target.value);
                }}
                className="h-9 w-full rounded-lg border border-[#e2e9e5] bg-white px-2 text-[11px] font-medium text-[#40534a] outline-none transition-colors focus:border-[#75a994] focus:ring-2 focus:ring-[#75a994]/15"
              >
                {memberships.map((membership) => (
                  <option
                    key={membership.id}
                    value={membership.organization.id}
                  >
                    {membership.organization.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="flex items-center justify-between border-t border-[#e8eeeb] pt-2">
            <span className="text-[10px] text-[#84918a]">
              Environment
            </span>

            <span className="rounded-full bg-[#e3f3e9] px-2 py-0.5 text-[9px] font-semibold text-[#28734e]">
              Sandbox
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AppShell({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [notificationsOpen, setNotificationsOpen] = useState(false);

  const { user, signOut } = useAuth();

  const pathname = usePathname();

  const displayName =
    user?.display_name?.trim() || user?.email || "User";

  const userInitials =
    displayName
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "U";

  const currentPage =
    searchableItems.find((item) => item.href === pathname)?.label ??
    searchableItems.find((item) =>
      pathname.startsWith(`${item.href}/`)
    )?.label ??
    "Platform";

  const filteredItems = useMemo(() => {
    const normalized = query.trim().toLowerCase();

    if (!normalized) {
      return searchableItems;
    }

    return searchableItems.filter((item) =>
      item.label.toLowerCase().includes(normalized)
    );
  }, [query]);

  async function handleSignOut() {
    await signOut();
  }

  return (
    <div className="min-h-screen bg-[#f7f8f9] text-[#202c28]">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[258px] border-r border-[#e9eeeb] bg-white lg:block">
        <SidebarContent />
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button
            type="button"
            aria-label="Close navigation"
            className="absolute inset-0 bg-[#15201c]/35 backdrop-blur-[2px]"
            onClick={() => setMobileOpen(false)}
          />

          <aside className="absolute inset-y-0 left-0 w-[280px] bg-white shadow-2xl">
            <div className="absolute right-3 top-5 z-10">
              <button
                type="button"
                aria-label="Close menu"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-2 text-[#6e7c75] hover:bg-[#f2f5f3]"
              >
                <X size={18} />
              </button>
            </div>

            <SidebarContent
              onNavigate={() => setMobileOpen(false)}
            />
          </aside>
        </div>
      )}

      <div className="min-h-screen lg:pl-[258px]">
        <header className="sticky top-0 z-20 flex h-[76px] items-center justify-between border-b border-[#e9eeeb] bg-white/90 px-4 backdrop-blur-xl sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              className="rounded-lg p-2 text-[#56645e] hover:bg-[#f3f6f4] lg:hidden"
            >
              <Menu size={20} />
            </button>

            <div className="hidden items-center gap-2 text-[12px] text-[#96a09b] sm:flex">
              <span>Platform</span>
              <ChevronRight size={13} />
            </div>

            <h1 className="truncate text-[14px] font-semibold text-[#26362f]">
              {currentPage}
            </h1>
          </div>

          <div className="flex items-center gap-2 sm:gap-3">
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setSearchOpen(true);
              }}
              aria-label="Search platform"
              className="flex size-9 items-center justify-center rounded-lg border border-[#e9eeeb] text-[#728078] transition-colors hover:bg-[#f5f7f6]"
            >
              <Search size={17} />
            </button>

            <div className="relative">
              <button
                type="button"
                onClick={() =>
                  setNotificationsOpen((value) => !value)
                }
                aria-label="Notifications"
                aria-expanded={notificationsOpen}
                className="relative flex size-9 items-center justify-center rounded-lg border border-[#e9eeeb] text-[#728078] transition-colors hover:bg-[#f5f7f6]"
              >
                <Bell size={17} />

                <span className="absolute right-2 top-2 size-1.5 rounded-full border border-white bg-[#d58d45]" />
              </button>

              {notificationsOpen && (
                <div className="absolute right-0 top-12 z-50 w-[290px] overflow-hidden rounded-xl border border-[#e8eeeb] bg-white shadow-xl">
                  <div className="border-b border-[#edf0ee] px-4 py-3">
                    <p className="text-[13px] font-semibold text-[#283a32]">
                      Notifications
                    </p>

                    <p className="mt-0.5 text-[11px] text-[#89958f]">
                      Sample platform activity
                    </p>
                  </div>

                  <div className="space-y-3 p-4">
                    <div className="flex gap-3">
                      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-[#fff3e4] text-[#ba7b35]">
                        <Activity size={14} />
                      </span>

                      <div>
                        <p className="text-[11px] font-semibold text-[#3c4943]">
                          Workflow needs review
                        </p>

                        <p className="mt-1 text-[10px] leading-relaxed text-[#84918a]">
                          Supplier invoice extraction is awaiting approval.
                        </p>
                      </div>
                    </div>

                    <div className="flex gap-3">
                      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-[#eaf4ee] text-[#34805e]">
                        <PlugZap size={14} />
                      </span>

                      <div>
                        <p className="text-[11px] font-semibold text-[#3c4943]">
                          Sandbox integrations ready
                        </p>

                        <p className="mt-1 text-[10px] leading-relaxed text-[#84918a]">
                          Sample business connections are available.
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="border-t border-[#edf0ee] px-4 py-2.5">
                    <span className="text-[10px] text-[#99a39d]">
                      Notifications are demonstration fixtures.
                    </span>
                  </div>
                </div>
              )}
            </div>

            <div className="hidden h-7 w-px bg-[#e9eeeb] sm:block" />

            <div className="flex items-center gap-2">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-[#e8f0ec] text-[11px] font-bold text-[#386b56]">
                {userInitials}
              </div>

              <div className="hidden min-w-0 sm:block">
                <p className="max-w-[150px] truncate text-[11px] font-semibold text-[#37463f]">
                  {displayName}
                </p>

                <p className="max-w-[150px] truncate text-[10px] text-[#929d96]">
                  {user?.email}
                </p>
              </div>

              <button
                type="button"
                onClick={() => void handleSignOut()}
                aria-label="Sign out"
                title="Sign out"
                className="flex size-9 items-center justify-center rounded-lg border border-[#e9eeeb] text-[#728078] transition-colors hover:border-[#e8caca] hover:bg-[#fff6f6] hover:text-[#b34b4b]"
              >
                <LogOut size={16} />
              </button>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1600px] px-4 py-7 sm:px-6 lg:px-8 lg:py-9">
          {children}
        </main>
      </div>

      {searchOpen && (
        <div className="fixed inset-0 z-[60] bg-[#17211d]/25 px-4 pt-[15vh] backdrop-blur-[3px]">
          <button
            type="button"
            aria-label="Close search"
            className="absolute inset-0 size-full cursor-default"
            onClick={() => setSearchOpen(false)}
          />

          <div
            role="dialog"
            aria-modal="true"
            aria-label="Search platform navigation"
            className="relative mx-auto max-w-lg overflow-hidden rounded-2xl border border-[#e5ebe7] bg-white shadow-2xl"
          >
            <div className="flex items-center gap-3 border-b border-[#edf0ee] px-4">
              <Search
                size={18}
                className="text-[#88958e]"
              />

              <input
                autoFocus
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    setSearchOpen(false);
                  }
                }}
                placeholder="Search platform modules..."
                className="h-14 flex-1 bg-transparent text-[13px] outline-none placeholder:text-[#a1aaa5]"
              />

              <kbd className="rounded border border-[#e7ece8] px-1.5 py-1 text-[10px] text-[#8b968f]">
                ESC
              </kbd>
            </div>

            <div className="max-h-[340px] overflow-y-auto p-2">
              {filteredItems.length === 0 ? (
                <p className="px-3 py-8 text-center text-[12px] text-[#929d96]">
                  No matching modules found.
                </p>
              ) : (
                filteredItems.map((item) => {
                  const Icon = item.icon;

                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setSearchOpen(false)}
                      className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-[12px] font-medium text-[#516159] hover:bg-[#f2f7f4] hover:text-[#1c654f]"
                    >
                      <Icon size={16} />

                      {item.label}

                      <ChevronRight
                        size={14}
                        className="ml-auto text-[#b1bbb5]"
                      />
                    </Link>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      <Toaster
        position="bottom-right"
        richColors
        closeButton
      />
    </div>
  );
}
