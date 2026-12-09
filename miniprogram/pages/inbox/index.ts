/**
 * 收件箱（S06，兼容 S17 多邮箱）。
 *
 * 页签只保留：待处理 / 已归档 / 已完成。
 * - 待处理：左滑完成；右滑选择归档或待办（待办自动建日程）。
 * - 已归档：左滑删除（仅移除当前用户收件箱中的链接）；右滑选择待处理或已完成。
 * - 已完成：左滑/右滑都恢复为待处理。
 * 全部邮件与搜索在独立页面，底部右侧「全部邮件」进入。
 */

import * as authService from "../../services/auth";
import {
  archiveEmail,
  completeEmail,
  deleteEmail,
  fetchInbox,
  notInterestedEmail,
  restoreEmail,
  todoEmail,
} from "../../services/emails";
import * as mailboxService from "../../services/mailbox";
import { reportInboxLoadFailure } from "../../services/alerts";
import { ApiError } from "../../services/request";
import type { MailboxInfo } from "../../types/api";
import type { EmailRecord, InboxTab } from "../../types/models";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens } from "../../utils/storage";

interface TabDef {
  key: InboxTab;
  label: string;
  count: number;
  active: boolean;
}

interface AccountDot {
  active: boolean;
}

/** 行内研判角标（由四象限字段派生）。 */
interface RowBadges {
  /** 研判结果可用；未研判或研判失败时为 false。 */
  assessed: boolean;
  /** 重要 = importance === important（兼容刷新前的 urgent）。 */
  isImportant: boolean;
  /** 普通 = importance === normal（兼容刷新前的 medium）。 */
  isNormal: boolean;
  /** 低 = importance === low。 */
  isLow: boolean;
  /** 紧急 = urgency ∈ {urgent, today}。 */
  isUrgent: boolean;
  /** 服务端推荐评价入选后展示「AI推荐」。 */
  showAiRecommend: boolean;
}

/** 可滑动行：offsetX 为当前行的水平位移（px）。 */
interface SwipeRow extends EmailRecord, RowBadges {
  offsetX: number;
}

const TAB_LABELS: Record<"pending" | "archived" | "completed", string> = {
  pending: "待处理",
  archived: "已归档",
  completed: "已完成",
};

