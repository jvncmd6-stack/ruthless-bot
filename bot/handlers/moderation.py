import html
from datetime import datetime, timedelta, timezone
from telegram import ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import (
    ROLE_LEVELS,
    log_moderation_action,
    require_member,
    require_role,
    resolve_target_member,
)


def _can_act_on_target(actor_tg_id: int, actor_role: str, target_tg_id: int, target_role: str) -> bool:
    if actor_tg_id == target_tg_id or target_tg_id == settings.owner_id:
        return False
    if actor_tg_id == settings.owner_id:
        return True
    actor_lvl = ROLE_LEVELS.get(actor_role, 6)
    target_lvl = ROLE_LEVELS.get(target_role, 6)
    return actor_lvl < target_lvl


def _extract_reason(update: Update, args: list[str], default: str = "Pelanggaran aturan circle") -> str:
    if update.message and update.message.reply_to_message:
        text = " ".join(args).strip()
        return text or default
    text = " ".join(args[1:]).strip() if len(args) > 1 else ""
    return text or default


@require_role("Moderator")
async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    actor = update.effective_user
    actor_member = context.user_data["member"]
    target = await resolve_target_member(update, context.args)

    if not target:
        await update.message.reply_text("Balas pesan anggota atau sertakan @username / Member ID.")
        return

    if not _can_act_on_target(actor.id, actor_member["role_name"], target["telegram_id"], target["role_name"]):
        await update.message.reply_text("Otoritas tidak mencukupi untuk menindak anggota tersebut.")
        return

    reason = _extract_reason(update, context.args)

    async with db.POOL.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO warnings (user_id, issued_by, category, level, reason)
            VALUES ($1, $2, 'Manual Moderation', 2, $3)
            """,
            target["id"],
            actor.id,
            reason,
        )
        total_warns = await conn.fetchval(
            "SELECT COUNT(*) FROM warnings WHERE user_id = $1 AND active = TRUE",
            target["id"],
        )

    total_warns = int(total_warns or 1)
    remaining = max(0, settings.max_warnings - total_warns)
    extra_action = "Warning Issued"

    if total_warns == settings.max_warnings - 1 and settings.max_warnings > 1:
        until = datetime.now(timezone.utc) + timedelta(minutes=settings.default_mute_minutes)
        try:
            await context.bot.restrict_chat_member(
                chat_id=settings.main_group_id,
                user_id=target["telegram_id"],
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until,
            )
            extra_action = f"Warning + Auto-Mute ({settings.default_mute_minutes} menit)"
        except Exception:
            extra_action = "Warning (Gagal auto-mute: cek hak admin bot)"
    elif total_warns >= settings.max_warnings:
        extra_action = "MAX WARNING REACHED — Admin Review / Ban Required"

    await log_moderation_action(
        context,
        actor,
        "WARN_ISSUED",
        target_tg_id=target["telegram_id"],
        details=f"{target['member_code']} ({total_warns}/{settings.max_warnings}) | {reason} | {extra_action}",
    )

    await update.message.reply_text(
        f"<b>{settings.circle_name} MODERATION ALERT</b>\n"
        f"Target: <b>{html.escape(target['display_name'])}</b> (<code>{target['member_code']}</code>)\n"
        f"Violation: {html.escape(reason)}\n"
        f"Action: <b>{extra_action}</b>\n"
        f"Warnings: <b>{total_warns}/{settings.max_warnings}</b> (Remaining: {remaining})",
        parse_mode="HTML",
    )


@require_member
async def warnings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args) or context.user_data["member"]
    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, reason, level, created_at
            FROM warnings
            WHERE user_id = $1 AND active = TRUE
            ORDER BY created_at DESC
            """,
            target["id"],
        )

    if not rows:
        await update.message.reply_text(
            f"<code>{target['member_code']}</code> memiliki 0 warning aktif.",
            parse_mode="HTML",
        )
        return

    lines = [
        f"<b>[{settings.circle_name} — WARNING HISTORY]</b>",
        f"Member: <b>{html.escape(target['display_name'])}</b> (<code>{target['member_code']}</code>)\n",
    ]
    for idx, r in enumerate(rows, start=1):
        dt = r["created_at"].strftime("%d/%m %H:%M")
        lines.append(f"{idx}. [{dt}] {html.escape(r['reason'])}")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_role("Moderator")
