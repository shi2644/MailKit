/**
 * 日程快照同步：把本地日程上传为订阅源，供系统日历自动拉取。
 *
 * 服务端日程库是数据源，快照只是订阅用的投影：
 * 任何日程变化（新增、完成、删除）后调用一次，订阅日历据此自动更新。
 */

import type { ScheduleItem } from "../types/models";
import { getReminderSettings } from "../utils/storage";
import { parseTimeLabel, toTimestamp } from "../utils/time";
import type { CalendarFeedEvent } from "./calendarFeed";
import { syncCalendarFeed } from "./calendarFeed";
import { getCachedSchedules } from "./scheduleCache";

function toFeedEvent(item: ScheduleItem): CalendarFeedEvent | null {
  let start: number;
  let end: number;
  if (item.start && item.start > 0) {
    // 服务端时间戳最准确，直接使用。
    start = item.start;
    end = item.end && item.end > start ? item.end : start + 30 * 60;
  } else {
    const parsed = parseTimeLabel(item.timeLabel);
    if (!parsed) {
      return null;
    }
    start = toTimestamp(item.date, parsed.start);
    end = parsed.end
      ? toTimestamp(item.date, parsed.end)
      : start + 30 * 60;
  }

  const settings = getReminderSettings();
  const alarms: number[] = [];
  // 重要日程额外提前一天提醒。
  if (item.urgency === "urgent" && settings.dayBefore) {
    alarms.push(1440);
  }
  (settings.leads || [settings.lead]).forEach((minutes) => {
    if (minutes > 0 && !alarms.includes(minutes)) {
      alarms.push(minutes);
    }
  });
  return {
    uid: item.id,
    title: item.title,
    start,
    end,
    description:
      (item.notes ? `${item.notes}\n\n` : "") +
      `${item.source} · 由 MailKit 同步`,
    kind: item.kind || "notice",
    location: item.location,
    alarms,
  };
}

/** 当前未完成日程的订阅快照。 */
export function buildScheduleSnapshot(): CalendarFeedEvent[] {
  return getCachedSchedules()
    .filter((item) => !item.done)
    .map(toFeedEvent)
    .filter((event): event is CalendarFeedEvent => event !== null);
}

/** 上传最新快照；失败时不打断业务流程。 */
let feedTimer = 0;
export function pushScheduleSnapshot(): Promise<string | null> {
  if (feedTimer) {
    clearTimeout(feedTimer);
  }
  return new Promise<string | null>((resolve) => {
    feedTimer = setTimeout(() => {
      feedTimer = 0;
      syncCalendarFeed(buildScheduleSnapshot())
        .then(resolve)
        .catch(() => resolve(null));
    }, 600) as unknown as number;
  });
}
