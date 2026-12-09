/**
 * 我的（S09）。
 *
 * 用户卡展示服务端真实姓名与登录邮箱，点击可修改姓名；
 * 统计由真实邮件与日程数据计算。
 */

import * as authService from "../../services/auth";
import { fetchInbox } from "../../services/emails";
import * as mailboxService from "../../services/mailbox";
import { ApiError } from "../../services/request";
import { fetchAllSchedules } from "../../services/schedules";
import * as userService from "../../services/user";
import type { MeInfo, UserInfo } from "../../types/api";
import type { MonthlyStats } from "../../types/models";
import { toErrorMessage } from "../../utils/errors";
import { toDateKey } from "../../utils/format";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens, getUser, saveUser } from "../../utils/storage";

/** 统计缓存：避免每次 onShow 都重拉全量邮件。 */
const STATS_TTL_MS = 60 * 1000;
let statsCache: { at: number; value: MonthlyStats } | null = null;

Page({
  data: {
    statusBarHeight: 44,
    name: "未设置姓名",
    email: "",
    hasName: false,
    stats: null as MonthlyStats | null,
  },

  async onShow() {
    this.syncTabBar();
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }

    this.setData({ statusBarHeight: getStatusBarHeight() });
    this.applyUser(getUser());

    try {
      const me = await userService.fetchMe();
      saveUser(me);
      this.applyUser(me);
    } catch (error) {
      if (this.handleAuthError(error)) {
        return;
      }
    }

    this.loadStats();
  },

  /** 本月统计：真实邮件、日程与绑定邮箱数量。 */
  async loadStats() {
    const cachedAt = statsCache ? Date.now() - statsCache.at : Infinity;
    if (cachedAt < STATS_TTL_MS) {
      this.setData({ stats: statsCache!.value });
      return;
    }

    const now = new Date();
    const month = now.getMonth() + 1;
    const prefix = `${now.getFullYear()}-${month < 10 ? `0${month}` : month}`;

    const [inbox, schedules, mailboxes] = await Promise.all([
      fetchInbox("all").catch(() => null),
      fetchAllSchedules().catch(() => []),
      mailboxService.fetchMailboxes().catch(() => []),
    ]);

    const received = inbox
      ? inbox.emails.filter((email) =>
          toDateKey(new Date(email.receivedAt * 1000)).startsWith(prefix)
        ).length
      : 0;
    const stats: MonthlyStats = {
      received,
      scheduled: schedules.filter((item) => item.date.startsWith(prefix)).length,
      mailboxes: mailboxes.length,
    };
    statsCache = { at: Date.now(), value: stats };
    this.setData({ stats });
  },

  applyUser(user: UserInfo | MeInfo | null) {
    const displayName = (user?.display_name || "").trim();
    this.setData({
      name: displayName || "未设置姓名",
      email: user?.login_email || "",
      hasName: Boolean(displayName),
    });
  },

  handleAuthError(error: unknown): boolean {
    if (error instanceof ApiError && error.statusCode === 401) {
      clearTokens();
      wx.reLaunch({ url: "/pages/welcome/index" });
      return true;
    }
    return false;
  },

  syncTabBar() {
    const tabBar = typeof this.getTabBar === "function" ? this.getTabBar() : null;
    if (tabBar) {
      tabBar.setData({ selected: 3 });
    }
  },

  onEditName() {
    const current = this.data.hasName ? this.data.name : "";
    wx.showModal({
      title: "设置姓名",
      editable: true,
      content: current,
      placeholderText: "输入你的名字",
      success: (result: { confirm: boolean; content?: string }) => {
        if (!result.confirm) {
          return;
        }
        const value = (result.content || "").trim();
        if (!value) {
          wx.showToast({ title: "请输入姓名", icon: "none" });
          return;
        }
        if (value.length > 50) {
          wx.showToast({ title: "姓名最多 50 个字符", icon: "none" });
          return;
        }
        this.saveName(value);
      },
    });
  },

  async saveName(displayName: string) {
    wx.showLoading({ title: "保存中", mask: true });
    try {
      const me = await userService.updateMe({ display_name: displayName });
      saveUser(me);
      this.applyUser(me);
      wx.showToast({ title: "已保存", icon: "success" });
    } catch (error) {
      if (this.handleAuthError(error)) {
        return;
      }
      wx.showToast({
        title: toErrorMessage(error, "保存失败，请重试"),
        icon: "none",
      });
    } finally {
      wx.hideLoading();
    }
  },

  onOpenChat() {
    wx.navigateTo({ url: "/pages/chat/index" });
  },

  onOpenProfile() {
    wx.navigateTo({ url: "/pages/profile/index" });
  },

  onOpenDigest() {
    wx.navigateTo({ url: "/pages/digest/index" });
  },

  onOpenReminderSettings() {
    wx.navigateTo({ url: "/pages/reminder-settings/index" });
  },

  onOpenSubscriptions() {
    wx.navigateTo({ url: "/pages/subscriptions/index" });
  },

  onOpenNotifications() {
    wx.navigateTo({ url: "/pages/notifications/index" });
  },

  onOpenWeChatBind() {
    wx.navigateTo({ url: "/pages/wechat-bind/index" });
  },

  onOpenMailboxes() {
    wx.navigateTo({ url: "/pages/mailboxes/index" });
  },

  onOpenSchedule() {
    wx.switchTab({ url: "/pages/schedule/index" });
  },

  onLogout() {
    wx.showModal({
      title: "退出登录",
      content: "确定退出当前账号吗？",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          authService.logout().then(() => {
            wx.reLaunch({ url: "/pages/welcome/index" });
          });
        }
      },
    });
  },
});
