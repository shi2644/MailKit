/**
 * 全部邮件：独立搜索与筛选页。
 *
 * 支持多关键词（空格分隔）、按时间范围、按状态筛选，以及最新/最早/发件人排序。
 */

import * as authService from "../../services/auth";
import { fetchInbox } from "../../services/emails";
import { ApiError } from "../../services/request";
import type { EmailRecord } from "../../types/models";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens } from "../../utils/storage";

type TimeRange = "all" | "today" | "7d" | "30d";
type SortMode = "newest" | "oldest" | "sender";
type StatusFilter =
  | "all"
  | "pending"
  | "archived"
  | "completed"
  | "not_interested";

const TIME_OPTIONS: Array<{ key: TimeRange; label: string }> = [
  { key: "all", label: "全部时间" },
  { key: "today", label: "今天" },
  { key: "7d", label: "近 7 天" },
  { key: "30d", label: "近 30 天" },
];

const STATUS_OPTIONS: Array<{ key: StatusFilter; label: string }> = [
  { key: "all", label: "全部状态" },
  { key: "pending", label: "待处理" },
  { key: "archived", label: "已归档" },
  { key: "completed", label: "已完成" },
  { key: "not_interested", label: "不感兴趣" },
];

const SORT_OPTIONS: Array<{ key: SortMode; label: string }> = [
  { key: "newest", label: "最新优先" },
  { key: "oldest", label: "最早优先" },
  { key: "sender", label: "按发件人" },
];

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    error: "",
    keyword: "",
    timeRange: "all" as TimeRange,
    statusFilter: "all" as StatusFilter,
    sort: "newest" as SortMode,
    timeOptions: TIME_OPTIONS,
    statusOptions: STATUS_OPTIONS,
    sortOptions: SORT_OPTIONS,
    emails: [] as EmailRecord[],
    total: 0,
    resultCount: 0,
    visibleLimit: 40,
    hasMore: false,
  },

  allEmails: [] as EmailRecord[],
  searchTimer: 0,

  onLoad(query: { status?: string }) {
    const status = (query.status || "all") as StatusFilter;
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      statusFilter:
        status === "not_interested"
          ? status
          : status === "pending" ||
              status === "archived" ||
              status === "completed"
            ? status
            : "all",
    });
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    void this.load();
  },

  onUnload() {
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const data = await fetchInbox("all");
      this.allEmails = data.emails;
      this.setData({ total: data.allCount });
      this.applyFilters();
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ error: "邮件加载失败，请重试" });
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

  onTimeTap(event: { currentTarget: { dataset: { key: TimeRange } } }) {
    this.setData({ timeRange: event.currentTarget.dataset.key });
    this.applyFilters();
  },

  onStatusTap(event: { currentTarget: { dataset: { key: StatusFilter } } }) {
    this.setData({ statusFilter: event.currentTarget.dataset.key });
    this.applyFilters();
  },

  onSortTap(event: { currentTarget: { dataset: { key: SortMode } } }) {
    this.setData({ sort: event.currentTarget.dataset.key });
    this.applyFilters();
  },

  /** 多关键词全部命中；字段覆盖发件人、标题、摘要与 AI 结论。 */
  matches(email: EmailRecord, tokens: string[]): boolean {
    if (tokens.length === 0) {
      return true;
    }
    const haystack = [
      email.sender,
      email.senderAddress,
      email.subject,
      email.snippet,
      email.analysisSummary,
    ]
      .join(" ")
      .toLowerCase();
    return tokens.every((token) => haystack.includes(token));
  },

  withinRange(email: EmailRecord): boolean {
    const range = this.data.timeRange;
    if (range === "all") {
      return true;
    }
    const now = new Date();
    const startOfToday = new Date(
      now.getFullYear(),
      now.getMonth(),
      now.getDate()
    ).getTime();
    if (range === "today") {
      return email.receivedAt * 1000 >= startOfToday;
    }
    const days = range === "7d" ? 7 : 30;
    return email.receivedAt * 1000 >= Date.now() - days * 86400000;
  },

  matchStatus(email: EmailRecord): boolean {
    const filter = this.data.statusFilter;
    if (filter === "all") {
      return true;
    }
    if (filter === "pending") {
      return !email.archived && !email.completed && email.status !== "deleted";
    }
    if (filter === "archived") {
      return email.archived;
    }
    if (filter === "not_interested") {
      return Boolean(email.notInterested);
    }
    return email.completed;
  },

  applyFilters() {
    const tokens = this.data.keyword
      .trim()
      .toLowerCase()
      .split(/\s+/)
      .filter(Boolean);
    const filtered = this.allEmails.filter(
      (email) =>
        this.matches(email, tokens) &&
        this.withinRange(email) &&
        this.matchStatus(email)
    );
    const sorted = filtered.slice();
    if (this.data.sort === "oldest") {
      sorted.sort((left, right) => left.receivedAt - right.receivedAt);
    } else if (this.data.sort === "sender") {
      sorted.sort((left, right) =>
        left.sender.localeCompare(right.sender, "zh-Hans-CN")
      );
    } else {
      sorted.sort((left, right) => right.receivedAt - left.receivedAt);
    }
    this.setData({
      emails: sorted.slice(0, this.data.visibleLimit),
      resultCount: sorted.length,
      hasMore: sorted.length > this.data.visibleLimit,
    });
  },

  onLoadMore() {
    const limit = this.data.visibleLimit + 40;
    this.setData({ visibleLimit: limit });
    this.applyFilters();
  },

  onBack() {
    wx.navigateBack({ delta: 1 });
  },

  onEmailTap(event: { currentTarget: { dataset: { id: string } } }) {
    wx.navigateTo({
      url: `/pages/email-detail/index?id=${event.currentTarget.dataset.id}`,
    });
  },

  async onPullDownRefresh() {
    await this.load();
  },
});
