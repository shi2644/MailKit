"""业务状态与队列主题的统一定义。

数据库仍以字符串存储，读写时使用这里的常量，避免 server / worker / back
各自维护一套魔法字符串。
"""

from enum import StrEnum


class EmailStatus(StrEnum):
    """邮件处理状态。"""

    RECEIVED = "received"
    ASSESSING = "assessing"
    PENDING = "pending"
    SNOOZED = "snoozed"
    HANDLED = "handled"
    ARCHIVED = "archived"
    DELETED = "deleted"
    FAILED = "failed"


class MailboxStatus(StrEnum):
    """邮箱绑定状态。"""

    PENDING_AUTH = "pending_auth"
    VERIFYING = "verifying"
    ACTIVE = "active"
    REAUTH = "reauth"
    ERROR = "error"
    PAUSED = "paused"


class RoutingStatus(StrEnum):
    """中心邮箱接入后的归属识别状态。"""

    ROUTED = "routed"
    UNROUTED = "unrouted"
    AMBIGUOUS = "ambiguous"


class Importance(StrEnum):
    """AI 判定的重要性。"""

    IMPORTANT = "important"
    NORMAL = "normal"
    LOW = "low"


class Decision(StrEnum):
    """分流决策。"""

    PUSH = "push"
    DIGEST = "digest"
    ARCHIVE = "archive"


class Urgency(StrEnum):
    """时间维度的紧急性（四象限的横轴）。"""

    URGENT = "urgent"
    TODAY = "today"
    THIS_WEEK = "this_week"
    LATER = "later"


class FeedbackType(StrEnum):
    """用户对研判结果的纠正类型（反馈纠错闭环）。"""

    NOT_IMPORTANT = "not_important"
    IMPORTANT = "important"
    WRONG_TIME = "wrong_time"


class AssessmentStatus(StrEnum):
    """研判任务状态。"""

    SUCCESS = "success"
    FALLBACK = "fallback"
    FAILED = "failed"


class NotificationStatus(StrEnum):
    """通知发送状态。"""

    SCHEDULED = "scheduled"
    SENT = "sent"
    SUPPRESSED = "suppressed"
    FAILED = "failed"
    CLICKED = "clicked"


class QueueTopic(StrEnum):
    """Redis Stream 主题。"""

    MAIL_INGESTED = "mail.ingested"
    MAIL_ASSESS = "mail.assess"
    NOTIFICATION_SEND = "notification.send"
