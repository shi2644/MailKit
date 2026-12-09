/**
 * 登录令牌与用户信息本地存储。
 *
 * 只存短期访问令牌、刷新令牌与展示用用户信息，不存邮件内容或其他敏感数据。
 */

import type { UserInfo } from "../types/api";

const ACCESS_TOKEN_KEY = "cove_access_token";
const REFRESH_TOKEN_KEY = "cove_refresh_token";
const USER_KEY = "cove_user";
const CALENDAR_SUBSCRIBED_KEY = "mailcue_calendar_subscribed";
const REMINDER_SETTINGS_KEY = "mailcue_reminder_settings";
const CHAT_SESSION_KEY = "mailkit_chat_session_id";

/** 提醒偏好：可多选提前分钟数与是否重要日程提前一天提醒。 */
export interface ReminderSettings {
  /** 多选提醒分钟数；兼容旧版时首项也写入 lead。 */
  leads: number[];
  /** 兼容旧字段：固定取 leads 首项。 */
  lead: number;
  dayBefore: boolean;
}

const DEFAULT_REMINDER_SETTINGS: ReminderSettings = {
  leads: [10],
  lead: 10,
  dayBefore: true,
};

/** 保存令牌。 */
export function saveTokens(accessToken: string, refreshToken: string): void {
  wx.setStorageSync(ACCESS_TOKEN_KEY, accessToken);
  wx.setStorageSync(REFRESH_TOKEN_KEY, refreshToken);
}

/** 保存展示用用户信息。 */
export function saveUser(user: UserInfo): void {
  wx.setStorageSync(USER_KEY, JSON.stringify(user));
}

/** 读取用户信息；不存在时返回 null。 */
export function getUser(): UserInfo | null {
  const raw = wx.getStorageSync(USER_KEY);
  if (typeof raw !== "string" || !raw) {
    return null;
  }
  try {
    return JSON.parse(raw) as UserInfo;
  } catch {
    return null;
  }
}

/** 读取访问令牌；不存在时返回空字符串。 */
export function getAccessToken(): string {
  const value = wx.getStorageSync(ACCESS_TOKEN_KEY);
  return typeof value === "string" ? value : "";
}

/** 读取刷新令牌；不存在时返回空字符串。 */
export function getRefreshToken(): string {
  const value = wx.getStorageSync(REFRESH_TOKEN_KEY);
  return typeof value === "string" ? value : "";
}

/** 是否已有登录令牌。 */
export function hasTokens(): boolean {
  return Boolean(getAccessToken() && getRefreshToken());
}

/** 是否已在系统日历中订阅日程。 */
export function isCalendarSubscribed(): boolean {
  return Boolean(wx.getStorageSync(CALENDAR_SUBSCRIBED_KEY));
}

/** 记录系统日历订阅状态。 */
export function setCalendarSubscribed(subscribed: boolean): void {
  if (subscribed) {
    wx.setStorageSync(CALENDAR_SUBSCRIBED_KEY, "1");
    return;
  }
  wx.removeStorageSync(CALENDAR_SUBSCRIBED_KEY);
}

/** 读取提醒偏好。 */
export function getReminderSettings(): ReminderSettings {
  const raw = wx.getStorageSync(REMINDER_SETTINGS_KEY);
  if (typeof raw !== "string" || !raw) {
    return DEFAULT_REMINDER_SETTINGS;
  }
  try {
    const parsed = JSON.parse(raw) as Partial<ReminderSettings>;
    const rawLeads = Array.isArray(parsed.leads) ? parsed.leads : [];
    const legacyLead =
      typeof parsed.lead === "number" && parsed.lead > 0 ? parsed.lead : 10;
    const leads = rawLeads
      .filter((value): value is number => typeof value === "number" && value > 0)
      .slice(0, 8);
    const normalized = leads.length > 0 ? leads : [legacyLead];
    return {
      leads: normalized,
      lead: normalized[0],
      dayBefore:
        typeof parsed.dayBefore === "boolean"
          ? parsed.dayBefore
          : DEFAULT_REMINDER_SETTINGS.dayBefore,
    };
  } catch {
    return DEFAULT_REMINDER_SETTINGS;
  }
}

/** 保存提醒偏好。 */
export function setReminderSettings(settings: ReminderSettings): void {
  wx.setStorageSync(REMINDER_SETTINGS_KEY, JSON.stringify(settings));
}

/** 读取聊天会话 ID；不存在时返回空字符串。 */
export function getChatSessionId(): string {
  const value = wx.getStorageSync(CHAT_SESSION_KEY);
  return typeof value === "string" ? value : "";
}

/** 保存聊天会话 ID，供服务端加载最近上下文。 */
export function saveChatSessionId(sessionId: string): void {
  if (!sessionId) {
    wx.removeStorageSync(CHAT_SESSION_KEY);
    return;
  }
  wx.setStorageSync(CHAT_SESSION_KEY, sessionId);
}

/** 清除本地令牌与用户信息。 */
export function clearTokens(): void {
  wx.removeStorageSync(ACCESS_TOKEN_KEY);
  wx.removeStorageSync(REFRESH_TOKEN_KEY);
  wx.removeStorageSync(USER_KEY);
  wx.removeStorageSync(CHAT_SESSION_KEY);
}
