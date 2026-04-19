from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from app.services.llm_service import generate_expense_story


def _fake_response(content: str) -> SimpleNamespace:
    usage = SimpleNamespace(prompt_tokens=1200, completion_tokens=300)
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message)
    return SimpleNamespace(choices=[choice], usage=usage)


def test_generate_expense_story_returns_structured_json() -> None:
    aggregated_data = {
        "period": "2026-01-01 to 2026-01-31",
        "total_spent": 1234.56,
        "top_categories": [{"name": "Food", "amount": 500.0, "percentage": 40.5}],
    }

    content = (
        '{"story":"В январе ты уверенно контролировал траты.",' 
        '"recommendations":["Сократи импульсные покупки",'
        '"Планируй меню на неделю","Поставь лимит на развлечения"]}'
    )

    with patch("app.services.llm_service._create_chat_completion", return_value=_fake_response(content)):
        result = asyncio.run(generate_expense_story(aggregated_data=aggregated_data))

    assert result.story
    assert len(result.recommendations) == 3
    assert result.usage.prompt_tokens == 1200
    assert result.usage.completion_tokens == 300
    assert result.usage.total_cost > 0


def test_generate_expense_story_recovers_json_from_wrapped_text() -> None:
    aggregated_data = {"period": "2026-01-01 to 2026-01-31"}
    wrapped = (
        "Конечно, вот ответ: "
        '{"story":"Краткий рассказ","recommendations":["Совет 1","Совет 2","Совет 3"]}'
        " Спасибо"
    )

    with patch("app.services.llm_service._create_chat_completion", return_value=_fake_response(wrapped)):
        result = asyncio.run(generate_expense_story(aggregated_data=aggregated_data))

    assert result.story == "Краткий рассказ"
    assert result.recommendations == ["Совет 1", "Совет 2", "Совет 3"]
