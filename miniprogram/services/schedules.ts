/**
 * 日程领域服务：服务端持久化 + 本地缓存。
 *
 * 服务端 /schedules（calendar_events 表）是唯一数据源；
 * 页面、日历圆点、系统日历导入与订阅快照都基于同一份缓存，
 * 任何写操作成功后立即刷新订阅快照。
 */

import type { ScheduleItem, Urgency } from "../types/models";
import { toDateKey } from "../utils/format";
import { parseTimeLabel, toTimestamp } from "../utils/time";
import { pushScheduleSnapshot } from "./calendarSync";
import { request } from "./request";
import { getCachedSchedules, setCachedSchedules } from "./scheduleCache";

/** 服务端返回的一条日程。 */
interface ApiSchedule {
  id: string;
  title: string;
  start: number;
  end: number;
  all_day: boolean;
  urgency: string;
  status: string;
  done: boolean;
  source: string;
  source_email_id: string | null;
  notes: string | null;
  reminders: number[] | null;
  completed_at: string | null;
  kind?: string;
  location?: string | null;
}

interface ScheduleListResponse {
  items: ApiSchedule[];
}

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/** 秒级时间戳 → 本地日期键 yyyy-mm-dd。 */
function dateKeyOf(timestamp: number): string {
  return toDateKey(new Date(timestamp * 1000));
}

