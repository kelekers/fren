import logging
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from src import config
from src.llm.router import LLMRouter
from src.memory.database import MemoryDB
from src.memory.rag import EpisodicRAG
from src.memory.summarizer import run_daily_summary
from src.proactive.engine import ProactiveEngine

logger = logging.getLogger(__name__)
llm_router = LLMRouter()
memory_db = MemoryDB()
episodic_rag = EpisodicRAG(memory_db)
proactive_engine = ProactiveEngine(llm_router, memory_db, episodic_rag)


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


async def recall_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    query = " ".join(context.args) if context.args else ""
    if not query:
        await update.message.reply_text("Pakai format: /recall <kata kunci>")
        return

    results = await episodic_rag.retrieve_relevant(query, top_k=5, min_score=0.1, skip_latest=0, include_score=True)
    if not results:
        await update.message.reply_text(f"Belum ada ingatan yang cocok dengan '{query}'.")
        return

    text = "\n\n".join(results)
    await update.message.reply_text(f"<b>Hasil Recall '{query}':</b>\n\n{text}", parse_mode="HTML")


async def mode_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Toggle antara mode delay realistis (dinamis) dan mode cepat (untuk tes)."""
    if not is_authorized(update):
        return

    proactive_engine.realistic_delay = not proactive_engine.realistic_delay
    status = "REALISTIS (jeda dinamis sesuai kesibukan)" if proactive_engine.realistic_delay else "CEPAT (2-4 detik, cocok untuk tes)"
    await update.message.reply_text(f"Mode balasan diubah ke: <b>{status}</b>", parse_mode="HTML")


async def test_proactive_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Paksa Fren mengirim pesan proaktif sekarang juga untuk tes."""
    if not is_authorized(update):
        return

    await proactive_engine.trigger_proactive(context.bot, update.effective_chat.id, force=True)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not is_authorized(update):
        return

    # Masukkan ke antrean batching + delay dinamis
    await proactive_engine.queue_user_message(
        bot=context.bot,
        chat_id=update.effective_chat.id,
        user_text=update.message.text,
    )
