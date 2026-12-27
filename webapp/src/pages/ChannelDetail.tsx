import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, fmt, timeAgo, type ChannelDetailT, type ChannelStatsT, type EventT, type MemberT } from "../api";
import { useMeData, useToast } from "../App";
import { Avatar, InviteCard } from "../components";
import { useLang, useT, type TKey } from "../i18n";
import { Icon } from "../icons";
import { confirmDialog, copyText, haptic, openUrl, share } from "../tg";

const PRESETS = [100, 500, 1000, 5000];
type Tab = "manage" | "stats" | "log" | "team";

export default function ChannelDetail() {
  const { id } = useParams();
  const t = useT();
  const lang = useLang();
  const me = useMeData();
  const toast = useToast();
  const nav = useNavigate();
  const [count, setCount] = useState("");
  const [tab, setTab] = useState<Tab>("manage");

  const q = useQuery({
    queryKey: ["channel", id],
    queryFn: () => api<ChannelDetailT>(`/channels/${id}`),
    // Poll fast while something is moving, slowly otherwise.
    refetchInterval: (query) => {
      const d = query.state.data;
      return d && (d.approve_budget > 0 || (d.auto_approve && d.pending > 0) || d.scanning) ? 3000 : 15000;
    },
  });
  const refetch = () => q.refetch();
  const patch = useMutation({
    mutationFn: (auto: boolean) => api(`/channels/${id}`, { method: "PATCH", json: { auto_approve: auto } }),
    onSuccess: refetch,
  });
  const approve = useMutation({
    mutationFn: (n: number | null) => api(`/channels/${id}/approve`, { method: "POST", json: { count: n } }),
    onSuccess: () => { haptic("success"); setCount(""); refetch(); },
  });
  const stop = useMutation({ mutationFn: () => api(`/channels/${id}/stop`, { method: "POST" }), onSuccess: refetch });
  const refresh = useMutation({
    mutationFn: () => api(`/channels/${id}/refresh`, { method: "POST" }),
    onSuccess: () => { haptic("success"); refetch(); },
  });
  const unlink = useMutation({
    mutationFn: () => api(`/channels/${id}`, { method: "DELETE" }),
    onSuccess: () => nav("/channels", { replace: true }),
  });

  const ch = q.data;
  if (!ch) {
    return (
      <div className="page">
        <div className="skeleton" style={{ height: 70 }} />
        <div className="skeleton" style={{ height: 100 }} />
        <div className="skeleton" style={{ height: 200 }} />
      </div>
    );
  }

  const ready = ch.bot_is_admin && ch.bot_can_invite;
  const n = Number(count) || 0;
  const isOwner = ch.role === "owner";
  const canManage = ch.role !== "viewer";
  const ownerLimit = isOwner ? me.limit : ch.owner_limit;
  const tabs: [Tab, string][] = [["manage", t("tab_manage")], ["stats", t("tab_stats")], ["log", t("tab_log")], ["team", t("tab_team")]];

  return (
    <div className="page">
      <div className="topbar">
        <Avatar name={ch.title} className="avatar" />
        <div className="topbar__who">
          <b>{ch.title}</b>
          <small>{ch.username ? `@${ch.username}` : ch.chat_type}{!isOwner && ` · ${t(`role_${ch.role}` as TKey)}`}</small>
        </div>
        <button className="btn btn--glass btn--sm" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
          <span className={refresh.isPending ? "spin" : ""}><Icon name="refresh" size={18} /></span>
        </button>
      </div>

      <div className="stat-grid">
        <div className="stat stat--hl">
          <small><Icon name="clock" size={14} /> {t("pending")}</small>
          <b>{fmt(ch.pending)}</b>
        </div>
        <div className="stat">
          <small><Icon name="checkc" size={14} /> {t("accepted")}</small>
          <b>{fmt(ch.approved_count)}</b>
        </div>
      </div>

      <div className="seg">
        {tabs.map(([k, label]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => { haptic(); setTab(k); }}>{label}</button>
        ))}
      </div>

      {tab === "manage" && (
        <>
          {!ready && (
            <div className="notice notice--warn">
              <Icon name="alert" />
              <div>
                <b>{ch.bot_is_admin ? t("rights_bad") : t("bot_bad")}</b>
                {isOwner && <button className="btn btn--soft btn--sm" style={{ marginTop: 8 }} onClick={() => openUrl(me.conf.add_channel_url)}>
                  {t("add")}
                </button>}
              </div>
            </div>
          )}

          {ready && ownerLimit <= 0 && ch.pending > 0 && (
            <>
              <div className="notice notice--warn"><Icon name="alert" /><div><b>{t(isOwner ? "limit_zero" : "owner_limit_zero")}</b></div></div>
              {isOwner && <InviteCard />}
            </>
          )}

          <div className="card">
            <div className="switch-row">
              <div className="ico ico--sm"><Icon name="zap" size={20} /></div>
              <div className="row-card__body">
                <b style={{ fontSize: 16 }}>{t("auto")}</b>
                <p className="muted" style={{ fontSize: 13 }}>{t("auto_sub")}</p>
              </div>
              <button
                className={`switch ${ch.auto_approve ? "on" : ""}`}
                aria-label={t("auto")}
                disabled={!ready || !canManage || patch.isPending}
                onClick={() => { haptic(); patch.mutate(!ch.auto_approve); }}
              />
            </div>
          </div>

          {!canManage && <div className="notice"><Icon name="eye" /><div><b>{t("viewer_note")}</b></div></div>}

          {!ch.auto_approve && canManage && (
            <div className="card">
              <b style={{ fontSize: 16 }}>{t("manual")}</b>
              <p className="muted" style={{ fontSize: 13, marginTop: 3 }}>{t("manual_sub")}</p>
              <div className="chips">
                {PRESETS.map((p) => (
                  <button key={p} className={`chip ${n === p ? "on" : ""}`} onClick={() => setCount(String(p))}>{fmt(p)}</button>
                ))}
                <button className="chip" disabled={!ready || !ch.pending} onClick={() => approve.mutate(null)}>
                  {t("all")} ({fmt(ch.pending)})
                </button>
              </div>
              <div className="inline">
                <input className="input" inputMode="numeric" placeholder="0" value={count}
                  onChange={(e) => setCount(e.target.value.replace(/\D/g, "").slice(0, 8))} />
                <button className="btn btn--primary" disabled={!ready || n < 1 || approve.isPending} onClick={() => approve.mutate(n)}>
                  {t("approve_btn")}
                </button>
              </div>
              {ch.approve_budget > 0 && (
                <>
                  <div className="progress"><i /></div>
                  <div className="queue">
                    <span>{t("in_queue", { n: fmt(ch.approve_budget) })}</span>
                    <button className="btn btn--sm btn--danger" onClick={() => stop.mutate()}>{t("stop")}</button>
                  </div>
                </>
              )}
            </div>
          )}

          <OldRequestsCard ch={ch} onRefresh={() => refresh.mutate()} busy={refresh.isPending} copied={() => toast(t("copied"))} />

          <div className="card">
            <b style={{ fontSize: 16 }}>{t("recent")}</b>
            <div style={{ marginTop: 8 }}>
              {ch.recent.length === 0 && <p className="muted">{t("empty")}</p>}
              {ch.recent.map((r, i) => (
                <div className="req" key={i}>
                  <span className="req__name">
                    {r.first_name || "—"} {r.username && <small>@{r.username}</small>}
                    {r.source === "scan" && <small> · {t("old")}</small>}
                  </span>
                  <span className={`pill ${r.status === "approved" ? "pill--ok" : r.status === "pending" ? "" : "pill--bad"}`}>
                    {t(`st_${r.status}` as TKey)}
                  </span>
                  <small>{timeAgo(r.processed_at ?? r.requested_at, lang)}</small>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
      {tab === "stats" && <StatsTab id={ch.id} />}
      {tab === "log" && <JournalTab id={ch.id} />}
      {tab === "team" && <TeamTab ch={ch} />}

      <button className="btn btn--danger btn--block" onClick={async () => {
        if (await confirmDialog(t(isOwner ? "unlink_q" : "leave_q"))) unlink.mutate();
      }}>
        <Icon name="trash" size={18} /> {t(isOwner ? "unlink" : "leave")}
      </button>
    </div>
  );
}

function OldRequestsCard({ ch, onRefresh, busy, copied }: { ch: ChannelDetailT; onRefresh: () => void; busy: boolean; copied: () => void }) {
  const t = useT();
  const lang = useLang();
  const me = useMeData();
  const helper = me.conf.helper_username;

  if (ch.helper_is_admin) {
    return (
      <div className="card row-card">
        <div className="ico ico--sm" style={{ background: "var(--ok-soft)", color: "var(--ok)" }}><Icon name="archive" size={20} /></div>
        <div className="row-card__body">
          <b style={{ fontSize: 15 }}>{t("helper_ok")}</b>
          <p style={{ fontSize: 13 }}>
            {ch.scanning ? <><span className="spin"><Icon name="refresh" size={12} /></span> {t("scanning")}</>
              : `${t("last_scan")}: ${timeAgo(ch.last_scan_at, lang)}`}
          </p>
        </div>
      </div>
    );
  }
  return (
    <div className="card">
      <div className="row-card">
        <div className="ico ico--sm"><Icon name="archive" size={20} /></div>
        <div className="row-card__body"><b style={{ fontSize: 16 }}>{t("helper_title")}</b></div>
      </div>
      {helper ? (
        <>
          <p className="muted" style={{ marginTop: 10, lineHeight: 1.5 }}>{t("helper_sub")}</p>
          <div className="helper-tag">
            <code>@{helper}</code>
            <button className="btn btn--soft btn--sm" onClick={() => { copyText(`@${helper}`); copied(); }}>
              <Icon name="copy" size={16} />
            </button>
          </div>
          <button className="btn btn--primary btn--block" style={{ marginTop: 10 }} disabled={busy} onClick={onRefresh}>
            <Icon name="refresh" size={18} /> {t("refresh")}
          </button>
        </>
      ) : (
        <p className="muted" style={{ marginTop: 10 }}>{t("helper_off")}</p>
      )}
    </div>
  );
}

function Bars({ values, soft }: { values: number[]; soft?: boolean }) {
  const max = Math.max(1, ...values);
  return (
    <div className={`bars ${soft ? "bars--soft" : ""}`}>
      {values.map((v, i) => <div key={i} title={String(v)} style={{ height: `${(v / max) * 100}%` }} />)}
    </div>
  );
}

function StatsTab({ id }: { id: number }) {
  const t = useT();
  const q = useQuery({ queryKey: ["ch-stats", id], queryFn: () => api<ChannelStatsT>(`/channels/${id}/stats`), refetchInterval: 30_000 });
  const s = q.data;
  if (!s) return <div className="skeleton" style={{ height: 260 }} />;
  const first = s.series[0].date.slice(5), last = s.series[s.series.length - 1].date.slice(5);
  const g = s.members_growth;
  return (
    <>
      <div className="stat-grid">
        <div className="stat"><small>{t("members_now")}</small><b>{s.members == null ? "—" : fmt(s.members)}</b></div>
        <div className="stat"><small>{t("growth_14")}</small><b style={{ color: g > 0 ? "var(--ok)" : g < 0 ? "var(--danger)" : undefined }}>{g > 0 ? "+" : ""}{fmt(g)}</b></div>
        <div className="stat"><small>{t("today_requests")}</small><b>{fmt(s.requests_today)}</b></div>
        <div className="stat"><small>{t("today_approved")}</small><b>{fmt(s.approved_today)}</b></div>
      </div>
      {s.members == null && <p className="muted center" style={{ fontSize: 13 }}>{t("members_soon")}</p>}
      <div className="card"><b>{t("chart_approved")}</b><Bars values={s.series.map((x) => x.approved)} />
        <div className="bars-x"><span>{first}</span><span>{last}</span></div></div>
      <div className="card"><b>{t("chart_requests")}</b><Bars values={s.series.map((x) => x.requests)} soft />
        <div className="bars-x"><span>{first}</span><span>{last}</span></div></div>
    </>
  );
}

function JournalTab({ id }: { id: number }) {
  const t = useT();
  const lang = useLang();
  const q = useQuery({ queryKey: ["ch-log", id], queryFn: () => api<EventT[]>(`/channels/${id}/journal`), refetchInterval: 15_000 });
  if (!q.data) return <div className="skeleton" style={{ height: 220 }} />;
  return (
    <div className="card">
      {q.data.length === 0 && <p className="muted">{t("empty")}</p>}
      {q.data.map((e) => (
        <div className="ev" key={e.id}>
          <div className={`ev__dot ${e.actor == null ? "ev__dot--bot" : ""}`}><Icon name={e.actor == null ? "checkc" : "user"} size={16} /></div>
          <div className="ev__b">
            {t(`ev_${e.kind}` as TKey, { who: e.actor ?? "Bot", n: fmt(e.count), note: e.note ?? "" })}
            <small>{new Date(e.updated_at).toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })} · {timeAgo(e.updated_at, lang)}</small>
          </div>
        </div>
      ))}
    </div>
  );
}

function TeamTab({ ch }: { ch: ChannelDetailT }) {
  const t = useT();
  const toast = useToast();
  const isOwner = ch.role === "owner";
  const q = useQuery({ queryKey: ["ch-team", ch.id], queryFn: () => api<MemberT[]>(`/channels/${ch.id}/members`) });
  const invite = useMutation({
    mutationFn: (role: "manager" | "viewer") => api<{ link: string }>(`/channels/${ch.id}/invite`, { method: "POST", json: { role } }),
    onSuccess: (r) => { haptic("success"); copyText(r.link); toast(t("invite_ready")); share(r.link, t("invite_share", { ch: ch.title })); },
    onError: (e: Error) => toast(e.message),
  });
  const remove = useMutation({
    mutationFn: (uid: number) => api(`/channels/${ch.id}/members/${uid}`, { method: "DELETE" }),
    onSuccess: () => q.refetch(),
  });
  return (
    <>
      {isOwner && (
        <div className="card">
          <p className="muted" style={{ fontSize: 13, lineHeight: 1.5 }}>{t("team_sub")}</p>
          <div className="inline" style={{ marginTop: 10 }}>
            <button className="btn btn--primary" style={{ flex: 1 }} disabled={invite.isPending} onClick={() => invite.mutate("manager")}>
              <Icon name="userplus" size={18} /> {t("add_manager")}
            </button>
            <button className="btn btn--soft" style={{ flex: 1 }} disabled={invite.isPending} onClick={() => invite.mutate("viewer")}>
              <Icon name="eye" size={18} /> {t("add_viewer")}
            </button>
          </div>
        </div>
      )}
      <div className="card">
        {q.data?.length === 0 && <p className="muted">{t("no_team")}</p>}
        {q.data?.map((m) => (
          <div className="req" key={m.user_id}>
            <span className="req__name">{m.first_name} {m.username && <small>@{m.username}</small>}</span>
            <span className={`pill ${m.role === "manager" ? "pill--ok" : ""}`}>{t(`role_${m.role}` as TKey)}</span>
            {isOwner && (
              <button className="btn btn--sm btn--danger" onClick={async () => { if (await confirmDialog(`${t("remove")}: ${m.first_name}?`)) remove.mutate(m.user_id); }}>
                <Icon name="trash" size={14} />
              </button>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
