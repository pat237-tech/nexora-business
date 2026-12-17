import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, firstError, refreshSession, setAccessToken } from "./api";

type Screen =
  | { name: "boot" }
  | { name: "login" }
  | { name: "register" }
  | { name: "mfa-setup"; token: string }
  | { name: "mfa-verify"; token: string }
  | { name: "forgot" }
  | { name: "reset"; uid: string; token: string }
  | { name: "home" };

type MfaResponse = { mfa_required: "setup" | "verify"; mfa_token: string };
type TokenResponse = { access: string; tenant_id: string | null };

function Card({ title, children }: { title: string; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <main className="auth">
      <div className="brand">
        <img src="/icon.svg" alt="" width={40} height={40} />
        <div>
          <strong>{t("app.name")}</strong>
          <small>{t("app.tagline")}</small>
        </div>
      </div>
      <section className="card">
        <h1>{title}</h1>
        {children}
      </section>
    </main>
  );
}

function Field(props: { label: string; type?: string; value: string; onChange: (v: string) => void; help?: string;
  autoComplete?: string; inputMode?: "numeric" | "email" | "text"; required?: boolean }) {
  const id = props.label.replace(/\W+/g, "-").toLowerCase();
  return (
    <label htmlFor={id} className="field">
      <span>{props.label}</span>
      <input id={id} type={props.type ?? "text"} value={props.value} required={props.required ?? true}
        autoComplete={props.autoComplete} inputMode={props.inputMode}
        onChange={(e) => props.onChange(e.target.value)} />
      {props.help && <small>{props.help}</small>}
    </label>
  );
}

function ErrorBox({ message }: { message: string | null }) {
  return message ? <p role="alert" className="error">{message}</p> : null;
}

function useSubmit() {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(firstError(err, t("common.error")));
    } finally {
      setBusy(false);
    }
  }, [t]);
  return { busy, error, run };
}

// ------------------------------------------------------------------ écrans
function Login({ go }: { go: (s: Screen) => void }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useSubmit();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await api<MfaResponse>("POST", "/auth/login", { email, password });
      go(r.mfa_required === "setup" ? { name: "mfa-setup", token: r.mfa_token } : { name: "mfa-verify", token: r.mfa_token });
    });
  };
  return (
    <Card title={t("login.title")}>
      <form onSubmit={submit}>
        <Field label={t("common.email")} type="email" value={email} onChange={setEmail} autoComplete="username" inputMode="email" />
        <Field label={t("common.password")} type="password" value={password} onChange={setPassword} autoComplete="current-password" />
        <ErrorBox message={error} />
        <button disabled={busy}>{t("login.submit")}</button>
      </form>
      <p className="links">
        <button className="link" onClick={() => go({ name: "forgot" })}>{t("login.forgot")}</button>
        <span>{t("login.noAccount")} <button className="link" onClick={() => go({ name: "register" })}>{t("login.register")}</button></span>
      </p>
    </Card>
  );
}

function Register({ go }: { go: (s: Screen) => void }) {
  const { t } = useTranslation();
  const [f, setF] = useState({ company_name: "", niu: "", establishment_name: "", full_name: "", email: "", password: "" });
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const { busy, error, run } = useSubmit();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await api<MfaResponse>("POST", "/auth/register", f);
      go({ name: "mfa-setup", token: r.mfa_token });
    });
  };
  return (
    <Card title={t("register.title")}>
      <form onSubmit={submit}>
        <Field label={t("register.company")} value={f.company_name} onChange={set("company_name")} />
        <Field label={t("register.niu")} value={f.niu} onChange={set("niu")} required={false} />
        <Field label={t("register.establishment")} value={f.establishment_name} onChange={set("establishment_name")} />
        <Field label={t("register.fullName")} value={f.full_name} onChange={set("full_name")} autoComplete="name" />
        <Field label={t("common.email")} type="email" value={f.email} onChange={set("email")} autoComplete="username" />
        <Field label={t("common.password")} type="password" value={f.password} onChange={set("password")}
          autoComplete="new-password" help={t("register.passwordHelp")} />
        <ErrorBox message={error} />
        <button disabled={busy}>{t("register.submit")}</button>
      </form>
      <p className="links"><button className="link" onClick={() => go({ name: "login" })}>{t("register.haveAccount")}</button></p>
    </Card>
  );
}

// Demandes de configuration TOTP, par jeton d'étape. Le mode strict de React rejoue les effets en développement :
// un simple useRef ne suffit pas (le composant est réinstancié). La promesse, elle, est partagée : une seule
// requête part pour un même jeton. Une demande en échec est retirée pour pouvoir être refaite.
const setupRequests = new Map<string, Promise<{ qr_svg: string; secret: string }>>();
function requestSetup(token: string): Promise<{ qr_svg: string; secret: string }> {
  let pending = setupRequests.get(token);
  if (!pending) {
    pending = api<{ qr_svg: string; secret: string }>("POST", "/auth/totp/setup", { mfa_token: token });
    setupRequests.set(token, pending);
    pending.catch(() => setupRequests.delete(token));
  }
  return pending;
}

