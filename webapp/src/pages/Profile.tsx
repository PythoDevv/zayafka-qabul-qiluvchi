import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, fmt, timeAgo } from "../api";
import { useMeData, useToast } from "../App";
import { Avatar, LangSwitch, useInviteShare } from "../components";
import { useLang, useT } from "../i18n";
import { Icon } from "../icons";
import { copyText, openUrl } from "../tg";

interface Friend { first_name: string; username?: string; paid: boolean; created_at: string }

export default function Profile() {
  const me = useMeData();
  const t = useT();
  const lang = useLang();
  const nav = useNavigate();
  const toast = useToast();
  const onShare = useInviteShare();
  const friends = useQuery({ queryKey: ["referrals"], queryFn: () => api<Friend[]>("/referrals") });
  const name = [me.user.first_name, me.user.last_name].filter(Boolean).join(" ");

  return (
    <div className="page">
      <div className="profile-head">
        <Avatar name={me.user.first_name} photo={me.user.photo_url} />
        <h1>{name}</h1>
        <small>{me.user.username ? `@${me.user.username} · ` : ""}ID {me.user.id}</small>
      </div>

      <div className="stat-grid">
        <div className="stat stat--hl"><small>{t("friends")}</small><b>{fmt(me.referral.count)}</b></div>
        <div className="stat"><small>{t("earned")}</small><b>{fmt(me.referral.count * me.referral.reward)}</b></div>
      </div>

      <div className="card">
        <b style={{ fontSize: 16 }}>{t("ref_link")}</b>
        <p className="muted" style={{ fontSize: 13, marginTop: 3 }}>{t("invite_sub", { n: fmt(me.referral.reward) })}</p>
        <div className="link-box">
          <code>{me.referral.link}</code>
          <button className="btn btn--soft btn--sm" onClick={() => { copyText(me.referral.link); toast(t("copied")); }}>
            <Icon name="copy" size={16} />
          </button>
        </div>
        <button className="btn btn--primary btn--block" onClick={onShare}><Icon name="share" size={18} /> {t("share")}</button>
      </div>

      {(friends.data?.length ?? 0) > 0 && (
        <div className="card">
          <b style={{ fontSize: 16 }}>{t("friends_n", { n: friends.data!.length })}</b>
          <div style={{ marginTop: 6 }}>
            {friends.data!.map((f, i) => (
              <div className="req" key={i}>
                <span className="req__name">{f.first_name} {f.username && <small>@{f.username}</small>}</span>
                {f.paid ? <span className="pill pill--ok">+{fmt(me.referral.reward)}</span>
                  : <span className="pill">{t("not_active")}</span>}
                <small>{timeAgo(f.created_at, lang)}</small>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card menu">
        <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 0" }}>
          <Icon name="globe" /><span style={{ flex: 1, fontWeight: 600 }}>{t("language")}</span>
          <div style={{ background: "var(--grad)", borderRadius: 16 }}><LangSwitch /></div>
        </div>
        <button onClick={() => nav("/history")}><Icon name="list" /><span>{t("history")}</span><Icon name="chev" /></button>
        {me.conf.guide_url && (
          <button onClick={() => openUrl(me.conf.guide_url)}><Icon name="play" /><span>{t("guide")}</span><Icon name="chev" /></button>
        )}
        {me.conf.support_url && (
          <button onClick={() => openUrl(me.conf.support_url)}><Icon name="help" /><span>{t("support")}</span><Icon name="chev" /></button>
        )}
        {me.is_admin && (
          <button onClick={() => nav("/admin")}><Icon name="shield" /><span>{t("admin")}</span><Icon name="chev" /></button>
        )}
      </div>
    </div>
  );
}
