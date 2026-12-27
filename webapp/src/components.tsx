import { useNavigate } from "react-router-dom";
import { fmt, useSetLang, type ChannelT, type Lang } from "./api";
import { useMeData } from "./App";
import { useLang, useT } from "./i18n";
import { Icon } from "./icons";
import { haptic, share } from "./tg";

export function Avatar({ name, photo, className = "avatar" }: { name: string; photo?: string; className?: string }) {
  return <div className={className}>{photo ? <img src={photo} alt="" /> : (name || "?").trim().charAt(0).toUpperCase()}</div>;
}

export function LangSwitch() {
  const lang = useLang();
  const set = useSetLang();
  const items: [Lang, string][] = [["uz", "O'z"], ["ru", "Рус"], ["en", "Eng"]];
  return (
    <div className="langs">
      {items.map(([k, label]) => (
        <button key={k} className={lang === k ? "on" : ""} onClick={() => { haptic(); set.mutate(k); }}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function TopBar() {
  const me = useMeData();
  const t = useT();
  return (
    <div className="topbar">
      <Avatar name={me.user.first_name} photo={me.user.photo_url} />
      <div className="topbar__who">
        <small>{t("hello")}</small>
        <b>{[me.user.first_name, me.user.last_name].filter(Boolean).join(" ")}</b>
      </div>
      <LangSwitch />
    </div>
  );
}

export function useInviteShare() {
  const me = useMeData();
  const t = useT();
  return () => {
    haptic();
    share(me.referral.link, t("share_text"));
  };
}

export function InviteCard() {
  const me = useMeData();
  const t = useT();
  const onShare = useInviteShare();
  return (
    <button className="card invite row-card" onClick={onShare}>
      <div className="ico"><Icon name="gift" size={26} /></div>
      <div className="row-card__body">
        <b>{t("invite_title")} <span className="pill" style={{ background: "#fff", color: "var(--o2)" }}>{t("new")}</span></b>
        <p>{t("invite_sub", { n: fmt(me.referral.reward) })}</p>
      </div>
      <span className="chev"><Icon name="chev" /></span>
    </button>
  );
}

export function ChannelRow({ ch }: { ch: ChannelT }) {
  const t = useT();
  const nav = useNavigate();
  const ok = ch.bot_is_admin && ch.bot_can_invite;
  return (
    <button className="card row-card" onClick={() => nav(`/channels/${ch.id}`)}>
      <Avatar name={ch.title} className="ch-avatar" />
      <div className="row-card__body">
        <b style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", display: "block" }}>{ch.title}</b>
        <div className="ch-meta">
          {ok ? (
            <span className="pill">{fmt(ch.pending)} {t("waiting")}</span>
          ) : (
            <span className="pill pill--bad">{t("bot_bad")}</span>
          )}
          <span className="pill pill--ok">{fmt(ch.approved_count)} ✓</span>
          {ch.auto_approve && ok && <span className="pill pill--ok"><Icon name="zap" size={11} /> {t("auto")}</span>}
          {ch.role !== "owner" && <span className="pill">{t(ch.role === "manager" ? "role_manager" : "role_viewer")}</span>}
        </div>
      </div>
      <span className="chev"><Icon name="chev" /></span>
    </button>
  );
}

export function Sparks() {
  const spots = [[12, 18], [78, 12], [64, 46], [22, 70], [88, 66], [46, 84], [36, 30]];
  return (
    <>
      {spots.map(([l, tp], i) => (
        <i key={i} className="spark" style={{ left: `${l}%`, top: `${tp}%`, animationDelay: `${i * 0.4}s` }} />
      ))}
    </>
  );
}
