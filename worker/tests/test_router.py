"""邮件归属识别测试。"""

from shared.contracts.status import RoutingStatus
from worker.app.pipeline.router import route_recipients


def test_route_to_single_user() -> None:
    """命中唯一用户时返回 routed。"""
    result = route_recipients(
        ("cove@qq.com", "Student@Example.com"),
        {"student@example.com": "u1"},
    )

    assert result.status is RoutingStatus.ROUTED
    assert result.user_id == "u1"
    assert result.matched_address == "student@example.com"


def test_route_multiple_addresses_same_user() -> None:
    """同一用户多个地址命中时仍然是 routed。"""
    result = route_recipients(
        ("student@example.com", "student@school.edu"),
        {"student@example.com": "u1", "student@school.edu": "u1"},
    )

    assert result.status is RoutingStatus.ROUTED
    assert result.user_id == "u1"


def test_route_ambiguous() -> None:
    """命中多个用户时返回 ambiguous。"""
    result = route_recipients(
        ("a@example.com", "b@example.com"),
        {"a@example.com": "u1", "b@example.com": "u2"},
    )

    assert result.status is RoutingStatus.AMBIGUOUS
    assert result.user_id is None
    assert result.candidates == ("u1", "u2")


def test_route_unrouted() -> None:
    """无匹配时返回 unrouted。"""
    result = route_recipients(
        ("cove@qq.com",),
        {"student@example.com": "u1"},
    )

    assert result.status is RoutingStatus.UNROUTED
    assert result.user_id is None
