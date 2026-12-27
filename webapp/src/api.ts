import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { tg } from "./tg";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { "X-Init-Data": tg?.initData ?? "" };
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`/api/v1${path}`, {
    ...init,
    headers,
    body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const d = await res.json();
      msg = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail);
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json();
}

export interface Me {
  user: { id: number; first_name: string; last_name?: string; username?: string; photo_url?: string; lang: Lang };
  limit: number;
  approved_total: number;
  channels: number;
  pending: number;
  is_admin: boolean;
  is_super: boolean;
  gate: { title: string; url: string }[];
  referral: { link: string; count: number; reward: number };
  conf: {
    bot_username: string;
    helper_username: string;
    guide_url: string;
    support_url: string;
    add_channel_url: string;
    add_group_url: string;
  };
}

export type Lang = "uz" | "ru" | "en";

export interface ChannelT {
  id: number;
  title: string;
  username?: string;
  chat_type: string;
  bot_is_admin: boolean;
  bot_can_invite: boolean;
  helper_is_admin: boolean;
  auto_approve: boolean;
  approve_budget: number;
  approved_count: number;
  pending: number;
  last_scan_at?: string;
  scan_error?: string;
  scanning: boolean;
  role: Role;
}

export type Role = "owner" | "manager" | "viewer";

export interface ChannelDetailT extends ChannelT {
  owner_limit: number;
  recent: { first_name?: string; username?: string; status: string; source: string; requested_at: string; processed_at?: string }[];
}

export interface ChannelStatsT {
  series: { date: string; approved: number; requests: number; members: number | null }[];
  members: number | null;
  members_growth: number;
  approved_today: number;
  requests_today: number;
}

export interface EventT {
  id: number; kind: string; count: number; note?: string; actor?: string; actor_username?: string;
  created_at: string; updated_at: string;
}

export interface MemberT { user_id: number; first_name: string; username?: string; role: Role; created_at: string }

export interface Tx {
  id: number;
  delta: number;
  reason: string;
  note?: string;
  channel?: string;
  created_at: string;
}

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });
export const useChannels = () =>
  useQuery({ queryKey: ["channels"], queryFn: () => api<ChannelT[]>("/channels"), refetchInterval: 10_000 });

export function useInvalidate() {
  const qc = useQueryClient();
  return (...keys: string[]) => keys.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}

export function useSetLang() {
  const inv = useInvalidate();
  return useMutation({
    mutationFn: (lang: Lang) => api("/me", { method: "PATCH", json: { lang } }),
    onSuccess: () => inv("me"),
  });
}

export const fmt = (n: number) => n.toLocaleString("ru-RU").replace(/,/g, " ");

export function timeAgo(iso: string | undefined, lang: Lang): string {
  if (!iso) return "—";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  const u = { uz: ["hozir", "daq", "soat", "kun"], ru: ["сейчас", "мин", "ч", "дн"], en: ["now", "min", "h", "d"] }[lang];
  if (s < 60) return u[0];
  if (s < 3600) return `${Math.floor(s / 60)} ${u[1]}`;
  if (s < 86400) return `${Math.floor(s / 3600)} ${u[2]}`;
  return `${Math.floor(s / 86400)} ${u[3]}`;
}
