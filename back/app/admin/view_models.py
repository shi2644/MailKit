"""管理后台只读视图模型。

后台按用户要求展示完整数据（不脱敏），用于人工检查 AI 邮件处理质量。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class DashboardStats:
    """仪表盘统计；只保留当前数据库里真实产出的指标。"""

    users: int
    mailboxes: int
    emails: int
    today_emails: int
    pending: int
    calendar_events: int
    email_schedules: int
    #: 成功研判数（失败记录单独统计）。
    assessments: int
    assessments_failed: int
    unassessed: int
    important: int
    low_confidence: int
    #: 分析缓存条目数与累计命中次数。
    cache_entries: int
    cache_hits: int
    #: 活动告警数与最近 24 小时自检次数。
    active_alerts: int
    checks_24h: int
    decision_counts: tuple[tuple[str, int], ...]
    recent: tuple[AnalysisRow, ...]


@dataclass(frozen=True)
class PersonaRow:
    """用户角色画像。"""

    id: str
    name: str
    subtitle: str
    description: str
    topics: tuple[str, ...]
    priority: str
    is_active: bool


@dataclass(frozen=True)
class UserRow:
    """用户列表行。"""

    id: str
    login_email: str
    display_name: str
    status: str
    onboarding_state: str
    mailbox_count: int
    analysis_count: int
    persona_count: int
    persona_names: tuple[str, ...]
    last_login_at: datetime | None
    created_at: datetime | None


@dataclass(frozen=True)
class MailboxRow:
    """邮箱列表行。"""

    id: str
    provider: str
    address: str
    status: str
    last_sync_at: datetime | None


@dataclass(frozen=True)
class ProfileRow:
    """全局画像。"""

    identity_type: str
    stage: str | None
    major: str | None
    research_directions: tuple[str, ...]
    work_content: str | None
    personality: tuple[str, ...]
    mbti: str | None
    wants: tuple[str, ...]
    interests: tuple[str, ...]
    rhythms: tuple[str, ...]
    reminder_intensity: str
    status: str
    source: str
    version: int
    updated_at: datetime


@dataclass(frozen=True)
class ProfileFactRow:
    """一条当前生效的画像事实。"""

    category: str
    key: str
    value: str
    polarity: str | None
    strength: int
    status: str
    updated_at: datetime


@dataclass(frozen=True)
class TopicWeightRow:
    """用户关注主题及权重。"""

    code: str
    name: str
    category: str
    weight: int
    muted: bool


@dataclass(frozen=True)
class CalendarEventRow:
    """用户日程。"""

    id: str
    title: str
    start_at: datetime
    end_at: datetime
    all_day: bool
    location: str | None
    source: str
    status: str
    urgency: str
    source_email_id: str | None
    source_email_subject: str | None


@dataclass(frozen=True)
class DigestRow:
    """每日摘要。"""

    date: date
    total_count: int
    pending_count: int
    archived_count: int
    event_count: int
    generated_at: datetime
    read_at: datetime | None


@dataclass(frozen=True)
class NotificationRow:
    """通知记录。"""

    id: str
    type: str
    title: str
    body: str
    status: str
    scheduled_at: datetime | None
    sent_at: datetime | None
    email_id: str | None


@dataclass(frozen=True)
class DeviceRow:
    """设备。"""

    id: str
    platform: str
    app_version: str | None
    timezone: str | None
    last_active_at: datetime | None


@dataclass(frozen=True)
class AuthSessionRow:
    """登录会话。"""

    id: str
    device_label: str
    status: str
    expires_at: datetime
    last_used_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class ConsentRow:
    """同意记录。"""

    consent_type: str
    version: str
    granted_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class AuditLogRow:
    """审计日志。"""

    event: str
    target: str | None
    result: str
    created_at: datetime


@dataclass(frozen=True)
class UserDetail:
    """用户详情页数据。"""

    user: UserRow
    personas: tuple[PersonaRow, ...]
    profile: ProfileRow | None
    topic_weights: tuple[TopicWeightRow, ...]
    mailboxes: tuple[MailboxRow, ...]
    calendar_events: tuple[CalendarEventRow, ...]
    digests: tuple[DigestRow, ...]
    notifications: tuple[NotificationRow, ...]
    devices: tuple[DeviceRow, ...]
    auth_sessions: tuple[AuthSessionRow, ...]
    consents: tuple[ConsentRow, ...]
    audit_logs: tuple[AuditLogRow, ...]
    recent_analyses: tuple[AnalysisRow, ...]


@dataclass(frozen=True)
class AnalysisRow:
    """邮件分析列表行。"""

    email_id: str
    user_email: str
    user_display_name: str
    mailbox_provider: str
    mailbox_address: str
    subject: str
    sender: str
    received_at: datetime
    decision: str
    importance: str
    urgency: str
    urgency_score: float
    topics: tuple[str, ...]
    email_status: str
    archive_reason_text: str | None
    score: int
    confidence: float
    summary: str
    feedback_type: str | None
    model_version: str
    has_attachments: bool


@dataclass(frozen=True)
class AssessmentRow:
    """研判详情。"""

    importance: str
    urgency: str
    urgency_score: float
    topics: tuple[str, ...]
    score: int
    confidence: float
    decision: str
    summary: str
    why_text: str
    reasons: list[dict[str, object]] | None
    extracted: dict[str, object] | None
    #: 完整研判 JSON（含 source/guess/overall_confidence）。
    analysis_json: dict[str, object] | None
    reasoning_steps: list[dict[str, object]] | None
    model_version: str
    prompt_version: str
    latency_ms: int | None
    status: str
    assessed_at: datetime


@dataclass(frozen=True)
class AttachmentRow:
    """附件元数据；内容通过下载路由读取。"""

    id: str
    filename: str
    content_type: str
    size_bytes: int
    is_image: bool


@dataclass(frozen=True)
class AttachmentContent:
    """附件二进制内容。"""

    id: str
    filename: str
    content_type: str
    content: bytes


@dataclass(frozen=True)
class FeedbackRow:
    """用户反馈行。"""

    feedback_type: str
    note: str | None
    created_at: datetime


@dataclass(frozen=True)
class ActionRow:
    """用户动作行。"""

    action: str
    created_at: datetime


@dataclass(frozen=True)
class AnnotationRow:
    """管理员对研判 JSON 的改进建议。"""

    id: str
    suggestion: str
    admin_email: str
    analysis_json: dict[str, object] | None
    model_version: str
    prompt_version: str
    created_at: datetime


@dataclass(frozen=True)
class EvaluationRow:
    """管理员对研判流程的结构化评价。"""

    id: str
    admin_email: str
    overall_rating: int
    ratings: dict[str, int]
    tags: tuple[str, ...]
    comment: str
    analysis_json: dict[str, object] | None
    model_version: str
    prompt_version: str
    created_at: datetime


@dataclass(frozen=True)
class AnalysisDetail:
    """邮件分析详情，含原文、附件与推理过程。"""

    email_id: str
    user_id: str
    user_email: str
    user_display_name: str
    mailbox_provider: str
    mailbox_address: str
    subject: str
    sender: str
    recipients: tuple[str, ...]
    received_at: datetime
    status: str
    body_text: str
    body_html: str
    body_sha256: str | None
    analysis_source: str | None
    archive_reason_text: str | None
    attachments: tuple[AttachmentRow, ...]
    personas: tuple[PersonaRow, ...]
    profile: ProfileRow | None
    profile_topics: tuple[TopicWeightRow, ...]
    profile_facts: tuple[ProfileFactRow, ...]
    assessment: AssessmentRow | None
    feedback: tuple[FeedbackRow, ...]
    actions: tuple[ActionRow, ...]
    annotations: tuple[AnnotationRow, ...] = ()
    evaluations: tuple[EvaluationRow, ...] = ()
