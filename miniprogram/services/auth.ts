/**
 * 认证领域服务：注册、登录、刷新与退出。
 *
 * 登录/注册成功后在本地保存令牌；页面不直接操作存储。
 */

import type { MessageResponse, TokenResponse } from "../types/api";
import {
  clearTokens,
  getRefreshToken,
  hasTokens,
  saveTokens,
  saveUser,
} from "../utils/storage";
import { request } from "./request";

/** 发送注册验证码。 */
export async function requestRegisterCode(email: string): Promise<void> {
  await request<MessageResponse>("/auth/verification-codes", {
    method: "POST",
    data: { email, purpose: "register" },
    auth: false,
  });
}

/** 发送登录验证码（仅已注册邮箱）。 */
export async function requestLoginCode(email: string): Promise<void> {
  await request<MessageResponse>("/auth/verification-codes", {
    method: "POST",
    data: { email, purpose: "login" },
    auth: false,
  });
}

/** 邮箱验证码注册；成功后保存令牌并返回用户信息。 */
export async function register(email: string, code: string): Promise<TokenResponse> {
  const tokens = await request<TokenResponse>("/auth/register", {
    method: "POST",
    data: { email, code },
    auth: false,
  });
  saveTokens(tokens.access_token, tokens.refresh_token);
  saveUser(tokens.user);
  return tokens;
}

/** 邮箱验证码登录；成功后保存令牌并返回用户信息。 */
export async function login(email: string, code: string): Promise<TokenResponse> {
  const tokens = await request<TokenResponse>("/auth/login", {
    method: "POST",
    data: { email, code },
    auth: false,
  });
  saveTokens(tokens.access_token, tokens.refresh_token);
  saveUser(tokens.user);
  return tokens;
}

/** 小程序微信一键登录/注册；code 来自 wx.login()。 */
export async function loginWithWeChat(code: string): Promise<TokenResponse> {
  const tokens = await request<TokenResponse>("/auth/wechat/login", {
    method: "POST",
    data: { code },
    auth: false,
  });
  saveTokens(tokens.access_token, tokens.refresh_token);
  saveUser(tokens.user);
  return tokens;
}

/** 退出登录：先尝试撤销服务端会话，无论成败都清除本地令牌。 */
export async function logout(): Promise<void> {
  const refreshToken = getRefreshToken();
  try {
    if (refreshToken) {
      await request<MessageResponse>("/auth/logout", {
        method: "POST",
        data: { refresh_token: refreshToken },
        auth: false,
      });
    }
  } catch {
    // 网络失败也允许本地退出；服务端会话会自然过期。
  } finally {
    clearTokens();
  }
}

/** 本地是否已有登录令牌。 */
export function isLoggedIn(): boolean {
  return hasTokens();
}
