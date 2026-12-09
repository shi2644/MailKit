"""四象限重要性、紧急性与分流决策的回归测试。

覆盖 `_importance_for` 的三档分档、课程/考试/老师规则加分、
`_urgency_for` 的时间分档与无截止兜底，以及 `_decision_for` 的
「重要性 × 紧急性」四象限、置信度兜底与仅知会保护。
"""

import copy

from worker.app.ai.pipeline import (
    _decision_for,
    _importance_for,
    _urgency_for,
    derive_assessment,
)
from worker.tests.ai_fixtures import VALID_ANALYSIS

RECEIVED = "2026-11-23T09:00:00+08:00"  # UTC 2026-11-23T01:00:00


def _point(start_date: str, start_time: str, time_type: str = "payment") -> dict:
    return {
        "kind": "point",
        "type": time_type,
        "start_date": start_date,
        "start_time": start_time,
        "end_date": None,
        "end_time": None,
        "raw": "",
        "confidence": 0.9,
    }


def _range(start_date: str, end_date: str, end_time: str) -> dict:
    return {
        "kind": "range",
        "type": "registration",
        "start_date": start_date,
        "start_time": None,
        "end_date": end_date,
        "end_time": end_time,
        "raw": "",
        "confidence": 0.9,
    }


def test_urgency_overdue() -> None:
    urgency, score = _urgency_for(
        [_point("2026-11-22", "23:59")], RECEIVED, "仅知会"
    )
    assert urgency == "urgent"
    assert score == 1.0


def test_urgency_within_24h() -> None:
    urgency, score = _urgency_for(
        [_point("2026-11-23", "18:00")], RECEIVED, "仅知会"
    )
    assert urgency == "urgent"
    assert score == 0.9


def test_urgency_within_48h() -> None:
    urgency, score = _urgency_for(
        [_point("2026-11-24", "18:00")], RECEIVED, "仅知会"
    )
    assert urgency == "today"
    assert score == 0.7


def test_urgency_within_week() -> None:
    urgency, score = _urgency_for(
        [_point("2026-11-28", "12:00")], RECEIVED, "仅知会"
    )
    assert urgency == "this_week"
    assert score == 0.4


def test_urgency_beyond_week() -> None:
    urgency, score = _urgency_for(
        [_point("2026-12-20", "10:00")], RECEIVED, "仅知会"
    )
    assert urgency == "later"
    assert score == 0.1


def test_urgency_picks_earliest_deadline() -> None:
    urgency, _ = _urgency_for(
        [
            _point("2026-12-20", "10:00"),
            _point("2026-11-23", "18:00"),
        ],
        RECEIVED,
        "仅知会",
    )
    assert urgency == "urgent"


def test_urgency_range_uses_end_time() -> None:
    urgency, score = _urgency_for(
        [_range("2026-11-20", "2026-11-23", "18:00")], RECEIVED, "仅知会"
    )
    assert urgency == "urgent"
    assert score == 0.9


def test_urgency_no_clock_uses_end_of_day() -> None:
    # 无时刻的截止按当天 23:59:59，仍在 24h 内。
    urgency, score = _urgency_for(
        [_point("2026-11-23", "")], RECEIVED, "仅知会"
    )
    assert urgency == "urgent"
    assert score == 0.9


def test_urgency_no_deadline_reply_intent_gets_today() -> None:
    urgency, score = _urgency_for([], RECEIVED, "需回复")
    assert urgency == "today"
    assert score == 0.5


def test_urgency_no_deadline_notice_gets_later() -> None:
    urgency, score = _urgency_for([], RECEIVED, "仅知会")
    assert urgency == "later"
    assert score == 0.0


def test_urgency_ignores_non_deadline_types() -> None:
    # exam 不属于硬截止，不应提升紧急性。
    urgency, score = _urgency_for(
        [_point("2026-11-23", "18:00", "exam")], RECEIVED, "仅知会"
    )
    assert urgency == "later"
    assert score == 0.0


