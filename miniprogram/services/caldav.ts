/**
 * CalDAV 自动同步：系统日历添加一次账户后自动拉取日程。
 *
 * 服务端在日程增删改后自动写入；这里负责读取账户信息、手动同步与重置密码。
 */

import { request } from "./request";

/** 系统日历添加账户所需的信息。 */
export interface CalDavAccount {
  url: string;
  username: string;
  password: string;
  calendar_url: string;
}

/** 读取或创建当前用户的 CalDAV 账户。 */
export function fetchCalDavAccount(): Promise<CalDavAccount> {
  return request<CalDavAccount>("/calendar/caldav");
}

/** 重置密码；手机端需要重新填写新密码。 */
export function resetCalDavPassword(): Promise<CalDavAccount> {
  return request<CalDavAccount>("/calendar/caldav/reset", { method: "POST" });
}

/** 立即把当前日程写入 CalDAV。 */
export function syncCalDav(): Promise<{ synced: number }> {
  return request<{ synced: number }>("/calendar/caldav/sync", {
    method: "POST",
  });
}
