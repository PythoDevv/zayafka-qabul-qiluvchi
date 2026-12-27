import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, ApiError, fmt, useInvalidate } from "../api";
import { useMeData, useToast } from "../App";
import { Icon } from "../icons";
import { confirmDialog, haptic, openUrl } from "../tg";

// Admin panel is for the bot's own team, so it is Uzbek-only.
type Tab = "stats" | "users" | "channels" | "settings" | "broadcast" | "admins";
const TABS: [Tab, string][] = [
  ["stats", "Statistika"], ["users", "Foydalanuvchilar"], ["channels", "Kanallar"],
  ["broadcast", "Xabar yuborish"], ["settings", "Sozlamalar"], ["admins", "Adminlar"],
];
const SUPER_ONLY: Tab[] = ["settings", "admins"];

export default function Admin() {
  const me = useMeData();
  const [tab, setTab] = useState<Tab>("stats");
  if (!me.is_admin) return <div className="page"><div className="page-title">403</div></div>;
  return (
    <div className="page">
      <div className="page-title">Admin panel</div>
      <div className="tabs">
        {TABS.filter(([k]) => me.is_super || !SUPER_ONLY.includes(k)).map(([k, label]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => { haptic(); setTab(k); }}>{label}</button>
        ))}
      </div>
      {tab === "stats" && <Stats />}
      {tab === "users" && <Users />}
      {tab === "channels" && <AdminChannels />}
      {tab === "settings" && <Settings />}
      {tab === "broadcast" && <Broadcast />}
      {tab === "admins" && <Admins />}
    </div>
  );
}

interface StatsT {
  users: number; users_today: number; users_blocked_bot: number; channels: number; channels_active: number;
  channels_helper: number; pending: number; approved_total: number; approved_today: number; referrals: number;
  series: { date: string; approved: number }[]; helper?: { username?: string; name?: string }; helper_configured: boolean;
}

function Kpi({ label, value, hl }: { label: string; value: number; hl?: boolean }) {
  return <div className={`stat ${hl ? "stat--hl" : ""}`}><small>{label}</small><b>{fmt(value)}</b></div>;
}

function Stats() {
  const q = useQuery({ queryKey: ["a-stats"], queryFn: () => api<StatsT>("/admin/stats"), refetchInterval: 15_000 });
  const s = q.data;
  if (!s) return <div className="skeleton" style={{ height: 300 }} />;
  const max = Math.max(1, ...s.series.map((x) => x.approved));
  return (
    <>
      <div className="kpis">
        <Kpi label="Foydalanuvchilar" value={s.users} hl />
        <Kpi label="Bugun qo'shildi" value={s.users_today} />
        <Kpi label="Kanallar (faol)" value={s.channels_active} />
        <Kpi label="Kutayotgan zayavka" value={s.pending} hl />
        <Kpi label="Bugun qabul" value={s.approved_today} />
        <Kpi label="Jami qabul" value={s.approved_total} />
        <Kpi label="Referallar" value={s.referrals} />
        <Kpi label="Botni bloklagan" value={s.users_blocked_bot} />
      </div>
      <div className="card">
        <b>Qabul qilingan — 14 kun</b>
        {s.series.length === 0 ? <p className="muted" style={{ marginTop: 8 }}>Hali ma'lumot yo'q</p> : (
          <>
            <div className="bars">
              {s.series.map((x) => <div key={x.date} title={`${x.date}: ${x.approved}`} style={{ height: `${(x.approved / max) * 100}%` }} />)}
            </div>
            <div className="bars-x"><span>{s.series[0].date.slice(5)}</span><span>{s.series[s.series.length - 1].date.slice(5)}</span></div>
          </>
        )}
      </div>
      <div className="card row-card">
        <div className="ico ico--sm"><Icon name="archive" size={20} /></div>
        <div className="row-card__body">
          <b style={{ fontSize: 15 }}>Yordamchi akkaunt</b>
          <p>{s.helper_configured && s.helper?.username
            ? `@${s.helper.username} · ${s.channels_helper} ta kanalda admin`
            : "Sozlanmagan — eski zayavkalar olinmaydi (.env: TG_API_ID, TG_API_HASH, HELPER_SESSION)"}</p>
        </div>
      </div>
    </>
  );
}

interface AUser {
  id: number; first_name: string; last_name?: string; username?: string; limit: number; approved_total: number;
  channels: number; referrals: number; is_blocked: boolean; bot_blocked: boolean; created_at: string;
}

