/**
 * 日历订阅服务：把日程快照上传到服务端，返回系统日历订阅地址。
 *
 * 用户只在系统日历里订阅一次，之后日程变化自动同步，无需重复导入。
 */

import { request } from "./request";

/** 订阅源中的一条日程。 */
export interface CalendarFeedEvent {
  uid: string;
  title: string;
  start: number;
  end: number;
  description: string;
  kind?: string;
  location?: string;
  /** 多条提醒：提前分钟数列表，空数组表示不提醒。 */
  alarms: number[];
}

interface CalendarFeedResponse {
  url: string;
  token: string;
}

/** 上传日程快照，返回订阅地址。 */
export async function syncCalendarFeed(
  events: CalendarFeedEvent[]
): Promise<string> {
  const response = await request<CalendarFeedResponse>("/calendar/feed", {
    method: "POST",
    data: { events },
  });
  return response.url;
}
