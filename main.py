"""Личный помощник для Telegram-аккаунта (userbot на Telethon).

Все сообщения уходят от вашего собственного аккаунта, без пометки «бот».
Команды пишутся в любом чате с точкой в начале, например `.help`.
"""
import asyncio
import html
import logging
import os
import time
from datetime import datetime, timedelta

from telethon import TelegramClient, events, utils
from telethon.tl.functions.messages import DeleteScheduledMessagesRequest, MarkDialogUnreadRequest
from telethon.tl.types import InputDialogPeer

import ai
import db
import timeparse
from config import (AI_CONTEXT_MESSAGES, AI_DAILY_LIMIT_PER_CHAT, ANTIDELETE_MEDIA,
                    ANTIDELETE_MEDIA_MAX_MB, API_HASH, API_ID, AWAY_COOLDOWN_HOURS,
                    CACHE_DAYS, DEBOUNCE_SECONDS, MANUAL_PAUSE_MINUTES, MEDIA_DIR,
                    RULE_COOLDOWN_MINUTES, SESSION_PATH, TZ)

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("assistant")

if not API_ID or not API_HASH:
    raise SystemExit("Заполните TG_API_ID и TG_API_HASH в файле .env (см. README)")

client = TelegramClient(SESSION_PATH, API_ID, API_HASH,
                        device_model="Desktop", system_version="Linux", app_version="1.0")

ME = None                                   # ваш аккаунт (заполняется при старте)
last_owner_activity = time.time()           # когда вы последний раз что-то писали
last_manual_in_chat: dict[int, float] = {}  # chat_id -> когда вы писали в этот чат сами
cooldowns: dict[tuple, float] = {}          # (chat_id, ключ) -> до какого времени молчать
pending_ai: dict[int, asyncio.Task] = {}    # отложенные ИИ-ответы (ждём, пока собеседник допишет)
sent_by_us: dict[int, str] = {}             # chat_id -> текст последнего авто-сообщения

HELP = """<b>Команды</b> (пишите в любом чате, лучше в «Избранном»):

<b>ИИ</b>
<code>.ai вопрос</code> — ответ придёт в «Избранное» (можно ответом на сообщение)
<code>.write задача</code> — ИИ напишет текст и заменит им вашу команду прямо в чате

<b>Автоответ</b>
<code>.away on</code> / <code>.away off</code> / <code>.away auto 30</code> — «нет на месте» (auto — если вы молчите 30 мин)
<code>.awaytext текст</code> — шаблон автоответа
<code>.aireply on|off</code> — вместо шаблона отвечает ИИ (открыто, как автоответчик, с 🤖)
<code>.myname Анна</code> — как автоответчик называет вас
<code>.unread on|off</code> — после автоответа помечать чат непрочитанным
<code>.ignore</code> — в этом чате не отвечать автоматически (повтор — снова включить)
<code>.rule слово = ответ</code> / <code>.unrule слово</code> / <code>.rules</code> — ответы на ключевые слова

<b>Напоминания</b>
<code>.remind 30m купить хлеб</code>, <code>.remind 18:30 позвонить</code>, <code>.remind завтра 9:00 ...</code>,
<code>.remind 05.12 10:00 ...</code>, <code>.remind каждый день 8:00 ...</code>
<code>.reminders</code> — список, <code>.unremind 3</code> — удалить

<b>Сохранение</b>
<code>.save тег</code> — ответом на сообщение: копия в «Избранное» + в базу
<code>.find слово</code> — поиск по сохранённому
<code>.antidelete on|off</code> — присылать копии удалённых и изменённых собеседниками сообщений

<code>.status</code> — текущие настройки"""


# ---------- вспомогательное ----------

def now_dt() -> datetime:
    return datetime.now(TZ)