const SWIPE_MAX = 110;
const SWIPE_TRIGGER = 56;

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    error: "",
    tab: "pending" as "pending" | "archived" | "completed",
    tabs: [] as TabDef[],
    emails: [] as SwipeRow[],
    pendingCount: 0,
    allCount: 0,
    archivedCount: 0,
    completedCount: 0,
    todayCount: 0,
    todayArchivedCount: 0,
    todayPendingCount: 0,
    accountLabel: "全部邮箱",
    accountDots: [] as AccountDot[],
    accountIndex: 0,
    visibleLimit: 30,
    hasMore: false,
  },

  allEmails: [] as EmailRecord[],
  mailboxes: [] as MailboxInfo[],
  swipeState: { index: -1, startX: 0, startY: 0, swiping: false },
  ignoreTap: false,
  reloadSeq: 0,

  onShow() {
    this.syncTabBar();
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    this.setData({ statusBarHeight: getStatusBarHeight() });
    void this.load();
  },

  syncTabBar() {
    const tabBar = typeof this.getTabBar === "function" ? this.getTabBar() : null;
    if (tabBar) {
      tabBar.setData({ selected: 0 });
    }
  },

  async onPullDownRefresh() {
    await this.load();
    wx.stopPullDownRefresh();
  },

  currentMailbox(): string {
    if (this.data.accountIndex === 0) {
      return "";
    }
    return this.mailboxes[this.data.accountIndex - 1]?.address || "";
  },

  async load() {
    this.setData({ loading: this.data.emails.length === 0, error: "" });
    const watchdog = setTimeout(() => {
      if (this.data.loading) {
        this.setData({ loading: false, error: "加载超时，请下拉重试" });
        reportInboxLoadFailure("inbox load timeout > 12s");
      }
    }, 12000) as unknown as number;
    try {
      const mailboxes = await mailboxService.fetchMailboxes().catch(() => []);
      this.mailboxes = mailboxes;
      if (this.data.accountIndex > mailboxes.length) {
        this.setData({ accountIndex: 0, accountLabel: "全部邮箱" });
      }
      await this.reloadInbox();
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      reportInboxLoadFailure(
        error instanceof Error ? error.message : "inbox load failed"
      );
      this.setData({ loading: false, error: "加载失败，请下拉重试" });
    } finally {
      clearTimeout(watchdog);
    }
  },

  filterTab(tab: "pending" | "archived" | "completed"): EmailRecord[] {
    const weekMs = 7 * 86400000;
    if (tab === "archived") {
      return this.allEmails.filter(
        (email) => email.archived && email.activity !== "low"
      );
    }
    if (tab === "completed") {
      return this.allEmails
        .filter((email) => {
          if (!email.completed) {
            return false;
          }
          const time = email.completedAt ? email.completedAt * 1000 : 0;
          return time > 0 && Date.now() - time <= weekMs;
        })
        .sort(
          (left, right) => (right.completedAt || 0) - (left.completedAt || 0)
        );
    }
    return this.allEmails.filter(
      (email) =>
        !email.archived &&
        !email.completed &&
        email.status !== "deleted"
    );
  },

  async reloadInbox() {
    const seq = ++this.reloadSeq;
    const data = await fetchInbox("all", this.currentMailbox());
    if (seq !== this.reloadSeq) {
      return;
    }
    this.allEmails = data.emails;
    const tabs: TabDef[] = (
      ["pending", "archived", "completed"] as Array<
        "pending" | "archived" | "completed"
      >
    ).map((key) => ({
      key,
      label: TAB_LABELS[key],
      count:
        key === "pending"
          ? data.pendingCount
          : key === "archived"
            ? data.archivedCount
            : data.completedCount,
      active: key === this.data.tab,
    }));

    const filtered = this.filterTab(this.data.tab);
    this.setData({
      loading: false,
      tabs,
      emails: this.withSwipeState(filtered.slice(0, this.data.visibleLimit)),
      hasMore: filtered.length > this.data.visibleLimit,
      pendingCount: data.pendingCount,
      allCount: data.allCount,
      archivedCount: data.archivedCount,
      completedCount: data.completedCount,
      todayCount: data.todayCount,
      todayArchivedCount: data.todayArchivedCount,
      todayPendingCount: data.todayPendingCount,
      accountDots: [
        { active: this.data.accountIndex === 0 },
        ...this.mailboxes.map((_, index) => ({
          active: this.data.accountIndex === index + 1,
        })),
      ],
    });
  },

  withSwipeState(rows: EmailRecord[]): SwipeRow[] {
    return rows.map((row) => {
      // 未研判（status=received/assessing）或字段缺失时不给四象限结论。
      const assessed =
        row.importance != null &&
        row.urgency != null &&
        row.status !== "received" &&
        row.status !== "assessing";
      // 兼容刷新前的历史等级：urgent 视为重要，medium 视为普通。
      const level =
        row.importance === "urgent"
          ? "important"
          : row.importance === "medium"
            ? "normal"
            : row.importance;
      const isImportant = level === "important";
      const isNormal = level === "normal";
      const isLow = level === "low";
      const isUrgent = row.urgency === "urgent" || row.urgency === "today";
      const retained =
        !row.archived && !row.completed && row.status !== "deleted";
      return {
        ...row,
        offsetX: 0,
        assessed,
        isImportant,
        isNormal,
        isLow,
        isUrgent,
        showAiRecommend: assessed && retained && Boolean(row.aiRecommended),
      };
    });
  },

  onTabTap(event: {
    currentTarget: { dataset: { key: "pending" | "archived" | "completed" } };
  }) {
    const key = event.currentTarget.dataset.key;
    if (key === this.data.tab) {
      return;
    }
    const filtered = this.filterTab(key);
    this.setData({
      tab: key,
      visibleLimit: 30,
      emails: this.withSwipeState(filtered.slice(0, 30)),
      hasMore: filtered.length > 30,
    });
    // 后台静默刷新，保证数据最新；切换本身即时完成。
    this.reloadInbox().catch(() => {
      reportInboxLoadFailure("tab switch load failed");
      wx.showToast({ title: "加载失败，请下拉重试", icon: "none" });
    });
  },

  onLoadMore() {
    const limit = this.data.visibleLimit + 30;
    const filtered = this.filterTab(this.data.tab);
    this.setData({
      visibleLimit: limit,
      emails: this.withSwipeState(filtered.slice(0, limit)),
      hasMore: filtered.length > limit,
    });
  },

  onAccountTap() {
    if (this.mailboxes.length === 0) {
      return;
    }
    const options = ["全部邮箱", ...this.mailboxes.map((item) => item.address)];
    wx.showActionSheet({
      itemList: options,
      success: (result: { tapIndex: number }) => {
        this.setData({
          accountIndex: result.tapIndex,
          accountLabel: options[result.tapIndex],
        });
        this.reloadInbox().catch(() => {
          wx.showToast({ title: "加载失败，请下拉重试", icon: "none" });
        });
      },
    });
  },

  onBindMailbox() {
    wx.navigateTo({ url: "/pages/mailboxes/index?add=1" });
  },

  onAddSchedule() {
    wx.navigateTo({ url: "/pages/add-schedule/index" });
  },

  onOpenAllEmails() {
    wx.navigateTo({ url: "/pages/all-emails/index" });
  },

  onOpenMore() {
    const status =
      this.data.tab === "archived"
        ? "archived"
        : this.data.tab === "completed"
          ? "completed"
          : "pending";
    wx.navigateTo({
      url: `/pages/all-emails/index?status=${status}`,
    });
  },

  onRowTouchStart(event: {
    currentTarget: { dataset: { index: number } };
    touches: Array<{ clientX: number; clientY: number }>;
  }) {
    const touch = event.touches[0];
    if (!touch) {
      return;
    }
    this.swipeState = {
      index: Number(event.currentTarget.dataset.index),
      startX: touch.clientX,
      startY: touch.clientY,
      swiping: false,
    };
  },

  onRowTouchMove(event: {
    touches: Array<{ clientX: number; clientY: number }>;
  }) {
    const state = this.swipeState;
    const touch = event.touches[0];
    if (state.index < 0 || !touch) {
      return;
    }
    const deltaX = touch.clientX - state.startX;
    const deltaY = touch.clientY - state.startY;
    if (!state.swiping) {
      if (Math.abs(deltaY) > Math.abs(deltaX) || Math.abs(deltaX) < 12) {
        return;
      }
      state.swiping = true;
    }
    let offsetX = deltaX;
    if (offsetX > SWIPE_MAX) {
      offsetX = SWIPE_MAX + (offsetX - SWIPE_MAX) * 0.25;
    } else if (offsetX < -SWIPE_MAX) {
      offsetX = -SWIPE_MAX + (offsetX + SWIPE_MAX) * 0.25;
    }
    this.setData({ [`emails[${state.index}].offsetX`]: offsetX });
  },

  async onRowTouchEnd() {
    const state = this.swipeState;
    this.swipeState = { index: -1, startX: 0, startY: 0, swiping: false };
    if (!state.swiping || state.index < 0) {
      return;
    }
    this.ignoreTap = true;
    setTimeout(() => {
      this.ignoreTap = false;
    }, 300);

    const item = this.data.emails[state.index];
    if (!item) {
      return;
    }
    const offset = item.offsetX;
    this.setData({ [`emails[${state.index}].offsetX`]: 0 });
    if (offset <= -SWIPE_TRIGGER) {
      await this.onSwipeLeft(item);
    } else if (offset >= SWIPE_TRIGGER) {
      this.onSwipeRight(item);
    }
  },

  async onSwipeLeft(item: SwipeRow) {
    if (this.data.tab === "pending") {
      await this.runEmailAction("已标记完成", item.id, () =>
        completeEmail(item.id)
      );
      return;
    }
    if (this.data.tab === "archived") {
      this.confirmDelete(item);
      return;
    }
    await this.runEmailAction("已恢复为待处理", item.id, () =>
      restoreEmail(item.id)
    );
  },

  onSwipeRight(item: SwipeRow) {
    if (this.data.tab === "pending") {
      wx.showActionSheet({
        itemList: ["归档", "待办", "不感兴趣"],
        success: (result: { tapIndex: number }) => {
          if (result.tapIndex === 0) {
            void this.runEmailAction("已归档", item.id, () =>
              archiveEmail(item.id)
            );
          } else if (result.tapIndex === 1) {
            void this.runTodo(item);
          } else if (result.tapIndex === 2) {
            void this.runEmailAction("已归档 · 不感兴趣", item.id, () =>
              notInterestedEmail(item.id)
            );
          }
        },
      });
      return;
    }
    if (this.data.tab === "archived") {
      wx.showActionSheet({
        itemList: ["待处理", "已完成"],
        success: (result: { tapIndex: number }) => {
          void this.runEmailAction(
            result.tapIndex === 0 ? "已恢复为待处理" : "已标记完成",
            item.id,
            () =>
              result.tapIndex === 0
                ? restoreEmail(item.id)
                : completeEmail(item.id)
          );
        },
      });
      return;
    }
    void this.runEmailAction("已恢复为待处理", item.id, () =>
      restoreEmail(item.id)
    );
  },

  async runEmailAction(
    successText: string,
    emailId: string,
    action: () => Promise<unknown>
  ) {
    try {
      await action();
      wx.showToast({ title: successText, icon: "none" });
      await this.reloadInbox();
    } catch {
      wx.showToast({ title: "操作失败，请重试", icon: "none" });
      await this.reloadInbox();
    }
  },

  async runTodo(item: SwipeRow) {
    try {
      const result = await todoEmail(item.id);
      if (result.missing_time) {
        wx.showModal({
          title: "没有识别到日期",
          content:
            "这封邮件的研判结果里没有可用日期，已标为待办，但没有自动创建日程。可以手动添加一条日程。",
          showCancel: false,
          confirmText: "知道了",
        });
      } else if (result.schedule_created) {
        wx.showToast({ title: "已加入待办并创建日程", icon: "none" });
      } else {
        wx.showToast({ title: "已加入待办", icon: "none" });
      }
      await this.reloadInbox();
    } catch {
      wx.showToast({ title: "操作失败，请重试", icon: "none" });
      await this.reloadInbox();
    }
  },

  confirmDelete(item: SwipeRow) {
    wx.showModal({
      title: "删除这封邮件？",
      content: "只会从你的收件箱移除，不会删除物理邮件，也不影响其他收件人。",
      confirmText: "删除",
      confirmColor: "#d0483f",
      cancelText: "取消",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          void this.runEmailAction("已从收件箱移除", item.id, () =>
            deleteEmail(item.id)
          );
        }
      },
    });
  },

  onRowLongPress(event: {
    currentTarget: { dataset: { index: number } };
  }) {
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.emails[index];
    if (item) {
      this.onSwipeRight(item);
    }
  },

  onEmailTap(event: {
    currentTarget: { dataset: { id: string; index: number } };
  }) {
    if (this.ignoreTap) {
      return;
    }
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.emails[index];
    if (item && item.offsetX !== 0) {
      this.setData({ [`emails[${index}].offsetX`]: 0 });
      return;
    }
    wx.navigateTo({
      url: `/pages/email-detail/index?id=${event.currentTarget.dataset.id}`,
    });
  },
});
