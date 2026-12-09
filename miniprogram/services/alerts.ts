/**
 * 客户端异常上报：收件箱加载失败写入管理后台告警。
 */

import { request } from "./request";

export function reportInboxLoadFailure(detail: string): void {
  request("/client-alerts", {
    method: "POST",
    data: { check_code: "inbox_load_failure", detail: detail.slice(0, 500) },
  }).catch(() => {
    // 上报失败不打扰用户。
  });
}
