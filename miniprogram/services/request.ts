/**
 * 统一请求封装：base URL、鉴权头、超时、401 自动刷新、错误文案。
 *
 * 页面与组件禁止直接调用 wx.request，所有请求都经过本模块。
 */

import { BASE_URL, REQUEST_TIMEOUT_MS } from "../config";
import type { ApiErrorBody, TokenResponse } from "../types/api";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  saveTokens,
} from "../utils/storage";

/** 文件下载超时：附件/原文 .eml 可能较大，比普通请求放宽。 */
const DOWNLOAD_TIMEOUT_MS = 120000;

/** 接口错误；statusCode 为 0 表示网络失败。 */
export class ApiError extends Error {
  statusCode: number;

  constructor(message: string, statusCode: number) {
    super(message);
    this.statusCode = statusCode;
  }
}

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestOptions {
  method?: HttpMethod;
  data?: Record<string, unknown>;
  /** 默认自动带访问令牌；传 false 时匿名请求（登录/注册/刷新）。 */
  auth?: boolean;
}

/** 把服务端错误体转成用户可读文案。 */
function resolveErrorMessage(body: ApiErrorBody | undefined, statusCode: number): string {
  const detail = body && body.detail;
  if (typeof detail === "string" && detail) {
    return detail;
  }
  if (Array.isArray(detail)) {
    return "请求参数有误，请检查后重试";
  }
  if (statusCode >= 500) {
    return "服务暂时不可用，请稍后重试";
  }
  return "请求失败，请重试";
}

function buildHeader(auth: boolean, token: string): Record<string, string> {
  const header: Record<string, string> = { "Content-Type": "application/json" };
  if (auth && token) {
    header.Authorization = `Bearer ${token}`;
  }
  return header;
}

/** 发送一次请求，不做任何重试。 */
function sendRequest<T>(
  path: string,
  options: RequestOptions,
  token: string
): Promise<T> {
  const useAuth = options.auth !== false;

  return new Promise<T>((resolve, reject) => {
    wx.request({
      url: `${BASE_URL}${path}`,
      method: options.method ?? "GET",
      data: options.data,
      timeout: REQUEST_TIMEOUT_MS,
      header: buildHeader(useAuth, token),
      success: (response: {
        statusCode: number;
        data: unknown;
      }) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          resolve(response.data as T);
          return;
        }
        reject(
          new ApiError(
            resolveErrorMessage(response.data as ApiErrorBody, response.statusCode),
            response.statusCode
          )
        );
      },
      fail: () => {
        reject(new ApiError("连接服务器失败：请检查网络后重试", 0));
      },
    });
  });
}

/** 并发 401 时共用一个刷新请求，避免重复轮换 refresh token。 */
let refreshPromise: Promise<string> | null = null;

async function refreshAccessToken(): Promise<string> {
  if (refreshPromise) {
    return refreshPromise;
  }

  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    return "";
  }

  refreshPromise = (async () => {
    try {
      const tokens = await sendRequest<TokenResponse>(
        "/auth/refresh",
        { method: "POST", data: { refresh_token: refreshToken }, auth: false },
        ""
      );
      saveTokens(tokens.access_token, tokens.refresh_token);
      return tokens.access_token;
    } catch {
      clearTokens();
      return "";
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

/**
 * 发起接口请求。
 *
 * 访问令牌过期（401）时自动用 refresh token 轮换一次并重试；
 * 刷新失败则清除本地令牌并抛出 401。
 *
 * @throws ApiError 接口返回非 2xx 或网络失败时抛出。
 */
/**
 * 下载文件到本地临时路径（附件预览使用）。
 *
 * @throws ApiError 下载失败或服务端返回非 2xx。
 */
function downloadOnce(path: string, token: string): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    wx.downloadFile({
      url: `${BASE_URL}${path}`,
      header: buildHeader(true, token),
      timeout: DOWNLOAD_TIMEOUT_MS,
      success: (response: { statusCode: number; tempFilePath: string }) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          resolve(response.tempFilePath);
          return;
        }
        reject(new ApiError("附件下载失败", response.statusCode));
      },
      fail: () => {
        reject(new ApiError("附件下载失败，请检查网络", 0));
      },
    });
  });
}

/** 下载文件；访问令牌过期时自动刷新一次并重试。 */
export async function downloadFile(path: string): Promise<string> {
  const token = getAccessToken();
  try {
    return await downloadOnce(path, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.statusCode !== 401 || !token) {
      throw error;
    }
    const renewed = await refreshAccessToken();
    if (!renewed) {
      throw new ApiError("登录已失效，请重新登录", 401);
    }
    return downloadOnce(path, renewed);
  }
}

export async function request<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const useAuth = options.auth !== false;
  const token = useAuth ? getAccessToken() : "";

  try {
    return await sendRequest<T>(path, options, token);
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      error.statusCode !== 401 ||
      !useAuth ||
      !token
    ) {
      throw error;
    }

    const renewed = await refreshAccessToken();
    if (!renewed) {
      throw new ApiError("登录已失效，请重新登录", 401);
    }
    return sendRequest<T>(path, options, renewed);
  }
}
