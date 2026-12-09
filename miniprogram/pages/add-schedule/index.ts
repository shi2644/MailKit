/**
 * 添加日程（S19）。
 *
 * 输入一句话 → 调用服务端 schedule-json-extract skill 解析成日程 JSON
 * → 用户逐条确认后保存。skill 无法生成时展示返回的原因。
 */

import { addSchedules, parseScheduleText } from "../../services/schedules";
import type { ParsedScheduleEvent } from "../../services/schedules";
import type { Urgency } from "../../types/models";
import { formatDayLabel } from "../../utils/format";
import { goBack } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";
import { urgencyForDate } from "../../utils/time";

interface DraftSchedule {
  id: string;
  title: string;
  timeLabel: string;
  date: string;
  dateLabel: string;
  startTime: string;
  endTime: string;
  allDay: boolean;
  urgency: Urgency;
  selected: boolean;
}

const EXAMPLE = "下周三下午 3 点和导师开会，之后去健身一小时。";

function composeTimeLabel(startTime: string, endTime: string): string {
  return endTime ? `${startTime} – ${endTime}` : startTime;
}

function toMinutes(time: string): number {
  const [hour, minute] = time.split(":").map(Number);
  return hour * 60 + minute;
}

function addMinutes(time: string, minutes: number): string {
  const total = (toMinutes(time) + minutes) % (24 * 60);
  const hour = Math.floor(total / 60);
  const minute = total % 60;
  return `${hour < 10 ? "0" : ""}${hour}:${minute < 10 ? "0" : ""}${minute}`;
}

/** 保留原时长的修改；异常区间按 1 小时处理。 */
function durationOf(startTime: string, endTime: string): number {
  const duration = toMinutes(endTime) - toMinutes(startTime);
  return duration > 0 ? duration : 60;
}

/** skill 事件 → 页面草稿；日期不合法时丢弃。 */
function toDraft(
  event: ParsedScheduleEvent,
  index: number
): DraftSchedule | null {
  const date = (event.start || "").slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    return null;
  }
  const startTime = event.all_day ? "" : (event.start || "").slice(11, 16);
  const allDay = event.all_day || !startTime;
  let endTime =
    !allDay && event.end && event.end.slice(0, 10) === date
      ? event.end.slice(11, 16)
      : "";
  if (endTime && endTime <= startTime) {
    endTime = "";
  }
  const [year, month, day] = date.split("-").map(Number);
  return {
    id: `skill-${index}`,
    title: event.title,
    timeLabel: allDay ? "全天" : composeTimeLabel(startTime, endTime),
    date,
    dateLabel: formatDayLabel(new Date(year, month - 1, day)),
    startTime,
    endTime,
    allDay,
    urgency: urgencyForDate(date),
    selected: true,
  };
}

Page({
  data: {
    statusBarHeight: 44,
    input: "",
    example: EXAMPLE,
    generating: false,
    generated: false,
    drafts: [] as DraftSchedule[],
    parseReason: "",
    adding: false,
  },

  onLoad(query: { text?: string }) {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    let text = query.text || "";
    try {
      text = decodeURIComponent(text);
    } catch {
      // 保持原始文本
    }
    if (text.trim()) {
      this.setData({ input: text.trim().slice(0, 500) });
    }
  },

  onBack() {
    goBack();
  },

  onExampleTap() {
    this.setData({ input: EXAMPLE });
  },

  onInput(event: { detail: { value: string } }) {
    this.setData({ input: event.detail.value });
  },

  async onGenerate() {
    const text = this.data.input.trim();
    if (!text) {
      wx.showToast({ title: "先描述一下你的安排", icon: "none" });
      return;
    }
    if (this.data.generating) {
      return;
    }

    this.setData({ generating: true, generated: false, parseReason: "" });
    try {
      const result = await parseScheduleText(text);
      const drafts = result.events
        .map((event, index) => toDraft(event, index))
        .filter((item): item is DraftSchedule => item !== null);
      this.setData({
        generating: false,
        generated: true,
        drafts,
        parseReason: result.reason || "",
      });
    } catch (error) {
      const message =
        error instanceof Error && error.message
          ? error.message
          : "日程解析失败，请稍后重试";
      this.setData({
        generating: false,
        generated: true,
        drafts: [],
        parseReason: message,
      });
      wx.showToast({ title: message, icon: "none" });
    }
  },

  onDraftToggle(event: { currentTarget: { dataset: { id: string } } }) {
    const id = event.currentTarget.dataset.id;
    this.setData({
      drafts: this.data.drafts.map((draft) =>
        draft.id === id ? { ...draft, selected: !draft.selected } : draft
      ),
    });
  },

  /** 点击日期/时间选择器时不触发行选中。 */
  onPickerTap() {
    // 仅用于 catchtap 阻止冒泡。
  },

  onDraftDateChange(event: {
    currentTarget: { dataset: { id: string } };
    detail: { value: string };
  }) {
    const id = event.currentTarget.dataset.id;
    const date = event.detail.value;
    const [year, month, day] = date.split("-").map(Number);
    const dateLabel = formatDayLabel(new Date(year, month - 1, day));
    this.setData({
      drafts: this.data.drafts.map((draft) =>
        draft.id === id ? { ...draft, date, dateLabel } : draft
      ),
    });
  },

  onDraftTimeChange(event: {
    currentTarget: { dataset: { id: string } };
    detail: { value: string };
  }) {
    const id = event.currentTarget.dataset.id;
    const startTime = event.detail.value;
    this.setData({
      drafts: this.data.drafts.map((draft) => {
        if (draft.id !== id || draft.allDay) {
          return draft;
        }
        const duration = durationOf(draft.startTime, draft.endTime);
        const endTime = addMinutes(startTime, duration);
        return {
          ...draft,
          startTime,
          endTime,
          timeLabel: composeTimeLabel(startTime, endTime),
        };
      }),
    });
  },

  async onAddAll() {
    const selected = this.data.drafts.filter((draft) => draft.selected);
    if (selected.length === 0 || this.data.adding) {
      return;
    }

    this.setData({ adding: true });
    try {
      await addSchedules(
        selected.map((draft) => ({
          title: draft.title,
          timeLabel: draft.timeLabel,
          urgency: draft.urgency,
          date: draft.date,
          allDay: draft.allDay,
        }))
      );
      wx.showToast({ title: "已添加到日程", icon: "success" });
      setTimeout(() => {
        wx.navigateBack({ delta: 1 });
      }, 600);
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "添加失败，请检查网络后重试",
        icon: "none",
      });
    } finally {
      this.setData({ adding: false });
    }
  },
});
