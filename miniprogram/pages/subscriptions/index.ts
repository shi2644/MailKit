/**
 * 订阅与提醒。
 *
 * 上半部分：未来 7 天定时事件，可逐个开启/关闭单次提醒。
 * 下半部分：周期提醒（每天/每周），可新增和开关。
 */

import { ApiError } from "../../services/request";
import { refreshSchedules } from "../../services/schedules";
import {
  createEventSubscription,
  createRecurringSubscription,
  deleteSubscription,
  fetchSubscriptions,
  updateSubscription,
} from "../../services/subscriptions";
import type { SubscriptionInfo } from "../../services/subscriptions";
import type { ScheduleItem } from "../../types/models";
import { clearTokens } from "../../utils/storage";

interface EventRow {
  id: string;
  title: string;
  date: string;
  timeLabel: string;
  start: number;
  subscribed: boolean;
  subscriptionId: string;
}

const WEEKDAY_LABELS = ["一", "二", "三", "四", "五", "六", "日"];

function todayKey(): string {
  const now = new Date();
  const month = `${now.getMonth() + 1}`.padStart(2, "0");
  const day = `${now.getDate()}`.padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

Page({
  data: {
    loading: true,
    error: "",
    events: [] as EventRow[],
    recurring: [] as Array<SubscriptionInfo & { repeatLabel: string }>,
    title: "",
    time: "09:00",
    repeatIndex: 0,
    repeatOptions: ["每天", "每周"],
    weekdayLabels: WEEKDAY_LABELS,
    weekdayIndex: 0,
    weekdayOptions: WEEKDAY_LABELS.map((label, index) => `周${label}`),
    adding: false,
  },

  onShow() {
    this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const [schedules, subscriptions] = await Promise.all([
        refreshSchedules(),
        fetchSubscriptions(),
      ]);
      const today = todayKey();
      const eventSubs = new Map(
        subscriptions
          .filter((item) => item.kind === "event" && item.calendar_event_id)
          .map((item) => [item.calendar_event_id as string, item])
      );
      const events = schedules
        .filter((item) => !item.done && item.date >= today)
        .slice(0, 30)
        .map((item: ScheduleItem) => {
          const sub = eventSubs.get(item.id);
          return {
            id: item.id,
            title: item.title,
            date: item.date.slice(5),
            timeLabel: item.timeLabel,
            start: item.start || 0,
            subscribed: Boolean(sub?.enabled),
            subscriptionId: sub?.id || "",
          };
        });
      const recurring = subscriptions
        .filter((item) => item.kind === "recurring")
        .map((item) => ({
          ...item,
          repeatLabel: this.repeatLabel(item),
        }));
      this.setData({ events, recurring });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ error: "订阅加载失败，请重试" });
    } finally {
      this.setData({ loading: false });
    }
  },

  repeatLabel(item: SubscriptionInfo): string {
    const time = item.time_of_day || "09:00";
    if (item.rrule === "weekly") {
      const days = (item.weekdays || [])
        .map((day) => WEEKDAY_LABELS[day - 1] || "")
        .filter(Boolean)
        .join("、");
      return `每周${days || "一"} ${time}`;
    }
    return `每天 ${time}`;
  },

  async onToggleEvent(event: { currentTarget: { dataset: { index: number } } }) {
    const index = Number(event.currentTarget.dataset.index);
    const row = this.data.events[index];
    if (!row) {
      return;
    }
    try {
      if (row.subscribed && row.subscriptionId) {
        await updateSubscription(row.subscriptionId, { enabled: false });
      } else if (row.subscriptionId) {
        await updateSubscription(row.subscriptionId, { enabled: true });
      } else {
        const sub = await createEventSubscription(row.id, 10);
        row.subscriptionId = sub.id;
      }
      const events = this.data.events.slice();
      events[index] = { ...row, subscribed: !row.subscribed };
      this.setData({ events });
    } catch {
      wx.showToast({ title: "操作失败，请重试", icon: "none" });
    }
  },

  async onToggleRecurring(
    event: { currentTarget: { dataset: { index: number } } }
  ) {
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.recurring[index];
    if (!item) {
      return;
    }
    try {
      await updateSubscription(item.id, { enabled: !item.enabled });
      const recurring = this.data.recurring.slice();
      recurring[index] = { ...item, enabled: !item.enabled };
      this.setData({ recurring });
    } catch {
      wx.showToast({ title: "操作失败，请重试", icon: "none" });
    }
  },

  async onDeleteRecurring(
    event: { currentTarget: { dataset: { index: number } } }
  ) {
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.recurring[index];
    if (!item) {
      return;
    }
    const confirmed = await new Promise<boolean>((resolve) => {
      wx.showModal({
        title: "删除订阅",
        content: `删除「${item.title}」？`,
        success: (result) => resolve(result.confirm),
        fail: () => resolve(false),
      });
    });
    if (!confirmed) {
      return;
    }
    try {
      await deleteSubscription(item.id);
      this.setData({
        recurring: this.data.recurring.filter((_, idx) => idx !== index),
      });
    } catch {
      wx.showToast({ title: "删除失败", icon: "none" });
    }
  },

  onTitleInput(event: { detail: { value: string } }) {
    this.setData({ title: event.detail.value });
  },

  onTimeChange(event: { detail: { value: string } }) {
    this.setData({ time: event.detail.value });
  },

  onRepeatChange(event: { detail: { value: string } }) {
    this.setData({ repeatIndex: Number(event.detail.value) });
  },

  onWeekdayChange(event: { detail: { value: string } }) {
    this.setData({ weekdayIndex: Number(event.detail.value) });
  },

  async onAddRecurring() {
    if (this.data.adding) {
      return;
    }
    const title = this.data.title.trim();
    if (!title) {
      wx.showToast({ title: "请输入提醒内容", icon: "none" });
      return;
    }
    const weekly = this.data.repeatIndex === 1;
    this.setData({ adding: true });
    try {
      await createRecurringSubscription({
        title,
        rrule: weekly ? "weekly" : "daily",
        weekdays: [this.data.weekdayIndex + 1],
        time_of_day: this.data.time,
      });
      this.setData({ title: "" });
      await this.load();
      wx.showToast({ title: "已添加", icon: "success" });
    } catch {
      wx.showToast({ title: "添加失败，请重试", icon: "none" });
    } finally {
      this.setData({ adding: false });
    }
  },
});