function MfaSetup({ token, onDone }: { token: string; onDone: (r: TokenResponse) => void }) {
  const { t } = useTranslation();
  const [setup, setSetup] = useState<{ qr_svg: string; secret: string } | null>(null);
  const [code, setCode] = useState("");
  // Réponse après confirmation : elle contient les codes de secours, affichés une seule fois.
  const [result, setResult] = useState<(TokenResponse & { recovery_codes?: string[] }) | null>(null);
  const { busy, error, run } = useSubmit();
  // Les erreurs restent affichées par useSubmit (aucune n'est masquée).
  useEffect(() => {
    void run(async () => setSetup(await requestSetup(token)));
  }, [token, run]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => setResult(await api<TokenResponse & { recovery_codes?: string[] }>("POST", "/auth/totp/confirm", { mfa_token: token, code })));
  };
  if (result?.recovery_codes) {
    return (
      <Card title={t("mfa.recoveryTitle")}>
        <p>{t("mfa.recoveryText")}</p>
        <ul className="recovery" aria-label={t("mfa.recoveryTitle")}>
          {result.recovery_codes.map((c) => <li key={c}><code>{c}</code></li>)}
        </ul>
        <button onClick={() => onDone(result)}>{t("mfa.recoveryDone")}</button>
      </Card>
    );
  }
  return (
    <Card title={t("mfa.setupTitle")}>
      <p>{t("mfa.setupText")}</p>
      {setup && (
        <>
          {/* QR code généré par notre propre serveur (SVG de chemins, sans script). */}
          <div className="qr" dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
          <p className="secret">{t("mfa.secretLabel")} <code>{setup.secret}</code></p>
        </>
      )}
      <form onSubmit={submit}>
        <Field label={t("mfa.code")} value={code} onChange={setCode} inputMode="numeric" autoComplete="one-time-code" />
        <ErrorBox message={error} />
        <button disabled={busy || !setup}>{t("mfa.submit")}</button>
      </form>
    </Card>
  );
}

function MfaVerify({ token, onDone }: { token: string; onDone: (r: TokenResponse) => void }) {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const { busy, error, run } = useSubmit();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => onDone(await api<TokenResponse>("POST", "/auth/totp/verify", { mfa_token: token, code })));
  };
  return (
    <Card title={t("mfa.verifyTitle")}>
      <p>{t("mfa.verifyText")}</p>
      <form onSubmit={submit}>
        <Field label={t("mfa.code")} value={code} onChange={setCode} inputMode="text" autoComplete="one-time-code" help={t("mfa.verifyHelp")} />
        <ErrorBox message={error} />
        <button disabled={busy}>{t("mfa.submit")}</button>
      </form>
    </Card>
  );
}

function Forgot({ go }: { go: (s: Screen) => void }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const { busy, error, run } = useSubmit();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api("POST", "/auth/password/forgot", { email });
      setSent(true);
    });
  };
  return (
    <Card title={t("forgot.title")}>
      {sent ? <p role="status">{t("forgot.sent")}</p> : (
        <form onSubmit={submit}>
          <p>{t("forgot.text")}</p>
          <Field label={t("common.email")} type="email" value={email} onChange={setEmail} />
          <ErrorBox message={error} />
          <button disabled={busy}>{t("forgot.submit")}</button>
        </form>
      )}
      <p className="links"><button className="link" onClick={() => go({ name: "login" })}>{t("common.back")}</button></p>
    </Card>
  );
}

function Reset({ uid, token, go }: { uid: string; token: string; go: (s: Screen) => void }) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  const [done, setDone] = useState(false);
  const { busy, error, run } = useSubmit();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api("POST", "/auth/password/reset", { uid, token, password });
      setDone(true);
      window.history.replaceState(null, "", "/");
    });
  };
  return (
    <Card title={t("reset.title")}>
      {done ? <p role="status">{t("reset.done")}</p> : (
        <form onSubmit={submit}>
          <Field label={t("common.password")} type="password" value={password} onChange={setPassword}
            autoComplete="new-password" help={t("register.passwordHelp")} />
          <ErrorBox message={error} />
          <button disabled={busy}>{t("reset.submit")}</button>
        </form>
      )}
      <p className="links"><button className="link" onClick={() => go({ name: "login" })}>{t("login.title")}</button></p>
    </Card>
  );
}

type Me = { full_name: string; is_platform_admin: boolean; active_tenant_id: string | null;
  memberships: { tenant_id: string; tenant_name: string; tenant_status: string; role: string }[] };
type Tenant = { id: string; name: string; status: string; niu: string };
type Establishment = { id: string; code: string; name: string; is_active: boolean };
type AuditRow = { seq: number; created_at: string; action: string };
type PlatformTenant = { id: string; name: string; status: string; user_count: number; establishment_count: number };

