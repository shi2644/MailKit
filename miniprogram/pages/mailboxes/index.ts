/**
 * 管理邮箱页（S04 + S16）。
 *
 * 展示已绑定邮箱；「添加邮箱」弹出服务商选择弹层（S16）。
 * 数据来自服务端 /mailboxes；未登录返回登录页。
 */

import * as authService from "../../services/auth";
import * as mailboxService from "../../services/mailbox";
import { ApiError } from "../../services/request";
import type { MailboxInfo } from "../../types/api";
import { toErrorMessage } from "../../utils/errors";
import { goBack, goStartUsing } from "../../utils/navigate";
import { providerLabel } from "../../utils/providers";
import { getStatusBarHeight } from "../../utils/system";

interface MailboxCard {
  id: string;
  address: string;
  letter: string;
  meta: string;
}

interface ProviderItem {
  value: string;
  name: string;
  desc: string;
  letter: string;
  tone: string;
}

const PROVIDER_SHEET: ProviderItem[] = [
  { value: "gmail", name: "Gmail / Google Workspace", desc: "个人与工作 Gmail 邮箱", letter: "G", tone: "red" },
  { value: "outlook", name: "Outlook / 企业邮箱", desc: "Office 365 与 Exchange", letter: "O", tone: "blue" },
  { value: "qq", name: "QQ 邮箱", desc: "使用转发方式接入", letter: "Q", tone: "cyan" },
  { value: "163", name: "163 网易邮箱", desc: "个人版与网易企业邮", letter: "1", tone: "red" },
  { value: "icloud", name: "iCloud 邮箱", desc: "使用转发方式接入", letter: "i", tone: "blue" },
  { value: "other", name: "其他邮箱", desc: "通用转发方式接入", letter: "·", tone: "gray" },
];

function toCard(mailbox: MailboxInfo): MailboxCard {
  return {
    id: mailbox.id,
    address: mailbox.address,
    letter: mailbox.address.slice(0, 1).toUpperCase(),
    meta: `${providerLabel(mailbox.provider)} · ${mailbox.is_default ? "使用中" : "已绑定"}`,
  };
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    error: "",
    items: [] as MailboxCard[],
    hasItems: false,
    sheetVisible: false,
    providers: PROVIDER_SHEET,
  },

  onLoad(query: { add?: string }) {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    if (query.add === "1") {
      this.setData({ sheetVisible: true });
    }
  },

  onBack() {
    goBack("/pages/inbox/index");
  },

  onShow() {
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const mailboxes = await mailboxService.fetchMailboxes();
      this.setData({
        loading: false,
        items: mailboxes.map(toCard),
        hasItems: mailboxes.length > 0,
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({
        loading: false,
        error: toErrorMessage(error, "加载失败，请重试"),
      });
    }
  },

  onAddMailbox() {
    this.setData({ sheetVisible: true });
  },

  onCloseSheet() {
    this.setData({ sheetVisible: false });
  },

  onProviderTap(event: { currentTarget: { dataset: { value: string } } }) {
    const provider = event.currentTarget.dataset.value;
    this.setData({ sheetVisible: false });
    wx.navigateTo({ url: `/pages/mailbox-bind/index?provider=${provider}` });
  },

  onUnbindTap(event: { currentTarget: { dataset: { id: string } } }) {
    this.confirmUnbind(event.currentTarget.dataset.id);
  },

  confirmUnbind(mailboxId: string) {
    wx.showModal({
      title: "取消绑定",
      content: "取消绑定后将不再接收该邮箱的邮件，确定取消绑定吗？",
      confirmText: "取消绑定",
      confirmColor: "#d70015",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          this.unbind(mailboxId);
        }
      },
    });
  },

  async unbind(mailboxId: string) {
    try {
      await mailboxService.unbindMailbox(mailboxId);
      wx.showToast({ title: "已取消绑定", icon: "none" });
      await this.load();
    } catch (error) {
      wx.showToast({
        title: toErrorMessage(error, "取消绑定失败，请重试"),
        icon: "none",
      });
    }
  },

  onStartUsing() {
    if (!this.data.hasItems) {
      wx.showToast({ title: "请先添加并验证邮箱", icon: "none" });
      return;
    }
    goStartUsing();
  },
});
