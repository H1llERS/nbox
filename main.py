# Мой телеграм-бот для загрузки изображений на NINJABOX с поддержкой альбомов
# Требует установки python-telegram-bot v20+ и nbox (pip install python-telegram-bot nbox aiohttp)
# Поддерживает загрузку до 5 изображений из альбома, с возможностью форматирования вывода ссылок
# Автор: tg: @H1LLERS

import os
import asyncio
import logging
from typing import Dict, Any, List
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, CallbackQueryHandler, filters

from nbox import NBOX

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ALBUM_WAIT_SECONDS = 2.0
ALBUM_MAX_ITEMS = 5  # изменено на 5


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет. Отправь одно или несколько фото (или файлы-изображения). Я загружу их на NINJABOX и сохраню ссылки. Нажми «Готово», чтобы получить все ссылки."
    )


def _ensure_urls_list(chat_data: Dict[str, Any]) -> List[str]:
    lst = chat_data.get("uploaded_urls")
    if lst is None:
        lst = []
        chat_data["uploaded_urls"] = lst
    return lst


def _done_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("Готово", callback_data="done")]])


async def _finalize_media_group(chat_id: int, media_group_id: str, context: ContextTypes.DEFAULT_TYPE):
    key = f"media_group:{chat_id}:{media_group_id}"
    mg: Dict[str, Any] = context.chat_data.pop(key, None)
    if not mg:
        return

    files = mg.get("files", [])
    if not files:
        return

    # Ограничим до ALBUM_MAX_ITEMS
    if len(files) > ALBUM_MAX_ITEMS:
        files = files[:ALBUM_MAX_ITEMS]

    loader = NBOX()
    for data in files:
        loader.add_photo(bytes(data))  # data — bytearray

    try:
        await context.bot.send_message(chat_id=chat_id, text=f"Отправляю на NINJABOX {len(files)} файлов. Ждите...")
        url = await loader.load_async(timeout=60)
        # сохраняем URL в буфер chat_data
        urls = _ensure_urls_list(context.chat_data)
        urls.append(url)
        # отправляем уведомление с кнопкой "Готово"
        await context.bot.send_message(chat_id=chat_id, text=f"Загружено: {len(files)} файлов. Ссылка добавлена в буфер. Кол-во ссылок: {len(urls)}",
                                       reply_markup=_done_keyboard())
    except Exception as e:
        logger.exception("Ошибка при отправке на NINJABOX (media_group)")
        await context.bot.send_message(chat_id=chat_id, text=f"Ошибка при отправке на NINJABOX: {e}")


async def upload_photos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if msg is None:
        return

    # Собираем одно изображение из сообщения: только самый большой размер для photo
    to_upload = []

    if msg.photo:
        ph = max(msg.photo, key=lambda p: p.file_size or 0)
        to_upload.append(ph)
    if msg.document and (msg.document.mime_type or "").startswith("image"):
        to_upload.append(msg.document)

    if not to_upload:
        await msg.reply_text("Не обнаружено изображений в сообщении.")
        return

    media_group_id = msg.media_group_id
    if media_group_id:
        key = f"media_group:{msg.chat_id}:{media_group_id}"
        mg: Dict[str, Any] = context.chat_data.get(key)
        if mg is None:
            mg = {"files": [], "msg_ids": set(), "task": None}
            context.chat_data[key] = mg
        # информируем пользователя о приёме (не обязательно)
        await msg.reply_text(f"Получено изображение в альбоме (ID {media_group_id}). Кол-во файлов: {len(mg['files']) + len(to_upload)}")

        # Дедупликатор по message_id
        if msg.message_id in mg["msg_ids"]:
            return
        mg["msg_ids"].add(msg.message_id)

        try:
            for f in to_upload:
                file_obj = await f.get_file()
                data = await file_obj.download_as_bytearray()
                # если уже набрали лимит — игнорируем дополнительные
                if len(mg["files"]) < ALBUM_MAX_ITEMS:
                    mg["files"].append(data)
        except Exception as e:
            logger.exception("Ошибка при скачивании файлов (media_group)")
            await msg.reply_text(f"Ошибка при загрузке изображений из Telegram: {e}")
            # убрать буфер при ошибке
            try:
                del context.chat_data[key]
            except Exception:
                pass
            return

        # debounce: отменяем предыдущую задачу и создаём новую — ждём окончания поступления сообщений
        if mg.get("task"):
            try:
                mg["task"].cancel()
            except Exception:
                pass

        async def waiter(chat_id=msg.chat_id, mgid=media_group_id, ctx=context):
            try:
                await asyncio.sleep(ALBUM_WAIT_SECONDS)
                await _finalize_media_group(chat_id, mgid, ctx)
            except asyncio.CancelledError:
                return

        mg["task"] = asyncio.create_task(waiter())

        return

    # Если не альбом — отправляем сразу (одно изображение в сообщении)
    loader = NBOX()
    try:
        for f in to_upload:
            file_obj = await f.get_file()
            data = await file_obj.download_as_bytearray()
            loader.add_photo(data)
    except Exception as e:
        logger.exception("Ошибка при скачивании файлов")
        await msg.reply_text(f"Ошибка при загрузке изображений из Telegram: {e}")
        return

    await msg.reply_text("Отправляю на NINJABOX. Ждите...")

    try:
        url = await loader.load_async(timeout=60)
        # сохраняем URL в буфер chat_data
        urls = _ensure_urls_list(context.chat_data)
        urls.append(url)
        # отправляем уведомление и кнопку "Готово"
        await msg.reply_text(f"Ссылка добавлена в буфер. Всего ссылок: {len(urls)}", reply_markup=_done_keyboard())
    except Exception as e:
        logger.exception("Ошибка при отправке на NINJABOX")
        await msg.reply_text(f"Ошибка при отправке на NINJABOX: {e}")