async def unwarn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Tentukan anggota yang akan dihapus warning-nya.")
        return

    async with db.POOL.acquire() as conn:
        warn_id = await conn.fetchval(
            """
            SELECT id FROM warnings
            WHERE user_id = $1 AND active = TRUE
            ORDER BY created_at DESC LIMIT 1
            """,
            target["id"],
        )
        if not warn_id:
            await update.message.reply_text("Anggota tidak memiliki warning aktif.")
            return

        await conn.execute("UPDATE warnings SET active = FALSE WHERE id = $1", warn_id)

    await log_moderation_action(
        context,
        update.effective_user,
        "UNWARN",
        target_tg_id=target["telegram_id"],
        details=f"Menghapus 1 warning aktif milik {target['member_code']}",
    )
    await update.message.reply_text(
        f"1 warning aktif milik <code>{target['member_code']}</code> berhasil dihapus.",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat or db.POOL is None:
        return

    actor = update.effective_user
    actor_member = context.user_data["member"]
    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Balas pesan anggota atau sertakan @username / Member ID.")
        return

    if not _can_act_on_target(actor.id, actor_member["role_name"], target["telegram_id"], target["role_name"]):
        await update.message.reply_text("Otoritas tidak mencukupi untuk mute anggota tersebut.")
        return

    minutes = settings.default_mute_minutes
    for arg in context.args:
        if arg.isdigit() and int(arg) != target["telegram_id"]:
            minutes = max(1, int(arg))
            break

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    await context.bot.restrict_chat_member(
        chat_id=target_chat_id,
        user_id=target["telegram_id"],
        permissions=ChatPermissions(can_send_messages=False),
        until_date=until,
    )

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE memberships SET status = 'Restricted', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
            actor.id,
            target["id"],
        )

    await log_moderation_action(
        context,
        actor,
        "MUTE",
        target_tg_id=target["telegram_id"],
        details=f"{target['member_code']} di-mute selama {minutes} menit.",
    )
    await update.message.reply_text(
        f"<code>{target['member_code']}</code> dibatasi mengirim pesan selama <b>{minutes} menit</b>.",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Tentukan anggota yang akan dibuka pembatasannya.")
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    await context.bot.restrict_chat_member(
        chat_id=target_chat_id,
        user_id=target["telegram_id"],
        permissions=ChatPermissions(
            can_send_messages=True,
            can_send_polls=True,
            can_send_other_messages=True,
            can_add_web_page_previews=True,
        ),
    )

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE memberships SET status = 'Active', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
            update.effective_user.id,
            target["id"],
        )

    await log_moderation_action(
        context,
        update.effective_user,
        "UNMUTE",
        target_tg_id=target["telegram_id"],
        details=f"Pembatasan {target['member_code']} dibuka.",
    )
    await update.message.reply_text(f"Akses pesan <code>{target['member_code']}</code> dipulihkan.", parse_mode="HTML")


