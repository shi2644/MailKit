/**
 * 当前用户资料服务：姓名、登录邮箱等。
 *
 * 服务端接口：GET /users/me、PATCH /users/me。
 */

import type { MeInfo } from "../types/api";
import { request } from "./request";

/** 获取当前登录用户的资料。 */
export async function fetchMe(): Promise<MeInfo> {
  return request<MeInfo>("/users/me");
}

/** 更新当前用户资料；目前只支持姓名。 */
export async function updateMe(data: {
  display_name?: string;
}): Promise<MeInfo> {
  return request<MeInfo>("/users/me", {
    method: "PATCH",
    data,
  });
}
