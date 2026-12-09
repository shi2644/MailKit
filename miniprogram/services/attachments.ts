/**
 * 附件打开：下载后按文件类型交给微信对应能力。
 *
 * 图片走 previewImage；pdf / Word / Excel / PPT 走 openDocument；
 * 文本返回内容，由页面用预览层展示。
 *
 * 打开失败或类型不支持时降级（铁律：用户始终能拿到附件本身）：
 * ① 转发到文件传输助手；② 再用系统方式尝试打开。
 */

import type { EmailAttachment } from "../types/models";
import { downloadAttachment } from "./emails";

const DOC_TYPES = ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"];
const TEXT_TYPES = ["txt", "log", "csv", "md", "json", "xml", "html", "eml"];
const IMAGE_TYPES = ["jpg", "jpeg", "png", "gif", "webp", "bmp"];

/** 文本附件预览结果。 */
export interface TextAttachmentPreview {
  name: string;
  text: string;
}

/** 附件打开的结果状态。 */
export type AttachmentOpenStatus =
  | "opened"
  | "previewed"
  | "forwarded"
  | "cancelled"
  | "failed";

export interface AttachmentOpenResult {
  status: AttachmentOpenStatus;
  preview: TextAttachmentPreview | null;
}

/** 取小写扩展名。 */
function extensionOf(name: string): string {
  return name.split(".").pop()?.toLowerCase() || "";
}

/** 是否图片附件（MIME 或扩展名）。 */
export function isImageAttachment(attachment: EmailAttachment): boolean {
  const mime = (attachment.contentType || "").toLowerCase();
  return (
    mime.startsWith("image/") || IMAGE_TYPES.includes(extensionOf(attachment.name))
  );
}

/** 根据文件名与 MIME 推断 openDocument 需要的类型。 */
export function resolveFileType(name: string, contentType: string): string {
  const extension = extensionOf(name);
  if (DOC_TYPES.includes(extension)) {
    return extension;
  }
  const mime = (contentType || "").toLowerCase();
  if (mime.includes("pdf")) {
    return "pdf";
  }
  if (mime.includes("word")) {
    return "doc";
  }
  if (mime.includes("excel") || mime.includes("spreadsheet")) {
    return "xls";
  }
  if (mime.includes("powerpoint") || mime.includes("presentation")) {
    return "ppt";
  }
  return "";
}

/** 是否文本附件（MIME、扩展名或提取文本的内嵌类型）。 */
export function isTextAttachment(attachment: EmailAttachment): boolean {
  const mime = (attachment.contentType || "").toLowerCase();
  return mime.startsWith("text/") || TEXT_TYPES.includes(extensionOf(attachment.name));
}

/** 读取文本附件（最多保留 20000 字用于预览）。 */
function readTextFile(filePath: string): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    wx.getFileSystemManager().readFile({
      filePath,
      encoding: "utf-8",
      success: (result: { data: unknown }) => {
        resolve(String(result.data || "").slice(0, 20000));
      },
      fail: () => {
        reject(new Error("文本附件读取失败"));
      },
    });
  });
}

/** 预览图片；失败时返回错误。 */
function previewImage(filePath: string): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    wx.previewImage({
      urls: [filePath],
      current: filePath,
      success: () => resolve(),
      fail: () => reject(new Error("图片打开失败")),
    });
  });
}

/** 用微信文档能力打开 pdf / office 文件。 */
function openDocument(filePath: string, fileType: string): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    wx.openDocument({
      filePath,
      fileType,
      showMenu: true,
      success: () => resolve(),
      fail: () => reject(new Error("文档打开失败")),
    });
  });
}

/** 把已下载的附件转发给好友/文件传输助手；失败返回 false。 */
export function forwardAttachmentFile(
  filePath: string,
  fileName: string
): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    wx.shareFileMessage({
      filePath,
      fileName,
      success: () => resolve(true),
      fail: () => resolve(false),
    });
  });
}

/** 用系统能力打开文档并展示菜单（可保存/转发）；失败返回 false。 */
function tryOpenWithMenu(
  filePath: string,
  fileType: string
): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    wx.openDocument({
      filePath,
      fileType,
      showMenu: true,
      success: () => resolve(true),
      fail: () => resolve(false),
    });
  });
}

