/**
 * 登录页（S03）。
 *
 * 邮箱 + 6 位验证码登录；成功后已绑定邮箱进收件箱，否则去管理邮箱。
 */

import * as authService from "../../services/auth";
import { toErrorMessage } from "../../utils/errors";
import { goAfterLogin, goBack } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";
import { isValidCode, isValidEmail, normalizeEmail } from "../../utils/validation";

const COUNTDOWN_SECONDS = 60;

/** 倒计时句柄放在模块级：同一时刻只存在一个登录页实例。 */
let countdownTimer: number | null = null;

function stopCountdown(): void {
  if (countdownTimer !== null) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

Page({
  data: {
    statusBarHeight: 44,
    email: "",
    code: "",
    countdown: 0,
    codeButtonText: "获取验证码",
    canSendCode: false,
    sendingCode: false,
    submitting: false,
    wechatLoggingIn: false,
    error: "",
    focusField: "",
  },

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight() });
  },

  onUnload() {
    stopCountdown();
  },

  onBack() {
    goBack();
  },

  onEmailInput(event: { detail: { value: string } }) {
    const email = event.detail.value;
    this.setData({
      email,
      canSendCode: this.data.countdown === 0 && isValidEmail(email),
    });
  },

  onCodeInput(event: { detail: { value: string } }) {
    const code = event.detail.value;
    this.setData({ code });
    // 展示稿没有额外的提交按钮：验证码输满 6 位即自动登录。
    if (
      isValidCode(code) &&
      isValidEmail(this.data.email) &&
      !this.data.submitting
    ) {
      this.onSubmit();
    }
  },

  /** 微信一键登录/注册：code 交给服务端换 openid/unionid。 */
  onWeChatLogin() {
    if (this.data.wechatLoggingIn || this.data.submitting) {
      return;
    }
    this.setData({ wechatLoggingIn: true, error: "" });
    wx.login({
      success: async (res) => {
        if (!res.code) {
          this.setData({
            wechatLoggingIn: false,
            error: "微信登录失败，请重试",
          });
          return;
        }
        try {
          await authService.loginWithWeChat(res.code);
          goAfterLogin();
        } catch (error) {
          this.setData({
            error: toErrorMessage(error, "微信登录失败，请重试"),
          });
        } finally {
          this.setData({ wechatLoggingIn: false });
        }
      },
      fail: () => {
        this.setData({
          wechatLoggingIn: false,
          error: "微信登录失败，请重试",
        });
      },
    });
  },

  onFieldFocus(event: { currentTarget: { dataset: { field: string } } }) {
    this.setData({ focusField: event.currentTarget.dataset.field });
  },

  onFieldBlur() {
    this.setData({ focusField: "" });
  },

  async onSendCode() {
    if (this.data.sendingCode) {
      return;
    }
    // 按钮置灰时点击也要给出反馈，避免看起来“没反应”。
    if (!isValidEmail(this.data.email)) {
      this.setData({ error: "请输入正确的邮箱地址" });
      return;
    }
    if (this.data.countdown > 0) {
      return;
    }

    this.setData({ sendingCode: true, error: "" });
    try {
      await authService.requestLoginCode(normalizeEmail(this.data.email));
      this.startCountdown();
      wx.showToast({ title: "验证码已发送", icon: "none" });
    } catch (error) {
      this.setData({
        error: toErrorMessage(error, "验证码发送失败，请重试"),
      });
    } finally {
      this.setData({ sendingCode: false });
    }
  },

  startCountdown() {
    stopCountdown();
    this.setData({ countdown: COUNTDOWN_SECONDS, canSendCode: false });

    countdownTimer = setInterval(() => {
      const next = this.data.countdown - 1;
      if (next <= 0) {
        stopCountdown();
        this.setData({
          countdown: 0,
          codeButtonText: "获取验证码",
          canSendCode: isValidEmail(this.data.email),
        });
        return;
      }
      this.setData({
        countdown: next,
        codeButtonText: `${next} 秒后重试`,
      });
    }, 1000) as unknown as number;
  },

  async onSubmit() {
    if (this.data.submitting) {
      return;
    }

    const email = normalizeEmail(this.data.email);
    const code = this.data.code.trim();
    if (!isValidEmail(email)) {
      this.setData({ error: "请输入正确的邮箱地址" });
      return;
    }
    if (!isValidCode(code)) {
      this.setData({ error: "请输入 6 位验证码" });
      return;
    }

    this.setData({ submitting: true, error: "" });
    try {
      await authService.login(email, code);
      goAfterLogin();
    } catch (error) {
      this.setData({ error: toErrorMessage(error, "登录失败，请重试") });
    } finally {
      this.setData({ submitting: false });
    }
  },

});
