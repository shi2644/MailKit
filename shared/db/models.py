"""共享数据库模型。

用户 API、后台任务与管理后台共用同一套表结构；本模块只定义 ORM，
不包含业务逻辑。所有时间字段按 UTC 存储，展示时再转本地时区。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


class User(Base):
    """用户账号与登录身份。"""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    login_email: Mapped[str | None] = mapped_column(
        String(254), unique=True, index=True
    )
    display_name: Mapped[str | None] = mapped_column(String(50))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    #: 小程序 openid；微信一键登录时写入。
    wechat_openid: Mapped[str | None] = mapped_column(String(128), unique=True)
    #: 微信开放平台 UnionID；小程序与服务号靠它识别为同一个人。
    wechat_unionid: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True
    )
    #: 服务号 openid；由 wechat_demo 通过内部接口写入。
    wechat_mp_openid: Mapped[str | None] = mapped_column(
        String(128), unique=True, index=True
    )
    apple_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    locale: Mapped[str] = mapped_column(String(20), default="zh-CN")
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Shanghai")
    onboarding_state: Mapped[str] = mapped_column(String(30), default="registered")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    profile: Mapped[UserProfile | None] = relationship(
        back_populates="user", uselist=False
    )
    personas: Mapped[list[UserPersona]] = relationship(back_populates="user")
    profile_topics: Mapped[list[ProfileTopic]] = relationship(back_populates="user")
    profile_facts: Mapped[list[ProfileFact]] = relationship(back_populates="user")
    profile_evidence: Mapped[list[ProfileEvidence]] = relationship()
    mailboxes: Mapped[list[Mailbox]] = relationship(back_populates="user")
    devices: Mapped[list[Device]] = relationship(back_populates="user")
    calendar_events: Mapped[list[CalendarEvent]] = relationship(back_populates="user")
    daily_digests: Mapped[list[DailyDigest]] = relationship(back_populates="user")
    notifications: Mapped[list[Notification]] = relationship(back_populates="user")
    feedback: Mapped[list[EmailFeedback]] = relationship(back_populates="user")
    actions: Mapped[list[EmailAction]] = relationship(back_populates="user")
    profile_changes: Mapped[list[ProfileChange]] = relationship(back_populates="user")
    consent_records: Mapped[list[ConsentRecord]] = relationship(back_populates="user")
    audit_logs: Mapped[list[AuditLog]] = relationship(back_populates="user")
    auth_sessions: Mapped[list[AuthSession]] = relationship(back_populates="user")
    chat_sessions: Mapped[list[ChatSession]] = relationship(back_populates="user")


class WeChatBindCode(Base):
    """服务号 openid 与小程序用户的短期绑定码。

    只存 code 的哈希，不存明文；一个 openid 同时只保留最新未消费的一条。
    """

    __tablename__ = "wechat_bind_codes"
    __table_args__ = (
        Index(
            "ix_wechat_bind_codes_openid_created",
            "mp_openid",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    mp_openid: Mapped[str] = mapped_column(String(128), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UserProfile(Base):
    """用户的全局画像：身份、阶段、研究方向与提醒偏好。"""

    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    identity_type: Mapped[str] = mapped_column(String(20), default="other")
    stage: Mapped[str | None] = mapped_column(String(20))
    major: Mapped[str | None] = mapped_column(String(100))
    research_directions: Mapped[list[str] | None] = mapped_column(JSON)
    work_content: Mapped[str | None] = mapped_column(String(500))
    #: 性格关键词，如理性、好奇、慢热。
    personality: Mapped[list[str] | None] = mapped_column(JSON)
    #: MBTI，统一大写；未提供时为空。
    mbti: Mapped[str | None] = mapped_column(String(20))
    #: 想做的事/想尝试的事，短句列表。
    wants: Mapped[list[str] | None] = mapped_column(JSON)
    interests: Mapped[list[str] | None] = mapped_column(JSON)
    rhythms: Mapped[list[str] | None] = mapped_column(JSON)
    reminder_intensity: Mapped[str] = mapped_column(
        String(30), default="important_instant"
    )
    status: Mapped[str] = mapped_column(String(20), default="empty")
    source: Mapped[str] = mapped_column(String(20), default="onboarding")
    version: Mapped[int] = mapped_column(Integer, default=1)
    #: 可扩展画像事实（如 answered_slots / skipped_slots / 自定义维度）。
    #: 新增稳定维度前先放这里，避免频繁迁移。
    extras: Mapped[dict[str, object] | None] = mapped_column(
        JSON, comment="可扩展画像事实；稳定后再升为独立列"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="profile")


class Topic(Base):
    """关注主题字典（系统预置 + 用户自定义）。"""

    __tablename__ = "topics"

    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    category: Mapped[str] = mapped_column(String(30), default="custom")
    is_system: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    profile_links: Mapped[list[ProfileTopic]] = relationship(back_populates="topic")
    assessment_links: Mapped[list[AssessmentTopic]] = relationship(
        back_populates="topic"
    )


class ProfileTopic(Base):
    """用户关注的主题与权重。"""

    __tablename__ = "profile_topics"
    __table_args__ = (
        UniqueConstraint("user_id", "topic_code", name="uq_profile_topics_user_topic"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    topic_code: Mapped[str] = mapped_column(
        ForeignKey("topics.code", ondelete="CASCADE"), index=True
    )
    weight: Mapped[int] = mapped_column(Integer, default=5)
    muted: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(20), default="onboarding")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="profile_topics")
    topic: Mapped[Topic] = relationship(back_populates="profile_links")


class ProfileFact(Base):
    """可扩展的画像事实：角色、喜好、状态、目标、约束等。

    一条记录代表一段时间内有效的一个事实。事实变化时关闭旧记录并新增，
    不覆盖历史；`valid_to` 为空表示仍在生效。
    """

    __tablename__ = "profile_facts"
    __table_args__ = (
        Index(
            "ix_profile_facts_user_category_status",
            "user_id",
            "category",
            "status",
        ),
        Index("ix_profile_facts_user_key", "user_id", "key"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: identity / preference / state / goal / constraint / context / trait
    category: Mapped[str] = mapped_column(String(30), index=True)
    #: 语义键，如 role、preference、life_state、goal、city
    key: Mapped[str] = mapped_column(String(50))
    #: 事实值，允许字符串、数组或对象。
    value: Mapped[object] = mapped_column(JSON)
    #: 仅 preference 使用：like / dislike / neutral。
    polarity: Mapped[str | None] = mapped_column(String(10))
    #: 强度 0–10，喜好程度或状态强度。
    strength: Mapped[int] = mapped_column(Integer, default=5)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    source: Mapped[str] = mapped_column(String(20), default="chat")
    #: active / superseded / ended / archived
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    mention_count: Mapped[int] = mapped_column(Integer, default=1)
    #: 可选来源证据：chat_message_id / email_id，不存正文。
    evidence: Mapped[dict[str, object] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="profile_facts")


class ProfileEvidence(Base):
    """画像事实的来源证据：聊天自述、邮件/日程行为、用户确认。

    只记录动作与引用，不保存邮件正文或聊天原文；`note` 是一句短说明。
    """

    __tablename__ = "profile_evidence"
    __table_args__ = (
        Index(
            "ix_profile_evidence_user_observed",
            "user_id",
            "observed_at",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: 关联的事实；观察先于事实产生时为空。
    fact_id: Mapped[str | None] = mapped_column(
        ForeignKey("profile_facts.id", ondelete="SET NULL"), index=True
    )
    #: chat_statement / email_action / calendar_action / user_verdict / observation
    kind: Mapped[str] = mapped_column(String(20))
    #: email / calendar_event / chat_message / profile。
    ref_type: Mapped[str | None] = mapped_column(String(20))
    ref_id: Mapped[str | None] = mapped_column(String(36))
    #: positive / negative / neutral。
    signal: Mapped[str] = mapped_column(String(10), default="neutral")
    weight: Mapped[float] = mapped_column(Float, default=0.5)
    #: 一句短说明，不存正文。
    note: Mapped[str | None] = mapped_column(String(200))
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ChatSession(Base):
    """聊天会话：原文按会话归档，摘要用于长对话压缩。

    `summary` 覆盖更早的消息；仍留在上下文窗口内的消息
    `summarized_at` 为空。会话只保存聊天文本与目标引用，不保存邮件正文。
    """

    __tablename__ = "chat_sessions"
    __table_args__ = (
        Index("ix_chat_sessions_user_last_active", "user_id", "last_active_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: 更早对话的滚动摘要；不包含邮件正文。
    summary: Mapped[str | None] = mapped_column(Text)
    summary_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    #: 多轮动作的待补全状态，如日程/长计划草稿；只存结构化字段。
    state: Mapped[dict[str, object] | None] = mapped_column(
        JSON, comment="多轮动作状态：calendar_draft / plan_draft"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    user: Mapped[User] = relationship(back_populates="chat_sessions")
    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class ChatMessage(Base):
    """一条聊天原文。

    `targets` 只存对象 id 与标题，供后续对话解析“第二封/刚才那个”；
    `summarized_at` 非空表示已压缩进会话摘要，不再进入模型上下文。
    """

    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_session_created", "session_id", "created_at"),
        Index(
            "ix_chat_messages_session_summarized", "session_id", "summarized_at"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )
    #: user / assistant。
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    #: 助手回复命中的编排任务与动作，用于统计与后续指代解析。
    task: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str | None] = mapped_column(String(20))
    targets: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)
    summarized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class ChatTrace(Base):
    """一轮对话的 Agent 轨迹：路由、执行步骤与模型调用记录。

    模型调用保存送给模型的消息与返回内容，仅用于管理后台排查；
    随助手消息级联删除，不写入日志。
    """

    __tablename__ = "chat_traces"
    __table_args__ = (
        Index("ix_chat_traces_user_created", "user_id", "created_at"),
        Index("ix_chat_traces_session_created", "session_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )
    #: 对应的助手消息；消息清理时级联删除轨迹。
    message_id: Mapped[str | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True
    )
    task: Mapped[str] = mapped_column(String(20), default="chat")
    action: Mapped[str] = mapped_column(String(30), default="none")
    #: rule / llm / legacy / verdict / state / fallback。
    route_source: Mapped[str] = mapped_column(String(20), default="rule")
    #: 路由或模型给出的一句话判断依据。
    reason: Mapped[str | None] = mapped_column(String(300))
    keyword: Mapped[str | None] = mapped_column(String(100))
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    route_ms: Mapped[int | None] = mapped_column(Integer)
    handler_ms: Mapped[int | None] = mapped_column(Integer)
    #: 结构化执行步骤：[{step,title,detail,elapsed_ms}]。
    steps: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)
    #: 本轮所有模型调用：[{seq,purpose,model,messages,response,error,latency_ms}]。
    llm_calls: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSON, comment="本轮模型调用的提示词与输出，仅后台排查"
    )
    #: 助手回复，便于列表快速预览。
    reply: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AgentIssueReport(Base):
    """用户对助手回复的问题反馈。

    用户在聊天输入框以 `/err` 开头说明问题；这类消息只存档，不进入
    Agent 编排。`context` 保存反馈时的最近对话与上一轮轨迹快照，
    便于后台统一分析。
    """

    __tablename__ = "agent_issue_reports"
    __table_args__ = (
        Index("ix_agent_issue_reports_status_created", "status", "created_at"),
        Index("ix_agent_issue_reports_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: 反馈时所在的会话；会话清理后置空，但问题记录保留。
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="SET NULL"), index=True
    )
    #: app（H5 / 小程序）或 wechat（服务号）。
    source: Mapped[str] = mapped_column(String(20), default="app", index=True)
    issue_text: Mapped[str] = mapped_column(Text)
    #: 最近对话、会话摘要与上一轮 Agent 轨迹快照。
    context: Mapped[dict[str, object] | None] = mapped_column(JSON)
    #: open / resolved / ignored。
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    admin_note: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentFailure(Base):
    """助手无法正常返回时的自动留痕。

    只记录请求文本、阶段和错误原因，供后台定位“卡住/无回复”；
    不保存模型完整提示词或邮件正文。
    """

    __tablename__ = "agent_failures"
    __table_args__ = (
        Index("ix_agent_failures_source_created", "source", "created_at"),
        Index("ix_agent_failures_stage_created", "stage", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="SET NULL"), index=True
    )
    #: app（H5 / 小程序）或 wechat（服务号）。
    source: Mapped[str] = mapped_column(String(20), default="app", index=True)
    #: orchestrate / route / handler / empty_reply / wechat_api / timeout。
    stage: Mapped[str] = mapped_column(String(30), default="orchestrate", index=True)
    request_text: Mapped[str] = mapped_column(Text)
    #: 一句话原因，例如 TimeoutError: ...
    reason: Mapped[str] = mapped_column(String(500))
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class UserPersona(Base):
    """用户设定的场景角色画像，一个用户可以有多个。

    与 `UserProfile` 的区别：Profile 是全局身份与偏好，Persona 是
    「学生 / 求职者 / 独立开发者」这类并列场景，便于分别匹配邮件。
    """

    __tablename__ = "user_personas"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(50))
    subtitle: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    topics: Mapped[list[str] | None] = mapped_column(JSON)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="personas")


class Mailbox(Base):
    """用户绑定的邮箱。"""

    __tablename__ = "mailboxes"
    __table_args__ = (
        # 软删后允许重新绑定同一地址，因此唯一性只约束未解绑记录。
        Index(
            "uq_mailboxes_user_address_active",
            "user_id",
            "address",
            unique=True,
            postgresql_where=text("unbound_at IS NULL"),
            sqlite_where=text("unbound_at IS NULL"),
        ),
        # 同一物理邮箱（含不同写法的别名）在任意用户下都只能有一条有效绑定。
        Index(
            "uq_mailboxes_canonical_active",
            "canonical_address",
            unique=True,
            postgresql_where=text("unbound_at IS NULL"),
            sqlite_where=text("unbound_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(30))
    address: Mapped[str] = mapped_column(String(254))
    # 规范化后的邮箱键：去掉大小写、加号子地址与 Gmail 点号，
    # QQ 数字邮箱统一为 @qq.com，用于阻止同一邮箱重复绑定。
    canonical_address: Mapped[str | None] = mapped_column(String(254))
    display_name: Mapped[str | None] = mapped_column(String(50))
    auth_type: Mapped[str] = mapped_column(String(20), default="imap")
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    is_default: Mapped[bool] = mapped_column(default=False)
    sync_cursor: Mapped[str | None] = mapped_column(String(255))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(200))
    forward_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    unbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="mailboxes")
    emails: Mapped[list[Email]] = relationship(back_populates="mailbox")
    aliases: Mapped[list[MailboxAlias]] = relationship(back_populates="mailbox")


class Email(Base):
    """邮件原文与元数据；后台需要查看完整内容以监控处理质量。"""

    __tablename__ = "emails"
    __table_args__ = (
        UniqueConstraint(
            "mailbox_id",
            "provider_message_id",
            name="uq_emails_mailbox_message",
        ),
        Index("ix_emails_fingerprint", "fingerprint"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    provider_message_id: Mapped[str] = mapped_column(String(255))
    thread_id: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(500), default="")
    sender_name: Mapped[str | None] = mapped_column(String(200))
    sender_address: Mapped[str] = mapped_column(String(254), default="")
    recipients: Mapped[list[str] | None] = mapped_column(JSON)
    snippet: Mapped[str] = mapped_column(String(500), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    #: 活跃度：active=正常；low=低活跃（归档且过期且重要性低）。
    activity: Mapped[str] = mapped_column(String(10), default="active", index=True)
    #: 用户标记「不感兴趣」。
    not_interested: Mapped[bool] = mapped_column(default=False, index=True)
    #: 完成时间；用于已完成列表排序。
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: 进入归档状态的时间；归档简报只统计该时间之后新增的归档邮件。
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    #: 已被归档简报收录的时间；非空后不再重复总结。
    archive_digested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    #: 面向用户的归档理由；由规则生成，不调用模型。
    archive_reason_text: Mapped[str | None] = mapped_column(String(300))
    has_attachments: Mapped[bool] = mapped_column(default=False)
    provider_labels: Mapped[list[str] | None] = mapped_column(JSON)
    is_read_in_provider: Mapped[bool] = mapped_column(default=False)
    body_text: Mapped[str] = mapped_column(Text, default="")
    body_html: Mapped[str] = mapped_column(Text, default="")
    body_ref: Mapped[str | None] = mapped_column(String(500))
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    # 还原后原始正文（转发前内容）的 SHA-256，用于匹配已分析过的相同内容。
    body_sha256: Mapped[str | None] = mapped_column(
        String(64),
        index=True,
        comment="还原后原始正文（转发前）的 SHA-256，用于复用 AI 分析结果",
    )
    # 复用的 AI 分析结果 JSON；AI 研判未实现前只有缓存命中会写入。
    analysis_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON, comment="复用的 AI 分析结果 JSON（缓存命中时写入）"
    )
    # 分析来源：cache=按哈希复用，ai=AI 研判产生。
    analysis_source: Mapped[str | None] = mapped_column(
        String(20), comment="分析来源：cache=按哈希复用，ai=AI 研判产生"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    mailbox: Mapped[Mailbox] = relationship(back_populates="emails")
    assessment: Mapped[EmailAssessment | None] = relationship(
        back_populates="email", uselist=False
    )
    attachments: Mapped[list[EmailAttachment]] = relationship(back_populates="email")
    feedback: Mapped[list[EmailFeedback]] = relationship(back_populates="email")
    actions: Mapped[list[EmailAction]] = relationship(back_populates="email")
    calendar_events: Mapped[list[CalendarEvent]] = relationship(
        back_populates="source_email"
    )


class EmailAttachment(Base):
    """邮件附件；内容存放在数据库中，由后台按权限读取。"""

    __tablename__ = "email_attachments"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255), default="")
    content_type: Mapped[str] = mapped_column(
        String(100), default="application/octet-stream"
    )
    # 邮件的 Content-ID（去掉尖括号），用于把 HTML 中的 cid: 图片引用还原。
    content_id: Mapped[str | None] = mapped_column(String(255), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    is_inline: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    email: Mapped[Email] = relationship(back_populates="attachments")


class EmailAnalysisCache(Base):
    """按原始正文 SHA-256 缓存的 AI 分析结果；相同内容只分析一次。

    AI 研判流程完成分析后写入本表；后续邮件正文哈希命中时
    直接把 `analysis` 复制到 `emails.analysis_json`，跳过重复分析。
    """

    __tablename__ = "email_analysis_cache"
    __table_args__: ClassVar[dict[str, str]] = {
        "comment": "已分析邮件的原始正文 SHA-256 与 AI 分析结果缓存；相同内容只分析一次",
    }

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    body_sha256: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        comment="已分析邮件原始正文（转发前）的 SHA-256",
    )
    analysis: Mapped[dict[str, object] | None] = mapped_column(
        JSON, comment="AI 分析结果 JSON"
    )
    model_version: Mapped[str] = mapped_column(
        String(50), default="", comment="产出分析的模型版本"
    )
    hit_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="该结果被后续邮件复用的次数"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class EmailAssessment(Base):
    """AI 对单封邮件的研判结果。"""
    __tablename__ = "email_assessments"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), unique=True, index=True
    )
    #: AI 判定重要性：important / normal / low。
    importance: Mapped[str] = mapped_column(String(20), index=True)
    score: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[float] = mapped_column(Float)
    #: 时间维度的紧急性（四象限横轴）：urgent / today / this_week / later。
    urgency: Mapped[str] = mapped_column(String(20), index=True, default="later")
    #: 紧急性分数 0–1（按最早硬截止的临近程度），用于排序细化。
    urgency_score: Mapped[float] = mapped_column(Float, default=0.0)
    decision: Mapped[str] = mapped_column(String(20), index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    why_text: Mapped[str] = mapped_column(Text, default="")
    reasons: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)
    topics: Mapped[list[str] | None] = mapped_column(JSON)
    extracted: Mapped[dict[str, object] | None] = mapped_column(JSON)
    #: 完整研判 JSON（模型返回经结构修复与置信度复算后的完整对象）。
    analysis_json: Mapped[dict[str, object] | None] = mapped_column(
        JSON, comment="完整研判 JSON（source/guess/overall_confidence 全量结构）"
    )
    reasoning_steps: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(50), default="")
    prompt_version: Mapped[str] = mapped_column(String(50), default="")
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="success")
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    email: Mapped[Email] = relationship(back_populates="assessment")
    topic_links: Mapped[list[AssessmentTopic]] = relationship(
        back_populates="assessment"
    )


class AssessmentTopic(Base):
    """研判命中的主题及权重。"""

    __tablename__ = "assessment_topics"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id", "topic_code", name="uq_assessment_topics_assessment_topic"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    assessment_id: Mapped[str] = mapped_column(
        ForeignKey("email_assessments.id", ondelete="CASCADE"), index=True
    )
    topic_code: Mapped[str] = mapped_column(
        ForeignKey("topics.code", ondelete="CASCADE"), index=True
    )
    weight: Mapped[int] = mapped_column(Integer, default=0)

    assessment: Mapped[EmailAssessment] = relationship(back_populates="topic_links")
    topic: Mapped[Topic] = relationship(back_populates="assessment_links")


class EmailFeedback(Base):
    """用户对研判结果的反馈。"""

    __tablename__ = "email_feedback"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    feedback_type: Mapped[str] = mapped_column(String(30), index=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    email: Mapped[Email] = relationship(back_populates="feedback")
    user: Mapped[User] = relationship(back_populates="feedback")


class AnalysisAnnotation(Base):
    """管理员对某封邮件研判 JSON 的改进建议，作为 skill 调整的标注数据。"""

    __tablename__ = "analysis_annotations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    admin_email: Mapped[str] = mapped_column(String(254))
    suggestion: Mapped[str] = mapped_column(Text)
    #: 提交建议时的完整研判 JSON 快照，便于之后对比模型改动。
    analysis_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(50), default="")
    prompt_version: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AnalysisEvaluation(Base):
    """管理员对一次 AI 研判与推理流程的结构化评价。"""

    __tablename__ = "analysis_evaluations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    admin_email: Mapped[str] = mapped_column(String(254))
    overall_rating: Mapped[int] = mapped_column(Integer)
    #: {"accuracy":1-5,"time":1-5,"reasoning":1-5}
    ratings: Mapped[dict[str, int] | None] = mapped_column(JSON)
    #: 例如 ["时间错误","重要性误判","理由不足"]。
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    comment: Mapped[str] = mapped_column(Text, default="")
    analysis_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(50), default="")
    prompt_version: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class LearningSetting(Base):
    """数据学习服务的全局开关（单行配置，id 固定为 1）。"""

    __tablename__ = "learning_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(default=False)
    updated_by: Mapped[str | None] = mapped_column(String(254))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class GoldExample(Base):
    """人工确认的金标准邮件，可作为回归评测样本和 few-shot 示例。"""

    __tablename__ = "learning_gold_examples"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), unique=True, index=True
    )
    label_json: Mapped[dict[str, object]] = mapped_column(JSON)
    category: Mapped[str] = mapped_column(String(50), default="")
    #: 逗号分隔的匹配关键词，用于给相似邮件注入 few-shot 示例。
    keywords: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    is_few_shot: Mapped[bool] = mapped_column(default=False)
    created_by: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LearningReviewItem(Base):
    """高影响、低置信或研判失败的邮件，进入人工复核队列。"""

    __tablename__ = "learning_review_items"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), unique=True, index=True
    )
    reason: Mapped[str] = mapped_column(String(30), default="high_impact", index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    current_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    label_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    category: Mapped[str] = mapped_column(String(50), default="")
    keywords: Mapped[str] = mapped_column(String(255), default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(254))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LearningEvaluationRun(Base):
    """一次金标准回归评测。"""

    __tablename__ = "learning_evaluation_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    prompt_version: Mapped[str] = mapped_column(String(50), default="")
    model_version: Mapped[str] = mapped_column(String(50), default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    completed: Mapped[int] = mapped_column(Integer, default=0)
    metrics: Mapped[dict[str, object] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearningEvaluationResult(Base):
    """回归评测中单封金标准邮件的对比结果。"""

    __tablename__ = "learning_evaluation_results"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "gold_example_id",
            name="uq_learning_evaluation_results_run_gold",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("learning_evaluation_runs.id", ondelete="CASCADE"), index=True
    )
    gold_example_id: Mapped[str] = mapped_column(
        ForeignKey("learning_gold_examples.id", ondelete="CASCADE"), index=True
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="success")
    predicted_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    #: 评测当时的金标准快照，避免之后编辑金标准影响历史结果。
    gold_json: Mapped[dict[str, object] | None] = mapped_column(JSON)
    metrics: Mapped[dict[str, object] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class CalendarCaldavAccount(Base):
    """用户的 CalDAV 账户，供系统日历一次性添加后自动同步。"""

    __tablename__ = "calendar_caldav_accounts"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_encrypted: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CalendarEvent(Base):
    """日程；可由邮件、自然语言或手动创建。"""

    __tablename__ = "calendar_events"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(default=False)
    location: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(String(1000))
    source: Mapped[str] = mapped_column(String(20), default="email")
    source_email_id: Mapped[str | None] = mapped_column(
        ForeignKey("emails.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="suggested", index=True)
    urgency: Mapped[str] = mapped_column(String(20), default="later")
    #: 日程类型：exam / payment / academic / assignment / competition /
    #: activity / outdoor / notice。用于颜色、标题前缀与日历分类。
    kind: Mapped[str] = mapped_column(String(20), default="notice", index=True)
    reminders: Mapped[list[int] | None] = mapped_column(JSON)
    calendar_target: Mapped[list[str] | None] = mapped_column(JSON)
    external_event_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="calendar_events")
    source_email: Mapped[Email | None] = relationship(back_populates="calendar_events")
    actions: Mapped[list[EmailAction]] = relationship(back_populates="calendar_event")


class ReminderSubscription(Base):
    """用户对单次日程或周期事件的提醒订阅。"""

    __tablename__ = "reminder_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "calendar_event_id",
            name="uq_reminder_subscriptions_user_event",
        ),
        Index(
            "ix_reminder_subscriptions_user_kind",
            "user_id",
            "kind",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20), default="event", index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="CASCADE"), index=True
    )
    rrule: Mapped[str | None] = mapped_column(String(20))
    weekdays: Mapped[list[int] | None] = mapped_column(JSON)
    time_of_day: Mapped[str | None] = mapped_column(String(5))
    lead_minutes: Mapped[int] = mapped_column(Integer, default=10)
    channel: Mapped[str] = mapped_column(String(20), default="wechat")
    enabled: Mapped[bool] = mapped_column(default=True, index=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship()
    calendar_event: Mapped[CalendarEvent | None] = relationship()


class Plan(Base):
    """长计划：目标、周期与拆解出的任务。"""

    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    meta: Mapped[dict[str, object] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship()
    items: Mapped[list["PlanItem"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )


class PlanItem(Base):
    """计划下的里程碑或周任务；可关联一条日程。"""

    __tablename__ = "plan_items"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000))
    kind: Mapped[str] = mapped_column(String(20), default="weekly")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    plan: Mapped[Plan] = relationship(back_populates="items")


class EmailAction(Base):
    """用户对邮件的动作，例如加日程、稍后提醒、完成、救援。"""

    __tablename__ = "email_actions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email_id: Mapped[str] = mapped_column(
        ForeignKey("emails.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    action: Mapped[str] = mapped_column(String(30), index=True)
    snooze_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    email: Mapped[Email] = relationship(back_populates="actions")
    user: Mapped[User] = relationship(back_populates="actions")
    calendar_event: Mapped[CalendarEvent | None] = relationship(
        back_populates="actions"
    )


class DailyDigest(Base):
    """每日摘要统计。"""

    __tablename__ = "daily_digests"
    __table_args__ = (
        UniqueConstraint("user_id", "date", name="uq_daily_digests_user_date"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, default=0)
    archived_count: Mapped[int] = mapped_column(Integer, default=0)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="daily_digests")


class ArchiveDigest(Base):
    """一次归档简报快照；邮件一旦收录就不再重复总结。"""

    __tablename__ = "archive_digests"
    __table_args__ = (
        UniqueConstraint("user_id", "window_end", name="uq_archive_digests_user_window"),
        Index("ix_archive_digests_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200), default="归档简报")
    summary: Mapped[str] = mapped_column(Text, default="")
    email_count: Mapped[int] = mapped_column(Integer, default=0)
    #: 本次收录的邮件 ID，按简报展示顺序保存。
    email_ids: Mapped[list[str] | None] = mapped_column(JSON)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class TopicAlias(Base):
    """LLM 发现的新标签到标准主题的动态映射。"""

    __tablename__ = "topic_aliases"
    __table_args__ = (
        UniqueConstraint("tag", "canonical_topic", name="uq_topic_aliases_tag_topic"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    tag: Mapped[str] = mapped_column(String(80), index=True)
    canonical_topic: Mapped[str] = mapped_column(String(30), index=True)
    parent_topic: Mapped[str | None] = mapped_column(String(30))
    polarity: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    source: Mapped[str] = mapped_column(String(20), default="llm")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    sample_email_ids: Mapped[list[str] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class EmailSimulationRun(Base):
    """后台模拟测试邮件的发送与处理追踪。"""

    __tablename__ = "email_simulation_runs"
    __table_args__ = (
        Index("ix_email_simulation_runs_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    created_by: Mapped[str] = mapped_column(String(254), default="")
    target_email: Mapped[str] = mapped_column(String(254), index=True)
    kind: Mapped[str] = mapped_column(String(30), default="custom")
    subject: Mapped[str] = mapped_column(String(300))
    token: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    message_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default="sent", index=True)
    error: Mapped[str | None] = mapped_column(String(500))
    email_id: Mapped[str | None] = mapped_column(
        ForeignKey("emails.id", ondelete="SET NULL"), index=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Notification(Base):
    """推送/站内通知。"""

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(30), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    deeplink: Mapped[str | None] = mapped_column(String(500))
    email_id: Mapped[str | None] = mapped_column(
        ForeignKey("emails.id", ondelete="SET NULL"), index=True
    )
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="SET NULL"), index=True
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="scheduled", index=True)
    suppress_reason: Mapped[str | None] = mapped_column(String(100))
    #: 投递失败后的重试状态；额度不足时保留 scheduled 并延后重试。
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="notifications")
    email: Mapped[Email | None] = relationship()
    calendar_event: Mapped[CalendarEvent | None] = relationship()


class Device(Base):
    """用户设备与推送标识。"""

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(20), default="ios")
    push_token: Mapped[str | None] = mapped_column(String(255), index=True)
    app_version: Mapped[str | None] = mapped_column(String(50))
    timezone: Mapped[str | None] = mapped_column(String(50))
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="devices")
    auth_sessions: Mapped[list[AuthSession]] = relationship(back_populates="device")


class ProfileChange(Base):
    """画像版本变更记录。"""

    __tablename__ = "profile_changes"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    version_from: Mapped[int] = mapped_column(Integer)
    version_to: Mapped[int] = mapped_column(Integer)
    diff: Mapped[dict[str, object] | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    user: Mapped[User] = relationship(back_populates="profile_changes")


class ConsentRecord(Base):
    """授权与同意记录。"""

    __tablename__ = "consent_records"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    consent_type: Mapped[str] = mapped_column(String(30), index=True)
    version: Mapped[str] = mapped_column(String(30))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    device_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="consent_records")


class AuditLog(Base):
    """安全审计日志：登录、绑定、导出、删除等。"""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    event: Mapped[str] = mapped_column(String(50), index=True)
    target: Mapped[str | None] = mapped_column(String(255))
    result: Mapped[str] = mapped_column(String(20), default="success")
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    user: Mapped[User | None] = relationship(back_populates="audit_logs")


class AuthSession(Base):
    """登录会话与 refresh token（只存哈希）。"""

    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[str | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="auth_sessions")
    device: Mapped[Device | None] = relationship(back_populates="auth_sessions")


class VerificationCode(Base):
    """登录/绑定验证码；只存哈希。"""

    __tablename__ = "verification_codes"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    email: Mapped[str] = mapped_column(String(254), index=True)
    purpose: Mapped[str] = mapped_column(String(30), index=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class EmailBlacklist(Base):
    """未绑定收件人达到阈值后的黑名单。"""

    __tablename__ = "email_blacklist"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    address: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    reason: Mapped[str] = mapped_column(String(50), default="unbound_recipient")
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MailboxAlias(Base):
    """同一个邮箱的其它地址别名（如学号与姓名两种形式）。

    用户绑定的地址之外，转发邮件的外层发件人可能是同一邮箱的另一个地址。
    命中显示名中的学号后，把观察到的地址记入本表，后续邮件即可按别名精确匹配。
    """

    __tablename__ = "mailbox_aliases"
    __table_args__ = (
        UniqueConstraint("address", name="uq_mailbox_aliases_address"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    address: Mapped[str] = mapped_column(String(254))
    source: Mapped[str] = mapped_column(String(30), default="display_name")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    mailbox: Mapped[Mailbox] = relationship(back_populates="aliases")


class MailboxTestBinding(Base):
    """邮箱绑定测试：发送测试邮件并等待它经转发回到中心邮箱。

    测试邮件是唯一允许学习「同一邮箱不同地址」关联的入口；
    测试成功后才创建有效邮箱并写入别名。
    """

    __tablename__ = "mailbox_test_bindings"
    __table_args__ = (
        UniqueConstraint("token", name="uq_mailbox_test_bindings_token"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    address: Mapped[str] = mapped_column(String(254))
    provider: Mapped[str] = mapped_column(String(30), default="qq")
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    forwarder_address: Mapped[str | None] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    succeeded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OAuthFlow(Base):
    """邮箱自动配置的一次 OAuth 授权流程。

    设备码只加密保存，接口只向客户端返回 flow id 与用户码，
    避免把 Microsoft 的设备码或令牌暴露给小程序。
    """

    __tablename__ = "oauth_flows"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(30), default="microsoft")
    device_code_encrypted: Mapped[str | None] = mapped_column(Text)
    user_code: Mapped[str] = mapped_column(String(40), default="")
    verification_uri: Mapped[str] = mapped_column(String(500), default="")
    interval_seconds: Mapped[int] = mapped_column(Integer, default=5)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error_message: Mapped[str | None] = mapped_column(String(300))
    failure_code: Mapped[str | None] = mapped_column(String(50))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MailboxOAuthCredential(Base):
    """邮箱自动转发的 OAuth 凭证；刷新令牌加密保存。"""

    __tablename__ = "mailbox_oauth_credentials"
    __table_args__ = (
        UniqueConstraint(
            "mailbox_id", name="uq_mailbox_oauth_credentials_mailbox"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(30), default="microsoft")
    account_email: Mapped[str] = mapped_column(String(254), default="")
    refresh_token_encrypted: Mapped[str] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(String(500), default="")
    rule_id: Mapped[str | None] = mapped_column(String(255))
    rule_name: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CalendarFeed(Base):
    """用户的日历订阅源；iPhone/系统日历订阅后自动同步日程。"""

    __tablename__ = "calendar_feeds"
    __table_args__ = (UniqueConstraint("user_id", name="uq_calendar_feeds_user"),)

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    payload: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UnboundEmail(Base):
    """未绑定用户的邮件；保存原文供后续分析。"""

    __tablename__ = "unbound_emails"
    __table_args__ = (
        UniqueConstraint("uid", "address", name="uq_unbound_emails_uid_address"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    address: Mapped[str] = mapped_column(String(254), index=True)
    sender_name: Mapped[str | None] = mapped_column(String(200))
    sender_address: Mapped[str | None] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(500), default="")
    body_text: Mapped[str] = mapped_column(Text, default="")
    raw_mime: Mapped[bytes] = mapped_column(LargeBinary)
    uid: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SelfCheckRun(Base):
    """周期自检的一次运行记录；每次运行都留档，便于查看趋势。"""

    __tablename__ = "self_check_runs"
    __table_args__: ClassVar[dict[str, str]] = {
        "comment": "自检机制每次运行的结果记录"
    }

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    check_code: Mapped[str] = mapped_column(String(50), index=True)
    # ok=正常，alert=发现异常，error=自检自身执行失败。
    status: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(String(300), default="")
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class SystemAlert(Base):
    """系统告警；同一自检同时最多保留一条活动告警，恢复后自动关闭。"""

    __tablename__ = "system_alerts"
    __table_args__ = (
        Index(
            "uq_system_alerts_active_check",
            "check_code",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        {"comment": "自检产生的系统告警；status=active 为活动告警"},
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    check_code: Mapped[str] = mapped_column(String(50), index=True)
    severity: Mapped[str] = mapped_column(String(20), default="warning")
    title: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    # active=活动，resolved=已恢复。
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