/** 秒级时间戳 → HH:mm（本地时区）。 */
function timeOf(timestamp: number): string {
  const date = new Date(timestamp * 1000);
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** 服务端历史紧急度取值归一化到客户端的 urgent / soon / week。 */
function normalizeUrgency(value: string): Urgency {
  if (value === "urgent" || value === "today") {
    return "urgent";
  }
  if (value === "soon") {
    return "soon";
  }
  return "week";
}

function fromApi(item: ApiSchedule): ScheduleItem {
  const start = Number(item.start) || 0;
  const end = Number(item.end) || 0;
  const startLabel = timeOf(start);
  const endLabel = end > start ? timeOf(end) : "";
  const sourceType = item.source === "email" ? "email" : "manual";
  return {
    id: item.id,
    title: item.title,
    timeLabel: item.all_day
      ? "全天"
      : endLabel
        ? `${startLabel} – ${endLabel}`
        : startLabel,
    source: sourceType === "email" ? "来自邮件" : "自定义添加",
    sourceType,
    emailId: item.source_email_id || undefined,
    urgency: normalizeUrgency(item.urgency),
    done: Boolean(item.done),
    completedAt: item.completed_at
      ? Math.floor(new Date(item.completed_at).getTime() / 1000)
      : undefined,
    kind: item.kind || "notice",
    location: item.location || undefined,
    notes: item.notes || undefined,
    date: dateKeyOf(start),
    start,
    end: end > start ? end : start + 30 * 60,
  };
}

/** 按开始时间升序；缺少时间戳时退回日期 + 展示时间。 */
function sortSchedules(items: ScheduleItem[]): ScheduleItem[] {
  return items.slice().sort((left, right) => {
    if (left.start && right.start) {
      return left.start - right.start;
    }
    return `${left.date} ${left.timeLabel}`.localeCompare(
      `${right.date} ${right.timeLabel}`
    );
  });
}

let inflight: Promise<ScheduleItem[]> | null = null;

/** 从服务端拉取全部日程并写入缓存；失败时退回本地缓存。 */
export async function refreshSchedules(): Promise<ScheduleItem[]> {
  if (inflight) {
    return inflight;
  }
  inflight = (async () => {
    try {
      const response = await request<ScheduleListResponse>("/schedules");
      const items = sortSchedules(response.items.map(fromApi));
      setCachedSchedules(items);
      return items;
    } catch (error) {
      const cached = getCachedSchedules();
      if (cached.length > 0) {
        return cached;
      }
      throw error;
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

/** 获取全部日程：优先用缓存，首次（无缓存）才回源。 */
export async function fetchAllSchedules(): Promise<ScheduleItem[]> {
  const cached = getCachedSchedules();
  if (cached.length > 0) {
    return cached;
  }
  try {
    return await refreshSchedules();
  } catch {
    return cached;
  }
}

/** 切换完成状态；成功后刷新缓存与订阅快照。 */
export async function toggleScheduleDone(scheduleId: string): Promise<boolean> {
  const items = getCachedSchedules();
  const target = items.find((item) => item.id === scheduleId);
  if (!target) {
    throw new Error("日程不存在，请下拉刷新");
  }
  const done = !target.done;
  const updated = await request<ApiSchedule>(`/schedules/${scheduleId}`, {
    method: "PATCH",
    data: { done },
  });
  setCachedSchedules(
    sortSchedules(
      items.map((item) => (item.id === scheduleId ? fromApi(updated) : item))
    )
  );
  void pushScheduleSnapshot();
  return done;
}

/** 添加日程时提交的单条数据。 */
export interface ScheduleDraftInput {
  title: string;
  timeLabel: string;
  urgency: Urgency;
  date: string;
  /** 来源：邮件详情里的时间节点写 email，添加日程页写 manual。 */
  source?: "email" | "manual";
  sourceEmailId?: string;
  /** 全天日程：只使用 date（可到 endDate），时间为本地 00:00–次日 00:00。 */
  allDay?: boolean;
  /** 全天日程的结束日期（含当天）；缺省与 date 相同。 */
  endDate?: string;
  /** 日程类型：exam/payment/academic/assignment/competition/activity/outdoor/notice。 */
  kind?: string;
  /** 地点。 */
  location?: string;
  /** 备注（完整摘要等）。 */
  notes?: string;
}

/** schedule-json-extract skill 返回的单条日程。 */
export interface ParsedScheduleEvent {
  title: string;
  start: string;
  end: string | null;
  all_day: boolean;
  location: string | null;
  description: string | null;
  timezone: string;
}

export interface ScheduleParseResult {
  events: ParsedScheduleEvent[];
  reason: string | null;
}

/** 调用服务端日程 skill，把自然语言解析成日程 JSON。 */
export async function parseScheduleText(
  text: string
): Promise<ScheduleParseResult> {
  return request<ScheduleParseResult>("/schedules/parse", {
    method: "POST",
    data: { text },
  });
}

/** 批量添加日程（来自「添加日程」页）。 */
export async function addSchedules(
  items: ScheduleDraftInput[]
): Promise<ScheduleItem[]> {
  const payload = items.map((item) => {
    let start: number;
    let end: number;
    if (item.allDay) {
      const endDate = item.endDate || item.date;
      if (endDate < item.date) {
        throw new Error("全天日程的结束日期不能早于开始日期");
      }
      start = toTimestamp(item.date, "00:00");
      end = toTimestamp(endDate, "00:00") + 24 * 60 * 60;
    } else {
      const parsed = parseTimeLabel(item.timeLabel);
      if (!parsed) {
        throw new Error(`「${item.title}」的时间格式不正确`);
      }
      const endDate = item.endDate || item.date;
      if (endDate < item.date) {
        throw new Error("结束日期不能早于开始日期");
      }
      start = toTimestamp(item.date, parsed.start);
      end = parsed.end
        ? toTimestamp(endDate, parsed.end)
        : start + 30 * 60;
    }
    if (end <= start) {
      throw new Error("结束时间必须晚于开始时间");
    }
    return {
      title: item.title,
      start,
      end,
      all_day: Boolean(item.allDay),
      urgency: item.urgency,
      source: item.source ?? "manual",
      source_email_id: item.sourceEmailId ?? null,
      kind: item.kind ?? "notice",
      location: item.location ?? null,
      notes: item.notes ?? null,
    };
  });

  const response = await request<ScheduleListResponse>("/schedules", {
    method: "POST",
    data: { items: payload },
  });
  const created = response.items.map(fromApi);
  setCachedSchedules(sortSchedules([...getCachedSchedules(), ...created]));
  void pushScheduleSnapshot();
  return created;
}

/** 删除日程。 */
export async function deleteSchedule(scheduleId: string): Promise<void> {
  await request<{ message: string }>(`/schedules/${scheduleId}`, {
    method: "DELETE",
  });
  setCachedSchedules(
    getCachedSchedules().filter((item) => item.id !== scheduleId)
  );
  void pushScheduleSnapshot();
}

/** 今天的日期键。 */
export function todayKey(): string {
  return toDateKey(new Date());
}