@require_role("Administrator")
async def kick_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat or db.POOL is None:
        return

    actor = update.effective_user
    actor_member = context.user_data["member"]
    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Tentukan anggota yang akan dikeluarkan.")
        return

    if not _can_act_on_target(actor.id, actor_member["role_name"], target["telegram_id"], target["role_name"]):
        await update.message.reply_text("Otoritas tidak mencukupi.")
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    reason = _extract_reason(update, context.args, "Dikeluarkan oleh admin")
    await context.bot.ban_chat_member(chat_id=target_chat_id, user_id=target["telegram_id"])
    await context.bot.unban_chat_member(chat_id=target_chat_id, user_id=target["telegram_id"])

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE memberships SET status = 'Inactive', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
            actor.id,
            target["id"],
        )

    await log_moderation_action(
        context,
        actor,
        "KICK",
        target_tg_id=target["telegram_id"],
        details=f"{target['member_code']} | {reason}",
    )
    await update.message.reply_text(
        f"<code>{target['member_code']}</code> dikeluarkan dari grup.\nAlasan: {html.escape(reason)}",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat or db.POOL is None:
        return

    actor = update.effective_user
    actor_member = context.user_data["member"]
    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Tentukan anggota yang akan diblokir.")
        return

    if not _can_act_on_target(actor.id, actor_member["role_name"], target["telegram_id"], target["role_name"]):
        await update.message.reply_text("Otoritas tidak mencukupi.")
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    reason = _extract_reason(update, context.args, "Diblokir permanen")
    await context.bot.ban_chat_member(chat_id=target_chat_id, user_id=target["telegram_id"])

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE memberships SET status = 'Banned', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
            actor.id,
            target["id"],
        )

    await log_moderation_action(
        context,
        actor,
        "BAN",
        target_tg_id=target["telegram_id"],
        details=f"{target['member_code']} | {reason}",
    )
    await update.message.reply_text(
        f"<code>{target['member_code']}</code> diblokir dari {settings.circle_name}.\nAlasan: {html.escape(reason)}",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text("Tentukan target anggota (ID / @username / Member ID).")
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    await context.bot.unban_chat_member(
        chat_id=target_chat_id,
        user_id=target["telegram_id"],
        only_if_banned=True,
    )

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE memberships SET status = 'Active', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
            update.effective_user.id,
            target["id"],
        )

    await log_moderation_action(
        context,
        update.effective_user,
        "UNBAN",
        target_tg_id=target["telegram_id"],
        details=f"Blokir {target['member_code']} dicabut.",
    )
    await update.message.reply_text(f"Blokir <code>{target['member_code']}</code> telah dicabut.", parse_mode="HTML")


@require_role("Moderator")
async def purge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    if not update.message.reply_to_message:
        await update.message.reply_text("Balas pesan awal yang ingin dihapus hingga pesan terbaru.")
        return

    start_id = update.message.reply_to_message.message_id
    end_id = update.message.message_id
    msg_ids = list(range(start_id, end_id + 1))

    for i in range(0, len(msg_ids), 100):
        try:
            await context.bot.delete_messages(
                chat_id=update.effective_chat.id,
                message_ids=msg_ids[i : i + 100],
            )
        except Exception:
            pass

    await log_moderation_action(
        context,
        update.effective_user,
        "PURGE",
        details=f"Menghapus {len(msg_ids)} pesan di chat {update.effective_chat.id}",
    )


@require_role("Moderator")
async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    if not update.message.reply_to_message:
        await update.message.reply_text("Balas pesan yang ingin disematkan.")
        return

    await context.bot.pin_chat_message(
        chat_id=update.effective_chat.id,
        message_id=update.message.reply_to_message.message_id,
        disable_notification=False,
    )
    await log_moderation_action(context, update.effective_user, "PIN_MESSAGE")


@require_role("Administrator")
async def lock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    await context.bot.set_chat_permissions(
        chat_id=target_chat_id,
        permissions=ChatPermissions(can_send_messages=False),
    )
    await log_moderation_action(context, update.effective_user, "GROUP_LOCKED")
    await update.message.reply_text(f"<b>[{settings.circle_name}]</b> Grup dikunci oleh staff.", parse_mode="HTML")


@require_role("Administrator")
async def unlock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    await context.bot.set_chat_permissions(
        chat_id=target_chat_id,
        permissions=ChatPermissions(
            can_send_messages=True,
            can_send_polls=True,
            can_send_other_messages=True,
            can_add_web_page_previews=True,
        ),
    )
    await log_moderation_action(context, update.effective_user, "GROUP_UNLOCKED")
    await update.message.reply_text(f"<b>[{settings.circle_name}]</b> Grup dibuka kembali.", parse_mode="HTML")


