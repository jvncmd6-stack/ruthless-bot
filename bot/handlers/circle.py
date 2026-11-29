import html
from datetime import datetime
from zoneinfo import ZoneInfo
from telegram import Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import (
    log_moderation_action,
    require_member,
    require_role,
)


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


@require_member
async def rules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menampilkan peraturan circle dari tabel bot_settings (bisa diubah admin via /setrules)."""
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        custom_rules = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'circle_rules'")

    rules_body = custom_rules or (
        "1. Hormati sesama anggota dan hierarki kepengurusan.\n"
        "2. Dilarang melakukan pelecehan verbal, doxxing, atau ancaman kekerasan.\n"
        "3. Dilarang spam, flood, atau menyebarkan tautan tanpa otoritas.\n"
        "4. Jaga kerahasiaan diskusi internal circle.\n"
        "5. Patuhi instruksi Moderator dan Administrator."
    )

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — CODE OF CONDUCT]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{html.escape(rules_body)}",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def setrules_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    new_rules = " ".join(context.args).strip()
    if not new_rules:
        await update.message.reply_text("Format: <code>/setrules [Teks Peraturan Baru]</code>", parse_mode="HTML")
        return

    async with db.POOL.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO bot_settings (key, value, updated_at)
            VALUES ('circle_rules', $1, NOW())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
            """,
            new_rules,
        )

    await log_moderation_action(context, update.effective_user, "UPDATE_RULES")
    await update.message.reply_text("Peraturan circle berhasil diperbarui.")


