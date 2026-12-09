/**
 * 完成时间线：按月展示已完成日程，给出完成报告。
 */

import * as authService from "../../services/auth";
import { fetchAllSchedules } from "../../services/schedules";
import type { ScheduleItem } from "../../types/models";
import { getStatusBarHeight } from "../../utils/system";

interface MonthGroup {
  key: string;
  label: string;
  count: number;
  items: ScheduleItem[];
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    error: "",
    total: 0,
    months: [] as MonthGroup[],
    bestMonth: "",
  },

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    void this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const all = await fetchAllSchedules();
      const done = all
        .filter((item) => item.done)
        .sort((left, right) => {
          const lt = left.completedAt || 0;
          const rt = right.completedAt || 0;
          return rt - lt;
        });
      const buckets = new Map<string, ScheduleItem[]>();
      for (const item of done) {
        const base = item.completedAt
          ? new Date(item.completedAt * 1000)
          : new Date(`${item.date}T12:00:00`);
        const key = `${base.getFullYear()}-${String(
          base.getMonth() + 1
        ).padStart(2, "0")}`;
        const list = buckets.get(key) || [];
        list.push(item);
        buckets.set(key, list);
      }
      const months: MonthGroup[] = Array.from(buckets.entries())
        .sort(([left], [right]) => right.localeCompare(left))
        .map(([key, items]) => {
          const [year, month] = key.split("-");
          return {
            key,
            label: `${year} 年 ${Number(month)} 月`,
            count: items.length,
            items,
          };
        });
      const best =
        months.length > 0
          ? months.reduce((max, item) => (item.count > max.count ? item : max))
              .label
          : "";
      this.setData({
        total: done.length,
        months,
        bestMonth: best,
      });
    } catch {
      this.setData({ error: "时间线加载失败，请重试" });
    } finally {
      this.setData({ loading: false });
      wx.stopPullDownRefresh();
    }
  },

  onBack() {
    wx.navigateBack({ delta: 1 });
  },

  async onPullDownRefresh() {
    await this.load();
  },
});
