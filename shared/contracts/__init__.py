"""跨服务共用的状态与队列契约。"""

from shared.contracts.queue_messages import RawMailMessage
from shared.contracts.status import (
    AssessmentStatus,
    Decision,
    EmailStatus,
    Importance,
    MailboxStatus,
    NotificationStatus,
    QueueTopic,
    RoutingStatus,
)

__all__ = [
    "AssessmentStatus",
    "Decision",
    "EmailStatus",
    "Importance",
    "MailboxStatus",
    "NotificationStatus",
    "QueueTopic",
    "RawMailMessage",
    "RoutingStatus",
]