def fmt_dt(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%d.%m %H:%M")


def on_cooldown(key: tuple) -> bool:
    return cooldowns.get(key, 0) > time.time()


def set_cooldown(key: tuple, seconds: float) -> None:
    cooldowns[key] = time.time() + seconds


def is_away() -> bool:
    mode = db.get("away")
    if mode == "on":
        return True
    if mode == "auto":
        return time.time() - last_owner_activity > int(db.get("auto_minutes")) * 60
    return False


def owner_busy_in_chat(chat_id: int) -> bool:
    return time.time() - last_manual_in_chat.get(chat_id, 0) < MANUAL_PAUSE_MINUTES * 60


async def send_like_human(chat_id: int, text: str, reply_to: int | None = None) -> None:
    """Отправка с «печатает…» и паузой, как у живого человека."""
    async with client.action(chat_id, "typing"):
        await asyncio.sleep(min(2 + len(text) / 20, 8))
        sent_by_us[chat_id] = text
        await client.send_message(chat_id, text, reply_to=reply_to)
    if db.get("mark_unread") == "on":
        # отправка помечает переписку прочитанной — возвращаем метку «непрочитано»
        try:
            peer = InputDialogPeer(await client.get_input_entity(chat_id))
            await client(MarkDialogUnreadRequest(peer=peer, unread=True))
        except Exception:
            log.warning("Не удалось пометить чат %s непрочитанным", chat_id)


def owner_name() -> str:
    return db.get("owner_name") or ME.first_name or utils.get_display_name(ME)


async def answer_command(event, text: str, html_mode: bool = True) -> None:
    """В «Избранном» команда превращается в ответ; в других чатах команда сразу
    удаляется (у собеседника тоже), а ответ приходит вам в «Избранное»."""
    parse_mode = "html" if html_mode else None
    if event.chat_id == ME.id:
        await event.edit(text, parse_mode=parse_mode, link_preview=False)
    else:
        await event.delete()
        await to_saved(text, parse_mode=parse_mode)


async def to_saved(text: str, **kw) -> None:
    await client.send_message("me", text, link_preview=False, **kw)


def esc(s: str) -> str:
    return html.escape(s or "")


# ---------- ваши исходящие сообщения: активность и команды ----------

@client.on(events.NewMessage(outgoing=True))
async def on_outgoing(event):
    global last_owner_activity
    text = event.raw_text or ""
    if sent_by_us.get(event.chat_id) == text:  # это наш же автоответ
        sent_by_us.pop(event.chat_id, None)
        return
    if text.startswith("."):
        cmd, _, arg = text[1:].partition(" ")
        handler = COMMANDS.get(cmd.lower())
        if handler:
            try:
                await handler(event, arg.strip())
            except Exception as e:  # чтобы одна ошибка не роняла помощника
                log.exception("Команда .%s", cmd)
                await to_saved(f"⚠️ Ошибка в команде .{esc(cmd)}: {esc(str(e))}", parse_mode="html")
            return
    if event.chat_id != ME.id:  # «Избранное» не считаем: туда пишет и сам помощник
        last_owner_activity = time.time()
        last_manual_in_chat[event.chat_id] = time.time()
        task = pending_ai.pop(event.chat_id, None)
        if task:
            task.cancel()  # вы ответили сами — ИИ молчит


async def cmd_help(event, arg):
    await answer_command(event, HELP)


async def cmd_status(event, arg):
    away = db.get("away")
    if away == "auto":
        away += f" ({db.get('auto_minutes')} мин)"
    text = (f"<b>Статус</b>\n"
            f"Нет на месте: <b>{away}</b> (сейчас {'отвечаю' if is_away() else 'не отвечаю'})\n"
            f"Шаблон: {esc(db.get('away_text'))}\n"
            f"ИИ-ответы: <b>{db.get('ai_reply')}</b> (имя: {esc(owner_name())})\n"
            f"Помечать непрочитанным: <b>{db.get('mark_unread')}</b>\n"
            f"Правил: {len(db.rules())}, напоминаний: {len(db.reminders())}\n"
            f"Удалённые сообщения: <b>{db.get('antidelete')}</b>")
    await answer_command(event, text)


async def cmd_ai(event, arg):
    reply = await event.get_reply_message()
    context = reply.raw_text if reply else None
    if not arg and not context:
        return await answer_command(event, "Напишите вопрос: <code>.ai ваш вопрос</code>")
    if event.chat_id == ME.id:
        await event.edit(f"🤔 {esc(arg)}", parse_mode="html")
        answer = await ai.assistant(arg or "Объясни и прокомментируй это сообщение", context)
        await event.edit(f"❓ {arg}\n\n{answer or 'Не получилось получить ответ.'}", parse_mode=None)
    else:
        await event.delete()
        answer = await ai.assistant(arg or "Объясни и прокомментируй это сообщение", context)
        await to_saved(f"❓ {arg}\n\n{answer or 'Не получилось получить ответ.'}")


async def cmd_write(event, arg):
    if not arg:
        return await answer_command(event, "Например: <code>.write вежливо перенеси встречу на завтра</code>")
    reply = await event.get_reply_message()
    task = ("Напиши текст сообщения, которое я отправлю в Telegram. Только сам текст, без пояснений. "
            f"Задача: {arg}")
    await event.edit("✍️…")
    answer = await ai.assistant(task, reply.raw_text if reply else None)
    if answer:
        await event.edit(answer, parse_mode=None)
    else:
        await event.delete()
        await to_saved("⚠️ .write: не получилось сгенерировать текст")


async def cmd_away(event, arg):
    parts = arg.split()
    mode = parts[0].lower() if parts else ""
    if mode not in ("on", "off", "auto"):
        return await answer_command(event, "Используйте: <code>.away on</code>, <code>.away off</code> "
                                           "или <code>.away auto 30</code>")
    db.put("away", mode)
    if mode == "auto" and len(parts) > 1 and parts[1].isdigit():
        db.put("auto_minutes", parts[1])
    await cmd_status(event, "")


async def cmd_awaytext(event, arg):
    if not arg:
        return await answer_command(event, f"Сейчас: {esc(db.get('away_text'))}")
    db.put("away_text", arg)
    await answer_command(event, "✅ Шаблон автоответа обновлён")


async def cmd_aireply(event, arg):
    if arg.lower() not in ("on", "off"):
        return await answer_command(event, "<code>.aireply on</code> или <code>.aireply off</code>")
    db.put("ai_reply", arg.lower())
    await answer_command(event, f"✅ ИИ-ответы: {arg.lower()}")


async def cmd_unread(event, arg):
    if arg.lower() not in ("on", "off"):
        return await answer_command(event, "<code>.unread on</code> или <code>.unread off</code>")
    db.put("mark_unread", arg.lower())
    await answer_command(event, f"✅ Помечать чаты непрочитанными после автоответа: {arg.lower()}")


async def cmd_myname(event, arg):
    if not arg:
        return await answer_command(event, f"Автоответчик называет вас: <b>{esc(owner_name())}</b>. "
                                           "Изменить: <code>.myname Анна</code>")
    db.put("owner_name", arg)
    await answer_command(event, f"✅ Автоответчик будет называть вас: {esc(arg)}")


async def cmd_ignore(event, arg):
    ignored = db.toggle_ignored(event.chat_id)
    await answer_command(event, "🔕 В этом чате автоответа не будет" if ignored
                         else "🔔 Автоответ в этом чате снова включён")


async def cmd_rule(event, arg):
    keyword, sep, answer = arg.partition("=")
    if not sep or not keyword.strip() or not answer.strip():
        return await answer_command(event, "Формат: <code>.rule цена = Прайс тут: ...</code>")
    db.add_rule(keyword.strip(), answer.strip())
    await answer_command(event, f"✅ На «{esc(keyword.strip())}» буду отвечать: {esc(answer.strip())}")


async def cmd_unrule(event, arg):
    ok = db.del_rule(arg)
    await answer_command(event, "✅ Удалено" if ok else "Такого правила нет")


async def cmd_rules(event, arg):
    rows = db.rules()
    if not rows:
        return await answer_command(event, "Правил пока нет. <code>.rule слово = ответ</code>")
    await answer_command(event, "<b>Правила</b>\n" + "\n".join(
        f"• <b>{esc(r['keyword'])}</b> → {esc(r['answer'])}" for r in rows))


async def cmd_remind(event, arg):
    try:
        when, repeat, text = timeparse.parse(arg, now_dt(), TZ)
    except timeparse.ParseError as e:
        return await answer_command(
            event, f"⚠️ {e}. Примеры: <code>.remind 30m чай</code>, <code>.remind завтра 9:00 врач</code>")
    if (when - now_dt()).days >= 365:
        return await answer_command(event, "⚠️ Можно не дальше, чем на год вперёд")
    # Отложенное сообщение в «Избранном»: Telegram сам пришлёт уведомление-напоминание,
    # даже если помощник в этот момент не запущен.
    msg = await client.send_message("me", f"⏰ {text}", schedule=when)
    rid = db.add_reminder(text, when.timestamp(), repeat, msg.id)
    rep = " (каждый день)" if repeat else ""
    await answer_command(event, f"✅ Напомню {when.strftime('%d.%m в %H:%M')}{rep}: {esc(text)}  [#{rid}]")


async def cmd_reminders(event, arg):
    db.purge_past_reminders()
    rows = db.reminders()
    if not rows:
        return await answer_command(event, "Напоминаний нет")
    await answer_command(event, "<b>Напоминания</b>\n" + "\n".join(
        f"#{r['id']} — {fmt_dt(r['due'])}{' 🔁' if r['repeat'] else ''} — {esc(r['text'])}" for r in rows))


async def cmd_unremind(event, arg):
    if not arg.lstrip("#").isdigit():
        return await answer_command(event, "Формат: <code>.unremind 3</code>")
    row = db.del_reminder(int(arg.lstrip("#")))
    if not row:
        return await answer_command(event, "Нет такого напоминания")
    try:
        await client(DeleteScheduledMessagesRequest(await client.get_input_entity("me"),
                                                    [row["sched_msg_id"]]))
    except Exception:
        log.warning("Не удалось удалить отложенное сообщение %s", row["sched_msg_id"])
    await answer_command(event, f"🗑 Напоминание #{row['id']} удалено")


async def cmd_save(event, arg):
    reply = await event.get_reply_message()
    if not reply:
        return await answer_command(event, "Отправьте <code>.save тег</code> ответом на нужное сообщение")
    chat = await event.get_chat()
    sender = await reply.get_sender()
    author = utils.get_display_name(sender) if sender else ""
    await client.forward_messages("me", reply)
    if arg:
        await to_saved(f"#{arg.replace(' ', '_')} — сохранено из «{utils.get_display_name(chat)}»")
    db.add_saved(utils.get_display_name(chat), author, arg, reply.raw_text or "[медиа]")
    await answer_command(event, "💾 Сохранено")


async def cmd_find(event, arg):
    if not arg:
        return await answer_command(event, "Формат: <code>.find слово</code>")
    rows = db.find_saved(arg)
    if not rows:
        return await answer_command(event, "Ничего не нашлось")
    out = [f"<b>Найдено ({len(rows)})</b>"]
    for r in rows:
        tag = f" #{esc(r['tag'])}" if r["tag"] else ""
        out.append(f"• {fmt_dt(r['created'])} {esc(r['author'])} ({esc(r['chat'])}){tag}:\n"
                   f"  {esc(r['text'][:300])}")
    await answer_command(event, "\n".join(out))


async def cmd_antidelete(event, arg):
    if arg.lower() not in ("on", "off"):
        return await answer_command(event, "<code>.antidelete on</code> или <code>.antidelete off</code>")
    db.put("antidelete", arg.lower())
    await answer_command(event, f"✅ Копии удалённых сообщений: {arg.lower()}")


COMMANDS = {
    "help": cmd_help, "помощь": cmd_help, "status": cmd_status,
    "ai": cmd_ai, "write": cmd_write,
    "away": cmd_away, "awaytext": cmd_awaytext, "aireply": cmd_aireply, "ignore": cmd_ignore,
    "unread": cmd_unread, "myname": cmd_myname,
    "rule": cmd_rule, "unrule": cmd_unrule, "rules": cmd_rules,
    "remind": cmd_remind, "напомни": cmd_remind, "reminders": cmd_reminders, "unremind": cmd_unremind,
    "save": cmd_save, "find": cmd_find, "antidelete": cmd_antidelete,
}


# ---------- входящие сообщения в личке ----------

@client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def on_incoming(event):
    sender = await event.get_sender()
    if sender is None or getattr(sender, "bot", False) or sender.id in (ME.id, 777000):
        return  # боты, сервисные уведомления Telegram, вы сами
    author = utils.get_display_name(sender)
    text = event.raw_text or ""
    chat_id = event.chat_id

    await cache_message(event, author)

    if db.is_ignored(chat_id) or owner_busy_in_chat(chat_id):
        return

    low = text.lower()
    for rule in db.rules():
        if rule["keyword"] in low:
            key = (chat_id, "rule", rule["keyword"])
            if not on_cooldown(key):
                set_cooldown(key, RULE_COOLDOWN_MINUTES * 60)
                await send_like_human(chat_id, rule["answer"])
            return

    if not is_away():
        return

    if db.get("ai_reply") == "on":
        old = pending_ai.pop(chat_id, None)
        if old:
            old.cancel()
        pending_ai[chat_id] = asyncio.create_task(ai_reply_later(chat_id))
    else:
        key = (chat_id, "away")
        if not on_cooldown(key):
            set_cooldown(key, AWAY_COOLDOWN_HOURS * 3600)
            await send_like_human(chat_id, db.get("away_text"))


async def ai_reply_later(chat_id: int) -> None:
    try:
        await asyncio.sleep(DEBOUNCE_SECONDS)  # даём собеседнику дописать
        if not is_away() or owner_busy_in_chat(chat_id):
            return
        if db.ai_count_and_inc(chat_id, now_dt().strftime("%Y-%m-%d")) > AI_DAILY_LIMIT_PER_CHAT:
            key = (chat_id, "away")
            if not on_cooldown(key):
                set_cooldown(key, AWAY_COOLDOWN_HOURS * 3600)
                await send_like_human(chat_id, db.get("away_text"))
            return
        history = []
        async for m in client.iter_messages(chat_id, limit=AI_CONTEXT_MESSAGES):
            body = m.raw_text or ("[стикер]" if m.sticker else "[фото/файл/голосовое]" if m.media else "")
            if body:
                history.append(("assistant" if m.out else "user", body))
        history.reverse()
        answer = await ai.reply_as_owner(owner_name(), history)
        if answer and is_away() and not owner_busy_in_chat(chat_id):
            await send_like_human(chat_id, f"🤖 {answer}")
    except asyncio.CancelledError:
        pass
    except Exception:
        log.exception("ИИ-ответ в чат %s", chat_id)
    finally:
        if pending_ai.get(chat_id) is asyncio.current_task():
            pending_ai.pop(chat_id, None)


# ---------- удалённые и изменённые сообщения ----------

async def cache_message(event, author: str) -> None:
    media_path = None
    f = event.message.file
    if ANTIDELETE_MEDIA and event.message.media and f and (f.size or 0) <= ANTIDELETE_MEDIA_MAX_MB * 2**20:
        try:
            media_path = await event.message.download_media(
                file=str(MEDIA_DIR / f"{event.chat_id}_{event.id}"))
        except Exception:
            log.warning("Не удалось скачать медиа %s", event.id)
    db.cache_put(event.chat_id, event.id, author, event.date.timestamp(),
                 event.raw_text or "", media_path)


@client.on(events.MessageDeleted)
async def on_deleted(event):
    rows = [r for r in (db.cache_pop(i, event.chat_id) for i in event.deleted_ids) if r]
    if not rows or db.get("antidelete") != "on":
        for r in rows:
            _remove_file(r["media"])
        return
    text_parts = [f"🗑 <b>Удалено {len(rows)} сообщ.</b>" if len(rows) > 1 else "🗑 <b>Удалено сообщение</b>"]
    for r in rows[:30]:
        text_parts.append(f"<b>{esc(r['author'])}</b> ({fmt_dt(r['date'])}): {esc(r['text']) or '[медиа]'}")
    await to_saved("\n".join(text_parts)[:4000], parse_mode="html")
    for r in rows:
        if r["media"] and os.path.exists(r["media"]):
            await client.send_file("me", r["media"], caption=f"🗑 от {r['author']} ({fmt_dt(r['date'])})")
        _remove_file(r["media"])


@client.on(events.MessageEdited(incoming=True, func=lambda e: e.is_private))
async def on_edited(event):
    old = db.cache_pop(event.id, event.chat_id)
    if not old:
        return
    db.cache_put(old["chat_id"], old["msg_id"], old["author"], old["date"],
                 event.raw_text or "", old["media"])
    if db.get("antidelete") == "on" and old["text"] and old["text"] != (event.raw_text or ""):
        await to_saved(f"✏️ <b>{esc(old['author'])}</b> изменил(а) сообщение\n"
                       f"Было: {esc(old['text'])}\nСтало: {esc(event.raw_text)}"[:4000], parse_mode="html")


def _remove_file(path: str | None) -> None:
    if path and os.path.exists(path):
        os.remove(path)


# ---------- фоновые задачи ----------

async def maintenance() -> None:
    while True:
        try:
            # повторяющиеся напоминания: ставим следующее, когда прошло текущее
            for r in db.reminders():
                if r["repeat"] == "daily" and r["due"] < time.time():
                    due = datetime.fromtimestamp(r["due"], TZ)
                    while due <= now_dt():
                        due += timedelta(days=1)
                    msg = await client.send_message("me", f"⏰ {r['text']}", schedule=due)
                    db.update_reminder(r["id"], due.timestamp(), msg.id)
            db.purge_past_reminders()
            for path in db.cache_prune(time.time() - CACHE_DAYS * 86400):
                _remove_file(path)
        except Exception:
            log.exception("Фоновая задача")
        await asyncio.sleep(60)


async def main() -> None:
    global ME
    await client.start()
    ME = await client.get_me()
    log.info("Запущен как %s (@%s)", utils.get_display_name(ME), ME.username)
    if not db.get("welcomed"):
        db.put("welcomed", "1")
        await to_saved("✅ Помощник запущен.\n\n" + HELP, parse_mode="html")
    asyncio.create_task(maintenance())
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
