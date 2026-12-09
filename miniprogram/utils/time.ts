/**
 * 日程时间解析与紧急度（纯函数，供页面与领域服务共用）。
 */

import type { ScheduleItem, Urgency } from "../types/models";
import { toDateKey } from "./format";

/** 解析 "09:30 – 10:30" / "14:00" 这类展示时间。 */
export function parseTimeLabel(
  timeLabel: string
): { start: string; end: string } | null {
  const parts = timeLabel
    .replace(/[—–]/g, "-")
    .split("-")
    .map((part) => part.trim())
    .filter(Boolean);
  const valid = (value: string) => /^\d{1,2}:\d{2}$/.test(value);
  if (parts.length === 0 || !valid(parts[0])) {
    return null;
  }
  return {
    start: parts[0],
    end: parts.length > 1 && valid(parts[1]) ? parts[1] : "",
  };
}

/** 本地时区的 "yyyy-mm-dd" + "HH:mm" → 秒级时间戳。 */
export function toTimestamp(date: string, time: string): number {
  const [year, month, day] = date.split("-").map(Number);
  const [hour, minute] = time.split(":").map(Number);
  return Math.floor(
    new Date(year, month - 1, day, hour, minute).getTime() / 1000
  );
}

/** 日程结束时间（秒）；优先用服务端 end，缺失时按开始时间 +30 分钟兜底。 */
export function scheduleEndTimestamp(item: ScheduleItem): number {
  if (item.end && item.end > 0) {
    return item.end;
  }
  if (item.start && item.start > 0) {
    return item.start + 30 * 60;
  }
  const parsed = parseTimeLabel(item.timeLabel);
  if (!parsed) {
    return 0;
  }
  const start = toTimestamp(item.date, parsed.start);
  return parsed.end
    ? toTimestamp(item.date, parsed.end)
    : start + 30 * 60;
}

/** 日程是否已经结束；今天早些时候的日程也算过期，进行中的日程不算。 */
export function isSchedulePast(
  item: ScheduleItem,
  now = Math.floor(Date.now() / 1000)
): boolean {
  const end = scheduleEndTimestamp(item);
  if (end > 0) {
    return end <= now;
  }
  return item.date < toDateKey(new Date(now * 1000));
}

/** 按日期距离计算紧急度。 */
export function urgencyForDate(date: string): Urgency {
  const [year, month, day] = date.split("-").map(Number);
  if (!year || !month || !day) {
    return "week";
  }
  const start = new Date(year, month - 1, day);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((start.getTime() - today.getTime()) / 86400000);
  if (days <= 1) {
    return "urgent";
  }
  if (days <= 7) {
    return "soon";
  }
  return "week";
}
