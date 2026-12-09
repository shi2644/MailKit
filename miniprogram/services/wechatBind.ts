/** 服务号绑定：把服务号 openid 绑到当前小程序用户。 */

import type { MessageResponse } from "../types/api";
import { request } from "./request";

export interface BindWeChatResult {
  bound: boolean;
  mp_openid: string;
  rebound: boolean;
}

/** 输入服务号发来的 6 位绑定码。 */
export async function bindWeChat(code: string): Promise<BindWeChatResult> {
  return request<BindWeChatResult>("/wechat/bind", {
    method: "POST",
    data: { code },
  });
}

/** 解除当前账号与服务号的绑定。 */
export async function unbindWeChat(): Promise<void> {
  await request<MessageResponse>("/wechat/unbind", { method: "POST" });
}
