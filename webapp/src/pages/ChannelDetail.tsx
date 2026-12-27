import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, fmt, timeAgo, type ChannelDetailT } from "../api";
import { useMeData, useToast } from "../App";
import { Avatar, InviteCard } from "../components";
import { useLang, useT, type TKey } from "../i18n";
import { Icon } from "../icons";
import { confirmDialog, copyText, haptic, openUrl } from "../tg";

const PRESETS = [100, 500, 1000, 5000];

export default function ChannelDetail() {
  const { id } = useParams();
  const t = useT();
  const lang = useLang();
  const me = useMeData();
  const toast = useToast();
  const nav = useNavigate();
  const [count, setCount] = useState("");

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

  return (
    <div className="page">
      <div className="topbar">
        <Avatar name={ch.title} className="avatar" />
        <div className="topbar__who">
          <b>{ch.title}</b>
          <small>{ch.username ? `@${ch.username}` : ch.chat_type}</small>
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

      {!ready && (
        <div className="notice notice--warn">
          <Icon name="alert" />
          <div>
            <b>{ch.bot_is_admin ? t("rights_bad") : t("bot_bad")}</b>
            <button className="btn btn--soft btn--sm" style={{ marginTop: 8 }} onClick={() => openUrl(me.conf.add_channel_url)}>
              {t("add")}
            </button>
          </div>
        </div>
      )}

      {ready && me.limit <= 0 && ch.pending > 0 && (
        <>
          <div className="notice notice--warn"><Icon name="alert" /><div><b>{t("limit_zero")}</b></div></div>
          <InviteCard />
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
            disabled={!ready || patch.isPending}
            onClick={() => { haptic(); patch.mutate(!ch.auto_approve); }}
          />
        </div>
      </div>

      {!ch.auto_approve && (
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

      <button className="btn btn--danger btn--block" onClick={async () => { if (await confirmDialog(t("unlink_q"))) unlink.mutate(); }}>
        <Icon name="trash" size={18} /> {t("unlink")}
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
