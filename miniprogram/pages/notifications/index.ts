/** 站内通知：提醒、早报、晚报。 */

import { fetchNotifications } from "../../services/notifications";
import type { NotificationInfo } from "../../services/notifications";
import { ApiError } from "../../services/request";
import { toErrorMessage } from "../../utils/errors";
import { clearTokens } from "../../utils/storage";

function formatTime(value: string | null): string {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  const hour = `${date.getHours()}`.padStart(2, "0");
  const minute = `${date.getMinutes()}`.padStart(2, "0");
  return `${month}-${day} ${hour}:${minute}`;
}

Page({
  data: {
    loading: true,
    error: "",
    items: [] as Array<
      NotificationInfo & { timeText: string; typeLabel: string }
    >,
  },

  onShow() {
    this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const items = await fetchNotifications();
      this.setData({
        items: items.map((item) => ({
          ...item,
          timeText: formatTime(item.scheduled_at || item.sent_at),
          typeLabel:
            item.type === "morning_digest"
              ? "早报"
              : item.type === "evening_digest"
                ? "晚报"
                : item.type === "archive_digest"
                  ? "归档简报"
                  : item.type === "important_email"
                    ? "重要邮件"
                    : item.type === "recommend_email"
                      ? "AI推荐"
                      : "日程提醒",
        })),
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ error: toErrorMessage(error, "通知加载失败") });
    } finally {
      this.setData({ loading: false });
    }
  },

  onOpenItem(event: { currentTarget: { dataset: { index: number } } }) {
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.items[index];
    if (!item) {
      return;
    }
    if (item.deeplink === "pages/schedule/index") {
      wx.switchTab({ url: "/pages/schedule/index" });
      return;
    }
    if (item.deeplink === "pages/digest/index") {
      wx.navigateTo({ url: "/pages/digest/index" });
      return;
    }
    if (item.deeplink?.startsWith("pages/email-detail/index")) {
      wx.navigateTo({ url: item.deeplink });
    }
  },
});
