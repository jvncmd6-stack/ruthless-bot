import logging
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from bot.config import settings
from bot.database import init_db

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
# Matikan log HTTP request mentah agar BOT_TOKEN tidak pernah tercetak di console Railway
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(settings.circle_name)


async def enforce_allowed_groups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if not chat:
        return
    if chat.type != "private" and chat.id not in settings.allowed_group_ids:
        logger.warning("Keluar otomatis dari grup tidak terdaftar (chat_id=%s)", chat.id)
        await context.bot.leave_chat(chat.id)


async def on_startup(application) -> None:
    await init_db()
    logger.info("Sistem %s siap. Seluruh 16 tabel terverifikasi.", settings.circle_name)


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(f"{settings.circle_name} SYSTEM: ONLINE")


def main() -> None:
    app = ApplicationBuilder().token(settings.bot_token).post_init(on_startup).build()

    app.add_handler(MessageHandler(filters.ALL, enforce_allowed_groups), group=-1)
    app.add_handler(CommandHandler("ping", ping_cmd))

    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
