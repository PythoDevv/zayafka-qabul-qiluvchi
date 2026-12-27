import { useNavigate } from "react-router-dom";
import { fmt, useChannels } from "../api";
import { useMeData } from "../App";
import { ChannelRow, InviteCard, Sparks, TopBar, useInviteShare } from "../components";
import { useT } from "../i18n";
import { Icon } from "../icons";
import { openUrl } from "../tg";

export function AddChannelCard({ first }: { first: boolean }) {
  const me = useMeData();
  const t = useT();
  return (
    <div className="card">
      <div className="row-card">
        <div className="ico"><Icon name="radio" size={26} /></div>
        <div className="row-card__body">
          <b>{first ? t("add_first") : t("add_channel")}</b>
          <p>{t("add_first_sub")}</p>
        </div>
      </div>
      <button className="btn btn--primary btn--block" style={{ marginTop: 14 }} onClick={() => openUrl(me.conf.add_channel_url)}>
        <Icon name="plus" size={20} /> {t("add")}
      </button>
      <button className="btn btn--soft btn--block btn--sm" style={{ marginTop: 8 }} onClick={() => openUrl(me.conf.add_group_url)}>
        {t("add_group")}
      </button>
    </div>
  );
}

export default function Home() {
  const me = useMeData();
  const t = useT();
  const nav = useNavigate();
  const channels = useChannels();
  const onShare = useInviteShare();
  const list = channels.data ?? [];

  return (
    <div className="page">
      <TopBar />

      <div className="hero">
        <Sparks />
        <small>{t("limit")}</small>
        <div className="hero__num">{fmt(me.limit)} <span>{t("pcs")}</span></div>
        <div className="hero__stats">
          <span><Icon name="radio" size={16} /> {me.channels} {t("ch_short")}</span>
          <span><Icon name="checkc" size={16} /> {fmt(me.approved_total)} {t("approved")}</span>
          <span><Icon name="clock" size={16} /> {fmt(me.pending)} {t("waiting")}</span>
        </div>
        <div className="hero__btns">
          <button className="btn btn--white" onClick={onShare}><Icon name="userplus" size={20} /> {t("get_limit")}</button>
          <button className="btn btn--glass" onClick={() => nav("/history")}><Icon name="list" size={20} /> {t("history")}</button>
        </div>
      </div>

      <InviteCard />

      {list.length === 0 && !channels.isLoading ? (
        <AddChannelCard first />
      ) : (
        <>
          <div className="section-h">
            <h2>{t("my_channels")}</h2>
            <button onClick={() => nav("/channels")}>{t("all")}</button>
          </div>
          <div className="list">
            {list.slice(0, 3).map((c) => <ChannelRow key={c.id} ch={c} />)}
          </div>
        </>
      )}

      {me.conf.guide_url && (
        <button className="card row-card" onClick={() => openUrl(me.conf.guide_url)}>
          <div className="ico ico--grad"><Icon name="play" size={22} /></div>
          <div className="row-card__body">
            <b>{t("guide")}</b>
            <p>{t("guide_sub")}</p>
          </div>
          <span className="chev"><Icon name="chev" /></span>
        </button>
      )}

      <div className="card">
        <h2 style={{ fontSize: 17 }}>{t("how")}</h2>
        <div className="steps">
          <div className="step"><i>1</i>{t("how1")}</div>
          <div className="step"><i>2</i>{t("how2")}</div>
          <div className="step"><i>3</i>{t("how3")}</div>
        </div>
      </div>
    </div>
  );
}
