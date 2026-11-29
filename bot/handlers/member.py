import html
from telegram import Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.card_generator import generate_member_card
from bot.utils.permissions import (
    get_member_record,
    log_moderation_action,
    require_member,
    resolve_target_member,
)


async def _generate_next_member_code(conn) -> str:
    last_id = await conn.fetchval("SELECT COALESCE(MAX(id), 0) FROM users")
    next_num = int(last_id) + 1
    return f"{settings.member_id_prefix}-{next_num:04d}"


async def _fetch_avatar_bytes(context: ContextTypes.DEFAULT_TYPE, telegram_id: int) -> bytes | None:
    """Mengambil foto profil Telegram anggota untuk dirender ke Digital Member Card."""
    try:
        photos = await context.bot.get_user_profile_photos(user_id=telegram_id, limit=1)
        if not photos.total_count or not photos.photos:
            return None
        largest_photo = photos.photos[0][-1]
        tg_file = await context.bot.get_file(largest_photo.file_id)
        data = await tg_file.download_as_bytearray()
        return bytes(data)
    except Exception:
        return None


async def _get_character_name(conn, user_db_id: int) -> str | None:
    return await conn.fetchval("SELECT char_name FROM characters WHERE user_id = $1", user_db_id)


async def _format_profile_caption(record: dict, warning_count: int, char_name: str | None) -> str:
    username_str = f"@{record['username']}" if record["username"] else "-"
    bio_str = html.escape(record["bio"]) if record["bio"] else "Belum diatur."
    join_str = record["joined_at"].strftime("%d %b %Y")
    char_line = f"• RP Persona: <b>{html.escape(char_name)}</b>\n" if char_name else ""
    return (
        f"<b>[{settings.circle_name} — MEMBER DOSSIER]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Member ID: <code>{record['member_code']}</code>\n"
        f"• Display Name: <b>{html.escape(record['display_name'])}</b>\n"
        f"• Username: {username_str}\n"
        f"• Role: <b>{html.escape(record['role_name'])}</b>\n"
        f"• Status: <b>{record['status']}</b>\n"
        f"{char_line}"
        f"• Join Date: {join_str}\n"
        f"• Activity: {record['message_count']:,} pesan\n"
        f"• Active Warnings: {warning_count}/{settings.max_warnings}\n"
        f"• Bio: <i>{bio_str}</i>"
    )


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Berfungsi di grup maupun Private Chat (PC) bot untuk akses penuh seluruh panel."""
    if not update.message or not update.effective_user:
        return

    record = await get_member_record(update.effective_user.id)
    if record:
        is_staff = update.effective_user.id == settings.owner_id or (record["hierarchy_level"] or 6) <= 5
        staff_hint = "\n• <code>/dashboard</code> — Buka Control Panel &amp; Pengaturan Sistem di PC ini" if is_staff else ""
        text = (
            f"<b>{settings.circle_name} — CENTRAL SYSTEM</b>\n"
            f"One circle. One standard. No unnecessary noise.\n\n"
            f"Member ID: <code>{record['member_code']}</code>\n"
            f"Role: <b>{html.escape(record['role_name'])}</b>\n"
            f"Status: <b>{record['status']}</b>\n\n"
            f"<b>Quick Access:</b>\n"
            f"• <code>/profile</code> — Dossier &amp; Premium Member Card\n"
            f"• <code>/help</code> — Direktori lengkap seluruh command"
            f"{staff_hint}"
        )
    else:
        text = (
            f"<b>{settings.circle_name} — CENTRAL SYSTEM</b>\n"
            f"One circle. One standard. No unnecessary noise.\n\n"
            "Identitas lu belum tercatat di sistem.\n"
            "Ketik <code>/register [Nama Panggilan]</code> untuk membuat identitas dan Digital Member Card."
        )

    await update.message.reply_text(text, parse_mode="HTML")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    text = (
        f"<b>{settings.circle_name} — MASTER COMMAND DIRECTORY</b>\n\n"
        "<b>01. MEMBER MANAGEMENT</b>\n"
        "/start | /help | /register [nama]\n"
        "/profile | /card [target] | /member | /whois [target]\n"
        "/setname [nama] | /setbio [bio] | /id | /check | /leave\n\n"
        "<b>02. ADMIN &amp; MODERATION</b>\n"
        "/warn | /warnings | /unwarn | /mute | /unmute\n"
        "/kick | /ban | /unban | /purge | /pin\n"
        "/lock | /unlock | /slowmode | /report | /logs\n\n"
        "<b>03. FORBIDDEN WORDS FILTER</b>\n"
        "/filter | /filterstatus | /badwords | /importwords\n"
        "/addword | /delword | /wordlist | /filterlevel\n"
        "/filteraction | /filterexempt | /filterlogs | /resetfilter\n\n"
        "<b>04. CIRCLE MANAGEMENT</b>\n"
        "/rules | /setrules | /announcement | /broadcast\n"
        "/event | /events | /attendance | /inactive\n"
        "/activity | /staff | /suggest | /complaint\n\n"
        "<b>05. SOCIAL &amp; INTERACTION</b>\n"
        "/daily | /question | /truth | /dare | /poll | /vote\n"
        "/confess | /quote | /ship | /roast | /rank | /top\n\n"
        "<b>06. ROLEPLAY SYSTEM</b>\n"
        "/character | /mycharacter | /claim | /unclaim | /claims\n"
        "/plot | /looking | /starter | /scene | /relationship\n"
        "/startscene | /endscene | /archive\n\n"
        "<b>09 &amp; 10. PC CONTROL PANEL &amp; SYSTEM</b>\n"
        "/dashboard — Panel Kontrol Interaktif (Bisa via PC Bot)\n"
        "/setconfig [key] [val] — Ubah pengaturan langsung di PC\n"
        "/setrole [target] [role] — Atur jabatan anggota\n"
        "/ping | /status | /serverinfo | /botinfo | /time | /backup | /settings"
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def register_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    tg_user = update.effective_user
    existing = await get_member_record(tg_user.id)
    if existing:
        await update.message.reply_text(
            f"Lu sudah terdaftar dengan Member ID <code>{existing['member_code']}</code>.",
            parse_mode="HTML",
        )
        return

    custom_name = " ".join(context.args).strip() if context.args else ""
    display_name = (custom_name or tg_user.full_name or tg_user.first_name)[:120]

    async with db.POOL.acquire() as conn:
        async with conn.transaction():
            member_code = await _generate_next_member_code(conn)
            role_name = "Founder" if tg_user.id == settings.owner_id else "Member"

            user_id = await conn.fetchval(
                """
                INSERT INTO users (telegram_id, member_code, username, display_name, role_id)
                VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    (SELECT id FROM roles WHERE name = $5)
                )
                RETURNING id
                """,
                tg_user.id,
                member_code,
                tg_user.username,
                display_name,
                role_name,
            )

            await conn.execute(
                "INSERT INTO memberships (user_id, status) VALUES ($1, 'Active')",
                user_id,
            )

    new_record = await get_member_record(tg_user.id)
    await log_moderation_action(
        context,
        tg_user,
        "MEMBER_REGISTERED",
        target_tg_id=tg_user.id,
        details=f"ID: {member_code} | Name: {display_name}",
    )

    caption = (
        f"<b>[{settings.circle_name} — REGISTRATION COMPLETE]</b>\n"
        f"Member ID: <code>{member_code}</code>\n"
        f"Display Name: <b>{html.escape(display_name)}</b>\n"
        f"Role: <b>{role_name}</b>\n"
        f"Status: <b>Active</b>"
    )
    if new_record:
        avatar_bytes = await _fetch_avatar_bytes(context, tg_user.id)
        card_image = generate_member_card(dict(new_record), avatar_bytes=avatar_bytes)
        await update.message.reply_photo(photo=card_image, caption=caption, parse_mode="HTML")
    else:
        await update.message.reply_text(caption, parse_mode="HTML")


@require_member
async def profile_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    member = context.user_data["member"]
    async with db.POOL.acquire() as conn:
        warn_count = await conn.fetchval(
            "SELECT COUNT(*) FROM warnings WHERE user_id = $1 AND active = TRUE",
            member["id"],
        )
        char_name = await _get_character_name(conn, member["id"])

    avatar_bytes = await _fetch_avatar_bytes(context, member["telegram_id"])
    caption = await _format_profile_caption(member, int(warn_count or 0), char_name)
    card_image = generate_member_card(member, avatar_bytes=avatar_bytes, character_name=char_name)
    await update.message.reply_photo(photo=card_image, caption=caption, parse_mode="HTML")


@require_member
async def card_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args) or context.user_data["member"]
    target_dict = dict(target)

    async with db.POOL.acquire() as conn:
        char_name = await _get_character_name(conn, target_dict["id"])

    avatar_bytes = await _fetch_avatar_bytes(context, target_dict["telegram_id"])
    card_image = generate_member_card(target_dict, avatar_bytes=avatar_bytes, character_name=char_name)
    await update.message.reply_photo(
        photo=card_image,
        caption=(
            f"<b>[{settings.circle_name} — DIGITAL CREDENTIAL]</b>\n"
            f"ID: <code>{target_dict['member_code']}</code> | Role: <b>{html.escape(target_dict['role_name'])}</b>"
        ),
        parse_mode="HTML",
    )


@require_member
async def whois_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args)
    if not target:
        await update.message.reply_text(
            f"Target tidak ditemukan. Balas pesan anggota atau ketik:\n"
            f"<code>/whois @username</code> atau <code>/whois {settings.member_id_prefix}-0001</code>",
            parse_mode="HTML",
        )
        return

    target_dict = dict(target)
    async with db.POOL.acquire() as conn:
        warn_count = await conn.fetchval(
            "SELECT COUNT(*) FROM warnings WHERE user_id = $1 AND active = TRUE",
            target_dict["id"],
        )
        char_name = await _get_character_name(conn, target_dict["id"])

    caption = await _format_profile_caption(target_dict, int(warn_count or 0), char_name)
    await update.message.reply_text(caption, parse_mode="HTML")


@require_member
async def member_list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.member_code, u.display_name, r.name AS role_name, m.status
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            LEFT JOIN memberships m ON m.user_id = u.id
            WHERE COALESCE(m.status, 'Active') != 'Banned'
            ORDER BY r.hierarchy_level ASC, u.id ASC
            LIMIT 50
            """
        )

    if not rows:
        await update.message.reply_text("Belum ada anggota terdaftar.")
        return

    lines = [f"<b>[{settings.circle_name} — ROSTER ({len(rows)})]</b>\n"]
    for row in rows:
        lines.append(
            f"<code>{row['member_code']}</code> | <b>{html.escape(row['display_name'])}</b> "
            f"— {row['role_name']} [{row['status']}]"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def setname_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    new_name = " ".join(context.args).strip()
    if not new_name or len(new_name) > 64:
        await update.message.reply_text(
            "Format: <code>/setname [Nama Baru Maks 64 Karakter]</code>",
            parse_mode="HTML",
        )
        return

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE users SET display_name = $1, username = $2 WHERE telegram_id = $3",
            new_name,
            update.effective_user.username,
            update.effective_user.id,
        )

    await update.message.reply_text(
        f"Display name diperbarui menjadi <b>{html.escape(new_name)}</b>.",
        parse_mode="HTML",
    )


