"""邮件列表、详情与操作响应结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EmailAttachmentInfo(BaseModel):
    """附件元数据；内容通过单独接口按需下载。"""

    id: str
    filename: str
    content_type: str
    size_bytes: int


class EmailListItem(BaseModel):
    """收件箱中的一封邮件。"""

    id: str
    mailbox_id: str
    mailbox_address: str
    subject: str
    sender_name: str | None
    sender_address: str
    snippet: str
    #: AI 研判摘要（guess.summary）；未研判时为空字符串。
    analysis_summary: str = ""
    #: 分流决策（push/digest/archive）；未研判时为 null。
    decision: str | None = None
    #: AI 判定重要性：important / normal / low。
    importance: str | None = None
    #: 时间维度的紧急性：urgent / today / this_week / later。
    urgency: str | None = None
    #: AI 研判出的主题 code 列表。
    topics: list[str] = Field(default_factory=list)
    #: 归档来源：ai=AI 自动归档；manual=手动归档；None=未归档。
    archive_reason: str | None = None
    #: 面向用户的归档理由（规则生成）。
    archive_reason_text: str | None = None
    #: 非重要但进入 Top 3 推荐，展示「AI 推荐」。
    ai_recommended: bool = False
    #: 面向用户的推荐理由（规则生成）。
    ai_recommend_reason: str | None = None
    #: 活跃度：active / low。
    activity: str = "active"
    #: 是否标记不感兴趣。
    not_interested: bool = False
    #: 完成时间；未完成时为 null。
    completed_at: datetime | None = None
    #: 已过最后活动时间（仅待处理有意义）。
    expired: bool = False
    received_at: datetime
    has_attachments: bool
    status: str


class EmailDetailResponse(EmailListItem):
    """邮件详情：正文、原文 HTML、AI 研判结果与附件元数据。"""

    body_text: str
    #: 邮件原文 HTML（已清洗，cid 图片已内联）；为空时前端退回纯文本。
    body_html: str
    #: skill/email-analysis 输出的 JSON（未研判时为 null）。
    analysis: dict[str, object] | None
    attachments: list[EmailAttachmentInfo]


class EmailListResponse(BaseModel):
    """当前用户的邮件列表，按收件时间倒序。"""

    items: list[EmailListItem]
    total: int


class EmailDigestResponse(BaseModel):
    """归档简报。"""

    id: str = ""
    title: str = ""
    summary: str
    email_count: int
    generated_at: datetime
    items: list[EmailListItem] = Field(default_factory=list)


class ArchiveDigestSummary(BaseModel):
    """归档简报列表卡片。"""

    id: str
    title: str
    summary: str
    email_count: int
    generated_at: datetime
    window_start: datetime
    window_end: datetime


class ArchiveDigestListResponse(BaseModel):
    """按时间倒序的归档简报列表。"""

    items: list[ArchiveDigestSummary] = Field(default_factory=list)


class EmailActionRequest(BaseModel):
    """邮件操作。

    - `archive`：归档；
    - `important`：标为重要待处理；
    - `todo`：待办（标为重要待处理 + 自动按研判时间建日程）；
    - `complete`：标记已完成；
    - `delete`：从当前用户的收件箱移除（软删除，不动物理邮件）；
    - `not_interested`：不感兴趣（自动归档并打标）；
    - `snooze`：不提醒；
    - `restore`：撤销，恢复为待处理。
    """

    action: Literal[
        "archive",
        "important",
        "todo",
        "complete",
        "delete",
        "not_interested",
        "snooze",
        "restore",
    ]


class EmailActionResponse(BaseModel):
    """操作后的邮件状态。"""

    status: str
    #: 待办操作是否成功创建了日程；没有识别到时间时为 False。
    schedule_created: bool = False
    #: 待办操作时研判 JSON 里是否缺少可用日期。
    missing_time: bool = False


class EmailFeedbackRequest(BaseModel):
    """用户对研判结果的纠正。

    - `not_important`：这封不重要/判错了 → 归档；
    - `important`：这封很重要 → 移回待处理（救援）；
    - `wrong_time`：时间错了 → 仅记录，不改状态（note 填正确时间）。
    """

    feedback_type: Literal["not_important", "important", "wrong_time"]
    note: str | None = Field(default=None, max_length=500)
