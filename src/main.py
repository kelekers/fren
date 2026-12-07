import logging
from datetime import timezone, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from src import config
from src.bot.handlers import (
    start_command,
    status_command,
    memory_command,
    remember_command,
    forget_command,
    summary_command,
    recall_command,
    mode_command,
    test_proactive_command,
    reset_command,
    reset_callback,
    handle_message,
    llm_router,
    memory_db,
    proactive_engine,
)
from src.memory.summarizer import run_daily_summary

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))


async def post_init(application):
    scheduler = AsyncIOScheduler(timezone=WIB)

    scheduler.add_job(
        run_daily_summary,
        trigger=CronTrigger(hour=23, minute=55, timezone=WIB),
        args=[llm_router, memory_db],
        id="daily_summary_job",
        replace_existing=True,
    )

    scheduler.add_job(
        proactive_engine.trigger_proactive,
        trigger=IntervalTrigger(minutes=30),
        args=[application.bot, config.ALLOWED_CHAT_ID, False],
        id="proactive_heartbeat_job",
        replace_existing=True,
    )

    scheduler.add_job(
        proactive_engine.check_future_triggers,
        trigger=IntervalTrigger(minutes=15),
        args=[application.bot, config.ALLOWED_CHAT_ID],
        id="future_triggers_job",
        replace_existing=True,
    )

    scheduler.start()
    logger.info("Scheduler aktif: daily summary (23:55), proactive (30m), & future triggers (15m).")


def main():
    if not config.TELEGRAM_BOT_TOKEN or "your_" in config.TELEGRAM_BOT_TOKEN:
        raise ValueError("TELEGRAM_BOT_TOKEN belum diisi di file .env!")

    app = ApplicationBuilder().token(config.TELEGRAM_BOT_TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("memory", memory_command))
    app.add_handler(CommandHandler("remember", remember_command))
    app.add_handler(CommandHandler("forget", forget_command))
    app.add_handler(CommandHandler("summary", summary_command))
    app.add_handler(CommandHandler("recall", recall_command))
    app.add_handler(CommandHandler("mode", mode_command))
    app.add_handler(CommandHandler("test_proactive", test_proactive_command))
    app.add_handler(CommandHandler("reset", reset_command))
    app.add_handler(CallbackQueryHandler(reset_callback, pattern="^reset_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Fren bot sedang berjalan...")
    app.run_polling()


if __name__ == "__main__":
    main()
