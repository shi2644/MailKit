/**
 * 画像服务：读取当前用户 AI 学到的画像。
 */

import type { ProfileInfo } from "../types/api";
import { request } from "./request";

export function fetchProfile(): Promise<ProfileInfo> {
  return request<ProfileInfo>("/profile");
}

/** 确认或否认一条画像推断；返回更新后的画像。 */
export function resolveHypothesis(
  factId: string,
  verdict: "confirm" | "reject"
): Promise<ProfileInfo> {
  return request<ProfileInfo>(`/profile/hypotheses/${factId}`, {
    method: "POST",
    data: { verdict },
  });
}