function useDebounced(v: string, ms = 350) {
  const [d, setD] = useState(v);
  useEffect(() => { const h = setTimeout(() => setD(v), ms); return () => clearTimeout(h); }, [v, ms]);
  return d;
}

function Users() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [sel, setSel] = useState<AUser | null>(null);
  const list = useQuery({ queryKey: ["a-users", dq], queryFn: () => api<AUser[]>(`/admin/users?q=${encodeURIComponent(dq)}`) });
  return (
    <>
      <input className="input" placeholder="Ism, @username yoki ID" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="card">
        {list.isLoading && <div className="skeleton" style={{ height: 120 }} />}
        {list.data?.length === 0 && <p className="muted center">Topilmadi</p>}
        {list.data?.map((u) => (
          <button className="urow" key={u.id} style={{ width: "100%", textAlign: "left" }} onClick={() => setSel(u)}>
            <div className="urow__b">
              <b>{u.first_name} {u.last_name ?? ""} {u.is_blocked && <span className="pill pill--bad">blok</span>}</b>
              <small>{u.username ? `@${u.username} · ` : ""}{u.id} · {u.channels} kanal · {u.referrals} referal</small>
            </div>
            <span className="pill">{fmt(u.limit)}</span>
          </button>
        ))}
      </div>
      {sel && <UserSheet u={sel} close={() => setSel(null)} />}
    </>
  );
}

function UserSheet({ u, close }: { u: AUser; close: () => void }) {
  const [delta, setDelta] = useState("");
  const [note, setNote] = useState("");
  const inv = useInvalidate();
  const toast = useToast();
  const me = useMeData();
  const onErr = (e: Error) => toast(e instanceof ApiError ? e.message : "Xato");
  const limit = useMutation({
    mutationFn: (d: number) => api(`/admin/users/${u.id}/limit`, { method: "POST", json: { delta: d, note: note || null } }),
    onSuccess: () => { haptic("success"); toast("Saqlandi"); inv("a-users"); close(); }, onError: onErr,
  });
  const block = useMutation({
    mutationFn: () => api(`/admin/users/${u.id}/block`, { method: "POST", json: { blocked: !u.is_blocked } }),
    onSuccess: () => { inv("a-users"); close(); }, onError: onErr,
  });
  const d = parseInt(delta, 10);
  return (
    <div className="sheet-bg" onClick={close}>
      <div className="sheet" onClick={(e) => e.stopPropagation()}>
        <b style={{ fontSize: 18 }}>{u.first_name} {u.last_name ?? ""}</b>
        <p className="muted" style={{ margin: "4px 0 14px" }}>
          ID {u.id} · limit {fmt(u.limit)} · qabul {fmt(u.approved_total)}{u.bot_blocked ? " · botni bloklagan" : ""}
        </p>
        {me.is_super && <><div className="field">
          <label>Limit qo'shish (ayirish uchun minus: -500)</label>
          <div className="chips" style={{ margin: "0 0 6px" }}>
            {[1000, 5000, 10000].map((p) => <button key={p} className="chip" onClick={() => setDelta(String(p))}>+{fmt(p)}</button>)}
          </div>
          <input className="input" inputMode="numeric" value={delta} onChange={(e) => setDelta(e.target.value.replace(/[^\d-]/g, ""))} />
        </div>
        <div className="field">
          <label>Izoh (ixtiyoriy)</label>
          <input className="input" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
        </div>
        <button className="btn btn--primary btn--block" disabled={!d || limit.isPending} onClick={() => limit.mutate(d)}>Saqlash</button></>}
        <button className="btn btn--danger btn--block" style={{ marginTop: 6 }} onClick={() => block.mutate()}>
          {u.is_blocked ? "Blokdan chiqarish" : "Bloklash"}
        </button>
      </div>
    </div>
  );
}

interface AChannel {
  id: number; title: string; username?: string; bot_is_admin: boolean; bot_can_invite: boolean; helper_is_admin: boolean;
  auto_approve: boolean; approve_budget: number; approved_count: number; pending: number;
  owner?: { id: number; first_name: string; username?: string };
}