def test_importance_thresholds() -> None:
    assert _importance_for(0.8) == "important"
    assert _importance_for(0.7) == "important"
    assert _importance_for(0.69) == "normal"
    assert _importance_for(0.41) == "normal"
    assert _importance_for(0.4) == "low"
    assert _importance_for(0.39) == "low"
    assert _importance_for(0.1) == "low"


def test_decision_quadrants() -> None:
    assert _decision_for("important", "urgent", 0.9, "需报名") == "push"
    assert _decision_for("important", "today", 0.9, "需报名") == "push"
    assert _decision_for("important", "this_week", 0.9, "需报名") == "digest"
    assert _decision_for("important", "later", 0.9, "需报名") == "digest"
    assert _decision_for("normal", "urgent", 0.9, "需报名") == "digest"
    assert _decision_for("low", "today", 0.9, "需报名") == "digest"
    assert _decision_for("normal", "later", 0.9, "需报名") == "archive"
    assert _decision_for("low", "this_week", 0.9, "需报名") == "archive"


def test_decision_low_confidence_never_archives() -> None:
    assert _decision_for("urgent", "urgent", 0.5, "需报名") == "digest"
    assert _decision_for("low", "later", 0.4, "需报名") == "digest"


def test_decision_notice_never_pushes_or_archives() -> None:
    assert _decision_for("urgent", "urgent", 0.9, "仅知会") == "digest"
    assert _decision_for("low", "later", 0.9, "仅知会") == "digest"


def _analysis_with_score(score: float) -> dict[str, object]:
    """复制一份合法研判 JSON，并替换影响力分数。"""
    data = copy.deepcopy(VALID_ANALYSIS)
    data["guess"]["missed_impact"]["score"] = score
    return data


def test_boost_keeps_generic_email_unchanged() -> None:
    derived = derive_assessment(_analysis_with_score(0.55))
    assert derived.boost == 0
    assert derived.boost_reason is None
    assert derived.score == 55
    assert derived.importance == "normal"


def test_boost_for_course_or_exam_keywords() -> None:
    data = _analysis_with_score(0.65)
    data["guess"]["summary"] = "期中考试安排"
    derived = derive_assessment(data)
    assert derived.boost == 15
    assert derived.boost_reason == "course_exam"
    assert derived.score == 80
    assert derived.importance == "important"


def test_boost_for_teacher_sender_name() -> None:
    data = _analysis_with_score(0.65)
    data["source"]["from"] = {"name": "张老师", "address": "zhang@school.edu"}
    derived = derive_assessment(data)
    assert derived.boost == 15
    assert derived.boost_reason == "teacher"
    assert derived.score == 80
    assert derived.importance == "important"


def test_boost_for_teacher_sender_address() -> None:
    data = _analysis_with_score(0.65)
    data["source"]["from"] = {"name": "张三", "address": "ta_cs@school.edu"}
    derived = derive_assessment(data)
    assert derived.boost_reason == "teacher"


def test_boost_for_prof_sender_name() -> None:
    data = _analysis_with_score(0.65)
    data["source"]["from"] = {"name": "Prof. Zhang", "address": "zhang@school.edu"}
    derived = derive_assessment(data)
    assert derived.boost_reason == "teacher"


def test_boost_does_not_match_tanaka_address() -> None:
    data = _analysis_with_score(0.65)
    data["source"]["from"] = {"name": "Tanaka", "address": "tanaka@school.edu"}
    derived = derive_assessment(data)
    assert derived.boost == 0


def test_boost_does_not_match_example_for_exam() -> None:
    data = _analysis_with_score(0.65)
    data["guess"]["summary"] = "example notice"
    derived = derive_assessment(data)
    assert derived.boost == 0


def test_boost_applies_once_and_caps_at_100() -> None:
    data = _analysis_with_score(0.95)
    data["guess"]["summary"] = "期末考试安排"
    data["source"]["from"] = {"name": "王助教", "address": "ta@school.edu"}
    derived = derive_assessment(data)
    assert derived.boost == 15
    assert derived.boost_reason == "course_exam+teacher"
    assert derived.score == 100
    assert derived.importance == "important"