/** 弹降级动作面板：转发文件传输助手 / 系统方式打开。 */
function chooseFallbackAction(attachment: EmailAttachment): Promise<string> {
  return new Promise<string>((resolve) => {
    wx.showActionSheet({
      alertText: `「${attachment.name}」无法直接打开，可通过以下方式获取文件`,
      itemList: ["转发到文件传输助手", "用系统方式打开/保存"],
      success: (result: { tapIndex: number }) => {
        resolve(result.tapIndex === 0 ? "forward" : "system");
      },
      fail: () => resolve(""),
    });
  });
}

/**
 * 下载并打开附件；失败时自动降级为转发/系统打开，绝不静默中断。
 *
 * 下载过程的 loading 由本函数管理，弹层（重试/降级面板）出现前先收起，
 * 避免遮罩冲突。
 *
 * @returns 打开结果：文本附件带预览内容；转发/取消/失败只回状态。
 */
export async function openAttachmentWithFallback(
  emailId: string,
  attachment: EmailAttachment
): Promise<AttachmentOpenResult> {
  let filePath = "";
  try {
    wx.showLoading({ title: "正在下载", mask: true });
    filePath = await downloadAttachment(emailId, attachment.id);
    wx.hideLoading();
  } catch {
    wx.hideLoading();
    const retried = await retryDownload(emailId, attachment);
    if (retried.status !== "downloaded") {
      return retried;
    }
    filePath = retried.filePath;
  }

  const fileType = resolveFileType(attachment.name, attachment.contentType);
  if (isImageAttachment(attachment)) {
    try {
      await previewImage(filePath);
      return { status: "opened", preview: null };
    } catch {
      return chooseAndApplyFallback(filePath, attachment, "");
    }
  }
  if (isTextAttachment(attachment)) {
    try {
      const text = await readTextFile(filePath);
      return { status: "previewed", preview: { name: attachment.name, text } };
    } catch {
      return chooseAndApplyFallback(filePath, attachment, "");
    }
  }
  if (fileType) {
    try {
      await openDocument(filePath, fileType);
      return { status: "opened", preview: null };
    } catch {
      return chooseAndApplyFallback(filePath, attachment, fileType);
    }
  }
  return chooseAndApplyFallback(filePath, attachment, "");
}

/** 下载失败时询问并重试一次；仍失败返回失败状态。 */
async function retryDownload(
  emailId: string,
  attachment: EmailAttachment
): Promise<{ status: "downloaded"; filePath: string } | AttachmentOpenResult> {
  return new Promise((resolve) => {
    wx.showModal({
      title: "附件下载失败",
      content: "网络可能不稳定。重试下载，或稍后再试？",
      confirmText: "重试",
      cancelText: "取消",
      success: (result: { confirm: boolean }) => {
        if (!result.confirm) {
          resolve({ status: "cancelled", preview: null });
          return;
        }
        wx.showLoading({ title: "正在下载", mask: true });
        downloadAttachment(emailId, attachment.id)
          .then((downloaded: string) => {
            wx.hideLoading();
            resolve({ status: "downloaded", filePath: downloaded });
          })
          .catch(() => {
            wx.hideLoading();
            resolve({ status: "failed", preview: null });
          });
      },
      fail: () => resolve({ status: "cancelled", preview: null }),
    });
  });
}

/** 弹降级面板并执行用户选择：转发 / 系统打开。 */
async function chooseAndApplyFallback(
  filePath: string,
  attachment: EmailAttachment,
  fileType: string
): Promise<AttachmentOpenResult> {
  const choice = await chooseFallbackAction(attachment);
  if (!choice) {
    return { status: "cancelled", preview: null };
  }
  if (choice === "forward") {
    const forwarded = await forwardAttachmentFile(filePath, attachment.name);
    if (forwarded) {
      wx.showToast({ title: "请发送到文件传输助手", icon: "none" });
      return { status: "forwarded", preview: null };
    }
    wx.showToast({ title: "转发失败，请到电脑端下载", icon: "none" });
    return { status: "failed", preview: null };
  }
  if (fileType) {
    const opened = await tryOpenWithMenu(filePath, fileType);
    if (opened) {
      return { status: "opened", preview: null };
    }
  }
  wx.showModal({
    title: "无法打开该文件",
    content: "当前微信版本不支持此类型。可转发到文件传输助手，或到电脑端 MailKit 下载。",
    showCancel: false,
  });
  return { status: "failed", preview: null };
}