@require_member
async def setbio_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    new_bio = " ".join(context.args).strip()
    if not new_bio or len(new_bio) > 250:
        await update.message.reply_text(
            "Format: <code>/setbio [Bio Baru Maks 250 Karakter]</code>",
            parse_mode="HTML",
        )
        return

    async with db.POOL.acquire() as conn:
        await conn.execute(
            "UPDATE users SET bio = $1 WHERE telegram_id = $2",
            new_bio,
            update.effective_user.id,
        )

    await update.message.reply_text("Bio anggota berhasil diperbarui (otomatis tampil di Digital Card).")


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    target_user = (
        update.message.reply_to_message.from_user
        if update.message.reply_to_message and update.message.reply_to_message.from_user
        else update.effective_user
    )
    chat_id = update.effective_chat.id if update.effective_chat else "-"
    await update.message.reply_text(
        f"User ID: <code>{target_user.id}</code>\nChat ID: <code>{chat_id}</code>",
        parse_mode="HTML",
    )


async def check_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    record = await get_member_record(update.effective_user.id)
    if not record:
        await update.message.reply_text(
            "Status: <b>Unregistered</b>. Ketik /register untuk mendaftar.",
            parse_mode="HTML",
        )
        return

    await update.message.reply_text(
        f"Member ID: <code>{record['member_code']}</code>\n"
        f"Role: <b>{record['role_name']}</b>\n"
        f"Membership Status: <b>{record['status']}</b>",
        parse_mode="HTML",
    )


@require_member
async def leave_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    tg_user = update.effective_user
    if tg_user.id == settings.owner_id:
        await update.message.reply_text("Founder tidak dapat menggunakan /leave.")
        return

    member = context.user_data["member"]
    async with db.POOL.acquire() as conn:
        await conn.execute(
            """
            UPDATE memberships
            SET status = 'Inactive', updated_by = $1, updated_at = NOW()
            WHERE user_id = $2
            """,
            tg_user.id,
            member["id"],
        )

    await log_moderation_action(
        context,
        tg_user,
        "MEMBER_LEFT",
        target_tg_id=tg_user.id,
        details=f"{member['member_code']} keluar dari circle secara sukarela.",
    )

    await update.message.reply_text(
        f"[{settings.circle_name}]\nKeanggotaan <code>{member['member_code']}</code> dinonaktifkan.",
        parse_mode="HTML",
    )

    try:
        await context.bot.ban_chat_member(chat_id=settings.main_group_id, user_id=tg_user.id)
        await context.bot.unban_chat_member(chat_id=settings.main_group_id, user_id=tg_user.id)
    except Exception:
        pass
