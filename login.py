"""Первый вход в аккаунт: спросит телефон, код из Telegram и пароль 2FA (если есть).
Запускается один раз, создаёт файл сессии data/account.session."""
import asyncio

from telethon import TelegramClient, utils

from config import API_HASH, API_ID, SESSION_PATH


async def main():
    if not API_ID or not API_HASH:
        raise SystemExit("Сначала заполните TG_API_ID и TG_API_HASH в файле .env")
    client = TelegramClient(SESSION_PATH, API_ID, API_HASH,
                            device_model="Desktop", system_version="Linux", app_version="1.0")
    await client.start()
    me = await client.get_me()
    print(f"\n✅ Вход выполнен: {utils.get_display_name(me)} (@{me.username}). Теперь запускайте main.py")
    await client.disconnect()


asyncio.run(main())
