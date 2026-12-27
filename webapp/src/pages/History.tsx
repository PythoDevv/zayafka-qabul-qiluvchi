import { useQuery } from "@tanstack/react-query";
import { api, fmt, type Tx } from "../api";
import { useT, type TKey } from "../i18n";
import { Icon, type IconName } from "../icons";

const ICON: Record<string, IconName> = { start_bonus: "gift", referral: "userplus", admin: "shield", approve: "checkc" };

export default function History() {
  const t = useT();
  const q = useQuery({ queryKey: ["history"], queryFn: () => api<Tx[]>("/history") });
  return (
    <div className="page">
      <div className="page-title">{t("history")}</div>
      <div className="card">
        {q.isLoading && <div className="skeleton" style={{ height: 160 }} />}
        {q.data?.length === 0 && <p className="muted center">{t("empty")}</p>}
        {q.data?.map((tx) => (
          <div className="urow" key={tx.id}>
            <div className="ico ico--sm"><Icon name={ICON[tx.reason] ?? "list"} size={18} /></div>
            <div className="urow__b">
              <b>{t(`r_${tx.reason}` as TKey)}{tx.channel ? ` · ${tx.channel}` : ""}</b>
              <small>{new Date(tx.created_at).toLocaleString("ru-RU", { timeZone: "Asia/Tashkent" })}</small>
            </div>
            <b style={{ color: tx.delta > 0 ? "var(--ok)" : "var(--text)" }}>
              {tx.delta > 0 ? "+" : "−"}{fmt(Math.abs(tx.delta))}
            </b>
          </div>
        ))}
      </div>
    </div>
  );
}
