import html
import io
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from telegram import Update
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

_BOOT_MONOTONIC = time.monotonic()


def _format_uptime() -> str:
    elapsed = int(time.monotonic() - _BOOT_MONOTONIC)
    days, rem = divmod(elapsed, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {minutes}m {seconds}s"
    return f"{hours}h {minutes}m {seconds}s"


@require_member
async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/status — Mengecek kesehatan bot dan koneksi PostgreSQL."""
    if not update.message:
        return

    db_status = "DISCONNECTED"
    latency_ms = "-"
    if db.POOL is not None:
        t0 = time.monotonic()
        try:
            async with db.POOL.acquire() as conn:
                await conn.fetchval("SELECT 1")
            latency_ms = f"{(time.monotonic() - t0) * 1000:.1f} ms"
            db_status = "CONNECTED (16 Tables)"
        except Exception:
            db_status = "ERROR"

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — OPERATIONAL STATUS]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Core Engine: <b>ONLINE</b>\n"
        f"• Database: <b>{db_status}</b>\n"
        f"• DB Latency: <code>{latency_ms}</code>\n"
        f"• Uptime: <code>{_format_uptime()}</code>\n"
        f"• Timezone: <code>{settings.timezone}</code>",
        parse_mode="HTML",
    )


@require_member
async def serverinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/serverinfo — Menampilkan informasi grup Telegram & statistik circle."""
    if not update.message or not update.effective_chat or db.POOL is None:
        return

    chat = update.effective_chat
    tg_member_count = await context.bot.get_chat_member_count(chat.id)

    async with db.POOL.acquire() as conn:
        reg_count = await conn.fetchval("SELECT COUNT(*) FROM users")
        active_count = await conn.fetchval("SELECT COUNT(*) FROM memberships WHERE status = 'Active'")

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — GROUP &amp; CIRCLE INFO]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Chat Title: <b>{html.escape(chat.title or settings.circle_name)}</b>\n"
        f"• Chat ID: <code>{chat.id}</code>\n"
        f"• Telegram Members: <b>{tg_member_count}</b>\n"
        f"• Registered IDs: <b>{reg_count}</b> ({active_count} Active)",
        parse_mode="HTML",
    )


@require_member
async def botinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/botinfo — Informasi identitas sistem bot tanpa membocorkan kredensial."""
    if not update.message:
        return

    me = await context.bot.get_me()
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — SYSTEM SPECIFICATION]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Bot Name: <b>{html.escape(me.full_name)}</b>\n"
        f"• Bot Username: @{me.username}\n"
        f"• Architecture: Centralized Single-Bot + PostgreSQL\n"
        f"• Member ID Format: <code>{settings.member_id_prefix}-0001</code>\n"
        f"• Allowed Groups: <b>{len(settings.allowed_group_ids)}</b>\n"
        f"• Standard: <i>One circle. One standard. No unnecessary noise.</i>",
        parse_mode="HTML",
    )


@require_member
async def time_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/time — Menampilkan waktu operasional sesuai TIMEZONE dari Railway Variables."""
    if not update.message:
        return

    now_local = datetime.now(ZoneInfo(settings.timezone))
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — SYSTEM CLOCK]</b>\n"
        f"• Date: <b>{now_local.strftime('%A, %d %B %Y')}</b>\n"
        f"• Time: <code>{now_local.strftime('%H:%M:%S')}</code> ({settings.timezone})",
        parse_mode="HTML",
    )


