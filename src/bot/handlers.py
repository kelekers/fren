import logging
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from src import config
from src.llm.router import LLMRouter
from src.memory.database import MemoryDB
from src.memory.summarizer import run_daily_summary

logger = logging.getLogger(__name__)
llm_router = LLMRouter()
memory_db = MemoryDB()


def is_authorized(update: Update) -> bool:
    if config.ALLOWED_CHAT_ID == 0:
        return True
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


async def memory_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    ctx = memory_db.build_memory_context()
    if not ctx:
        await update.message.reply_text("Buku memori masih kosong. Coba ngobrol dulu lalu ketik /summary.")
        return

    await update.message.reply_text(f"<b>Isi Memori Fren:</b>\n\n{ctx}", parse_mode="HTML")


async def summary_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    result = await run_daily_summary(llm_router, memory_db)
    await update.message.reply_text(result)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not is_authorized(update):
        return

    user_text = update.message.text
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    # Ambil 30 pesan terakhir & konteks memori dari SQLite
    recent_history = memory_db.get_recent_messages(limit=30)
    memory_context = memory_db.build_memory_context()

    reply_text, provider_used = await llm_router.generate_reply(
        user_message=user_text,
        history=recent_history,
        memory_context=memory_context,
    )
    logger.info(f"Replied via {provider_used}")

    # Simpan percakapan ke SQLite
    memory_db.add_message("user", user_text)
    memory_db.add_message("assistant", reply_text)

    await update.message.reply_text(reply_text)
