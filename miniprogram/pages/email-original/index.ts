/**
 * 邮件原文（独立页面）。
 *
 * 用 rich-text 渲染服务端清洗并内联 cid 图片后的 HTML，尽量保留原始排版；
 * 没有 HTML 时退回纯文本。附件可下载后用微信对应能力打开。
 *
 * 兜底（铁律：绝不白屏）：
 * - 原文加载失败：显示失败态 + 重试，仍可「复制纯文本」与「下载 .eml」；
 * - 复制纯文本：优先用已加载内容；加载失败时走独立的 text 下载接口；
 * - 下载 .eml：转发到文件传输助手，失败时改用 .txt 分享。
 */

import { openAttachmentWithFallback } from "../../services/attachments";
import {
  downloadOriginalEml,
  downloadOriginalText,
  fetchEmail,
} from "../../services/emails";
import { extractUrls, openMailLink } from "../../services/links";
import { ApiError } from "../../services/request";
import type { EmailRecord } from "../../types/models";
import { goBack } from "../../utils/navigate";
import { clearTokens } from "../../utils/storage";
import { getStatusBarHeight } from "../../utils/system";

/** 纯文本在页面上的最大展示字符数；超出部分截断，可复制全文或下载 .eml。 */
const TEXT_DISPLAY_LIMIT = 50000;
/** 剪贴板复制的最大字符数；超出时引导下载 .eml。 */
const CLIPBOARD_TEXT_LIMIT = 1000000;
/** 转发文件的最大字节数；超出时改为引导电脑端下载。 */
const SHARE_FILE_LIMIT_BYTES = 9 * 1024 * 1024;

function readFileText(filePath: string): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    wx.getFileSystemManager().readFile({
      filePath,
      encoding: "utf-8",
      success: (result: { data: unknown }) => {
        resolve(String(result.data || ""));
      },
      fail: () => {
        reject(new Error("读取文件失败"));
      },
    });
  });
}

function copyToClipboard(text: string): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    wx.setClipboardData({
      data: text,
      success: () => resolve(),
      fail: () => reject(new Error("复制失败，请重试")),
    });
  });
}

function shareFile(filePath: string, fileName: string): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    wx.shareFileMessage({
      filePath,
      fileName,
      success: () => resolve(true),
      fail: () => resolve(false),
    });
  });
}

/** 查询文件大小；超出转发上限时引导其他兜底路径。 */
function statFileSize(filePath: string): Promise<number> {
  return new Promise<number>((resolve, reject) => {
    wx.getFileSystemManager().stat({
      path: filePath,
      success: (result: { stats?: { size: number } }) => {
        resolve(result.stats?.size ?? 0);
      },
      fail: () => reject(new Error("读取文件信息失败")),
    });
  });
}

/** 把临时文件另存到用户目录，供转发失败时换 .txt 扩展名重试。 */
function saveAsUserFile(
  sourcePath: string,
  fileName: string
): Promise<string> {
  const fileSystem = wx.getFileSystemManager();
  const userDataPath = String(
    (wx as unknown as { env: { USER_DATA_PATH: string } }).env.USER_DATA_PATH
  );
  const target = `${userDataPath}/${fileName}`;
  return new Promise<string>((resolve, reject) => {
    fileSystem.copyFile({
      srcPath: sourcePath,
      destPath: target,
      success: () => resolve(target),
      fail: () => reject(new Error("保存文件失败")),
    });
  });
}

