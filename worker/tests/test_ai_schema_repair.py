"""研判结果结构修复测试：时间 raw 必须带「含义：」前缀。"""

from worker.app.ai.schema_repair import repair_analysis


def _repair(times: list[dict]) -> dict:
    """用最小模型输出走一遍修复流程。"""
    return repair_analysis(
        {
            "guess": {
                "summary": "通知",
                "is_event": True,
                "times": times,
                "key_points": [],
            }
        },
        subject="通知",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
    )


def test_repair_times_prefixes_missing_meaning() -> None:
    """报名截止时间缺少含义时补「报名截止时间：」。"""
    result = _repair(
        [
            {
                "kind": "point",
                "type": "registration",
                "start_date": "2026-11-29",
                "start_time": None,
                "end_date": None,
                "end_time": None,
                "raw": "11月29日（周日）",
                "confidence": 0.8,
            }
        ]
    )

    assert result["guess"]["times"][0]["raw"] == "报名截止时间：11月29日（周日）"


def test_repair_times_keeps_existing_meaning() -> None:
    """模型已写含义时保持原样。"""
    result = _repair(
        [
            {
                "kind": "point",
                "type": "registration",
                "start_date": "2026-11-29",
                "start_time": None,
                "end_date": None,
                "end_time": None,
                "raw": "报名截止时间：11月29日（周日）",
                "confidence": 0.8,
            }
        ]
    )

    assert result["guess"]["times"][0]["raw"] == "报名截止时间：11月29日（周日）"


def test_repair_times_bare_clock_gets_event_label() -> None:
    """纯时刻（以数字开头）不能被误判为已有含义。"""
    result = _repair(
        [
            {
                "kind": "range",
                "type": "event",
                "start_date": "2026-11-27",
                "start_time": "16:00",
                "end_date": "2026-11-27",
                "end_time": "17:00",
                "raw": "16:00-17:00",
                "confidence": 0.9,
            }
        ]
    )

    assert result["guess"]["times"][0]["raw"] == "活动时间：16:00-17:00"


def test_repair_adds_schedule_summary() -> None:
    """缺少日程标题时从 summary 回退生成。"""
    result = _repair([])

    assert result["guess"]["schedule_summary"] == "通知"


def test_repair_links_keep_only_high_confidence_objects() -> None:
    """链接只保留「描述 + URL + ≥0.9」对象，旧字符串格式按正文链接转换。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "报名通知",
                "is_event": False,
                "times": [],
                "key_points": [
                    {
                        "subject": "报名",
                        "links": [
                            {
                                "description": "报名链接",
                                "url": "https://a.example/signup",
                                "confidence": 0.95,
                            },
                            {
                                "description": "低置信",
                                "url": "https://b.example",
                                "confidence": 0.8,
                            },
                            "https://c.example/info",
                        ],
                        "confidence": 0.9,
                    }
                ],
            }
        },
        subject="报名通知",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
    )

    links = result["guess"]["key_points"][0]["links"]
    assert [link["url"] for link in links] == [
        "https://a.example/signup",
        "https://c.example/info",
    ]
    assert links[1] == {
        "description": "正文链接",
        "url": "https://c.example/info",
        "confidence": 0.95,
    }


def test_repair_normalizes_notes_and_precautions() -> None:
    """note / precaution 统一为「含义：内容」，无含义时补默认前缀。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "活动通知",
                "is_event": False,
                "times": [],
                "key_points": [
                    {
                        "subject": "活动",
                        "notes": ["主持人: 小明", "现场提供茶歇"],
                        "confidence": 0.9,
                    }
                ],
                "precautions": ["请提前到场", "着装要求：正装"],
            }
        },
        subject="活动通知",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
    )

    guess = result["guess"]
    assert guess["key_points"][0]["notes"] == [
        "主持人：小明",
        "补充：现场提供茶歇",
    ]
    assert guess["precautions"] == [
        "要求：请提前到场",
        "着装要求：正装",
    ]


def test_repair_defaults_missing_precautions_to_empty_list() -> None:
    """模型未给注意事项时输出空数组，满足 schema 必填。"""
    assert _repair([])["guess"]["precautions"] == []


def test_repair_merges_qr_links() -> None:
    """二维码解码链接写入第一条事项，description 为二维码链接。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "活动通知",
                "is_event": False,
                "times": [],
                "key_points": [
                    {
                        "subject": "活动",
                        "links": [],
                        "confidence": 0.9,
                    }
                ],
            }
        },
        subject="活动通知",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
        qr_links=["https://qr.example/join"],
    )

    links = result["guess"]["key_points"][0]["links"]
    assert links == [
        {
            "description": "二维码链接",
            "url": "https://qr.example/join",
            "confidence": 0.95,
        }
    ]


def test_repair_events_keeps_multi_event_and_repairs_event_times() -> None:
    """多事件邮件：事件保留、事件内时间按同样规则修复、版本 0.7。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "本邮件包含两件事。",
                "is_event": True,
                "times": [],
                "key_points": [],
                "events": [
                    {
                        "summary": "缴费",
                        "schedule_summary": "缴费",
                        "times": [
                            {
                                "kind": "point",
                                "type": "payment",
                                "start_date": "2026-12-05",
                                "start_time": "23:59",
                                "raw": "2026年12月5日 23:59",
                                "confidence": 0.9,
                            }
                        ],
                        "key_points": [],
                        "precautions": [],
                    },
                    {
                        "summary": "报名",
                        "times": [],
                        "key_points": [],
                        "precautions": [],
                    },
                ],
            }
        },
        subject="两件事",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
    )

    guess = result["guess"]
    assert result["schema_version"] == "0.7"
    assert len(guess["events"]) == 2
    assert guess["events"][0]["summary"] == "缴费"
    assert guess["events"][0]["times"][0]["raw"] == "缴费截止时间：2026年12月5日 23:59"
    # 事件缺 schedule_summary 时从事件 summary 兜底
    assert guess["events"][1]["schedule_summary"] == "报名"


def test_repair_events_drops_single_event() -> None:
    """只有一条事件不算多事件：清空 events，前端回退单卡模式。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "通知",
                "is_event": False,
                "times": [],
                "key_points": [],
                "events": [
                    {
                        "summary": "唯一一件事",
                        "schedule_summary": "唯一一件事",
                        "times": [],
                        "key_points": [],
                        "precautions": [],
                    }
                ],
            }
        },
        subject="通知",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
    )
    assert result["guess"]["events"] == []


def test_repair_merges_qr_links_into_empty_key_points() -> None:
    """多事件且顶层 key_points 为空：二维码链接建「邮件内链接」条目承载。"""
    result = repair_analysis(
        {
            "guess": {
                "summary": "本邮件包含两件事。",
                "is_event": True,
                "times": [],
                "key_points": [],
                "events": [
                    {
                        "summary": "缴费",
                        "schedule_summary": "缴费",
                        "times": [],
                        "key_points": [],
                        "precautions": [],
                    },
                    {
                        "summary": "报名",
                        "schedule_summary": "报名",
                        "times": [],
                        "key_points": [],
                        "precautions": [],
                    },
                ],
            }
        },
        subject="两件事",
        sender_name=None,
        sender_address="sender@example.com",
        received_at="2026-11-23T09:00:00+08:00",
        qr_links=["https://qr.example/join"],
    )

    key_points = result["guess"]["key_points"]
    assert len(key_points) == 1
    assert key_points[0]["subject"] == "邮件内链接"
    assert key_points[0]["links"][0]["url"] == "https://qr.example/join"
