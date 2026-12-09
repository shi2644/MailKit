/**
 * 邮箱绑定领域服务。
 */

import type {
  BindingTestInfo,
  ForwardTargetResponse,
  MailboxInfo,
  MailboxListResponse,
  MessageResponse,
} from "../types/api";
import { request } from "./request";

/** 向待绑定邮箱发送验证码。 */
export async function requestBindCode(address: string): Promise<void> {
  await request<MessageResponse>("/mailboxes/verification-codes", {
    method: "POST",
    data: { address },
  });
}

/** 校验验证码并绑定邮箱。 */
export async function bindMailbox(
  address: string,
  provider: string,
  code: string
): Promise<MailboxInfo> {
  return request<MailboxInfo>("/mailboxes", {
    method: "POST",
    data: { address, provider, code },
  });
}

/** 获取当前用户已绑定的邮箱。 */
export async function fetchMailboxes(): Promise<MailboxInfo[]> {
  const response = await request<MailboxListResponse>("/mailboxes");
  return response.items;
}

/** 解绑邮箱。 */
export async function unbindMailbox(mailboxId: string): Promise<void> {
  await request<MessageResponse>(`/mailboxes/${mailboxId}`, {
    method: "DELETE",
  });
}

/** 获取中心转发地址。 */
export async function fetchForwardTarget(): Promise<ForwardTargetResponse> {
  return request<ForwardTargetResponse>("/mailboxes/forward-target");
}

/** 发起绑定测试：服务器向待绑定邮箱发送测试邮件。 */
export async function startBindingTest(
  address: string,
  provider: string,
  code?: string
): Promise<BindingTestInfo> {
  const data: Record<string, unknown> = { address, provider };
  if (code) {
    data.code = code;
  }
  return request<BindingTestInfo>("/mailboxes/test-bindings", {
    method: "POST",
    data,
  });
}

/** 轮询绑定测试状态。 */
export async function fetchBindingTest(
  testId: string
): Promise<BindingTestInfo> {
  return request<BindingTestInfo>(`/mailboxes/test-bindings/${testId}`);
}
