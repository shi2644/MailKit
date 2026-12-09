/**
 * 归档简报详情：查看一次增量归档的摘要与全部邮件。
 */

import * as authService from "../../services/auth";
import { fetchDigest } from "../../services/emails";
import type { ApiEmail } from "../../services/emails";
import { ApiError } from "../../services/request";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens } from "../../utils/storage";

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const pad = (input: number) => String(input).padStart(2, "0");
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日 ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

Page({
  data: {
    statusBarHeight: 44,
    digestId: "",
    loading: true,
    error: "",
    summary: "",
    emailCount: 0,
    generatedLabel: "",
    items: [] as ApiEmail[],
  },

  onLoad(options: { id?: string } = {}) {
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      digestId: options.id || "",
    });
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    void this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const digest = await fetchDigest(this.data.digestId || undefined);
      this.setData({
        summary: digest.summary,
        emailCount: digest.email_count,
        generatedLabel: formatDate(digest.generated_at),
        items: digest.items,
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ error: "归档简报加载失败，请稍后重试" });
    } finally {
      this.setData({ loading: false });
      wx.stopPullDownRefresh();
    }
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
