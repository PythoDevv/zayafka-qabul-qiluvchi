import { useChannels } from "../api";
import { ChannelRow } from "../components";
import { useT } from "../i18n";
import { AddChannelCard } from "./Home";

export default function Channels() {
  const t = useT();
  const q = useChannels();
  const list = q.data ?? [];
  return (
    <div className="page">
      <div className="page-title">{t("channels")}</div>
      {q.isLoading ? (
        <>
          <div className="skeleton" style={{ height: 82 }} />
          <div className="skeleton" style={{ height: 82 }} />
        </>
      ) : (
        <div className="list">{list.map((c) => <ChannelRow key={c.id} ch={c} />)}</div>
      )}
      <AddChannelCard first={!q.isLoading && list.length === 0} />
    </div>
  );
}