function AdminChannels() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const list = useQuery({ queryKey: ["a-channels", dq], queryFn: () => api<AChannel[]>(`/admin/channels?q=${encodeURIComponent(dq)}`) });
  return (
    <>
      <input className="input" placeholder="Kanal nomi yoki @username" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="card">
        {list.isLoading && <div className="skeleton" style={{ height: 120 }} />}
        {list.data?.length === 0 && <p className="muted center">Topilmadi</p>}
        {list.data?.map((c) => (
          <button className="urow" key={c.id} style={{ width: "100%", textAlign: "left" }}
            onClick={() => c.username && openUrl(`https://t.me/${c.username}`)}>
            <div className="urow__b">
              <b>{c.title}</b>
              <small>
                {c.owner ? `${c.owner.first_name}${c.owner.username ? " @" + c.owner.username : ""}` : "egasiz"}
                {" · "}{fmt(c.pending)} kutmoqda · {fmt(c.approved_count)} qabul
                {c.auto_approve ? " · avto" : ""}{c.helper_is_admin ? " · eski ✓" : ""}
              </small>
            </div>
            <span className={`pill ${c.bot_is_admin && c.bot_can_invite ? "pill--ok" : "pill--bad"}`}>
              {c.bot_is_admin && c.bot_can_invite ? "faol" : "admin emas"}
            </span>
          </button>
        ))}
      </div>
    </>
  );
}

interface SettingsT {
  referral_reward: number; start_bonus: number; guide_url: string; support_url: string;
  required_channels: { id: number; title: string; url: string; chat: string }[];
  greet_enabled: boolean; greet_text: string; greet_button: string;
}

function Settings() {
  const q = useQuery({ queryKey: ["a-settings"], queryFn: () => api<SettingsT>("/admin/settings") });
  const inv = useInvalidate();
  const toast = useToast();
  const [f, setF] = useState<{ reward: string; bonus: string; guide: string; support: string; req: string; greet: boolean; gtext: string; gbtn: string } | null>(null);
  useEffect(() => {
    if (q.data && !f) {
      setF({
        reward: String(q.data.referral_reward), bonus: String(q.data.start_bonus),
        guide: q.data.guide_url, support: q.data.support_url,
        greet: q.data.greet_enabled, gtext: q.data.greet_text, gbtn: q.data.greet_button,
        req: q.data.required_channels.map((c) => (c.url.includes("+") || c.url.includes("joinchat") ? `${c.chat} ${c.url}` : c.chat)).join("\n"),
      });
    }
  }, [q.data, f]);
  const save = useMutation({
    mutationFn: () => api<SettingsT>("/admin/settings", {
      method: "PUT",
      json: {
        referral_reward: Number(f!.reward) || 0, start_bonus: Number(f!.bonus) || 0,
        guide_url: f!.guide.trim(), support_url: f!.support.trim(),
        greet_enabled: f!.greet, greet_text: f!.gtext.trim() || null, greet_button: f!.gbtn.trim() || null,
        required_channels: f!.req.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
          const [chat, url] = l.split(/\s+/);
          return { chat, url: url || null };
        }),
      },
    }),
    onSuccess: () => { haptic("success"); toast("Saqlandi"); setF(null); inv("a-settings", "me"); },
    onError: (e: Error) => toast(e.message),
  });
  if (!f) return <div className="skeleton" style={{ height: 300 }} />;
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="card">
      <div className="field"><label>1 ta referal uchun limit</label><input className="input" inputMode="numeric" value={f.reward} onChange={set("reward")} /></div>
      <div className="field"><label>Yangi foydalanuvchiga boshlang'ich limit</label><input className="input" inputMode="numeric" value={f.bonus} onChange={set("bonus")} /></div>
      <div className="field"><label>Video qo'llanma havolasi</label><input className="input" placeholder="https://youtube.com/…" value={f.guide} onChange={set("guide")} /></div>
      <div className="field"><label>Yordam (admin) havolasi</label><input className="input" placeholder="https://t.me/…" value={f.support} onChange={set("support")} /></div>
      <div className="field">
        <label>Majburiy obuna kanallari — har qatorda bittadan: @kanal (yopiq kanal: -100… https://t.me/+…). Bot u yerda admin bo'lishi shart.</label>
        <textarea className="input" value={f.req} onChange={set("req")} placeholder="@mening_kanalim" />
      </div>
      <div className="switch-row" style={{ margin: "6px 0 10px" }}>
        <div className="row-card__body"><b>Zayavkachiga xabar</b><p className="muted" style={{ fontSize: 13 }}>Zayavka yuborgan har kimga botdan xabar boradi</p></div>
        <button className={`switch ${f.greet ? "on" : ""}`} onClick={() => setF({ ...f, greet: !f.greet })} />
      </div>
      <div className="field"><label>Xabar matni ({"{ism}"}, {"{kanal}"}; HTML)</label><textarea className="input" rows={6} value={f.gtext} onChange={set("gtext")} /></div>
      <div className="field"><label>Tugma matni</label><input className="input" value={f.gbtn} onChange={set("gbtn")} maxLength={64} /></div>
      <button className="btn btn--primary btn--block" disabled={save.isPending} onClick={() => save.mutate()}>Saqlash</button>
    </div>
  );
}