@require_role("Administrator")
async def slowmode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(
            "Format: <code>/slowmode [detik: 0, 10, 30, 60, 300, 900, 3600]</code>",
            parse_mode="HTML",
        )
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    delay = int(context.args[0])
    await context.bot.set_chat_slow_mode_delay(chat_id=target_chat_id, slow_mode_delay=delay)
    await log_moderation_action(context, update.effective_user, "SLOWMODE", details=f"{delay} detik")
    await update.message.reply_text(f"Slowmode diatur ke <b>{delay} detik</b>.", parse_mode="HTML")


@require_member
async def report_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengirim laporan ke LOG_GROUP_ID lengkap dengan tombol Inline Warn / Mute / Dismiss."""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if not update.message.reply_to_message or not update.message.reply_to_message.from_user:
        await update.message.reply_text(
            "Balas pesan yang melanggar aturan dengan <code>/report [alasan]</code>.",
            parse_mode="HTML",
        )
        return

    reported_user = update.message.reply_to_message.from_user
    replied_snippet = (update.message.reply_to_message.text or update.message.reply_to_message.caption or "[Media/Non-Text]")[:180]
    reason = " ".join(context.args).strip() or "Laporan pelanggaran dari anggota"

    async with db.POOL.acquire() as conn:
        report_id = await conn.fetchval(
            """
            INSERT INTO reports (reporter_id, reported_id, reason)
            VALUES ($1, $2, $3)
            RETURNING id
            """,
            update.effective_user.id,
            reported_user.id,
            reason,
        )

    # Tombol aksi langsung terhubung ke dashboard_callback (dash:rep_warn / rep_mute / rep_dismiss)
    action_keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("⚠ Warn Target", callback_data=f"dash:rep_warn:{report_id}"),
                InlineKeyboardButton(f"🔇 Mute ({settings.default_mute_minutes}m)", callback_data=f"dash:rep_mute:{report_id}"),
            ],
            [
                InlineKeyboardButton("✖ Dismiss Report", callback_data=f"dash:rep_dismiss:{report_id}"),
            ],
        ]
    )

    try:
        await context.bot.send_message(
            chat_id=settings.log_group_id,
            text=(
                f"<b>[{settings.circle_name} — PRIORITY MEMBER REPORT #{report_id}]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Pelapor: {update.effective_user.mention_html()} (<code>{update.effective_user.id}</code>)\n"
                f"• Terlapor: {reported_user.mention_html()} (<code>{reported_user.id}</code>)\n"
                f"• Alasan: <b>{html.escape(reason)}</b>\n"
                f"• Cuplikan Pesan: <i>\"{html.escape(replied_snippet)}\"</i>\n\n"
                "Pilih tindakan eksekusi cepat di bawah ini:"
            ),
            reply_markup=action_keyboard,
            parse_mode="HTML",
        )
    except Exception:
        pass

    await update.message.reply_text(
        f"Laporan <b>#{report_id}</b> telah diteruskan ke panel moderasi.",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def logs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT action, actor_telegram_id, target_telegram_id, details, created_at
            FROM moderation_logs
            ORDER BY created_at DESC
            LIMIT 10
            """
        )

    if not rows:
        await update.message.reply_text("Belum ada catatan moderasi.")
        return

    lines = [f"<b>[{settings.circle_name} — RECENT MODERATION LOGS]</b>\n"]
    for r in rows:
        ts = r["created_at"].strftime("%d/%m %H:%M")
        target_info = f" -> <code>{r['target_telegram_id']}</code>" if r["target_telegram_id"] else ""
        lines.append(
            f"• [{ts}] <b>{r['action']}</b> by <code>{r['actor_telegram_id']}</code>{target_info}\n"
            f"  <i>{html.escape(r['details'] or '-')}</i>"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")
