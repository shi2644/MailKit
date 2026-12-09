"""邮件归属识别。

中心邮箱收到的邮件通过收件人地址匹配到用户：一个用户可能有多个地址，
一个地址也可能命中多个用户（例如共享邮箱），因此需要明确三种结果。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from shared.contracts.status import RoutingStatus


@dataclass(frozen=True)
class RoutingResult:
    """归属识别结果。"""

    status: RoutingStatus
    user_id: str | None
    matched_address: str | None
    candidates: tuple[str, ...]


def route_recipients(
    recipients: tuple[str, ...],
    address_to_user: Mapping[str, str],
) -> RoutingResult:
    """根据收件人地址判断邮件归属。

    Args:
        recipients: 解析出的收件人地址（已归一化或未归一化均可）。
        address_to_user: 邮箱地址到用户 ID 的映射；键大小写不敏感。

    Returns:
        `routed`（唯一用户）、`ambiguous`（多个用户）或 `unrouted`（无匹配）。
    """
    normalized = {
        address.strip().lower(): user_id
        for address, user_id in address_to_user.items()
        if address.strip() and user_id
    }

    matched: dict[str, str] = {}
    for recipient in recipients:
        address = recipient.strip().lower()
        user_id = normalized.get(address)
        if user_id is not None:
            matched.setdefault(user_id, address)

    if len(matched) == 1:
        user_id, address = next(iter(matched.items()))
        return RoutingResult(
            status=RoutingStatus.ROUTED,
            user_id=user_id,
            matched_address=address,
            candidates=(),
        )

    if len(matched) > 1:
        return RoutingResult(
            status=RoutingStatus.AMBIGUOUS,
            user_id=None,
            matched_address=None,
            candidates=tuple(sorted(matched)),
        )

    return RoutingResult(
        status=RoutingStatus.UNROUTED,
        user_id=None,
        matched_address=None,
        candidates=(),
    )
