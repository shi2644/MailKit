/** 站内通知列表。 */

import { request } from "./request";

export interface NotificationInfo {
  id: string;
  type: string;
  title: string;
  body: string;
  deeplink: string | null;
  scheduled_at: string | null;
  sent_at: string | null;
  status: string;
}

export async function fetchNotifications(): Promise<NotificationInfo[]> {
  return request<NotificationInfo[]>("/notifications", { method: "GET" });
}
