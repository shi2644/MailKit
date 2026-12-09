/**
 * 前端领域模型。
 *
 * 全部字段来源于服务端真实数据；没有对应接口的功能不在前端展示。
 */

/** 邮件处理状态（与服务端 EmailStatus 对齐）。 */
export type EmailStatus =
  | "received"
  | "assessing"
  | "pending"
  | "snoozed"
  | "handled"
  | "archived"
  | "deleted"
  | "failed";

/** 附件元数据；内容按需从服务端下载。 */
export interface EmailAttachment {
  id: string;
  name: string;
  size: string;
  contentType: string;
}

/** skill/email-analysis 输出的时间条目（字段与 0.3 schema 对齐）。 */
export interface SkillTime {
  kind: "range" | "point";
  type: string;
  start_date: string | null;
  start_time: string | null;
  end_date: string | null;
  end_time: string | null;
  raw: string;
  /** 时间抽取置信度；只把 ≥0.9 的节点展示为可添加日程。 */
  confidence?: number;
}

/** skill 输出的一条链接（描述与 URL 一一对应）。 */
export interface SkillLink {
  description: string;
  url: string;
  confidence?: number;
}

/** skill 输出中的一条事项（含报名信息与补充信息）。 */
export interface SkillKeyPoint {
  subject: string;
  status: string | null;
  location: string | null;
  materials: string[];
  fee: string | null;
  channel: string | null;
  /** 新格式为 SkillLink；旧数据是 URL 字符串。 */
  links: Array<SkillLink | string>;
  notes: string[];
}

/** skill/email-analysis 输出 JSON（详情页按需取用）。 */
export interface SkillAnalysis {
  schema_version: string;
  source?: {
    subject?: string;
    from?: { name: string | null; address: string };
  };
  guess?: {
    summary?: string;
    /** 用于创建日程的短标题（≤50 字）。 */
    schedule_summary?: string;
    times?: SkillTime[];
    key_points?: SkillKeyPoint[];
    /** 对收件人的要求或期望，每条为「含义：内容」。 */
    precautions?: string[];
    intent?: { primary?: string; all?: string[] };
    is_event?: boolean;
    interest_points?: { category?: string; tags?: string[] } | null;
    missed_impact?: { description?: string; score?: number };
    /** 一邮件多事件（≥2 条）时填写；单事件为空。 */
    events?: SkillEvent[];
  };
  overall_confidence?: number;
  /** worker 派生的四象限结论（不在 skill 输出内，写回 JSON 顶层）。 */
  assessment?: {
    importance?: string;
    score?: number;
    urgency?: string;
    urgency_score?: number;
    decision?: string;
    /** 规则加分（0–100 制），课程/考试/老师规则命中时为正数。 */
    boost?: number;
    /** 命中的加分规则：course_exam、teacher 或两者组合。 */
    boost_reason?: string | null;
  };
}

/** 多事件邮件中的一条独立事项（字段规则与顶层同名一致）。 */
export interface SkillEvent {
  summary: string;
  /** 该事件的日程标题（≤50 字）。 */
  schedule_summary: string;
  times: SkillTime[];
  key_points: SkillKeyPoint[];
  precautions: string[];
}

/** 一封邮件（列表与详情共用）。 */
export interface EmailRecord {
  id: string;
  /** 所属绑定邮箱。 */
  mailboxId: string;
  mailbox: string;
  sender: string;
  senderAddress: string;
  avatarText: string;
  /** 展示用时间：09:12 / 昨天 / 11 月 18 日。 */
  timeLabel: string;
  subject: string;
  /** 服务端截取的正文摘要。 */
  snippet: string;
  /** AI 研判的一句话摘要；列表主文案，优先于 snippet。 */
  analysisSummary: string;
  status: EmailStatus;
  archived: boolean;
  /** 已完成（服务端 status=handled）。 */
  completed: boolean;
  /** 已标记为「重要待处理」。 */
  important: boolean;
  /** AI 判定重要性：important / normal / low。 */
  importance?: string | null;
  /** 时间维度紧急性。 */
  urgency?: string | null;
  /** 进入推荐评价并入选的非重要邮件。 */
  aiRecommended?: boolean;
  /** 推荐理由（规则生成）。 */
  aiRecommendReason?: string | null;
  /** 归档来源：ai / manual。 */
  archiveReason?: string | null;
  /** 归档理由（规则生成）。 */
  archiveReasonText?: string | null;
  /** 活跃度：active / low。 */
  activity?: string;
  /** 是否不感兴趣。 */
  notInterested?: boolean;
  /** 完成时间（秒）。 */
  completedAt?: number;
  /** 已过最后活动时间。 */
  expired?: boolean;
  /** 分流决策（push/digest/archive）；未研判时为 null。 */
  decision: string | null;
  hasAttachments: boolean;
  attachments: EmailAttachment[];
  /** 详情接口返回的完整正文；列表为空字符串。 */
  original: string;
  /** 邮件原文 HTML（已清洗，cid 图片已内联）；列表为空字符串。 */
  bodyHtml: string;
  /** AI 研判 JSON；未研判时为 null。 */
  analysis: SkillAnalysis | null;
  /** 收件时间（秒级时间戳），用于排序与统计。 */
  receivedAt: number;
}

/** 收件箱页签。 */
export type InboxTab = "pending" | "archived" | "completed" | "all";

/** 收件箱聚合数据。 */
export interface InboxData {
  pendingCount: number;
  allCount: number;
  archivedCount: number;
  /** 已完成邮件数量。 */
  completedCount: number;
  /** 今天收到的邮件数量。 */
  todayCount: number;
  /** 今天收到且已归档的邮件数量。 */
  todayArchivedCount: number;
  /** 今天收到且待处理（未归档）的邮件数量。 */
  todayPendingCount: number;
  emails: EmailRecord[];
}

/** 日程紧急度。 */
export type Urgency = "urgent" | "soon" | "week";

/** 一条日程。 */
export interface ScheduleItem {
  id: string;
  title: string;
  /** 展示用时间：09:30 – 10:30。 */
  timeLabel: string;
  /** 来源：来自邮件 / 自定义添加。 */
  source: string;
  /** 来源类型：邮件或手动。 */
  sourceType: "email" | "manual";
  /** 对应邮件 ID，可跳转详情。 */
  emailId?: string;
  urgency: Urgency;
  done: boolean;
  /** yyyy-mm-dd（本地时区），用于日历圆点。 */
  date: string;
  /** 服务端返回的秒级开始/结束时间；用于排序、订阅与系统日历。 */
  start?: number;
  end?: number;
  /** 完成时间（秒），用于「最近一周已完成」折叠区。 */
  completedAt?: number;
  /** 日程类型，用于颜色与标题前缀。 */
  kind?: string;
  /** 地点（自动日程可能包含详细地点）。 */
  location?: string;
  /** 备注：地点、链接、材料、注意事项等。 */
  notes?: string;
}

/** 我的页统计（真实数据计算）。 */
export interface MonthlyStats {
  received: number;
  scheduled: number;
  mailboxes: number;
}
