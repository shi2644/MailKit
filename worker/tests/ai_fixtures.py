"""AI 研判测试共用的合法输出样本（满足 output.schema.json 0.7）。"""

VALID_ANALYSIS = {
    "schema_version": "0.7",
    "source": {
        "subject": "讲座通知",
        "from": {"name": "Longfeng Forum", "address": "longfeng@cuhk.edu.cn"},
        "received_at": "2026-11-23T09:00:00+08:00",
    },
    "guess": {
        "complexity": {
            "level": "low",
            "score": 0.15,
        },
        "summary": "通知一场讲座",
        "schedule_summary": "参加讲座",
        "times": [],
        "key_points": [
            {
                "subject": "讲座",
                "status": None,
                "location": "报告厅",
                "materials": [],
                "fee": None,
                "channel": None,
                "links": [
                    {
                        "description": "报名链接",
                        "url": "https://example.com/signup",
                        "confidence": 0.95,
                    }
                ],
                "notes": ["主讲人：张教授"],
                "confidence": 0.7,
            }
        ],
        "precautions": ["到场要求：请提前 15 分钟到场"],
        "speech": {
            "acts": ["告知"],
            "primary_act": "告知",
            "emotion": "中性",
            "intensity": "low",
            "confidence": 0.7,
            "evidence": ["邀请"],
        },
        "intent": {"primary": "仅知会", "all": ["仅知会"], "confidence": 0.8},
        "is_event": False,
        "interest_points": None,
        "missed_impact": {
            "category": "错过活动",
            "description": "错过讲座",
            "score": 0.55,
        },
    },
    "overall_confidence": 0.74,
}
