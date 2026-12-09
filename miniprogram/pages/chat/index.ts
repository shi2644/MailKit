/**
 * 聊天助手（底部 Tab）。
 *
 * - 发送后标题切换为「对方正在输入…」，等待模型/接口返回；
 * - 聊天记录按用户保存在本地，重新进入可继续；
 * - 破坏性操作仍先列出影响对象，二次确认后执行。
 */

import { fetchChatHistory, sendChatCommand } from "../../services/chat";
import type { ChatCommandResult, ChatHistoryResult } from "../../services/chat";
import { ApiError } from "../../services/request";
import { transcribeVoice } from "../../services/voice";
import { getStatusBarHeight } from "../../utils/system";
import {
  clearTokens,
  getUser,
  saveChatSessionId,
} from "../../utils/storage";

interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  /** 待确认的影响对象（破坏性操作）。 */
  targets?: Array<{ type: string; id: string; title: string }>;
  /** 待确认的原始指令文本。 */
  pendingText?: string;
  /** 本地记录时间（秒）。 */
  at?: number;
}

const HISTORY_LIMIT = 100;
const WELCOME_TEXT =
  "你好，我是 MailKit 助手。可以帮你查邮件、管日程、整理画像、推荐活动。\n" +
  "试试：找一下奖学金邮件、提醒我明天下午 3 点开会、我是 INTJ 性格偏内向、我想学潜水";

function historyStorageKey(): string {
  const user = getUser();
  return `chat_history_${user?.id || "guest"}`;
}

function loadHistory(): ChatMessage[] {
  try {
    const value = wx.getStorageSync(historyStorageKey());
    if (Array.isArray(value) && value.length > 0) {
      return value as ChatMessage[];
    }
  } catch {
    // 本地记录损坏时回到欢迎语。
  }
  return [{ role: "assistant", text: WELCOME_TEXT, at: Math.floor(Date.now() / 1000) }];
}

/** 服务端历史只用于展示文本，不复原已过期的确认卡片。 */
function toMessages(history: ChatHistoryResult): ChatMessage[] {
  return history.messages.map((message) => ({
    role: message.role,
    text: message.text,
    at: Math.floor(new Date(message.created_at).getTime() / 1000),
  }));
}

