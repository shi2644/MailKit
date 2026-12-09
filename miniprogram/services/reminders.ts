/** 服务端提醒偏好：早晚报时间与分级提前量。 */

import { request } from "./request";

export interface ReminderLeadsInfo {
  urgent: number[];
  important: number[];
  normal: number[];
}

export interface ReminderSettingsInfo {
  enabled: boolean;
  morning: string;
  evening: string;
  leads: ReminderLeadsInfo;
}

export async function fetchReminderSettings(): Promise<ReminderSettingsInfo> {
  return request<ReminderSettingsInfo>("/reminders/settings", { method: "GET" });
}

export async function saveReminderSettings(
  settings: ReminderSettingsInfo
): Promise<ReminderSettingsInfo> {
  return request<ReminderSettingsInfo>("/reminders/settings", {
    method: "PUT",
    data: settings as unknown as Record<string, unknown>,
  });
}
