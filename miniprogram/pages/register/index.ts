/**
 * 注册页（S02）。
 *
 * 邮箱 + 6 位验证码创建账号；成功后进入管理邮箱绑定收件箱。
 */

import * as authService from "../../services/auth";
import { toErrorMessage } from "../../utils/errors";
import { goAfterLogin, goBack } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";
import { isValidCode, isValidEmail, normalizeEmail } from "../../utils/validation";

const COUNTDOWN_SECONDS = 60;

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
    this.setData({ code: event.detail.value });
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
      await authService.requestRegisterCode(normalizeEmail(this.data.email));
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
      await authService.register(email, code);
      goAfterLogin();
    } catch (error) {
      this.setData({ error: toErrorMessage(error, "注册失败，请重试") });
    } finally {
      this.setData({ submitting: false });
    }
  },

});
