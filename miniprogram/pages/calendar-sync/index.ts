/**
 * 系统日历自动同步（CalDAV）。
 *
 * 手机系统日历添加一次账户后，日程由系统定时拉取，不再逐条弹窗确认。
 * 页面负责展示账户信息、复制、手动同步与重置密码。
 */

import {
  fetchCalDavAccount,
  resetCalDavPassword,
  syncCalDav,
} from "../../services/caldav";
import type { CalDavAccount } from "../../services/caldav";
import { ApiError } from "../../services/request";
import { goBack } from "../../utils/navigate";
import { clearTokens } from "../../utils/storage";
import { getStatusBarHeight } from "../../utils/system";

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    account: null as CalDavAccount | null,
    error: "",
    syncing: false,
    resetting: false,
    isHttp: false,
  },

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    this.load();
  },

  onBack() {
    goBack();
  },

  async load() {
    try {
      const account = await fetchCalDavAccount();
      this.setData({
        loading: false,
        account,
        error: "",
        isHttp: account.url.startsWith("http://"),
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({
        loading: false,
        account: null,
        error:
          error instanceof Error && error.message
            ? error.message
            : "账户信息加载失败，请稍后重试",
      });
    }
  },

  /** 复制单个字段；不弹出含密码的提示。 */
  onCopyField(event: { currentTarget: { dataset: { value: string } } }) {
    const value = event.currentTarget.dataset.value || "";
    if (!value) {
      return;
    }
    wx.setClipboardData({
      data: value,
      success: () => {
        wx.showToast({ title: "已复制", icon: "none" });
      },
    });
  },

  /** 复制全部账户信息，便于在系统设置中一次性粘贴。 */
  onCopyAll() {
    const account = this.data.account;
    if (!account) {
      return;
    }
    wx.setClipboardData({
      data: `服务器：${account.url}\n账号：${account.username}\n密码：${account.password}\n日历地址：${account.calendar_url}`,
      success: () => {
        wx.showToast({ title: "账户信息已复制", icon: "none" });
      },
    });
  },

  async onSyncNow() {
    if (this.data.syncing) {
      return;
    }
    this.setData({ syncing: true });
    try {
      const result = await syncCalDav();
      wx.showToast({
        title: `已同步 ${result.synced} 条日程`,
        icon: "none",
      });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "同步失败，请稍后重试",
        icon: "none",
      });
    } finally {
      this.setData({ syncing: false });
    }
  },

  /** 重置密码；旧密码立即失效，手机端需重新填写。 */
  onResetPassword() {
    if (this.data.resetting || !this.data.account) {
      return;
    }
    wx.showModal({
      title: "重置密码",
      content:
        "重置后旧密码立即失效，手机上已添加的账户会同步失败，需要重新填写新密码。",
      confirmText: "重置",
      confirmColor: "#d70015",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          void this.doReset();
        }
      },
    });
  },

  async doReset() {
    this.setData({ resetting: true });
    try {
      const account = await resetCalDavPassword();
      this.setData({
        account,
        isHttp: account.url.startsWith("http://"),
      });
      wx.showToast({ title: "密码已重置", icon: "none" });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "重置失败，请稍后重试",
        icon: "none",
      });
    } finally {
      this.setData({ resetting: false });
    }
  },
});
