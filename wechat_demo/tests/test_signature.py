from __future__ import annotations

import hashlib

from app.wechat import check_signature


def _sign(token: str, timestamp: str, nonce: str) -> str:
    raw = "".join(sorted((token, timestamp, nonce)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def test_check_signature_ok() -> None:
    assert check_signature("test-token", _sign("test-token", "1700000000", "abc"), "1700000000", "abc")


def test_check_signature_bad() -> None:
    assert not check_signature("test-token", "bad", "1700000000", "abc")


def test_check_signature_missing_params() -> None:
    assert not check_signature("test-token", "", "1700000000", "abc")
