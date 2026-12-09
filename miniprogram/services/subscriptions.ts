/** 单次日程订阅与周期订阅。 */

import { request } from "./request";

export interface SubscriptionInfo {
  id: string;
  kind: "event" | "recurring";
  title: string;
  calendar_event_id: string | null;
  rrule: "daily" | "weekly" | null;
  weekdays: number[] | null;
  time_of_day: string | null;
  lead_minutes: number;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
}

export async function fetchSubscriptions(): Promise<SubscriptionInfo[]> {
  return request<SubscriptionInfo[]>("/subscriptions", { method: "GET" });
}

export async function createEventSubscription(
  eventId: string,
  leadMinutes = 10
): Promise<SubscriptionInfo> {
  return request<SubscriptionInfo>("/subscriptions", {
    method: "POST",
    data: {
      kind: "event",
      calendar_event_id: eventId,
      lead_minutes: leadMinutes,
    },
  });
}

export async function createRecurringSubscription(payload: {
  title: string;
  rrule: "daily" | "weekly";
  weekdays: number[];
  time_of_day: string;
}): Promise<SubscriptionInfo> {
  return request<SubscriptionInfo>("/subscriptions", {
    method: "POST",
    data: {
      kind: "recurring",
      title: payload.title,
      rrule: payload.rrule,
      weekdays: payload.weekdays,
      time_of_day: payload.time_of_day,
      lead_minutes: 0,
    },
  });
}

export async function updateSubscription(
  id: string,
  patch: { enabled?: boolean; lead_minutes?: number }
): Promise<SubscriptionInfo> {
  return request<SubscriptionInfo>(`/subscriptions/${id}`, {
    method: "PATCH",
    data: patch,
  });
}

export async function deleteSubscription(id: string): Promise<void> {
  await request<{ message: string }>(`/subscriptions/${id}`, {
    method: "DELETE",
  });
}
