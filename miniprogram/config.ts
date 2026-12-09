/**
 * 小程序运行配置。
 *
 * 直接连接服务器公网 API：微信开发者工具需勾选「不校验合法域名」。
 * 真机预览/正式发布：微信要求 HTTPS + 已备案域名，IP 直连仅在开发者工具可用；
 * 域名就绪后把 BASE_URL 换成 https 地址，并在小程序后台配置 request 合法域名。
 */
export const BASE_URL = "http://127.0.0.1:8000";

/** 请求超时（毫秒）。 */
export const REQUEST_TIMEOUT_MS = 15000;

/**
 * web-view 可直接打开的域名白名单（与微信公众平台「业务域名」配置保持一致）。
 * 白名单外的链接点击后降级为：复制链接 / 生成二维码 / 小程序内尝试打开。
 */
export const WEBVIEW_WHITELIST_HOSTS: string[] = [
  (() => {
    try {
      return new URL(BASE_URL).hostname;
    } catch {
      return "";
    }
  })(),
].filter(Boolean);
