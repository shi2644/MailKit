/**
 * 页面跳转与登录后路由（页面共用）。
 */

import { fetchMailboxes } from "../services/mailbox";

/** 登录/注册成功后：已绑定邮箱进收件箱，否则先去管理邮箱。 */
export async function goAfterLogin(): Promise<void> {
  const mailboxes = await fetchMailboxes().catch(() => []);
  if (mailboxes.length > 0) {
    wx.reLaunch({ url: "/pages/inbox/index" });
    return;
  }
  wx.reLaunch({ url: "/pages/mailboxes/index" });
}

/** 管理邮箱页「开始使用」：直接进入收件箱。 */
export function goStartUsing(): void {
  wx.switchTab({ url: "/pages/inbox/index" });
}

/** 自定义导航的返回：无上级页面时回到指定的兜底页。 */
export function goBack(fallback = "/pages/welcome/index"): void {
  if (getCurrentPages().length > 1) {
    wx.navigateBack({ delta: 1 });
    return;
  }
  wx.reLaunch({ url: fallback });
}
