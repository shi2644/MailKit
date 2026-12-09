/**
 * 邮件领域服务：读取服务端已入库的真实邮件。
 *
 * 列表只返回邮件元数据与摘要；详情返回正文与附件元数据。
 */

import type {
  EmailAttachment,
  EmailRecord,
  InboxData,
  InboxTab,
  SkillAnalysis,
} from "../types/models";
import { ApiError, downloadFile, request } from "./request";

export interface ApiEmail {
  id: string;
  mailbox_id: string;
  mailbox_address: string;
  subject: string;
  sender_name: string | null;
  sender_address: string;
  snippet: string;
  analysis_summary: string;
  received_at: string;
  has_attachments: boolean;
  status: string;
  decision: string | null;
  importance?: string | null;
  urgency?: string | null;
  topics?: string[];
  archive_reason?: string | null;
  archive_reason_text?: string | null;
  ai_recommended?: boolean;
  ai_recommend_reason?: string | null;
  activity?: string;
  not_interested?: boolean;
  completed_at?: string | null;
  expired?: boolean;
}

interface ApiAttachment {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
}

interface ApiEmailDetail extends ApiEmail {
  body_text: string;
  body_html: string;
  analysis: SkillAnalysis | null;
  attachments: ApiAttachment[];
}

interface EmailListResponse {
  items: ApiEmail[];
  total: number;
}

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/** 收件时间展示：今天 HH:mm / 昨天 / M 月 D 日。 */
function toTimeLabel(timestamp: number): string {
  const date = new Date(timestamp * 1000);
  const now = new Date();
  const startOfDay = (value: Date) =>
    new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const diff = Math.round((startOfDay(now) - startOfDay(date)) / 86400000);
  if (diff === 0) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  if (diff === 1) {
    return "昨天";
  }
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日`;
}

/** 字节数转可读大小。 */
function formatSize(bytes: number): string {
  if (!bytes || bytes <= 0) {
    return "0 KB";
  }
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function toAttachment(item: ApiAttachment): EmailAttachment {
  return {
    id: item.id,
    name: item.filename || "附件",
    size: formatSize(item.size_bytes),
    contentType: item.content_type,
  };
}

function toRecord(item: ApiEmail): EmailRecord {
  const receivedAt = Math.floor(new Date(item.received_at).getTime() / 1000);
  const sender = (item.sender_name || "").trim() || item.sender_address;
  return {
    id: item.id,
    mailboxId: item.mailbox_id,
    mailbox: item.mailbox_address,
    sender,
    senderAddress: item.sender_address,
    avatarText: (sender || "?").slice(0, 1).toUpperCase(),
    timeLabel: toTimeLabel(receivedAt),
    subject: item.subject || "（无主题）",
    snippet: item.snippet || "",
    analysisSummary: item.analysis_summary || "",
    status: item.status as EmailRecord["status"],
    archived: item.status === "archived",
    completed: item.status === "handled",
    important: item.status === "pending",
    importance: item.importance ?? null,
    urgency: item.urgency ?? null,
    aiRecommended: Boolean(item.ai_recommended),
    aiRecommendReason: item.ai_recommend_reason ?? null,
    archiveReason: item.archive_reason ?? null,
    archiveReasonText: item.archive_reason_text ?? null,
    activity: item.activity ?? "active",
    notInterested: Boolean(item.not_interested),
    completedAt: item.completed_at
      ? Math.floor(new Date(item.completed_at).getTime() / 1000)
      : undefined,
    expired: Boolean(item.expired),
    decision: item.decision ?? null,
    hasAttachments: item.has_attachments,
    attachments: [],
    original: "",
    bodyHtml: "",
    analysis: null,
    receivedAt,
  };
}

function isToday(timestamp: number): boolean {
  const date = new Date(timestamp * 1000);
  const now = new Date();
  return (
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate()
  );
}

const WEEK_MS = 7 * 86400000;

function completedInLastWeek(email: EmailRecord): boolean {
  const time = email.completedAt ? email.completedAt * 1000 : 0;
  return time > 0 && Date.now() - time <= WEEK_MS;
}

function filterByTab(tab: InboxTab, emails: EmailRecord[]): EmailRecord[] {
  if (tab === "archived") {
    return emails.filter(
      (email) => email.archived && email.activity !== "low"
    );
  }
  if (tab === "pending") {
    return emails.filter(
      (email) =>
        !email.archived &&
        !email.completed &&
        email.status !== "deleted"
    );
  }
  if (tab === "completed") {
    return emails
      .filter((email) => email.completed && completedInLastWeek(email))
      .sort(
        (left, right) => (right.completedAt || 0) - (left.completedAt || 0)
      );
  }
  return emails;
}

/**
 * 获取收件箱数据。
 *
 * @param tab 当前页签。
 * @param mailbox 当前账号地址；空字符串表示全部聚合。
 */

/** 收件箱列表短期缓存：返回详情页/切页签时避免重复拉全量。 */
const INBOX_TTL_MS = 30 * 1000;
let inboxCache: { at: number; response: EmailListResponse } | null = null;

function clearInboxCache(): void {
  inboxCache = null;
}

async function fetchInboxResponse(): Promise<EmailListResponse> {
  const now = Date.now();
  if (inboxCache && now - inboxCache.at < INBOX_TTL_MS) {
    return inboxCache.response;
  }
  const response = await request<EmailListResponse>("/emails");
  inboxCache = { at: Date.now(), response };
  return response;
}

export async function fetchInbox(
  tab: InboxTab,
  mailbox = ""
): Promise<InboxData> {
  const response = await fetchInboxResponse();
  const all = response.items.map(toRecord);
  const scoped = mailbox
    ? all.filter((email) => email.mailbox === mailbox)
    : all;
  const todayEmails = scoped.filter((email) => isToday(email.receivedAt));
  const todayArchivedCount = todayEmails.filter((email) => email.archived).length;

  return {
    pendingCount: scoped.filter(
      (email) =>
        !email.archived &&
        !email.completed &&
        email.status !== "deleted"
    ).length,
    allCount: scoped.length,
    archivedCount: scoped.filter(
      (email) => email.archived && email.activity !== "low"
    ).length,
    completedCount: scoped.filter(
      (email) => email.completed && completedInLastWeek(email)
    ).length,
    todayCount: todayEmails.length,
    todayArchivedCount,
    todayPendingCount: todayEmails.length - todayArchivedCount,
    emails: filterByTab(tab, scoped),
  };
}

/**
 * 完整详情短期缓存（含原文）。
 *
 * 详情页用 includeBody=false 只取研判；原文页按需取全量。用户在
 * 详情与原文之间来回切换时，60 秒内直接复用，避免重复下载大正文。
 */
const DETAIL_CACHE_TTL_MS = 60 * 1000;
const DETAIL_CACHE_MAX = 6;
const detailCache = new Map<
  string,
  { at: number; detail: ApiEmailDetail }
>();

/** 同一封邮件的并发详情请求共用一次网络往返。 */
const detailInflight = new Map<string, Promise<ApiEmailDetail>>();

function loadDetail(
  emailId: string,
  includeBody: boolean
): Promise<ApiEmailDetail> {
  const key = `${emailId}:${includeBody ? "body" : "meta"}`;
  const existing = detailInflight.get(key);
  if (existing) {
    return existing;
  }
  const query = includeBody ? "" : "?include_body=false";
  const task = request<ApiEmailDetail>(`/emails/${emailId}${query}`).finally(
    () => {
      detailInflight.delete(key);
    }
  );
  detailInflight.set(key, task);
  return task;
}

function readDetailCache(emailId: string): ApiEmailDetail | null {
  const cached = detailCache.get(emailId);
  if (!cached || Date.now() - cached.at > DETAIL_CACHE_TTL_MS) {
    if (cached) {
      detailCache.delete(emailId);
    }
    return null;
  }
  return cached.detail;
}

function writeDetailCache(emailId: string, detail: ApiEmailDetail): void {
  if (detailCache.size >= DETAIL_CACHE_MAX) {
    const oldest = detailCache.keys().next().value;
    if (oldest) {
      detailCache.delete(oldest);
    }
  }
  detailCache.set(emailId, { at: Date.now(), detail });
}

/**
 * 按 ID 获取邮件详情；不存在时返回 null。
 *
 * @param includeBody 为 false 时跳过正文与原文 HTML，只拿研判、附件元数据；
 * 详情页首屏使用，原文页再按需加载全文。
 */
export async function fetchEmail(
  emailId: string,
  options: { includeBody?: boolean } = {}
): Promise<EmailRecord | null> {
  const includeBody = options.includeBody !== false;
  try {
    let detail = includeBody ? readDetailCache(emailId) : null;
    if (!detail) {
      detail = await loadDetail(emailId, includeBody);
      if (includeBody) {
        writeDetailCache(emailId, detail);
      }
    }
    return {
      ...toRecord(detail),
      original: detail.body_text || "",
      bodyHtml: detail.body_html || "",
      analysis: detail.analysis ?? null,
      attachments: detail.attachments.map(toAttachment),
    };
  } catch (error) {
    if (error instanceof ApiError && error.statusCode === 404) {
      return null;
    }
    throw error;
  }
}

/** 归档一封邮件。 */
export async function archiveEmail(emailId: string): Promise<string> {
  const response = await request<{ status: string }>(
    `/emails/${emailId}/actions`,
    { method: "POST", data: { action: "archive" } }
  );
  clearInboxCache();
  return response.status;
}

/** 标记一封邮件为重要待处理。 */
export async function markEmailImportant(emailId: string): Promise<string> {
  const response = await request<{ status: string }>(
    `/emails/${emailId}/actions`,
    { method: "POST", data: { action: "important" } }
  );
  clearInboxCache();
  return response.status;
}

/** 邮件操作结果；todo 额外返回是否建了日程。 */
export interface EmailActionResult {
  status: string;
  schedule_created: boolean;
  missing_time: boolean;
}

/** 对邮件执行快捷操作（待办/完成/删除/归档/不提醒/撤销）。 */
async function applyEmailAction(
  emailId: string,
  action:
    | "todo"
    | "complete"
    | "delete"
    | "not_interested"
    | "snooze"
    | "restore"
    | "archive"
): Promise<EmailActionResult> {
  const response = await request<EmailActionResult>(
    `/emails/${emailId}/actions`,
    { method: "POST", data: { action } }
  );
  clearInboxCache();
  return response;
}

/** 待办：标为重要待处理，服务端自动按研判时间建日程。 */
export function todoEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "todo");
}

/** 完成：移入已完成。 */
export function completeEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "complete");
}

/** 不感兴趣：归档并打标。 */
export function notInterestedEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "not_interested");
}

/** 删除：只移除当前用户收件箱中的这封邮件。 */
export function deleteEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "delete");
}

/** 不提醒：把邮件移入稍后提醒。 */
export function snoozeEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "snooze");
}

/** 撤销/恢复：把邮件恢复为待处理。 */
export function restoreEmail(emailId: string): Promise<EmailActionResult> {
  return applyEmailAction(emailId, "restore");
}

export type EmailFeedbackType = "not_important" | "important" | "wrong_time";

/** 提交对研判结果的纠正（不重要/很重要/时间错了）。 */
export async function submitEmailFeedback(
  emailId: string,
  feedbackType: EmailFeedbackType,
  note?: string
): Promise<string> {
  const response = await request<{ status: string }>(
    `/emails/${emailId}/feedback`,
    { method: "POST", data: { feedback_type: feedbackType, note } }
  );
  clearInboxCache();
  return response.status;
}

/** 下载附件到本地临时路径。 */
export function downloadAttachment(
  emailId: string,
  attachmentId: string
): Promise<string> {
  return downloadFile(`/emails/${emailId}/attachments/${attachmentId}`);
}

/** 下载整封邮件的 .eml 文件（原文渲染失败时的兜底）。 */
export function downloadOriginalEml(emailId: string): Promise<string> {
  return downloadFile(`/emails/${emailId}/original.eml`);
}

/** 下载整封邮件的纯文本（复制纯文本的兜底通道）。 */
export function downloadOriginalText(emailId: string): Promise<string> {
  return downloadFile(`/emails/${emailId}/original.text`);
}

/** 归档简报。 */
export interface EmailDigest {
  id?: string;
  title?: string;
  summary: string;
  email_count: number;
  generated_at: string;
  items: ApiEmail[];
}

/** 归档简报历史卡片。 */
export interface ArchiveDigestSummary {
  id: string;
  title: string;
  summary: string;
  email_count: number;
  generated_at: string;
  window_start: string;
  window_end: string;
}

interface ArchiveDigestList {
  items: ArchiveDigestSummary[];
}

export function fetchDigest(digestId?: string): Promise<EmailDigest> {
  const query = digestId ? `?digest_id=${encodeURIComponent(digestId)}` : "";
  return request<EmailDigest>(`/emails/digest${query}`);
}

export function fetchDigestList(limit = 20): Promise<ArchiveDigestSummary[]> {
  return request<ArchiveDigestList>(`/emails/digests?limit=${limit}`).then(
    (response) => response.items
  );
}

/** 本地过滤：发件人、标题、摘要。 */
export function filterEmails(emails: EmailRecord[], keyword: string): EmailRecord[] {
  const query = keyword.trim().toLowerCase();
  if (!query) {
    return emails;
  }
  return emails.filter((email) =>
    [
      email.sender,
      email.senderAddress,
      email.subject,
      email.snippet,
      email.analysisSummary,
    ]
      .join(" ")
      .toLowerCase()
      .includes(query)
  );
}
