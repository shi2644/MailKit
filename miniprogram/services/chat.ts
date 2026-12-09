/**
 * 聊天助手领域服务：自然语言 CRUD 邮件与日程、会话历史。
 */

import { request } from "./request";

export interface ChatTarget {
  type: "email" | "schedule";
  id: string;
  title: string;
}

export interface ChatCommandResult {
  intent: string;
  task?: string;
  message: string;
  needs_confirmation: boolean;
  targets: ChatTarget[];
  affected: number;
  /** 服务端会话 ID；后续请求带回以加载最近对话。 */
  session_id?: string;
}

export interface ChatHistoryMessage {
  role: "user" | "assistant";
  text: string;
  targets: ChatTarget[];
  created_at: string;
}

export interface ChatHistoryResult {
  session_id: string | null;
  messages: ChatHistoryMessage[];
}

/** 发送一条自然语言指令；附带手机当前时间，避免“明天”被服务端时区带偏。 */
export async function sendChatCommand(
  text: string,
  confirm = false,
  sessionId = ""
): Promise<ChatCommandResult> {
  const now = new Date();
  const data: Record<string, unknown> = {
    text,
    confirm,
    client_now: now.toISOString(),
    timezone_offset_minutes: now.getTimezoneOffset(),
  };
  if (sessionId) {
    data.session_id = sessionId;
  }
  return request<ChatCommandResult>("/chat/command", {
    method: "POST",
    data,
  });
}

/** 读取最近会话的聊天记录；不传 sessionId 时由服务端取最近会话。 */
export async function fetchChatHistory(
  sessionId = ""
): Promise<ChatHistoryResult> {
  if (sessionId) {
    return request<ChatHistoryResult>("/chat/history", {
      method: "GET",
      data: { session_id: sessionId },
    });
  }
  return request<ChatHistoryResult>("/chat/history", { method: "GET" });
}