Page({
  data: {
    statusBarHeight: 44,
    input: "",
    inputFocus: false,
    messages: [] as ChatMessage[],
    sending: false,
    typing: false,
    recording: false,
    transcribing: false,
    scrollIntoView: "",
    quickPrompts: ["找一下奖学金邮件", "完善我的画像", "我最近在备考", "推荐点活动"],
  },


  onLoad() {
    const messages = loadHistory();
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      messages,
      scrollIntoView: "chat-bottom",
    });
    this.initRecorder();
  },

  /** 每次进入聊天页都拉一次服务端最近会话，服务号那边的新消息也能看到。 */
  onShow() {
    this.loadServerHistory();
  },

  /** 用服务端记录替换本地缓存；失败时保留本地记录继续可用。 */
  async loadServerHistory() {
    try {
      // 不固定旧会话：服务端返回该用户最近一次会话，服务号与小程序共享。
      const history = await fetchChatHistory();
      if (history.session_id) {
        saveChatSessionId(history.session_id);
      }
      if (history.messages.length === 0) {
        return;
      }
      const messages = toMessages(history);
      this.setData({
        messages,
        scrollIntoView: `msg-${messages.length - 1}`,
      });
      this.persist(messages);
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
      }
    }
  },

  onUnload() {
    const recorder = this.recorder;
    if (recorder && this.data.recording) {
      recorder.stop();
    }
    this.persist(this.data.messages);
  },

  recorder: null as WechatMiniprogram.RecorderManager | null,

  initRecorder() {
    const recorder = wx.getRecorderManager();
    this.recorder = recorder;
    recorder.onStop((result) => {
      this.setData({ recording: false });
      if (result.tempFilePath) {
        this.finishRecording(result.tempFilePath);
      }
    });
    recorder.onError(() => {
      this.setData({ recording: false, transcribing: false });
      wx.showToast({ title: "录音失败，请重试", icon: "none" });
    });
  },

  onVoiceTap() {
    if (this.data.transcribing) {
      return;
    }
    const recorder = this.recorder;
    if (!recorder) {
      return;
    }
    if (this.data.recording) {
      recorder.stop();
      return;
    }
    wx.authorize({
      scope: "scope.record",
      success: () => {
        this.setData({ recording: true });
        recorder.start({
          duration: 60000,
          sampleRate: 16000,
          numberOfChannels: 1,
          encodeBitRate: 48000,
          format: "mp3",
        });
      },
      fail: () => {
        wx.showModal({
          title: "需要麦克风权限",
          content: "请在设置里允许使用麦克风后再试。",
          showCancel: false,
        });
      },
    });
  },

  async finishRecording(filePath: string) {
    this.setData({ transcribing: true });
    try {
      const text = await transcribeVoice(filePath);
      this.setData({ input: text });
      wx.showToast({ title: "已转文字", icon: "none" });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      wx.showToast({ title: "语音识别失败，请重试", icon: "none" });
    } finally {
      this.setData({ transcribing: false });
    }
  },

  onBackToInbox() {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack({ delta: 1 });
      return;
    }
    wx.switchTab({ url: "/pages/inbox/index" });
  },

  goBack() {
    this.onBackToInbox();
  },

  onInput(event: { detail: { value: string } }) {
    this.setData({ input: event.detail.value });
  },

  onInputFocus() {
    this.setData({ inputFocus: true });
  },

  onInputBlur() {
    this.setData({ inputFocus: false });
  },

  persist(messages: ChatMessage[]) {
    try {
      wx.setStorageSync(historyStorageKey(), messages.slice(-HISTORY_LIMIT));
    } catch {
      // 存储失败不影响当前会话。
    }
  },

  append(message: ChatMessage) {
    const messages = this.data.messages.concat({
      ...message,
      at: message.at ?? Math.floor(Date.now() / 1000),
    });
    this.setData({
      messages,
      scrollIntoView: `msg-${messages.length - 1}`,
    });
    this.persist(messages);
  },

  appendResult(text: string, result: ChatCommandResult) {
    this.append({
      role: "assistant",
      text: result.message,
      targets: result.needs_confirmation ? result.targets : undefined,
      pendingText: result.needs_confirmation ? text : undefined,
    });
  },

  async onSend() {
    const text = this.data.input.trim();
    if (!text || this.data.sending) {
      return;
    }
    this.setData({ input: "" });
    await this.sendText(text);
  },

  async onQuickPrompt(event: { currentTarget: { dataset: { text: string } } }) {
    const text = event.currentTarget.dataset.text;
    if (!text || this.data.sending) {
      return;
    }
    await this.sendText(text);
  },

  async sendText(text: string) {
    this.append({ role: "user", text });
    this.setData({
      sending: true,
      typing: true,
      scrollIntoView: "msg-typing",
    });
    try {
      const result = await sendChatCommand(text, false);
      if (result.session_id) {
        saveChatSessionId(result.session_id);
      }
      this.appendResult(text, result);
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.append({
        role: "assistant",
        text: "指令处理失败，请重试。",
      });
    } finally {
      this.setData({ sending: false, typing: false });
    }
  },

  /** 清掉所有待确认卡片（确认或取消后）。 */
  resolvePending() {
    const messages = this.data.messages.map((message) =>
      message.targets && message.targets.length
        ? { ...message, targets: undefined, pendingText: undefined }
        : message
    );
    this.setData({ messages });
    this.persist(messages);
  },

  /** 确认执行破坏性操作：带 confirm=true 重发原指令。 */
  async onConfirm(event: { currentTarget: { dataset: { text: string } } }) {
    const text = event.currentTarget.dataset.text;
    if (!text || this.data.sending) {
      return;
    }
    this.resolvePending();
    this.setData({ sending: true, typing: true, scrollIntoView: "msg-typing" });
    try {
      const result = await sendChatCommand(text, true);
      if (result.session_id) {
        saveChatSessionId(result.session_id);
      }
      this.appendResult(text, result);
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.append({ role: "assistant", text: "执行失败，请重试。" });
    } finally {
      this.setData({ sending: false, typing: false });
    }
  },

  onCancel() {
    this.resolvePending();
    this.append({ role: "assistant", text: "已取消。" });
  },
});
