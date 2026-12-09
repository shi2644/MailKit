/**
 * 绑定服务号。
 *
 * 用户在服务号发送「绑定」拿到 6 位码，在这里输入后
 * 服务端把服务号 openid 绑到当前小程序用户，两端共享身份和会话。
 */

import { ApiError } from "../../services/request";
import { toErrorMessage } from "../../utils/errors";
import { bindWeChat } from "../../services/wechatBind";
import { clearTokens } from "../../utils/storage";

Page({
  data: {
    code: "",
    submitting: false,
    error: "",
  },

  onCodeInput(event: { detail: { value: string } }) {
    this.setData({ code: event.detail.value.replace(/\D/g, "").slice(0, 6) });
  },

  async onSubmit() {
    if (this.data.submitting) {
      return;
    }
    const code = this.data.code.trim();
    if (code.length !== 6) {
      this.setData({ error: "请输入 6 位绑定码" });
      return;
    }

    this.setData({ submitting: true, error: "" });
    try {
      const result = await bindWeChat(code);
      wx.showToast({
        title: result.rebound ? "已重新绑定" : "绑定成功",
        icon: "success",
      });
      setTimeout(() => wx.navigateBack({ delta: 1 }), 800);
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({
        error: toErrorMessage(error, "绑定失败，请重新获取绑定码"),
      });
    } finally {
      this.setData({ submitting: false });
    }
  },
});