function Home({ onLogout }: { onLogout: () => void }) {
  const { t } = useTranslation();
  const [me, setMe] = useState<Me | null>(null);
  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [ests, setEsts] = useState<Establishment[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [platform, setPlatform] = useState<PlatformTenant[] | null>(null);
  const { error, run } = useSubmit();

  const load = useCallback(() => run(async () => {
    const m = await api<Me>("GET", "/auth/me");
    setMe(m);
    if (m.active_tenant_id) {
      setTenant(await api<Tenant>("GET", "/tenant/"));
      setEsts((await api<{ results: Establishment[] }>("GET", "/tenant/establishments")).results);
      const role = m.memberships.find((x) => x.tenant_id === m.active_tenant_id)?.role;
      if (role === "owner") setAudit((await api<{ results: AuditRow[] }>("GET", "/audit/entries?limit=8")).results);
    } else if (m.is_platform_admin) {
      setPlatform((await api<{ results: PlatformTenant[] }>("GET", "/platform/tenants")).results);
    }
  }), [run]);
  useEffect(() => { void load(); }, [load]);

  const switchTo = (tenantId: string) => void run(async () => {
    const r = await api<TokenResponse>("POST", "/auth/switch-tenant", { tenant_id: tenantId });
    setAccessToken(r.access);
    await load();
  });
  const logout = () => void run(async () => {
    await api("POST", "/auth/logout");
    setAccessToken(null);
    onLogout();
  });

  if (!me) return <Card title={t("common.loading")}><ErrorBox message={error} /></Card>;
  const role = me.memberships.find((x) => x.tenant_id === me.active_tenant_id)?.role;
  return (
    <div className="shell">
      <header>
        <img src="/icon.svg" alt="" width={32} height={32} />
        <strong>{t("app.name")}</strong>
        <span className="spacer" />
        {me.memberships.length > 1 && (
          <select aria-label={t("home.switch")} value={me.active_tenant_id ?? ""} onChange={(e) => switchTo(e.target.value)}>
            {me.memberships.map((m) => <option key={m.tenant_id} value={m.tenant_id}>{m.tenant_name}</option>)}
          </select>
        )}
        <button className="secondary" onClick={logout}>{t("home.logout")}</button>
      </header>
      <main className="content">
        <h1>{t("home.welcome", { name: me.full_name })}</h1>
        <ErrorBox message={error} />
        {tenant && (
          <div className="grid">
            <section className="panel">
              <h2>{t("home.company")}</h2>
              <p className="big">{tenant.name}</p>
              <p>{t("home.status")} : <span className={`badge ${tenant.status}`}>
                {tenant.status === "active" ? t("home.statusActive") : t("home.statusSuspended")}</span></p>
              {role && <p>{t("home.role")} : {t(`tenants.role.${role}`)}</p>}
            </section>
            <section className="panel">
              <h2>{t("home.establishments")}</h2>
              <ul>{ests.map((e) => <li key={e.id}><code>{e.code}</code> {e.name}</li>)}</ul>
            </section>
            {audit.length > 0 && (
              <section className="panel wide">
                <h2>{t("home.journal")}</h2>
                <table>
                  <tbody>
                    {audit.map((a) => (
                      <tr key={a.seq}><td>#{a.seq}</td><td>{new Date(a.created_at).toLocaleString("fr-FR")}</td><td><code>{a.action}</code></td></tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
            <p className="soon wide">{t("home.soon")}</p>
          </div>
        )}
        {platform && (
          <section className="panel">
            <h2>Console Nexora</h2>
            <table>
              <thead><tr><th>Entreprise</th><th>Statut</th><th>Utilisateurs</th><th>Établissements</th></tr></thead>
              <tbody>{platform.map((p) => (
                <tr key={p.id}><td>{p.name}</td><td>{p.status}</td><td>{p.user_count}</td><td>{p.establishment_count}</td></tr>
              ))}</tbody>
            </table>
          </section>
        )}
      </main>
    </div>
  );
}

export default function App() {
  const [screen, setScreen] = useState<Screen>({ name: "boot" });

  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.pathname === "/reinitialisation" && url.searchParams.get("uid")) {
      setScreen({ name: "reset", uid: url.searchParams.get("uid")!, token: url.searchParams.get("token") ?? "" });
      return;
    }
    void refreshSession().then((ok) => setScreen(ok ? { name: "home" } : { name: "login" }));
  }, []);

  const signedIn = (r: TokenResponse) => {
    setAccessToken(r.access);
    setScreen({ name: "home" });
  };

  switch (screen.name) {
    case "boot": return null;
    case "login": return <Login go={setScreen} />;
    case "register": return <Register go={setScreen} />;
    case "mfa-setup": return <MfaSetup token={screen.token} onDone={signedIn} />;
    case "mfa-verify": return <MfaVerify token={screen.token} onDone={signedIn} />;
    case "forgot": return <Forgot go={setScreen} />;
    case "reset": return <Reset uid={screen.uid} token={screen.token} go={setScreen} />;
    case "home": return <Home onLogout={() => setScreen({ name: "login" })} />;
  }
}
