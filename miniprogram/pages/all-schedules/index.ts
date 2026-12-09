/**
 * 全部日程：独立搜索、状态筛选与排序。
 */

import * as authService from "../../services/auth";
import {
  fetchAllSchedules,
  toggleScheduleDone,
  todayKey,
} from "../../services/schedules";
import type { ScheduleItem } from "../../types/models";
import { getStatusBarHeight } from "../../utils/system";
import { isSchedulePast } from "../../utils/time";

type StatusFilter = "all" | "pending" | "completed" | "expired";
type SortMode = "soon" | "late";

const STATUS_OPTIONS: Array<{ key: StatusFilter; label: string }> = [
  { key: "all", label: "全部" },
  { key: "pending", label: "待办" },
  { key: "completed", label: "已完成" },
  { key: "expired", label: "已过期" },
];

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    error: "",
    keyword: "",
    statusFilter: "all" as StatusFilter,
    sort: "soon" as SortMode,
    statusOptions: STATUS_OPTIONS,
    schedules: [] as Array<ScheduleItem & { expired: boolean }>,
    total: 0,
    resultCount: 0,
    today: "",
    kindLabels: {
      exam: "考试",
      payment: "缴费",
      academic: "学籍",
      assignment: "作业",
      competition: "比赛",
      activity: "活动",
      outdoor: "户外",
      notice: "通知",
    } as Record<string, string>,
  },

  allSchedules: [] as ScheduleItem[],
  searchTimer: 0,
  minuteTimer: 0,

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight(), today: todayKey() });
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    void this.load();
  },

  onShow() {
    this.startMinuteTimer();
  },

  onHide() {
    this.stopMinuteTimer();
  },

  onUnload() {
    this.stopMinuteTimer();
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
  },

  startMinuteTimer() {
    if (this.minuteTimer) {
      return;
    }
    this.minuteTimer = setInterval(() => {
      this.applyFilters();
    }, 60 * 1000) as unknown as number;
  },

  stopMinuteTimer() {
    if (!this.minuteTimer) {
      return;
    }
    clearInterval(this.minuteTimer);
    this.minuteTimer = 0;
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      this.allSchedules = await fetchAllSchedules();
      this.setData({ total: this.allSchedules.length });
      this.applyFilters();
    } catch {
      this.setData({ error: "日程加载失败，请重试" });
    } finally {
      this.setData({ loading: false });
      wx.stopPullDownRefresh();
    }
  },

  onKeywordInput(event: { detail: { value: string } }) {
    this.setData({ keyword: event.detail.value });
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => this.applyFilters(), 180) as unknown as number;
  },

  onStatusTap(event: { currentTarget: { dataset: { key: StatusFilter } } }) {
    this.setData({ statusFilter: event.currentTarget.dataset.key });
    this.applyFilters();
  },

  onSortTap(event: { currentTarget: { dataset: { key: SortMode } } }) {
    this.setData({ sort: event.currentTarget.dataset.key });
    this.applyFilters();
  },

  matchStatus(item: ScheduleItem): boolean {
    const filter = this.data.statusFilter;
    if (filter === "all") {
      return true;
    }
    if (filter === "completed") {
      return item.done;
    }
    const past = isSchedulePast(item);
    if (filter === "expired") {
      return !item.done && past;
    }
    return !item.done && !past;
  },

  applyFilters() {
    const keyword = this.data.keyword.trim().toLowerCase();
    const filtered = this.allSchedules.filter((item) => {
      if (!this.matchStatus(item)) {
        return false;
      }
      if (!keyword) {
        return true;
      }
      return `${item.title} ${item.source}`.toLowerCase().includes(keyword);
    });
    const sorted = filtered.slice();
    sorted.sort((left, right) => {
      const leftTime = left.start || 0;
      const rightTime = right.start || 0;
      return this.data.sort === "late"
        ? rightTime - leftTime
        : leftTime - rightTime;
    });
    const rows = sorted.map((item) => ({
      ...item,
      expired: !item.done && isSchedulePast(item),
    }));
    this.setData({ schedules: rows, resultCount: rows.length });
  },

  async onToggleDone(event: {
    currentTarget: { dataset: { id: string } };
  }) {
    const id = event.currentTarget.dataset.id;
    try {
      await toggleScheduleDone(id);
      await this.load();
    } catch {
      wx.showToast({ title: "更新失败，请重试", icon: "none" });
    }
  },

  onBack() {
    wx.navigateBack({ delta: 1 });
  },

  async onPullDownRefresh() {
    await this.load();
  },
});
