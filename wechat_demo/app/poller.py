"""服务号提醒轮询：拉取到期通知，用模板消息投递并回写结果。"""

from __future__ import annotations

import logging
import threading
import time

from .agent_client import ack_notification, fetch_due_reminders
from .config import Settings
from .wechat_api import is_retryable, send_customer_text, send_template_message

logger = logging.getLogger(__name__)
POLL_SECONDS = 60


def _tick(settings: Settings) -> None:
    try:
        due = fetch_due_reminders(settings)
    except Exception as exc:  # noqa: BLE001 - 轮询失败下一轮重试
        logger.warning("wechat_reminder_tick_failed", extra={"error": type(exc).__name__})
        return

    for item in due:
        notification_id = str(item.get("id") or "")
        if not notification_id:
            continue
        openid = str(item.get("mp_openid") or "").strip()
        if not openid:
            # 没有服务号 openid 的用户只保留站内通知。
            try:
                ack_notification(settings, notification_id, status="sent")
            except Exception as exc:  # noqa: BLE001
                logger.warning("wechat_reminder_ack_failed", extra={"error": type(exc).__name__})
            continue

        title = str(item.get("title") or "MailKit 提醒")
        body = str(item.get("body") or "")
        content = f"【MailKit】{title}\n{body}".strip()
        try:
            send_template_message(settings, openid, content)
        except Exception as exc:  # noqa: BLE001 - 模板失败降级客服消息
            logger.warning(
                "wechat_reminder_send_failed",
                extra={"error": type(exc).__name__},
            )
            try:
                # 48 小时客服窗口内可直接送达；窗口外微信会拒绝。
                send_customer_text(settings, openid, content)
            except Exception as fallback_exc:  # noqa: BLE001
                logger.warning(
                    "wechat_reminder_customer_fallback_failed",
                    extra={"error": type(fallback_exc).__name__},
                )
                retry_later = is_retryable(exc) or is_retryable(fallback_exc)
                try:
                    ack_notification(
                        settings,
                        notification_id,
                        status="deferred" if retry_later else "failed",
                        reason=(
                            f"{type(exc).__name__};"
                            f"{type(fallback_exc).__name__}"
                        ),
                    )
                except Exception as ack_exc:  # noqa: BLE001
                    logger.warning(
                        "wechat_reminder_failed_ack_failed",
                        extra={"error": type(ack_exc).__name__},
                    )
                if retry_later:
                    logger.info("wechat_reminder_deferred_for_quota")
                continue
            logger.info("wechat_reminder_customer_fallback_sent")
            try:
                ack_notification(
                    settings,
                    notification_id,
                    status="sent",
                    reason="template_failed_customer_fallback",
                )
            except Exception as ack_exc:  # noqa: BLE001
                logger.warning(
                    "wechat_reminder_ack_failed",
                    extra={"error": type(ack_exc).__name__},
                )
            continue

        try:
            ack_notification(settings, notification_id, status="sent")
        except Exception as exc:  # noqa: BLE001
            logger.warning("wechat_reminder_ack_failed", extra={"error": type(exc).__name__})


def _loop(settings: Settings) -> None:
    time.sleep(8)
    while True:
        _tick(settings)
        time.sleep(POLL_SECONDS)


def start_poller(settings: Settings) -> threading.Thread | None:
    """启动后台轮询线程；未配置模板消息时返回 None。"""
    if not settings.reminders_enabled:
        return None
    thread = threading.Thread(
        target=_loop,
        args=(settings,),
        name="wechat-reminder-poller",
        daemon=True,
    )
    thread.start()
    logger.info("wechat_reminder_poller_started")
    return thread