async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # при /done просим формат (или пропуск)
    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is None:
        return
    await context.bot.send_message(chat_id=chat_id,
                                   text='Введите формат строки для вывода ссылок. Используйте %num для номера и %url для ссылки.\nПример: "%num сообщение %url"\nОтправьте /skip или пустое сообщение, чтобы использовать формат по умолчанию ("%num %url").')
    context.chat_data["awaiting_format"] = True


async def done_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query is None:
        return
    await query.answer()
    chat_id = query.message.chat_id
    # при нажатии кнопки тоже запрашиваем формат
    await context.bot.send_message(chat_id=chat_id,
                                   text='Введите формат строки для вывода ссылок. Используйте %num для номера и %url для ссылки.\nПример: "%num сообщение %url"\nОтправьте /skip или пустое сообщение, чтобы использовать формат по умолчанию ("%num %url").')
    context.chat_data["awaiting_format"] = True


async def _show_and_clear_urls(chat_id: int, update_obj, context: ContextTypes.DEFAULT_TYPE, fmt: str = "%num %url"):
    urls: List[str] = context.chat_data.get("uploaded_urls", [])
    if not urls:
        if update_obj and getattr(update_obj, "callback_query", None):
            await context.bot.send_message(chat_id=chat_id, text="Буфер пуст.")
        else:
            await context.bot.send_message(chat_id=chat_id, text="Буфер пуст.")
        return

    # Форматируем каждую ссылку по шаблону fmt (%num и %url)
    lines = []
    for i, u in enumerate(urls):
        line = fmt
        line = line.replace("%num", str(i + 1))
        line = line.replace("%url", u)
        lines.append(line)

    text = "\n".join(lines)
    await context.bot.send_message(chat_id=chat_id, text=text)
    context.chat_data["uploaded_urls"] = []
    # сбрасываем ожидание формата
    context.chat_data.pop("awaiting_format", None)


async def format_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # обрабатываем пользовательский ввод формата, если ожидается
    if not context.chat_data.get("awaiting_format"):
        return  # не в режиме ожидания — игнорируем
    msg = update.message
    if msg is None:
        return
    raw = (msg.text or "").strip()
    # /skip или пустое — использовать формат по умолчанию
    if raw == "" or raw.lower() == "/skip":
        fmt = "%num %url"
    else:
        fmt = raw
    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is None:
        context.chat_data.pop("awaiting_format", None)
        return
    await _show_and_clear_urls(chat_id, update, context, fmt)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отправь фото — получишь ссылку на загруженные изображения. Нажми «Готово» чтобы получить все ссылки.")

def main():
    token = os.environ.get("BOT_TOKEN", "8262147178:AAEC0rU_ecKpfKAjo-aRqjpsqndnubPg3Rs")
    app = ApplicationBuilder().token(token).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("done", done_cmd))
    app.add_handler(CallbackQueryHandler(done_callback, pattern="^done$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, format_input))
    app.add_handler(MessageHandler(filters.PHOTO | (filters.Document.IMAGE), upload_photos))

    logger.info("Бот запущен")
    app.run_polling()


if __name__ == "__main__":
    main()