@require_role("Head Administrator")
async def backup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/backup — Mengekspor snapshot JSON seluruh data inti database ke chat admin."""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    tables = [
        "roles",
        "users",
        "memberships",
        "warnings",
        "filter_categories",
        "forbidden_words",
        "filter_exemptions",
        "events",
        "characters",
        "faceclaims",
        "announcements",
        "bot_settings",
    ]
    snapshot: dict[str, list[dict]] = {}

    async with db.POOL.acquire() as conn:
        for tbl in tables:
            rows = await conn.fetch(f"SELECT * FROM {tbl} ORDER BY 1 ASC")
            snapshot[tbl] = [dict(r) for r in rows]

    raw_json = json.dumps(snapshot, indent=2, default=str, ensure_ascii=False)
    buf = io.BytesIO(raw_json.encode("utf-8"))
    ts_label = datetime.now(ZoneInfo(settings.timezone)).strftime("%Y%m%d_%H%M%S")
    buf.name = f"{settings.circle_name.lower()}_backup_{ts_label}.json"

    await log_moderation_action(
        context,
        update.effective_user,
        "DATABASE_BACKUP",
        details=f"Snapshot JSON diekspor ({len(tables)} tabel).",
    )
    await update.message.reply_document(
        document=buf,
        caption=(
            f"<b>[{settings.circle_name} — DATABASE SNAPSHOT]</b>\n"
            f"Timestamp: <code>{ts_label} ({settings.timezone})</code>\n"
            "Simpan file ini di tempat aman dan jangan unggah ke repositori publik."
        ),
        parse_mode="HTML",
    )


@require_role("Administrator")
async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/settings — Menampilkan seluruh konfigurasi aktif dari Railway Variables & bot_settings."""
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        db_cfg = await conn.fetch("SELECT key, value FROM bot_settings ORDER BY key ASC")

    db_lines = [f"• <code>{r['key']}</code>: <b>{html.escape(r['value'])}</b>" for r in db_cfg] or [
        "• Default runtime aktif."
    ]

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — ACTIVE CONFIGURATION]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<b>Environment Variables (Railway):</b>\n"
        f"• Circle Name: <b>{html.escape(settings.circle_name)}</b>\n"
        f"• Prefix ID: <code>{settings.member_id_prefix}</code>\n"
        f"• Timezone: <code>{settings.timezone}</code>\n"
        f"• Max Warnings: <b>{settings.max_warnings}</b>\n"
        f"• Default Mute: <b>{settings.default_mute_minutes} menit</b>\n"
        f"• Anti-Flood: <b>{settings.anti_flood_limit} msg / {settings.anti_flood_window_sec}s</b>\n\n"
        f"<b>Dynamic Database Settings:</b>\n" + "\n".join(db_lines),
        parse_mode="HTML",
    )


@require_role("Head Administrator")
async def setrole_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/setrole <user/ID/kode> <Nama Role> — Mengubah jabatan anggota sesuai hierarki."""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    actor = update.effective_user
    actor_member = context.user_data["member"]
    target = await resolve_target_member(update, context.args)

    if not target:
        await update.message.reply_text(
            f"Format: <code>/setrole [user/ID/{settings.member_id_prefix}-0001] [Nama Role]</code>\n"
            "Role valid: Co-Founder, Head Administrator, Administrator, Moderator, Member",
            parse_mode="HTML",
        )
        return

    role_args = context.args if update.message.reply_to_message else context.args[1:]
    requested_role = " ".join(role_args).strip()

    # Cocokkan nama role secara case-insensitive
    matched_role = next(
        (r_name for r_name in ROLE_LEVELS if r_name.lower() == requested_role.lower()),
        None,
    )
    if not matched_role or matched_role == "Founder":
        await update.message.reply_text(
            "Role tidak valid atau tidak dapat ditetapkan manual.\n"
            "Pilihan: <code>Co-Founder</code>, <code>Head Administrator</code>, "
            "<code>Administrator</code>, <code>Moderator</code>, <code>Member</code>",
            parse_mode="HTML",
        )
        return

    actor_lvl = 1 if actor.id == settings.owner_id else (actor_member["hierarchy_level"] or 6)
    target_new_lvl = ROLE_LEVELS[matched_role]
    if actor_lvl >= target_new_lvl and actor.id != settings.owner_id:
        await update.message.reply_text("Lu tidak bisa menetapkan jabatan yang setara atau lebih tinggi dari jabatan lu.")
        return

    async with db.POOL.acquire() as conn:
        await conn.execute(
            """
            UPDATE users
            SET role_id = (SELECT id FROM roles WHERE name = $1)
            WHERE id = $2
            """,
            matched_role,
            target["id"],
        )

    await log_moderation_action(
        context,
        actor,
        "ROLE_UPDATED",
        target_tg_id=target["telegram_id"],
        details=f"{target['member_code']} diubah menjadi {matched_role}",
    )
    await update.message.reply_text(
        f"Jabatan <code>{target['member_code']}</code> (<b>{html.escape(target['display_name'])}</b>) "
        f"resmi diperbarui menjadi <b>{matched_role}</b>.",
        parse_mode="HTML",
    )
