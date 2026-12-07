import logging
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from src import config
from src.llm.router import LLMRouter
from src.memory.database import MemoryDB
from src.memory.rag import EpisodicRAG
from src.memory.summarizer import run_daily_summary
from src.proactive.engine import ProactiveEngine
from src.proactive.state import get_or_create_daily_state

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


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    stats = memory_db.get_stats()
    state = get_or_create_daily_state(memory_db)
    pending_triggers = memory_db.get_pending_triggers()
    mode_str = "REALISTIS" if proactive_engine.realistic_delay else "CEPAT (Tes)"

    trigger_lines = ""
    if pending_triggers:
        items = [f"  - {t['event_desc']} ({t['trigger_at'][11:16]} WIB)" for t in pending_triggers[:5]]
        trigger_lines = "\n" + "\n".join(items)

    text = (
        f"<b>Status Fren</b>\n\n"
        f"• Mood Hari Ini: <code>{state['mood']}</code>\n"
        f"• Social Battery: <code>{state['social_battery']}%</code>\n"
        f"• Agenda Fren: <i>{state['daily_agenda']}</i>\n\n"
        f"• Mode Delay: <code>{mode_str}</code>\n"
        f"• Future Triggers: <code>{stats['pending_triggers']}</code>{trigger_lines}\n"
        f"• Total Chat: <code>{stats['messages']}</code> | RAG: <code>{stats['episodic_rag']}</code>\n"
        f"• Ukuran DB: <code>{stats['db_size_kb']} KB</code>"
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def memory_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    ctx = memory_db.build_memory_context()
    if not ctx:
        await update.message.reply_text("Buku memori masih kosong. Coba ngobrol dulu lalu ketik /summary.")
        return

    await update.message.reply_text(f"<b>Isi Memori Fren:</b>\n\n{ctx}", parse_mode="HTML")


async def remember_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    if not context.args or len(context.args) < 2:
        await update.message.reply_text("Format: <code>/remember kunci nilai fakta</code>", parse_mode="HTML")
        return

    key = context.args[0]
    value = " ".join(context.args[1:])
    memory_db.upsert_core_memory(key, value)
    await update.message.reply_text(f"Tersimpan di Core Memory: <b>{key.lower()}</b> = {value}", parse_mode="HTML")


async def forget_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    if not context.args:
        await update.message.reply_text("Format: <code>/forget kunci</code>", parse_mode="HTML")
        return

    key = context.args[0]
    deleted = memory_db.delete_core_memory(key)
    if deleted:
        await update.message.reply_text(f"Fakta <b>{key.lower()}</b> sudah dihapus dari Core Memory.", parse_mode="HTML")
    else:
        await update.message.reply_text(f"Kunci <b>{key.lower()}</b> tidak ditemukan di Core Memory.", parse_mode="HTML")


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
    if not is_authorized(update):
        return

    proactive_engine.realistic_delay = not proactive_engine.realistic_delay
    proactive_engine.reschedule_fast_if_pending(context.bot, update.effective_chat.id)
    status = "REALISTIS (jeda dinamis sesuai kesibukan)" if proactive_engine.realistic_delay else "CEPAT (2-4 detik, cocok untuk tes)"
    await update.message.reply_text(f"Mode balasan diubah ke: <b>{status}</b>", parse_mode="HTML")


async def test_proactive_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return

    await proactive_engine.trigger_proactive(context.bot, update.effective_chat.id, force=True)


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tampilkan konfirmasi sebelum menghapus seluruh ingatan bot."""
    if not is_authorized(update):
        return

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Ya, Reset Semua", callback_data="reset_confirm"),
            InlineKeyboardButton("Batal", callback_data="reset_cancel"),
        ]
    ])
    await update.message.reply_text(
        "⚠️ <b>Konfirmasi Reset Ingatan</b>\n\n"
        "Ini akan menghapus <b>semua</b> riwayat chat, Core Memory, Diary, Episodic RAG, Mood harian, dan Future Triggers secara permanen.\n\n"
        "Yakin mau mulai dari awal seakan orang baru?",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def reset_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not is_authorized(update):
        return

    if query.data == "reset_confirm":
        proactive_engine.reset_runtime_state()
        memory_db.reset_all()
        logger.info("Seluruh memori bot telah di-reset oleh user.")
        await query.edit_message_text(
            "✅ <b>Ingatan berhasil di-reset sepenuhnya.</b>\n"
            "Sekarang Fren tidak mengingat apa pun sebelumnya—silakan mulai chat dari awal.",
            parse_mode="HTML",
        )
    else:
        await query.edit_message_text("Reset dibatalkan. Semua ingatan tetap aman.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not is_authorized(update):
        return

    await proactive_engine.queue_user_message(
        bot=context.bot,
        chat_id=update.effective_chat.id,
        user_text=update.message.text,
        message_id=update.message.message_id,
    )
