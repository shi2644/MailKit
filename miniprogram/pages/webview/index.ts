/**
 * 内置浏览器（web-view）。
 *
 * 仅接受 http(s) 链接；小程序正式环境需在微信公众平台配置业务域名，
 * 开发者工具可临时关闭域名校验。底部常驻「复制链接」兜底，
 * 页面被平台拦截时用户仍能复制到浏览器打开。
 */

Page({
  data: {
    url: "",
    failed: false,
  },

  onLoad(query: { url?: string }) {
    let url = query.url || "";
    try {
      url = decodeURIComponent(url);
    } catch {
      // 保持原始文本
    }
    if (!/^https?:\/\//i.test(url)) {
      wx.showToast({ title: "链接格式不正确", icon: "none" });
      setTimeout(() => {
        wx.navigateBack({ delta: 1 });
      }, 800);
      return;
    }
    this.setData({ url, failed: false });
  },

  /** 业务域名未配置或页面被平台拦截时，给出复制兜底。 */
  onWebviewError() {
    this.setData({ failed: true });
    wx.showModal({
      title: "无法在小程序内打开",
      content:
        "该网页可能未配置为小程序业务域名。可以复制链接，粘贴到微信聊天或浏览器中打开。",
      confirmText: "复制链接",
      cancelText: "返回",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          this.onCopyLink();
        }
      },
    });
  },

  onCopyLink() {
    if (!this.data.url) {
      return;
    }
    wx.setClipboardData({
      data: this.data.url,
      success: () => {
        wx.showToast({ title: "已复制，可粘贴到浏览器打开", icon: "none" });
      },
    });
  },
});