@require_role("Administrator")
async def announcement_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /announcement Judul | Isi pengumuman"""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text(
            "Format: <code>/announcement Judul Pengumuman | Isi lengkap pengumuman</code>",
            parse_mode="HTML",
        )
        return

    title, content = [part.strip() for part in raw.split("|", 1)]
    if not title or not content:
        await update.message.reply_text("Judul dan isi pengumuman tidak boleh kosong.")
        return

    async with db.POOL.acquire() as conn:
        ann_id = await conn.fetchval(
            """
            INSERT INTO announcements (title, content, created_by)
            VALUES ($1, $2, $3)
            RETURNING id
            """,
            title,
            content,
            update.effective_user.id,
        )
        await conn.execute(
            """
            INSERT INTO notifications (event_type, recipient_id, payload)
            VALUES ('ANNOUNCEMENT', $1, $2)
            """,
            settings.main_group_id,
            f"#{ann_id} {title}",
        )

    formatted = (
        f"<b>[{settings.circle_name} — OFFICIAL ANNOUNCEMENT #{ann_id}]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<b>{html.escape(title.upper())}</b>\n\n"
        f"{html.escape(content)}"
    )

    await context.bot.send_message(chat_id=settings.main_group_id, text=formatted, parse_mode="HTML")
    await log_moderation_action(context, update.effective_user, "ANNOUNCEMENT", details=f"#{ann_id}: {title}")

    if update.effective_chat and update.effective_chat.id != settings.main_group_id:
        await update.message.reply_text(f"Pengumuman <b>#{ann_id}</b> berhasil dipublikasikan ke grup utama.", parse_mode="HTML")


@require_role("Head Administrator")
async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengirim pesan ke seluruh anggota aktif melalui private chat bot."""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    message_body = " ".join(context.args).strip()
    if not message_body:
        await update.message.reply_text("Format: <code>/broadcast [Pesan informasi ke seluruh anggota]</code>", parse_mode="HTML")
        return

    async with db.POOL.acquire() as conn:
        members = await conn.fetch(
            """
            SELECT u.telegram_id
            FROM users u
            JOIN memberships m ON m.user_id = u.id
            WHERE m.status = 'Active'
            """
        )

    sent_ok = 0
    sent_fail = 0
    payload = (
        f"<b>[{settings.circle_name} — DIRECT TRANSMISSION]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{html.escape(message_body)}"
    )

    for row in members:
        try:
            await context.bot.send_message(chat_id=row["telegram_id"], text=payload, parse_mode="HTML")
            sent_ok += 1
        except Exception:
            sent_fail += 1

    await log_moderation_action(
        context,
        update.effective_user,
        "BROADCAST",
        details=f"Terkirim: {sent_ok} | Gagal: {sent_fail}",
    )
    await update.message.reply_text(
        f"Broadcast selesai.\nTerkirim: <b>{sent_ok}</b> | Gagal (belum start bot): <b>{sent_fail}</b>",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def event_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /event YYYY-MM-DD HH:MM | Judul Event | Deskripsi"""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    raw = " ".join(context.args).strip()
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 2:
        await update.message.reply_text(
            "Format: <code>/event YYYY-MM-DD HH:MM | Judul Event | Deskripsi</code>\n"
            "Contoh: <code>/event 2026-12-05 21:00 | Night Briefing | Evaluasi mingguan</code>",
            parse_mode="HTML",
        )
        return

    dt_str, title = parts[0], parts[1]
    desc = parts[2] if len(parts) >= 3 else "-"

    try:
        naive_dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
        event_dt = naive_dt.replace(tzinfo=_tz())
    except ValueError:
        await update.message.reply_text("Format waktu tidak valid. Gunakan <code>YYYY-MM-DD HH:MM</code>.", parse_mode="HTML")
        return

    async with db.POOL.acquire() as conn:
        ev_id = await conn.fetchval(
            """
            INSERT INTO events (title, description, event_time, created_by)
            VALUES ($1, $2, $3, $4)
            RETURNING id
            """,
            title,
            desc,
            event_dt,
            update.effective_user.id,
        )

    await log_moderation_action(context, update.effective_user, "EVENT_CREATED", details=f"#{ev_id} {title}")
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — EVENT SCHEDULED #{ev_id}]</b>\n"
        f"• Agenda: <b>{html.escape(title)}</b>\n"
        f"• Waktu: <code>{event_dt.strftime('%d %b %Y %H:%M')} ({settings.timezone})</code>\n"
        f"• Detail: {html.escape(desc)}\n\n"
        f"Anggota dapat absen dengan mengetik <code>/attendance {ev_id}</code>",
        parse_mode="HTML",
    )


@require_member
async def events_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, title, description, event_time
            FROM events
            WHERE event_time >= NOW() - INTERVAL '6 hours'
            ORDER BY event_time ASC
            LIMIT 10
            """
        )

    if not rows:
        await update.message.reply_text("Tidak ada agenda kegiatan mendatang.")
        return

    lines = [f"<b>[{settings.circle_name} — UPCOMING EVENTS]</b>\n"]
    for r in rows:
        local_dt = r["event_time"].astimezone(_tz()).strftime("%d %b %Y %H:%M")
        lines.append(
            f"<b>#{r['id']} — {html.escape(r['title'])}</b>\n"
            f"   Waktu: <code>{local_dt}</code>\n"
            f"   Absen: <code>/attendance {r['id']}</code>"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def attendance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Format: <code>/attendance [Event ID]</code>", parse_mode="HTML")
        return

    event_id = int(context.args[0])
    member = context.user_data["member"]

    async with db.POOL.acquire() as conn:
        ev = await conn.fetchrow("SELECT id, title FROM events WHERE id = $1", event_id)
        if not ev:
            await update.message.reply_text("Event ID tidak ditemukan.")
            return

        await conn.execute(
            """
            INSERT INTO attendance (event_id, user_id, status)
            VALUES ($1, $2, 'Present')
            ON CONFLICT (event_id, user_id) DO UPDATE SET status = 'Present', checked_in_at = NOW()
            """,
            event_id,
            member["id"],
        )
        total_present = await conn.fetchval(
            "SELECT COUNT(*) FROM attendance WHERE event_id = $1 AND status = 'Present'",
            event_id,
        )

    await update.message.reply_text(
        f"Kehadiran tercatat untuk <code>{member['member_code']}</code> pada agenda "
        f"<b>#{ev['id']} {html.escape(ev['title'])}</b> (Total hadir: {total_present}).",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def inactive_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.member_code, u.display_name, u.message_count, COALESCE(m.status, 'Active') AS status
            FROM users u
            LEFT JOIN memberships m ON m.user_id = u.id
            WHERE u.message_count = 0 OR m.status IN ('Inactive', 'On Leave')
            ORDER BY u.id ASC
            LIMIT 40
            """
        )

    if not rows:
        await update.message.reply_text("Seluruh anggota tercatat aktif.")
        return

    lines = [f"<b>[{settings.circle_name} — INACTIVE / LOW-ACTIVITY ROSTER]</b>\n"]
    for r in rows:
        lines.append(
            f"• <code>{r['member_code']}</code> — <b>{html.escape(r['display_name'])}</b> "
            f"[{r['status']} | {r['message_count']} msg]"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def activity_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        total_members = await conn.fetchval("SELECT COUNT(*) FROM users")
        active_members = await conn.fetchval("SELECT COUNT(*) FROM memberships WHERE status = 'Active'")
        total_msgs = await conn.fetchval("SELECT COALESCE(SUM(message_count), 0) FROM users")
        top_rows = await conn.fetch(
            """
            SELECT member_code, display_name, message_count
            FROM users
            ORDER BY message_count DESC
            LIMIT 5
            """
        )

    lines = [
        f"<b>[{settings.circle_name} — ACTIVITY ANALYTICS]</b>",
        f"• Total Registered: <b>{total_members}</b>",
        f"• Active Status: <b>{active_members}</b>",
        f"• Total Messages Logged: <b>{total_msgs:,}</b>\n",
        "<b>Top 5 Contributors:</b>",
    ]
    for idx, r in enumerate(top_rows, start=1):
        lines.append(f"{idx}. <code>{r['member_code']}</code> {html.escape(r['display_name'])} — {r['message_count']} pesan")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def staff_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.member_code, u.display_name, u.username, r.name AS role_name
            FROM users u
            JOIN roles r ON u.role_id = r.id
            WHERE r.hierarchy_level <= 5
            ORDER BY r.hierarchy_level ASC, u.id ASC
            """
        )

    if not rows:
        await update.message.reply_text("Daftar pengurus belum tersedia.")
        return

    lines = [f"<b>[{settings.circle_name} — COMMAND HIERARCHY]</b>\n"]
    for r in rows:
        uname = f" (@{r['username']})" if r["username"] else ""
        lines.append(
            f"• <b>{html.escape(r['role_name'])}</b>: "
            f"<code>{r['member_code']}</code> {html.escape(r['display_name'])}{uname}"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def suggest_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    suggestion = " ".join(context.args).strip()
    if not suggestion:
        await update.message.reply_text("Format: <code>/suggest [Saran untuk pengembangan circle]</code>", parse_mode="HTML")
        return

    member = context.user_data["member"]
    await context.bot.send_message(
        chat_id=settings.log_group_id,
        text=(
            f"<b>[{settings.circle_name} — MEMBER SUGGESTION]</b>\n"
            f"Dari: <code>{member['member_code']}</code> ({update.effective_user.mention_html()})\n"
            f"Saran: {html.escape(suggestion)}"
        ),
        parse_mode="HTML",
    )
    await update.message.reply_text("Saran lu telah diteruskan ke jajaran pengurus.")


@require_member
async def complaint_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengirim keluhan secara privat ke LOG_GROUP_ID dan menghapus pesan asli jika dikirim di grup."""
    if not update.message or not update.effective_user:
        return

    complaint_text = " ".join(context.args).strip()
    if not complaint_text:
        await update.message.reply_text("Format: <code>/complaint [Keluhan privat untuk admin]</code>", parse_mode="HTML")
        return

    # Hapus pesan di grup agar privasi pelapor tetap terjaga
    if update.effective_chat and update.effective_chat.type != "private":
        try:
            await update.message.delete()
        except Exception:
            pass

    member = context.user_data["member"]
    await context.bot.send_message(
        chat_id=settings.log_group_id,
        text=(
            f"<b>[{settings.circle_name} — PRIVATE COMPLAINT]</b>\n"
            f"Pengirim: <code>{member['member_code']}</code> (<code>{update.effective_user.id}</code>)\n"
            f"Isi Keluhan:\n{html.escape(complaint_text)}"
        ),
        parse_mode="HTML",
    )

    try:
        await context.bot.send_message(
            chat_id=update.effective_user.id,
            text=f"[{settings.circle_name}] Keluhan privat lu telah diterima oleh tim administrator.",
        )
    except Exception:
        pass
