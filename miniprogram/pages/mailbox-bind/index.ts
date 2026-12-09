/**
 * 配置邮箱转发（S15）。
 *
 * 步骤：填写邮箱信息 → 设置转发（页面内直接给出手机设置指引）→ 确认完成。
 * Outlook 学校邮箱在手机浏览器「桌面模式」下创建收件箱规则即可，不依赖授权。
 */

import * as authService from "../../services/auth";
import * as mailboxService from "../../services/mailbox";
import { toErrorMessage } from "../../utils/errors";
import { goBack } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";
import { isValidCode, isValidEmail, normalizeEmail } from "../../utils/validation";

const COUNTDOWN_SECONDS = 60;
const TEST_POLL_INTERVAL_MS = 3000;
const TEST_POLL_MAX_ATTEMPTS = 60;

let countdownTimer: number | null = null;
let testPollTimer: number | null = null;

function stopCountdown(): void {
  if (countdownTimer !== null) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

function stopTestPolling(): void {
  if (testPollTimer !== null) {
    clearInterval(testPollTimer);
    testPollTimer = null;
  }
}

const OUTLOOK_IOS_STEPS = [
  "打开 https://outlook.office.com/mail/",
  "地址栏左侧点「大小 / ᴀA」→ 请求桌面网站",
  "登录你的 Outlook 账号",
  "右上角齿轮 → 邮件 → 规则 → 添加新规则",
  "条件选「应用于所有邮件」",
  "操作选「转发到」→ 填上方中心地址",
  "保存，发测试邮件确认",
];

const OUTLOOK_ANDROID_STEPS = [
  "打开 https://outlook.office.com/mail/",
  "右上角「⋮」→ 勾选「桌面版网站」",
  "登录你的 Outlook 账号",
  "右上角齿轮 → 邮件 → 规则 → 添加新规则",
  "条件选「应用于所有邮件」",
  "操作选「转发到」→ 填上方中心地址",
  "保存，发测试邮件确认",
];

function buildManualSteps(provider: string): string[] {
  switch (provider.toLowerCase()) {
    case "gmail":
      return [
        "Gmail 设置 → 转发和 POP/IMAP",
        "添加转发地址并完成验证",
        "选择保留邮件副本并保存",
      ];
    case "qq":
      return [
        "QQ 邮箱设置 → 账户 → 自动转发",
        "添加上方中心地址并开启转发",
      ];
    case "163":
      return [
        "163 邮箱设置 → 自动转发",
        "添加上方中心地址并开启转发",
      ];
    default:
      return [
        "进入邮箱设置，找到「自动转发」或「转发规则」",
        "添加上方中心地址，并选择保留邮件副本",
      ];
  }
}

const OUTLOOK_PROVIDERS = ["outlook", "microsoft", "office365", "m365"];

Page({
  data: {
    statusBarHeight: 44,
    address: "",
    code: "",
    provider: "qq",
    isOutlook: false,
    platform: "ios" as "ios" | "android",
    forwardTarget: "",
    manualSteps: [] as string[],
    step: 1,
    countdown: 0,
    codeButtonText: "发送验证码",
    canSendCode: false,
    sendingCode: false,
    submitting: false,
    testing: false,
    testStatus: "",
    error: "",
  },

  testId: "",
  pollingBusy: false,

  onLoad(query: { provider?: string }) {
    const provider = query.provider || "qq";
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      provider,
      isOutlook: OUTLOOK_PROVIDERS.includes(provider.toLowerCase()),
    });
    this.buildManualSteps();
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    this.loadForwardTarget();
  },

  buildManualSteps() {
    const outlook = OUTLOOK_PROVIDERS.includes(
      this.data.provider.toLowerCase()
    );
    this.setData({
      manualSteps: outlook
        ? this.data.platform === "android"
          ? OUTLOOK_ANDROID_STEPS
          : OUTLOOK_IOS_STEPS
        : buildManualSteps(this.data.provider),
    });
  },

  onSwitchPlatform(event: { currentTarget: { dataset: { value: string } } }) {
    const platform = event.currentTarget.dataset.value === "android"
      ? "android"
      : "ios";
    if (platform === this.data.platform) {
      return;
    }
    this.setData({ platform });
    this.buildManualSteps();
  },

  async loadForwardTarget() {
    try {
      const target = await mailboxService.fetchForwardTarget();
      this.setData({ forwardTarget: target.address });
    } catch {
      // 手动配置地址加载失败不阻塞主流程，页面会提示重试。
    }
  },

  onBack() {
    goBack();
  },

  onUnload() {
    stopCountdown();
    stopTestPolling();
  },

  onAddressInput(event: { detail: { value: string } }) {
    const address = event.detail.value;
    this.setData({
      address,
      canSendCode: this.data.countdown === 0 && isValidEmail(address),
    });
  },

  onCodeInput(event: { detail: { value: string } }) {
    const code = event.detail.value;
    this.setData({ code });
    if (isValidCode(code) && this.data.step < 2) {
      this.setData({ step: 2 });
    }
  },

  async onSendCode() {
    if (this.data.sendingCode) {
      return;
    }
    if (!isValidEmail(this.data.address)) {
      this.setData({ error: "请输入正确的邮箱地址" });
      return;
    }
    if (this.data.countdown > 0) {
      return;
    }

    this.setData({ sendingCode: true, error: "" });
    try {
      await mailboxService.requestBindCode(normalizeEmail(this.data.address));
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
          codeButtonText: "发送验证码",
          canSendCode: isValidEmail(this.data.address),
        });
        return;
      }
      this.setData({
        countdown: next,
        codeButtonText: `${next} 秒后重发`,
      });
    }, 1000) as unknown as number;
  },

  onCopyAddress() {
    if (!this.data.forwardTarget) {
      return;
    }
    wx.setClipboardData({
      data: this.data.forwardTarget,
      success: () => {
        wx.showToast({ title: "已复制", icon: "none" });
      },
    });
  },

  /** 发送测试邮件并轮询结果；成功即自动完成绑定。 */
  async onTestBinding() {
    if (this.data.testing || this.data.submitting) {
      return;
    }
    const address = normalizeEmail(this.data.address);
    const code = this.data.code.trim();
    if (!isValidEmail(address)) {
      this.setData({ error: "请输入正确的邮箱地址" });
      return;
    }
    if (!isValidCode(code)) {
      this.setData({ error: "请输入 6 位验证码" });
      return;
    }

    this.setData({
      testing: true,
      error: "",
      testStatus: "正在发送测试邮件…",
    });
    try {
      const test = await mailboxService.startBindingTest(
        address,
        this.data.provider,
        code
      );
      this.testId = test.id;
      this.setData({
        testStatus:
          "测试邮件已发送。请确认邮箱已开启转发，收到测试邮件后会自动完成绑定。",
      });
      this.startTestPolling();
    } catch (error) {
      this.setData({
        testing: false,
        testStatus: "",
        error: toErrorMessage(error, "测试邮件发送失败，请重试"),
      });
    }
  },

  /** 每 3 秒查询一次测试状态，最多等待 3 分钟。 */
  startTestPolling() {
    stopTestPolling();
    let attempts = 0;
    testPollTimer = setInterval(async () => {
      attempts += 1;
      if (attempts > TEST_POLL_MAX_ATTEMPTS) {
        this.failTest("测试超时，请检查转发规则后重新获取验证码再试");
        return;
      }
      if (this.pollingBusy) {
        return;
      }
      this.pollingBusy = true;
      try {
        const test = await mailboxService.fetchBindingTest(this.testId);
        if (test.status === "succeeded") {
          stopTestPolling();
          this.setData({
            testing: false,
            testStatus: `测试通过，已识别转发地址 ${
              test.forwarder_address || test.address
            }，绑定完成。`,
          });
          wx.showToast({ title: "绑定完成", icon: "success" });
          setTimeout(() => {
            wx.navigateBack({ delta: 1 });
          }, 900);
        } else if (test.status === "expired" || test.status === "failed") {
          this.failTest("测试未通过，请检查转发设置后重新获取验证码再试");
        }
      } catch {
        // 网络波动时继续轮询。
      } finally {
        this.pollingBusy = false;
      }
    }, TEST_POLL_INTERVAL_MS) as unknown as number;
  },

  failTest(message: string) {
    stopTestPolling();
    this.setData({ testing: false, testStatus: "", error: message });
  },

  /** 跳过测试，直接使用验证码完成绑定。 */
  async onFinish() {
    if (this.data.submitting || this.data.testing) {
      return;
    }

    const address = normalizeEmail(this.data.address);
    const code = this.data.code.trim();
    if (!isValidEmail(address)) {
      this.setData({ error: "请输入正确的邮箱地址" });
      return;
    }
    if (!isValidCode(code)) {
      this.setData({ error: "请输入 6 位验证码" });
      return;
    }

    this.setData({ submitting: true, error: "" });
    try {
      await mailboxService.bindMailbox(address, this.data.provider, code);
      wx.showToast({ title: "绑定成功", icon: "success" });
      wx.navigateBack({ delta: 1 });
    } catch (error) {
      this.setData({ error: toErrorMessage(error, "绑定失败，请重试") });
    } finally {
      this.setData({ submitting: false });
    }
  },
});
