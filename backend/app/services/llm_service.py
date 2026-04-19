from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, List

from openai import OpenAI
from pydantic import BaseModel


logger = logging.getLogger(__name__)

DEEPSEEK_INPUT_COST_PER_MILLION = 0.14
DEEPSEEK_OUTPUT_COST_PER_MILLION = 0.28


class LLMUsageParams(BaseModel):
    model_name: str
    prompt_tokens: int
    completion_tokens: int
    total_cost: float


class StoryResult(BaseModel):
    story: str
    recommendations: List[str]
    usage: LLMUsageParams


class PlanResult(BaseModel):
    plan: str
    usage: LLMUsageParams


def calculate_deepseek_cost(prompt_tokens: int, completion_tokens: int) -> float:
    input_cost = (prompt_tokens / 1_000_000) * DEEPSEEK_INPUT_COST_PER_MILLION
    output_cost = (completion_tokens / 1_000_000) * DEEPSEEK_OUTPUT_COST_PER_MILLION
    return round(input_cost + output_cost, 8)


def _extract_json_text(content: str) -> str:
    content = (content or "").strip()
    if not content:
        raise ValueError("LLM вернула пустой ответ")

    try:
        json.loads(content)
        return content
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1 or start >= end:
            raise
        candidate = content[start : end + 1]
        json.loads(candidate)
        return candidate


def _get_client() -> OpenAI:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("Не найден DEEPSEEK_API_KEY в переменных окружения")

    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    return OpenAI(api_key=api_key, base_url=base_url)


def _build_usage(model_name: str, usage_obj: Any) -> LLMUsageParams:
    prompt_tokens = int(getattr(usage_obj, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage_obj, "completion_tokens", 0) or 0)
    total_cost = calculate_deepseek_cost(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)

    logger.info(
        "LLM usage model=%s prompt_tokens=%s completion_tokens=%s total_cost=%s",
        model_name,
        prompt_tokens,
        completion_tokens,
        total_cost,
    )

    return LLMUsageParams(
        model_name=model_name,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_cost=total_cost,
    )


def _create_chat_completion(messages: list[dict[str, str]], model_name: str) -> Any:
    client = _get_client()
    try:
        return client.chat.completions.create(
            model=model_name,
            messages=messages,
            response_format={"type": "json_object"},
            stream=False,
        )
    except Exception:
        # Some DeepSeek deployments may not support response_format.
        return client.chat.completions.create(
            model=model_name,
            messages=messages,
            stream=False,
        )


async def generate_expense_story(aggregated_data: dict) -> StoryResult:
    model_name = "deepseek-chat"

    system_prompt = (
        "Ты — финансовый аналитик и эмпатичный рассказчик. "
        "Твоя задача — проанализировать финансовую выжимку пользователя и написать короткий, "
        "увлекательный рассказ о его расходах в стиле личного дневника. "
        "Пиши дружелюбно, используй 'ты'. Без воды. Никаких приветствий. "
        "Ты ДОЛЖЕН вернуть ответ СТРОГО в формате валидного JSON. "
        "Структура: {\"story\": \"текст рассказа\", \"recommendations\": [\"совет 1\", \"совет 2\", \"совет 3\"]}. "
        "Не добавляй markdown-блоки и не добавляй комментарии."
    )
    user_prompt = json.dumps(aggregated_data, ensure_ascii=False)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    response = await asyncio.to_thread(_create_chat_completion, messages, model_name)

    raw_content = response.choices[0].message.content
    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError:
        parsed = json.loads(_extract_json_text(raw_content))

    story = str(parsed.get("story", "")).strip()
    recommendations = parsed.get("recommendations", [])
    if not isinstance(recommendations, list):
        recommendations = []
    recommendations = [str(item).strip() for item in recommendations if str(item).strip()]

    usage = _build_usage(model_name=model_name, usage_obj=getattr(response, "usage", None))
    return StoryResult(story=story, recommendations=recommendations, usage=usage)


async def generate_monthly_plan(aggregated_data: dict) -> PlanResult:
    model_name = "deepseek-chat"

    system_prompt = (
        "Ты — финансовый планировщик. На основе расходов за прошлый период составь простой, "
        "реалистичный план расходов на следующий месяц. Учитывай частые категории трат. "
        "Пиши коротко и по делу. "
        "Верни ответ СТРОГО в формате JSON: {\"plan\": \"текст плана на следующий месяц\"}. "
        "Не добавляй markdown-блоки и не добавляй комментарии."
    )
    user_prompt = json.dumps(aggregated_data, ensure_ascii=False)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    response = await asyncio.to_thread(_create_chat_completion, messages, model_name)

    raw_content = response.choices[0].message.content
    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError:
        parsed = json.loads(_extract_json_text(raw_content))

    plan = str(parsed.get("plan", "")).strip()
    usage = _build_usage(model_name=model_name, usage_obj=getattr(response, "usage", None))

    return PlanResult(plan=plan, usage=usage)
