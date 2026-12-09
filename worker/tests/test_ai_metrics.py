"""回归评测指标测试。"""

from copy import deepcopy

from worker.app.ai.metrics import aggregate_metrics, compare_analysis
from worker.tests.ai_fixtures import VALID_ANALYSIS


def test_compare_identical_analysis_scores_one() -> None:
    """完全一致时所有指标为 1，且没有错误字段。"""
    metrics = compare_analysis(deepcopy(VALID_ANALYSIS), deepcopy(VALID_ANALYSIS))

    assert metrics["schema_valid"] == 1.0
    assert metrics["intent_accuracy"] == 1.0
    assert metrics["times_f1"] == 1.0
    assert metrics["links_f1"] == 1.0
    assert metrics["overall_score"] == 1.0
    assert metrics["errors"] == []


def test_compare_reports_field_errors() -> None:
    """枚举、链接与时间差异会进入错误字段。"""
    predicted = deepcopy(VALID_ANALYSIS)
    predicted["guess"]["intent"]["primary"] = "需报名"
    predicted["guess"]["key_points"][0]["links"] = []
    predicted["guess"]["times"] = [
        {
            "kind": "point",
            "type": "registration",
            "start_date": "2026-11-30",
            "start_time": None,
            "end_date": None,
            "end_time": None,
            "raw": "报名截止时间：11月30日",
            "confidence": 0.95,
        }
    ]

    metrics = compare_analysis(deepcopy(VALID_ANALYSIS), predicted)

    assert metrics["intent_accuracy"] == 0.0
    assert metrics["links_f1"] == 0.0
    assert "intent.primary" in metrics["errors"]
    assert "links" in metrics["errors"]
    assert metrics["overall_score"] < 1.0


def test_aggregate_averages_and_counts_errors() -> None:
    """汇总会计算平均指标并统计错误类型。"""
    good = compare_analysis(deepcopy(VALID_ANALYSIS), deepcopy(VALID_ANALYSIS))
    bad = compare_analysis(
        deepcopy(VALID_ANALYSIS),
        {**deepcopy(VALID_ANALYSIS), "schema_version": "0.4"},
    )

    summary = aggregate_metrics([good, bad])

    assert summary["succeeded"] == 2
    assert summary["schema_valid"] == 0.5
    assert summary["error_counts"]["schema"] == 1
