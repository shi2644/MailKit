/**
 * 归档简报：按时间展示历次简报卡片，点击查看该次全部邮件。
 */

import * as authService from "../../services/auth";
import { fetchDigestList } from "../../services/emails";
import type { ArchiveDigestSummary } from "../../services/emails";
import { ApiError } from "../../services/request";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens } from "../../utils/storage";

interface DigestCard extends ArchiveDigestSummary {
  whenLabel: string;
}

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
    loading: true,
    error: "",
    digests: [] as DigestCard[],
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
      const digests = await fetchDigestList(30);
      this.setData({
        digests: digests.map((item) => ({
          ...item,
          whenLabel: formatDate(item.generated_at),
        })),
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

  onDigestTap(event: { currentTarget: { dataset: { id: string } } }) {
    const id = event.currentTarget.dataset.id;
    if (!id) {
      return;
    }
    wx.navigateTo({
      url: `/pages/digest-detail/index?id=${encodeURIComponent(id)}`,
    });
  },

  async onPullDownRefresh() {
    await this.load();
  },
});
