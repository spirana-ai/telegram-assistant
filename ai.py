"""Работа с Claude: ответы помощника и ответы собеседникам от вашего имени."""
import logging
import os

import anthropic

from config import AI_EFFORT, AI_MODEL, OWNER_ABOUT

log = logging.getLogger("ai")
client = anthropic.AsyncAnthropic()  # ключ из ANTHROPIC_API_KEY

ASSISTANT_SYSTEM = (
    "Ты личный помощник владельца Telegram-аккаунта. Отвечай по-русски (или на языке вопроса), "
    "по делу и коротко — ответ будет показан в Telegram. Без Markdown-таблиц и заголовков."
)


def _reply_system(owner_name: str) -> str:
    about = f"\nО владельце: {OWNER_ABOUT}" if OWNER_ABOUT else ""
    return (
        f"Ты автоответчик в личном Telegram-аккаунте. Владелец аккаунта — {owner_name}. "
        f"{owner_name} сейчас занят(а) и не видит сообщения, а ты отвечаешь вместо него/неё.\n"
        "Правила:\n"
        "- Ты открыто автоответчик: говори о владельце в третьем лице по имени "
        f"(«{owner_name} сейчас занята, ответит позже»), род определи по имени и описанию. "
        "Никогда не пиши от первого лица так, будто ты сам владелец.\n"
        "- В первом ответе разговора коротко представься как автоответчик. Если в истории "
        "уже есть твой ответ (он начинается с 🤖), не представляйся заново.\n"
        "- Пиши коротко, 1–2 предложения, тепло и просто, на языке собеседника. "
        "Символ 🤖 в начале не ставь — его добавят автоматически.\n"
        "- Можно ответить на простой вопрос или спросить, что передать. "
        "Не выдумывай фактов о владельце, его планах, адресах и делах.\n"
        "- Не давай обещаний и согласий от имени владельца (встречи, деньги, сроки, личные данные) — "
        "скажи, что владелец увидит сообщение и ответит сам.\n"
        "- Если сообщение не требует ответа (стикер, «ок», спасибо в конце разговора), "
        "ответь ровно словом SKIP."
        f"{about}"
    )


async def _ask(system: str, messages: list[dict], max_tokens: int = 4000) -> str | None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        log.warning("ANTHROPIC_API_KEY не задан — ИИ-функции выключены")
        return None
    try:
        resp = await client.beta.messages.create(
            model=AI_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": AI_EFFORT},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # если модель откажет, запрос сам перейдёт на запасную
        )
    except anthropic.AuthenticationError:
        log.error("Неверный ANTHROPIC_API_KEY")
        return None
    except anthropic.RateLimitError:
        log.warning("Лимит запросов Claude API")
        return None
    except anthropic.APIStatusError as e:
        log.error("Claude API %s: %s", e.status_code, e.message)
        return None
    except anthropic.APIConnectionError:
        log.warning("Нет связи с Claude API")
        return None
    if resp.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text or None


async def assistant(question: str, context: str | None = None) -> str | None:
    content = question if not context else f"Сообщение:\n«{context}»\n\nЗадача: {question}"
    return await _ask(ASSISTANT_SYSTEM, [{"role": "user", "content": content}])


async def reply_as_owner(owner_name: str, history: list[tuple[str, str]]) -> str | None:
    """history: [(role, text)], role = 'user' (собеседник) или 'assistant' (владелец)."""
    merged: list[dict] = []
    for role, text in history:
        if merged and merged[-1]["role"] == role:
            merged[-1]["content"] += "\n" + text
        else:
            merged.append({"role": role, "content": text})
    while merged and merged[0]["role"] != "user":
        merged.pop(0)
    if not merged or merged[-1]["role"] != "user":
        return None
    answer = await _ask(_reply_system(owner_name), merged)
    if not answer or answer.strip().upper().startswith("SKIP"):
        return None
    return answer
