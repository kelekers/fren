import asyncio
import logging
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from src import config
from src.llm.router import LLMRouter
from src.memory.database import MemoryDB
from src.memory.rag import EpisodicRAG
from src.memory.summarizer import run_daily_summary

logger = logging.getLogger(__name__)
llm_router = LLMRouter()
memory_db = MemoryDB()
episodic_rag = EpisodicRAG(memory_db)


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
    """Tes pencarian memori RAG secara manual: /recall makanan"""
    if not is_authorized(update):
        return

    query = " ".join(context.args) if context.args else ""
    if not query:
        await update.message.reply_text("Pakai format: /recall <kata kunci>")
        return

    # skip_latest=0 khusus untuk tes agar obrolan barusan juga bisa langsung dicari
    results = await episodic_rag.retrieve_relevant(query, top_k=5, min_score=0.1, skip_latest=0, include_score=True)
    if not results:
        await update.message.reply_text(f"Belum ada ingatan yang cocok dengan '{query}'.")
        return

    text = "\n\n".join(results)
    await update.message.reply_text(f"<b>Hasil Recall '{query}':</b>\n\n{text}", parse_mode="HTML")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not is_authorized(update):
        return

    user_text = update.message.text
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    # 1. Tarik memori jangka pendek + memori lama relevan (RAG)
    recent_history = memory_db.get_recent_messages(limit=30)
    retrieved_episodes = await episodic_rag.retrieve_relevant(user_text, top_k=3)
    memory_context = memory_db.build_memory_context(retrieved_episodes=retrieved_episodes)

    # 2. Generate balasan
    reply_text, provider_used = await llm_router.generate_reply(
        user_message=user_text,
        history=recent_history,
        memory_context=memory_context,
    )
    logger.info(f"Replied via {provider_used} (RAG hits: {len(retrieved_episodes)})")

    # 3. Simpan ke SQLite & buat embedding di background
    memory_db.add_message("user", user_text)
    memory_db.add_message("assistant", reply_text)
    asyncio.create_task(episodic_rag.store_exchange(user_text, reply_text))

    await update.message.reply_text(reply_text)
