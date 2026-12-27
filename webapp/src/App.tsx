import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { ApiError, useMe, type Me } from "./api";
import { LangCtx, useT } from "./i18n";
import { Icon } from "./icons";
import Admin from "./pages/Admin";
import ChannelDetail from "./pages/ChannelDetail";
import Channels from "./pages/Channels";
import History from "./pages/History";
import Home from "./pages/Home";
import Profile from "./pages/Profile";
import { openUrl, tg } from "./tg";

const MeCtx = createContext<Me | null>(null);
export const useMeData = () => useContext(MeCtx)!;

const ToastCtx = createContext<(msg: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

function useTelegramBack() {
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => {
    const bb = tg?.BackButton;
    if (!bb) return;
    const root = ["/", "/channels", "/profile"].includes(loc.pathname);
    const go = () => nav(-1);
    if (root) bb.hide();
    else {
      bb.show();
      bb.onClick(go);
    }
    return () => bb.offClick(go);
  }, [loc.pathname, nav]);
}

function Nav() {
  const t = useT();
  return (
    <nav className="nav">
      <NavLink to="/" end>
        <Icon name="home" />
        {t("home")}
      </NavLink>
      <NavLink to="/channels">
        <Icon name="radio" />
        {t("channels")}
      </NavLink>
      <NavLink to="/profile">
        <Icon name="user" />
        {t("profile")}
      </NavLink>
    </nav>
  );
}

function Gate({ me, onCheck, busy }: { me: Me; onCheck: () => void; busy: boolean }) {
  const t = useT();
  return (
    <div className="page" style={{ paddingTop: 40 }}>
      <div className="page-title center">{t("gate_title")}</div>
      <div className="card">
        <p className="muted" style={{ marginBottom: 14 }}>{t("gate_sub")}</p>
        <div className="list">
          {me.gate.map((c) => (
            <button key={c.url} className="btn btn--soft btn--block" onClick={() => openUrl(c.url)}>
              <Icon name="radio" size={18} /> {c.title || c.url}
            </button>
          ))}
          <button className="btn btn--primary btn--block" onClick={onCheck} disabled={busy}>
            <Icon name="check" size={18} /> {t("check")}
          </button>
        </div>
      </div>
    </div>
  );
}

function Fatal({ error, retry }: { error: unknown; retry: () => void }) {
  const t = useT();
  const noAuth = error instanceof ApiError && error.status === 401;
  return (
    <div className="page" style={{ paddingTop: 80 }}>
      <div className="card center">
        <div className="ico" style={{ margin: "0 auto 12px" }}><Icon name="alert" /></div>
        <h2 style={{ fontSize: 18 }}>{noAuth ? t("open_tg") : t("error")}</h2>
        {!noAuth && <p className="muted" style={{ margin: "8px 0 14px" }}>{String((error as Error)?.message ?? "")}</p>}
        <button className="btn btn--primary btn--block" style={{ marginTop: 12 }} onClick={retry}>{t("retry")}</button>
      </div>
    </div>
  );
}

export default function App() {
  const me = useMe();
  const [toast, setToast] = useState("");
  const showToast = useCallback((m: string) => {
    setToast(m);
    window.setTimeout(() => setToast(""), 1800);
  }, []);
  useTelegramBack();
  const lang = me.data?.user.lang ?? "uz";

  let body;
  if (me.isLoading) {
    body = (
      <div className="page">
        <div className="skeleton" style={{ height: 52, marginTop: 6 }} />
        <div className="skeleton" style={{ height: 210 }} />
        <div className="skeleton" style={{ height: 90 }} />
        <div className="skeleton" style={{ height: 120 }} />
      </div>
    );
  } else if (me.error || !me.data) {
    body = <Fatal error={me.error} retry={() => me.refetch()} />;
  } else if (me.data.gate.length) {
    body = <Gate me={me.data} onCheck={() => me.refetch()} busy={me.isFetching} />;
  } else {
    body = (
      <>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/channels" element={<Channels />} />
          <Route path="/channels/:id" element={<ChannelDetail />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/history" element={<History />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="*" element={<Home />} />
        </Routes>
        <Nav />
      </>
    );
  }

  return (
    <LangCtx.Provider value={lang}>
      <MeCtx.Provider value={me.data ?? null}>
        <ToastCtx.Provider value={showToast}>
          <div className="app">
            <div className="backdrop" />
            {body}
            {toast && <div className="toast">{toast}</div>}
          </div>
        </ToastCtx.Provider>
      </MeCtx.Provider>
    </LangCtx.Provider>
  );
}
