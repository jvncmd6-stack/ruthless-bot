import html
import logging
import traceback
from zoneinfo import ZoneInfo
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from bot import database as db
from bot.config import settings
from bot.handlers import (
    circle,
    dashboard,
    filter_system,
    member,
    moderation,
    roleplay,
    social,
    utility,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
# Sembunyikan log HTTP mentah agar BOT_TOKEN tidak pernah tercetak di console Railway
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


async def track_chat_member_updates(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Section 07: Notifikasi otomatis saat anggota bergabung atau meninggalkan grup utama."""
    cmu = update.chat_member
    if not cmu or not update.effective_chat:
        return

    if update.effective_chat.id != settings.main_group_id:
        return

    old_status = cmu.old_chat_member.status
    new_status = cmu.new_chat_member.status
    target_user = cmu.new_chat_member.user

    if target_user.is_bot:
        return

    # Anggota baru bergabung
    if old_status in ("left", "kicked") and new_status in ("member", "administrator"):
        await context.bot.send_message(
            chat_id=settings.main_group_id,
            text=(
                f"<b>[{settings.circle_name} — NEW ARRIVAL]</b>\n"
                f"Selamat datang, {target_user.mention_html()}.\n"
                "Ketik <code>/register</code> untuk mengaktifkan identitas dan kartu anggota."
            ),
            parse_mode="HTML",
        )
        await context.bot.send_message(
            chat_id=settings.log_group_id,
            text=(
                f"<b>[{settings.circle_name} — JOIN LOG]</b>\n"
                f"User: {target_user.mention_html()} (<code>{target_user.id}</code>)"
            ),
            parse_mode="HTML",
        )

    # Anggota keluar / dikeluarkan
    elif old_status in ("member", "administrator", "restricted") and new_status in ("left", "kicked"):
        await context.bot.send_message(
            chat_id=settings.log_group_id,
            text=(
                f"<b>[{settings.circle_name} — DEPARTURE LOG]</b>\n"
                f"User: {html.escape(target_user.full_name)} (<code>{target_user.id}</code>)\n"
                f"Status: <b>{new_status.upper()}</b>"
            ),
            parse_mode="HTML",
        )


async def check_upcoming_events_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Section 07: Mengirim pengingat otomatis 30 menit sebelum event dimulai ke MAIN_GROUP_ID."""
    if db.POOL is None:
        return

    tz = ZoneInfo(settings.timezone)
    async with db.POOL.acquire() as conn:
        upcoming = await conn.fetch(
            """
            SELECT e.id, e.title, e.description, e.event_time
            FROM events e
            WHERE e.event_time > NOW()
              AND e.event_time <= NOW() + INTERVAL '30 minutes'
              AND NOT EXISTS (
                  SELECT 1
                  FROM notifications n
                  WHERE n.event_type = 'EVENT_REMINDER'
                    AND n.payload = e.id::text
              )
            ORDER BY e.event_time ASC
            """
        )

        for ev in upcoming:
            local_time = ev["event_time"].astimezone(tz).strftime("%d %b %Y %H:%M")
            desc_line = f"• Detail: {html.escape(ev['description'])}\n" if ev["description"] and ev["description"] != "-" else ""
            reminder_text = (
                f"<b>[{settings.circle_name} — EVENT REMINDER (30 MIN)]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Agenda: <b>#{ev['id']} {html.escape(ev['title'])}</b>\n"
                f"• Waktu Mulai: <code>{local_time} ({settings.timezone})</code>\n"
                f"{desc_line}\n"
                f"Konfirmasi kehadiran dengan ketik <code>/attendance {ev['id']}</code>"
            )

            try:
                await context.bot.send_message(
                    chat_id=settings.main_group_id,
                    text=reminder_text,
                    parse_mode="HTML",
                )
                await conn.execute(
                    """
                    INSERT INTO notifications (event_type, recipient_id, payload)
                    VALUES ('EVENT_REMINDER', $1, $2)
                    """,
                    settings.main_group_id,
                    str(ev["id"]),
                )
                logger.info("Reminder event #%s terkirim ke MAIN_GROUP_ID.", ev["id"])
            except Exception as exc:
                logger.error("Gagal mengirim reminder event #%s: %s", ev["id"], exc)


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menangkap seluruh runtime error tanpa mematikan proses worker di Railway."""
    logger.error("Unhandled exception pada update:", exc_info=context.error)

    tb_lines = traceback.format_exception(None, context.error, context.error.__traceback__)
    short_tb = html.escape("".join(tb_lines[-3:])[:800])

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
    if application.job_queue is not None:
        application.job_queue.run_repeating(
            check_upcoming_events_job,
            interval=60,
            first=10,
            name="event_30m_reminder",
        )
        logger.info("Scheduled Job 'event_30m_reminder' aktif (interval 60s).")
    logger.info("Sistem %s aktif. Seluruh 16 tabel PostgreSQL & 8 modul siap.", settings.circle_name)


def main() -> None:
    app = (
        ApplicationBuilder()
        .token(settings.bot_token)
        .post_init(on_startup)
        .build()
    )

    # Prioritas -1: Blokir grup di luar daftar ALLOWED_GROUP_IDS
    app.add_handler(MessageHandler(filters.ALL, enforce_allowed_groups), group=-1)

    # 01. MEMBER MANAGEMENT
    app.add_handler(CommandHandler("start", member.start_cmd))
    app.add_handler(CommandHandler("help", member.help_cmd))
    app.add_handler(CommandHandler("register", member.register_cmd))
    app.add_handler(CommandHandler("profile", member.profile_cmd))
    app.add_handler(CommandHandler("card", member.card_cmd))
    app.add_handler(CommandHandler("member", member.member_list_cmd))
    app.add_handler(CommandHandler("whois", member.whois_cmd))
    app.add_handler(CommandHandler("setname", member.setname_cmd))
    app.add_handler(CommandHandler("setbio", member.setbio_cmd))
    app.add_handler(CommandHandler("id", member.id_cmd))
    app.add_handler(CommandHandler("check", member.check_cmd))
    app.add_handler(CommandHandler("leave", member.leave_cmd))

    # 02. ADMIN & MODERATION SYSTEM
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

    # 03. FORBIDDEN WORDS DETECTION SYSTEM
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

    # 04. CIRCLE MANAGEMENT
    app.add_handler(CommandHandler("rules", circle.rules_cmd))
    app.add_handler(CommandHandler("setrules", circle.setrules_cmd))
    app.add_handler(CommandHandler("announcement", circle.announcement_cmd))
    app.add_handler(CommandHandler("broadcast", circle.broadcast_cmd))
    app.add_handler(CommandHandler("event", circle.event_cmd))
    app.add_handler(CommandHandler("events", circle.events_cmd))
    app.add_handler(CommandHandler("attendance", circle.attendance_cmd))
    app.add_handler(CommandHandler("inactive", circle.inactive_cmd))
    app.add_handler(CommandHandler("activity", circle.activity_cmd))
    app.add_handler(CommandHandler("staff", circle.staff_cmd))
    app.add_handler(CommandHandler("suggest", circle.suggest_cmd))
    app.add_handler(CommandHandler("complaint", circle.complaint_cmd))

    # 05. SOCIAL & INTERACTION SYSTEM
    app.add_handler(CommandHandler("daily", social.daily_cmd))
    app.add_handler(CommandHandler("question", social.question_cmd))
    app.add_handler(CommandHandler("truth", social.truth_cmd))
    app.add_handler(CommandHandler("dare", social.dare_cmd))
    app.add_handler(CommandHandler("poll", social.poll_cmd))
    app.add_handler(CommandHandler("vote", social.vote_cmd))
    app.add_handler(CommandHandler("confess", social.confess_cmd))
    app.add_handler(CommandHandler("quote", social.quote_cmd))
    app.add_handler(CommandHandler("ship", social.ship_cmd))
    app.add_handler(CommandHandler("roast", social.roast_cmd))
    app.add_handler(CommandHandler("rank", social.rank_cmd))
    app.add_handler(CommandHandler("top", social.top_cmd))

    # 06. ROLEPLAY SYSTEM
    app.add_handler(CommandHandler("character", roleplay.character_cmd))
    app.add_handler(CommandHandler("mycharacter", roleplay.mycharacter_cmd))
    app.add_handler(CommandHandler("claim", roleplay.claim_cmd))
    app.add_handler(CommandHandler("unclaim", roleplay.unclaim_cmd))
    app.add_handler(CommandHandler("claims", roleplay.claims_cmd))
    app.add_handler(CommandHandler("plot", roleplay.plot_cmd))
    app.add_handler(CommandHandler("looking", roleplay.looking_cmd))
    app.add_handler(CommandHandler("starter", roleplay.starter_cmd))
    app.add_handler(CommandHandler("scene", roleplay.scene_cmd))
    app.add_handler(CommandHandler("relationship", roleplay.relationship_cmd))
    app.add_handler(CommandHandler("archive", roleplay.archive_cmd))

    # 07. NOTIFICATION SYSTEM (Join / Leave Group Watcher)
    app.add_handler(ChatMemberHandler(track_chat_member_updates, ChatMemberHandler.CHAT_MEMBER))

    # 09. ADMIN DASHBOARD (Command + Inline Keyboard Callback)
    app.add_handler(CommandHandler("dashboard", dashboard.dashboard_cmd))
    app.add_handler(CallbackQueryHandler(dashboard.dashboard_callback, pattern=r"^dash:"))

    # 10. SYSTEM & UTILITY
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(CommandHandler("status", utility.status_cmd))
    app.add_handler(CommandHandler("serverinfo", utility.serverinfo_cmd))
    app.add_handler(CommandHandler("botinfo", utility.botinfo_cmd))
    app.add_handler(CommandHandler("time", utility.time_cmd))
    app.add_handler(CommandHandler("backup", utility.backup_cmd))
    app.add_handler(CommandHandler("settings", utility.settings_cmd))
    app.add_handler(CommandHandler("setrole", utility.setrole_cmd))

    # Auto-Moderation & Forbidden Words Watcher (group=1 agar tidak memblokir command)
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & (~filters.COMMAND) & (filters.TEXT | filters.CAPTION),
            filter_system.monitor_group_messages,
        ),
        group=1,
    )

    # Global Error Handler
    app.add_error_handler(global_error_handler)

    logger.info("Memulai polling %s...", settings.circle_name)
    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