function sanitizeFileName(name: string): string {
  return (name || "邮件").replace(/[\\/:*?"<>|\r\n\t]/g, "").slice(0, 60);
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    loadFailed: false,
    email: null as EmailRecord | null,
    bodyHtml: "",
    original: "",
    displayText: "",
    textTruncated: false,
    hasBody: false,
    openingId: "",
    textPreview: "",
    textPreviewName: "",
    actionBusy: "" as "" | "copy" | "download",
    links: [] as string[],
  },

  emailId: "",

  onLoad(query: { id?: string }) {
    this.emailId = query.id || "";
    this.setData({ statusBarHeight: getStatusBarHeight() });
    this.load();
  },

  onBack() {
    goBack();
  },

  async load() {
    this.setData({ loading: true, loadFailed: false });
    try {
      const email = await fetchEmail(this.emailId);
      const original = email?.original || "";
      const bodyHtml = email?.bodyHtml || "";
      this.setData({
        loading: false,
        email,
        bodyHtml,
        original,
        displayText:
          original.length > TEXT_DISPLAY_LIMIT
            ? original.slice(0, TEXT_DISPLAY_LIMIT)
            : original,
        textTruncated: original.length > TEXT_DISPLAY_LIMIT,
        hasBody: Boolean(email && (bodyHtml.trim() || original.trim())),
        links: extractUrls(bodyHtml, original),
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ loading: false, loadFailed: true, email: null });
    }
  },

  /** 复制完整纯文本：优先用已加载内容，失败时走独立 text 接口。 */
  async onCopyText() {
    if (this.data.actionBusy) {
      return;
    }
    this.setData({ actionBusy: "copy" });
    wx.showLoading({ title: "正在复制", mask: true });
    try {
      let text = this.data.original;
      if (!text) {
        const filePath = await downloadOriginalText(this.emailId);
        text = await readFileText(filePath);
      }
      if (!text.trim()) {
        wx.showToast({ title: "这封邮件没有纯文本正文", icon: "none" });
        return;
      }
      if (text.length > CLIPBOARD_TEXT_LIMIT) {
        wx.showModal({
          title: "内容过长",
          content: "纯文本超过复制上限，请改用「下载 .eml」获取完整原文。",
          showCancel: false,
        });
        return;
      }
      await copyToClipboard(text);
      wx.showToast({ title: "已复制纯文本", icon: "success" });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "复制失败，请重试",
        icon: "none",
      });
    } finally {
      wx.hideLoading();
      this.setData({ actionBusy: "" });
    }
  },

  /** 下载 .eml 并转发给文件传输助手；失败时降级为 .txt 分享。 */
  async onDownloadEml() {
    if (this.data.actionBusy) {
      return;
    }
    this.setData({ actionBusy: "download" });
    wx.showLoading({ title: "正在生成文件", mask: true });
    try {
      const filePath = await downloadOriginalEml(this.emailId);
      const size = await statFileSize(filePath);
      if (size > SHARE_FILE_LIMIT_BYTES) {
        wx.showModal({
          title: "文件过大",
          content: "这封邮件超过转发上限，请改用「复制纯文本」获取正文。",
          showCancel: false,
        });
        return;
      }
      const subject = this.data.email?.subject || "";
      const baseName = sanitizeFileName(subject) || "邮件原文";
      const shared = await shareFile(filePath, `${baseName}.eml`);
      if (shared) {
        wx.showToast({
          title: "请发送到文件传输助手",
          icon: "none",
        });
        return;
      }
      // .eml 转发可能不被支持：换 .txt 扩展名再试，内容仍是完整原文。
      const txtPath = await saveAsUserFile(filePath, `${baseName}.txt`);
      const sharedTxt = await shareFile(txtPath, `${baseName}.txt`);
      if (sharedTxt) {
        wx.showToast({
          title: "请发送到文件传输助手",
          icon: "none",
        });
        return;
      }
      wx.showModal({
        title: "无法转发文件",
        content:
          "当前微信版本不支持转发该文件。请改用「复制纯文本」，或到电脑端打开 MailKit 下载。",
        showCancel: false,
      });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "下载失败，请重试",
        icon: "none",
      });
    } finally {
      wx.hideLoading();
      this.setData({ actionBusy: "" });
    }
  },

  /** 下载附件并打开；失败自动降级为转发/系统打开。 */
  async onOpenAttachment(event: {
    currentTarget: { dataset: { id: string } };
  }) {
    if (this.data.openingId) {
      return;
    }
    const attachment = (this.data.email?.attachments || []).find(
      (item) => item.id === event.currentTarget.dataset.id
    );
    if (!attachment) {
      return;
    }
    this.setData({ openingId: attachment.id });

    try {
      const result = await openAttachmentWithFallback(this.emailId, attachment);
      if (result.status === "previewed" && result.preview) {
        this.setData({
          textPreview: result.preview.text,
          textPreviewName: result.preview.name,
        });
      }
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "附件打开失败，请重试",
        icon: "none",
      });
    } finally {
      this.setData({ openingId: "" });
    }
  },

  onCloseTextPreview() {
    this.setData({ textPreview: "", textPreviewName: "" });
  },

  /** 点击邮件内链接：白名单内 web-view，其余走降级兜底。 */
  onOpenLink(event: { currentTarget: { dataset: { url: string } } }) {
    openMailLink(event.currentTarget.dataset.url);
  },
});
