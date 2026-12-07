import logging
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from src import config
from src.llm.router import LLMRouter

logger = logging.getLogger(__name__)
llm_router = LLMRouter()

# Temporary in-memory history (akan diganti SQLite di tahap berikutnya)
temp_history: list[dict] = []


def is_authorized(update: Update) -> bool:
    if config.ALLOWED_CHAT_ID == 0:
        return True  # Jika belum diset, izinkan sementara untuk cek chat_id
    return update.effective_chat.id == config.ALLOWED_CHAT_ID


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if not is_authorized(update):
        logger.warning(f"Akses ditolak untuk chat_id: {chat_id}")
        return

    await update.message.reply_text(
        f"halo! bot udah aktif nih.\n(chat_id kamu: <code>{chat_id}</code>)",
        parse_mode="HTML",
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not is_authorized(update):
        return

    user_text = update.message.text
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    reply_text, provider_used = await llm_router.generate_reply(user_text, history=temp_history[-20:])
    logger.info(f"Replied via {provider_used}")

    temp_history.append({"role": "user", "content": user_text})
    temp_history.append({"role": "assistant", "content": reply_text})

    await update.message.reply_text(reply_text)