interface BroadcastT { id: number; text: string; is_post: boolean; status: string; total: number; sent: number; failed: number; created_at: string }

function Broadcast() {
  const [text, setText] = useState("");
  const toast = useToast();
  const list = useQuery({ queryKey: ["a-bc"], queryFn: () => api<BroadcastT[]>("/admin/broadcasts"), refetchInterval: 4000 });
  const send = useMutation({
    mutationFn: () => api("/admin/broadcasts", { method: "POST", json: { text } }),
    onSuccess: () => { haptic("success"); setText(""); toast("Navbatga qo'yildi"); list.refetch(); },
    onError: (e: Error) => toast(e.message),
  });
  return (
    <>
      <div className="card">
        <div className="field">
          <label>Barcha foydalanuvchilarga xabar (HTML: &lt;b&gt;, &lt;i&gt;, &lt;a href&gt;)</label>
          <textarea className="input" value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} />
        </div>
        <button className="btn btn--primary btn--block" disabled={!text.trim() || send.isPending}
          onClick={async () => { if (await confirmDialog("Hammaga yuborilsinmi?")) send.mutate(); }}>
          <Icon name="send" size={18} /> Yuborish
        </button>
      </div>
      <p className="muted" style={{ fontSize: 13 }}>📎 Rasm, video yoki tugmali post uchun: botga <b>/admin</b> → 📣 Ommaviy xabar</p>
      <div className="card">
        {list.data?.length === 0 && <p className="muted center">Hali xabar yuborilmagan</p>}
        {list.data?.map((b) => (
          <div className="urow" key={b.id}>
            <div className="urow__b">
              <b>{b.is_post ? "📎 Post" : b.text.replace(/<[^>]+>/g, "").slice(0, 60)}</b>
              <small>{new Date(b.created_at).toLocaleString("ru-RU", { timeZone: "Asia/Tashkent" })} · ✅ {fmt(b.sent)} · ❌ {fmt(b.failed)} / {fmt(b.total)}</small>
            </div>
            {(b.status === "running" || b.status === "pending")
              ? <button className="btn btn--sm btn--danger" onClick={() => api(`/admin/broadcasts/${b.id}/stop`, { method: "POST" }).then(() => list.refetch())}>To'xtatish</button>
              : <span className={`pill ${b.status === "done" ? "pill--ok" : "pill--bad"}`}>{b.status === "done" ? "tugadi" : "to'xtatildi"}</span>}
          </div>
        ))}
      </div>
    </>
  );
}

interface AdminT { id: number; first_name: string; username?: string; super: boolean }

function Admins() {
  const [q, setQ] = useState("");
  const toast = useToast();
  const list = useQuery({ queryKey: ["a-admins"], queryFn: () => api<AdminT[]>("/admin/admins") });
  const add = useMutation({
    mutationFn: () => api("/admin/admins", { method: "POST", json: { query: q } }),
    onSuccess: () => { haptic("success"); setQ(""); list.refetch(); }, onError: (e: Error) => toast(e.message),
  });
  const del = useMutation({ mutationFn: (id: number) => api(`/admin/admins/${id}`, { method: "DELETE" }), onSuccess: () => list.refetch() });
  return (
    <>
      <div className="card">
        <p className="muted" style={{ fontSize: 13, marginBottom: 8 }}>Admin: statistika, foydalanuvchilar, bloklash, kanallar, xabar yuborish. Limit, sozlamalar va adminlar — faqat katta admin.</p>
        <div className="inline">
          <input className="input" placeholder="ID yoki @username" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="btn btn--primary" disabled={!q.trim() || add.isPending} onClick={() => add.mutate()}>Qo'shish</button>
        </div>
      </div>
      <div className="card">
        {list.data?.map((a) => (
          <div className="urow" key={a.id}>
            <div className="urow__b"><b>{a.first_name || a.id}</b><small>{a.username ? `@${a.username} · ` : ""}{a.id}</small></div>
            {a.super ? <span className="pill pill--ok">Katta admin</span>
              : <button className="btn btn--sm btn--danger" onClick={async () => { if (await confirmDialog("Adminlikdan olinsinmi?")) del.mutate(a.id); }}>Olish</button>}
          </div>
        ))}
      </div>
    </>
  );
}
