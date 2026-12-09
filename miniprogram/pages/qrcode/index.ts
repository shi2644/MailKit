/**
 * 链接二维码（平台兜底）。
 *
 * 白名单外链接在小程序内打不开时，生成二维码供用户扫码在手机上打开；
 * 也可长按保存二维码后扫码。二维码图片通过带鉴权的下载接口获取。
 */

import { downloadFile } from "../../services/request";
import { normalizeUrl } from "../../services/links";
import { goBack } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";

Page({
  data: {
    statusBarHeight: 44,
    url: "",
    qrPath: "",
    loading: true,
    failed: false,
  },

  onLoad(query: { url?: string }) {
    const url = normalizeUrl(query.url || "");
    this.setData({ statusBarHeight: getStatusBarHeight(), url });
    if (!url) {
      this.setData({ loading: false, failed: true });
      return;
    }
    this.loadQr(url);
  },

  onBack() {
    goBack();
  },

  async loadQr(url: string) {
    this.setData({ loading: true, failed: false });
    try {
      const filePath = await downloadFile(
        `/tools/qrcode?text=${encodeURIComponent(url)}`
      );
      this.setData({ loading: false, qrPath: filePath });
    } catch {
      this.setData({ loading: false, failed: true });
    }
  },

  onRetry() {
    if (this.data.url) {
      this.loadQr(this.data.url);
    }
  },

  onCopyLink() {
    if (!this.data.url) {
      return;
    }
    wx.setClipboardData({
      data: this.data.url,
      success: () => {
        wx.showToast({ title: "链接已复制", icon: "none" });
      },
    });
  },
});
