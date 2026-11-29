import logging
import traceback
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
from bot.handlers import member, moderation
from bot.handlers import filter_system

# ... di dalam main():
# 03. Forbidden Words Detection Commands
app.add_handler(CommandHandler("filter", filter_system.filter_toggle_cmd))
app.add_handler(CommandHandler("filterstatus", filter_system.filterstatus_cmd))
app.add_handler(CommandHandler("badwords", filter_system.badwords_cmd))
app.add_handler(CommandHandler("addword", filter_system.addword_cmd))
app.add_handler(CommandHandler("delword", filter_system.delword_cmd))
app.add_handler(CommandHandler("wordlist", filter_system.wordlist_cmd))
app.add_handler(CommandHandler("filterlevel", filter_system.filterlevel_cmd))
app.add_handler(CommandHandler("filteraction", filter_system.filteraction_cmd))
app.add_handler(CommandHandler("filterexempt", filter_system.filterexempt_cmd))
app.add_handler(CommandHandler("filterlogs", filter_system.filterlogs_cmd))
app.add_handler(CommandHandler("resetfilter", filter_system.resetfilter_cmd))

# Auto-Moderation & Forbidden Words Watcher (group=1 agar tidak memblokir command)
app.add_handler(
    MessageHandler(
        filters.ChatType.GROUPS & (~filters.COMMAND) & (filters.TEXT | filters.CAPTION),
        filter_system.monitor_group_messages,
    ),
    group=1,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
# Sembunyikan log HTTP request mentah agar BOT_TOKEN tidak pernah muncul di console Railway
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(settings.circle_name)


async def enforce_allowed_groups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keluar otomatis jika bot dimasukkan ke grup di luar ALLOWED_GROUP_IDS."""
    chat = update.effective_chat
    if not chat:
        return

    if chat.type != "private" and chat.id not in settings.allowed_group_ids:
        logger.warning("Akses ditolak dari grup tidak terdaftar (chat_id=%s)", chat.id)
        try:
            await context.bot.leave_chat(chat.id)
        except Exception as exc:
            logger.error("Gagal meninggalkan grup asing %s: %s", chat.id, exc)


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menangkap seluruh runtime error tanpa mematikan proses worker di Railway."""
    logger.error("Unhandled exception pada update:", exc_info=context.error)

    tb_lines = traceback.format_exception(None, context.error, context.error.__traceback__)
    short_tb = "".join(tb_lines[-3:])[:800]

    try:
        await context.bot.send_message(
            chat_id=settings.log_group_id,
            text=(
                f"<b>[{settings.circle_name} — SYSTEM ERROR]</b>\n"
                f"<pre>{short_tb}</pre>"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            f"<b>{settings.circle_name} SYSTEM:</b> ONLINE",
            parse_mode="HTML",
        )


async def on_startup(application) -> None:
    await init_db()
    logger.info("Sistem %s aktif. Seluruh tabel PostgreSQL terverifikasi.", settings.circle_name)


def main() -> None:
    app = (
        ApplicationBuilder()
        .token(settings.bot_token)
        .post_init(on_startup)
        .build()
    )

    # Prioritas -1: Blokir grup di luar daftar ALLOWED_GROUP_IDS
    app.add_handler(MessageHandler(filters.ALL, enforce_allowed_groups), group=-1)

    # System Utility Dasar
    app.add_handler(CommandHandler("ping", ping_cmd))

    # 01. Member Management
    app.add_handler(CommandHandler("start", member.start_cmd))
    app.add_handler(CommandHandler("help", member.help_cmd))
    app.add_handler(CommandHandler("register", member.register_cmd))
    app.add_handler(CommandHandler("profile", member.profile_cmd))
    app.add_handler(CommandHandler("member", member.member_list_cmd))
    app.add_handler(CommandHandler("whois", member.whois_cmd))
    app.add_handler(CommandHandler("setname", member.setname_cmd))
    app.add_handler(CommandHandler("setbio", member.setbio_cmd))
    app.add_handler(CommandHandler("id", member.id_cmd))
    app.add_handler(CommandHandler("check", member.check_cmd))
    app.add_handler(CommandHandler("leave", member.leave_cmd))

    # 02. Admin & Moderation System
    app.add_handler(CommandHandler("warn", moderation.warn_cmd))
    app.add_handler(CommandHandler("warnings", moderation.warnings_cmd))
    app.add_handler(CommandHandler("unwarn", moderation.unwarn_cmd))
    app.add_handler(CommandHandler("mute", moderation.mute_cmd))
    app.add_handler(CommandHandler("unmute", moderation.unmute_cmd))
    app.add_handler(CommandHandler("kick", moderation.kick_cmd))
    app.add_handler(CommandHandler("ban", moderation.ban_cmd))
    app.add_handler(CommandHandler("unban", moderation.unban_cmd))
    app.add_handler(CommandHandler("purge", moderation.purge_cmd))
    app.add_handler(CommandHandler("pin", moderation.pin_cmd))
    app.add_handler(CommandHandler("lock", moderation.lock_cmd))
    app.add_handler(CommandHandler("unlock", moderation.unlock_cmd))
    app.add_handler(CommandHandler("slowmode", moderation.slowmode_cmd))
    app.add_handler(CommandHandler("report", moderation.report_cmd))
    app.add_handler(CommandHandler("logs", moderation.logs_cmd))

    # Global Error Handler
    app.add_error_handler(global_error_handler)

    logger.info("Memulai polling %s...", settings.circle_name)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
