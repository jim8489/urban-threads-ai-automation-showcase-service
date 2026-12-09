"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import "./business.css";
import { merchantApi, MerchantApiError } from "@/lib/merchant-api";
import type { MerchantDashboard, MerchantResource } from "@/lib/merchant-api";

type Tab = { id: MerchantResource | "overview"; label: string };
const TABS: Tab[] = [
  { id: "overview", label: "Overview" }, { id: "products", label: "Products & stock" },
  { id: "orders", label: "Orders" }, { id: "customers", label: "Customers" },
  { id: "leads", label: "CRM leads" }, { id: "suppliers", label: "Suppliers" },
  { id: "purchase-orders", label: "Purchase orders" }, { id: "invoices", label: "Invoices" },
  { id: "shipments", label: "Shipping" },
];

function ErrorText({ message }: { message: string }) { return <p className="merchant-error" role="alert">{message}</p>; }

export default function BusinessPage() {
  const [tab, setTab] = useState<Tab["id"]>("overview");
  const [authenticated, setAuthenticated] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [dashboard, setDashboard] = useState<MerchantDashboard | null>(null);
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async (nextTab: Tab["id"]) => {
    setLoading(true);
    setError("");
    try {
      if (nextTab === "overview") {
        setDashboard(await merchantApi.dashboard());
        setRows([]);
      } else {
        setRows(await merchantApi.list(nextTab));
      }
    } catch (cause) {
      if (
        cause instanceof MerchantApiError &&
        (cause.status === 401 || cause.status === 403)
      ) {
        setAuthenticated(false);
      }
      setError(cause instanceof Error ? cause.message : "Unable to load merchant data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;

    async function initialize() {
      try {
        await merchantApi.csrf();
        await merchantApi.me();
        if (!active) return;

        setAuthenticated(true);
        await load("overview");
      } catch {
        if (active) setAuthenticated(false);
      } finally {
        if (active) setLoading(false);
      }
    }

    void initialize();

    return () => {
      active = false;
    };
  }, [load]);
  const signIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
        await merchantApi.login(email, password);
        setPassword("");
        setAuthenticated(true);
        setNotice("Signed in to the merchant workspace.");
        await load(tab);
      }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Sign-in failed."); }
    finally { setBusy(false); }
  };
  const signOut = async () => {
    setBusy(true);
    try { await merchantApi.logout(); setAuthenticated(false); setDashboard(null); setRows([]); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Sign-out failed."); }
    finally { setBusy(false); }
  };
  const title = TABS.find((x) => x.id === tab)?.label ?? "Overview";
  const summaryCards = useMemo(() => dashboard ? Object.entries(dashboard) : [], [dashboard]);

  if (!authenticated) return <div className="merchant-page merchant-login-wrap"><section className="merchant-login">
    <p className="merchant-eyebrow">URBAN THREADS · STAFF ACCESS</p><h1>Merchant workspace</h1>
    <p className="merchant-muted">Sign in with a Django staff account created by the store administrator.</p>
    <form onSubmit={signIn} className="merchant-form">
      <label>Email<input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>
    {error && <ErrorText message={error} />}
    <p className="merchant-muted small">The merchant API uses Django sessions and CSRF protection. No server-to-server credentials are sent to this browser.</p>
  </section></div>;

  return <div className="merchant-page">
    <header className="merchant-header"><div><p className="merchant-eyebrow">URBAN THREADS · OPERATIONS</p><h1>Merchant workspace</h1><p className="merchant-muted">Commerce and inventory remain managed by the Urban Threads business API.</p></div><button className="secondary" onClick={signOut} disabled={busy}>Sign out</button></header>
    <div className="merchant-layout"><nav className="merchant-nav" aria-label="Merchant sections">{TABS.map((item) => (
              <button
                key={item.id}
                className={tab === item.id ? "active" : ""}
                onClick={() => {
                  setTab(item.id);
                  void load(item.id);
                }}
              >
                {item.label}
              </button>
            ))}</nav>
      <section className="merchant-content"><div className="merchant-content-head"><div><p className="merchant-eyebrow">STORE OPERATIONS</p><h2>{title}</h2></div><button className="secondary" onClick={() => void load(tab)} disabled={loading}>Refresh</button></div>
        {notice && <p className="merchant-notice">{notice}</p>}{error && <ErrorText message={error} />}
        {loading ? <p className="merchant-muted">Loading live business data…</p> : tab === "overview" ? <div className="merchant-stats">{summaryCards.map(([key, value]) => <article key={key}><span>{key.replaceAll("_", " ")}</span><strong>{value}</strong></article>)}</div> :
          <div className="merchant-table-wrap"><table><thead><tr>{(rows[0] ? Object.keys(rows[0]) : ["status"]).slice(0, 8).map((key) => <th key={key}>{key.replaceAll("_", " ")}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={String(row.id ?? index)}>{Object.keys(row).slice(0, 8).map((key) => <td key={key}>{typeof row[key] === "object" ? JSON.stringify(row[key]) : String(row[key] ?? "—")}</td>)}</tr>)}</tbody></table>{rows.length === 0 && <p className="merchant-muted">No records found.</p>}</div>}
        <p className="merchant-muted small">This workspace exposes the live list and overview surfaces first. Create/update actions are available through the authenticated merchant API; the next UI iteration can add guided forms for each operation.</p>
      </section>
    </div>
  </div>;
}
