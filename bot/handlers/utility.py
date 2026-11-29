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
from bot.handlers.dashboard import DYNAMIC_CONFIG_DEFAULTS, set_dynamic_setting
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
    if not update.message or not update.effective_chat or db.POOL is None:
        return

    target_chat_id = (
        settings.main_group_id
        if update.effective_chat.type == "private"
        else update.effective_chat.id
    )
    chat_obj = await context.bot.get_chat(target_chat_id)
    tg_member_count = await context.bot.get_chat_member_count(target_chat_id)

    async with db.POOL.acquire() as conn:
        reg_count = await conn.fetchval("SELECT COUNT(*) FROM users")
        active_count = await conn.fetchval("SELECT COUNT(*) FROM memberships WHERE status = 'Active'")

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — GROUP &amp; CIRCLE INFO]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Chat Title: <b>{html.escape(chat_obj.title or settings.circle_name)}</b>\n"
        f"• Chat ID: <code>{target_chat_id}</code>\n"
        f"• Telegram Members: <b>{tg_member_count}</b>\n"
        f"• Registered IDs: <b>{reg_count}</b> ({active_count} Active)",
        parse_mode="HTML",
    )


@require_member
async def botinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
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
    """Menampilkan seluruh konfigurasi Railway ENV dan pengaturan dinamis yang bisa diubah di PC bot."""
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch("SELECT key, value FROM bot_settings")
        db_map = {r["key"]: r["value"] for r in rows}

    merged = {**DYNAMIC_CONFIG_DEFAULTS, **db_map}
    dyn_lines = [f"• <code>{k}</code>: <b>{html.escape(v)}</b>" for k, v in sorted(merged.items())]

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — MASTER CONFIGURATION]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<b>Railway Environment Variables:</b>\n"
        f"• Circle Name: <b>{html.escape(settings.circle_name)}</b>\n"
        f"• Prefix ID: <code>{settings.member_id_prefix}</code>\n"
        f"• Timezone: <code>{settings.timezone}</code>\n"
        f"• Max Warnings: <b>{settings.max_warnings}</b>\n"
        f"• Default Mute: <b>{settings.default_mute_minutes} menit</b>\n"
        f"• Anti-Flood: <b>{settings.anti_flood_limit} msg / {settings.anti_flood_window_sec}s</b>\n\n"
        f"<b>Dynamic PC Settings (Ubah via /setconfig atau /dashboard):</b>\n"
        + "\n".join(dyn_lines),
        parse_mode="HTML",
    )


@require_role("Administrator")
async def setconfig_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/setconfig <key> <value> — Mengubah pengaturan sistem secara langsung lewat PC bot."""
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if len(context.args) < 2:
        valid_keys = "\n".join([f"• <code>{k}</code> (default: {v})" for k, v in DYNAMIC_CONFIG_DEFAULTS.items()])
        await update.message.reply_text(
            f"<b>Format:</b> <code>/setconfig [key] [value]</code>\n\n"
            f"<b>Daftar Key Tersedia:</b>\n{valid_keys}\n• <code>circle_rules</code> (teks peraturan)",
            parse_mode="HTML",
        )
        return

    key = context.args[0].strip().lower()
    value = " ".join(context.args[1:]).strip()

    allowed_keys = set(DYNAMIC_CONFIG_DEFAULTS.keys()) | {"circle_rules"}
    if key not in allowed_keys:
        await update.message.reply_text(f"Key <code>{html.escape(key)}</code> tidak dikenali. Ketik <code>/setconfig</code> untuk daftar key.", parse_mode="HTML")
        return

    # Validasi tipe nilai per key
    if key in ("filter_enabled", "filter_auto_delete", "filter_notify_admin", "anti_link", "verification_gate", "auto_daily", "auto_backup"):
        value = value.lower()
        if value not in ("on", "off"):
            await update.message.reply_text(f"Nilai untuk <code>{key}</code> harus <code>on</code> atau <code>off</code>.", parse_mode="HTML")
            return
    elif key == "filter_min_level":
        if value not in ("1", "2", "3", "4"):
            await update.message.reply_text("Nilai <code>filter_min_level</code> harus <code>1</code>, <code>2</code>, <code>3</code>, atau <code>4</code>.", parse_mode="HTML")
            return
    elif key == "inactive_days_limit":
        if not value.isdigit() or int(value) < 1:
            await update.message.reply_text("Nilai <code>inactive_days_limit</code> harus angka hari minimal 1.", parse_mode="HTML")
            return

    async with db.POOL.acquire() as conn:
        await set_dynamic_setting(conn, key, value)

    await log_moderation_action(
        context,
        update.effective_user,
        "PC_SETCONFIG",
        details=f"{key} -> {value[:80]}",
    )
    await update.message.reply_text(
        f"Konfigurasi <code>{key}</code> berhasil diperbarui menjadi <b>{html.escape(value)}</b>.",
        parse_mode="HTML",
    )


@require_role("Head Administrator")
async def setrole_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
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
