/**
 * 邮件内链接的统一打开与平台兜底。
 *
 * 小程序只能打开业务域名白名单内的网页；白名单外与群邀请链接
 * 一律走降级：复制链接 / 生成二维码（扫码打开）/ 小程序内尝试打开。
 * 微信禁止小程序内唤起进群，「尝试打开」对群链接不可用。
 */

import { WEBVIEW_WHITELIST_HOSTS } from "../config";

/** 群邀请/社交生态链接的域名：web-view 必然被拦截，只提供复制与二维码。 */
const GROUP_HOSTS = ["weixin.qq.com", "wechat.com", "work.weixin.qq.com", "qm.qq.com"];

/** 文本与 HTML 中的 URL 提取（保守：避开引号/括号/常见标点结尾）。 */
const URL_TEXT_RE = /https?:\/\/[^\s<>"')\]]+/gi;
const URL_HREF_RE = /href\s*=\s*["']([^"']+)["']/gi;

/** 链接尾部常见的多余标点。 */
const TRAILING_PUNCTUATION = /[.,;:!?)\]}]+$/;

function cleanUrl(raw: string): string {
  let url = raw.trim();
  url = url.replace(/&amp;/g, "&");
  url = url.replace(TRAILING_PUNCTUATION, "");
  if (url.endsWith("'") || url.endsWith('"')) {
    url = url.slice(0, -1);
  }
  return /^https?:\/\//i.test(url) ? url : "";
}

export function normalizeUrl(raw: string): string {
  const trimmed = (raw || "").trim();
  if (!trimmed) {
    return "";
  }
  return /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
}

/** 从 HTML 与纯文本中提取去重的 http(s) 链接。 */
export function extractUrls(
  html: string,
  text: string,
  limit = 20
): string[] {
  const urls: string[] = [];
  const push = (value: string) => {
    const url = cleanUrl(value);
    if (url && !urls.includes(url) && urls.length < limit) {
      urls.push(url);
    }
  };

  let match: RegExpExecArray | null;
  URL_HREF_RE.lastIndex = 0;
  while ((match = URL_HREF_RE.exec(html || "")) !== null) {
    push(match[1]);
  }
  URL_TEXT_RE.lastIndex = 0;
  while ((match = URL_TEXT_RE.exec(text || "")) !== null && urls.length < limit) {
    push(match[0]);
  }
  URL_TEXT_RE.lastIndex = 0;
  while ((match = URL_TEXT_RE.exec(html || "")) !== null && urls.length < limit) {
    push(match[0]);
  }
  return urls;
}

/** 是否微信生态内的群邀请/社交链接（小程序内禁止唤起进群）。 */
export function isGroupLink(url: string): boolean {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.toLowerCase();
    return GROUP_HOSTS.some((groupHost) => {
      if (host === groupHost) {
        return true;
      }
      if (!host.endsWith(`.${groupHost}`)) {
        return false;
      }
      // 公众号文章走普通网页流程，不按群链接强制生成二维码。
      return !(groupHost === "weixin.qq.com" && host.startsWith("mp."));
    });
  } catch {
    return false;
  }
}

/** 链接是否在小程序业务域名白名单内，可直接用 web-view 打开。 */
export function canOpenInWebview(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return WEBVIEW_WHITELIST_HOSTS.some(
      (allowed) => host === allowed || host.endsWith(`.${allowed}`)
    );
  } catch {
    return false;
  }
}

function navigateToWebview(url: string): void {
  wx.navigateTo({
    url: `/pages/webview/index?url=${encodeURIComponent(url)}`,
    fail: () => {
      copyLink(url);
    },
  });
}

function copyLink(url: string): void {
  wx.setClipboardData({
    data: url,
    success: () => {
      wx.showToast({
        title: "已复制，可粘贴到浏览器打开",
        icon: "none",
      });
    },
  });
}

function openQrCode(url: string): void {
  wx.navigateTo({
    url: `/pages/qrcode/index?url=${encodeURIComponent(url)}`,
    fail: () => {
      copyLink(url);
    },
  });
}

/** 是否可能是小程序跳转链接。 */
export function isMiniProgramLink(url: string): boolean {
  return (
    /^#?小程序:\/\//i.test(url) ||
    /^wx(?:app)?:\/\//i.test(url) ||
    /weixin:\/\/dl\/business/i.test(url)
  );
}

interface MiniProgramTarget {
  appId: string;
  path: string;
  envVersion: string;
}

function readQueryValue(text: string, key: string): string {
  const match = new RegExp(`[?&]${key}=([^&#]+)`, "i").exec(text);
  if (!match) {
    return "";
  }
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

/** 从链接中提取 appid / path / envVersion；没有 appid 时返回 null。 */
function parseMiniProgramTarget(raw: string): MiniProgramTarget | null {
  const appId = readQueryValue(raw, "appid");
  if (!/^wx[0-9a-zA-Z]{10,}$/.test(appId)) {
    return null;
  }
  return {
    appId,
    path: readQueryValue(raw, "path"),
    envVersion: readQueryValue(raw, "env_version") || "release",
  };
}

/** 打开指定小程序；失败时复制原链接，用户仍可在微信里粘贴打开。 */
function openMiniProgram(target: MiniProgramTarget, fallback: string): void {
  const options: Record<string, unknown> = {
    appId: target.appId,
    envVersion: target.envVersion,
    fail: () => {
      copyLink(fallback);
      wx.showToast({ title: "跳转失败，链接已复制", icon: "none" });
    },
  };
  if (target.path) {
    options.path = target.path;
  }
  wx.navigateToMiniProgram(options);
}

/** 打开小程序短链（无法解析 appid 时交给微信处理）。 */
function openMiniProgramShortLink(link: string): void {
  wx.navigateToMiniProgram({
    shortLink: link,
    fail: () => {
      copyLink(link);
      wx.showToast({
        title: "请把链接粘贴到微信聊天中打开",
        icon: "none",
      });
    },
  });
}

/**
 * 打开一个链接：
 * - 能解析 appid 的小程序链接直接跳转；
 * - 群邀请链接生成二维码；
 * - 白名单网页用 web-view 打开；
 * - 其余网页提供「小程序内打开 / 复制 / 二维码」，不再丢失站内打开入口。
 */
export function openMailLink(rawUrl: string): void {
  const raw = (rawUrl || "").trim();
  if (!raw) {
    return;
  }
  const miniProgram = parseMiniProgramTarget(raw);
  if (miniProgram) {
    openMiniProgram(miniProgram, raw);
    return;
  }
  if (/^#?小程序:\/\//i.test(raw) || /^weixin:\/\/dl\/business/i.test(raw)) {
    openMiniProgramShortLink(raw);
    return;
  }
  const url = normalizeUrl(raw);
  if (!url) {
    return;
  }
  if (isGroupLink(url)) {
    openQrCode(url);
    return;
  }
  if (canOpenInWebview(url)) {
    navigateToWebview(url);
    return;
  }
  wx.showActionSheet({
    alertText: "微信小程序无法直接打开该链接，请选择一种方式：",
    itemList: ["小程序内打开", "复制链接", "生成二维码"],
    success: (result: { tapIndex: number }) => {
      if (result.tapIndex === 0) {
        navigateToWebview(url);
      } else if (result.tapIndex === 1) {
        copyLink(url);
      } else {
        openQrCode(url);
      }
    },
  });
}
