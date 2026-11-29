from functools import wraps
from telegram import Update, User as TgUser
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings

# Mapping level hierarki sesuai dokumentasi (semakin kecil angka = semakin tinggi otoritas)
ROLE_LEVELS: dict[str, int] = {
    "Founder": 1,
    "Co-Founder": 2,
    "Head Administrator": 3,
    "Administrator": 4,
    "Moderator": 5,
    "Member": 6,
}


async def get_member_record(telegram_id: int):
    if db.POOL is None:
        return None
    async with db.POOL.acquire() as conn:
        return await conn.fetchrow(
            """
            SELECT
                u.id,
                u.telegram_id,
                u.member_code,
                u.username,
                u.display_name,
                u.bio,
                u.message_count,
                u.joined_at,
                r.name AS role_name,
                r.hierarchy_level,
                COALESCE(m.status, 'Active') AS status
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            LEFT JOIN memberships m ON m.user_id = u.id
            WHERE u.telegram_id = $1
            """,
            telegram_id,
        )


async def resolve_target_member(update: Update, args: list[str]):
    """Mencari target anggota dari reply pesan, Telegram ID, @username, atau Member Code."""
    if db.POOL is None:
        return None

    async with db.POOL.acquire() as conn:
        if update.message and update.message.reply_to_message and update.message.reply_to_message.from_user:
            tg_id = update.message.reply_to_message.from_user.id
            return await get_member_record(tg_id)

        if not args:
            return None

        token = args[0].strip()

        # Cek jika format Member Code (misal: RTH-0002)
        if token.upper().startswith(f"{settings.member_id_prefix.upper()}-"):
            row = await conn.fetchrow(
                "SELECT telegram_id FROM users WHERE UPPER(member_code) = UPPER($1)",
                token,
            )
            return await get_member_record(row["telegram_id"]) if row else None

        # Cek jika Telegram ID numerik
        if token.isdigit():
            return await get_member_record(int(token))

        # Cek jika @username
        clean_username = token.lstrip("@")
        row = await conn.fetchrow(
            "SELECT telegram_id FROM users WHERE LOWER(username) = LOWER($1)",
            clean_username,
        )
        return await get_member_record(row["telegram_id"]) if row else None


def require_member(func):
    """Memastikan pengirim sudah terdaftar dan statusnya tidak Banned/Restricted."""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        tg_user = update.effective_user
        if not tg_user or not update.message:
            return

        record = await get_member_record(tg_user.id)
        if not record:
            await update.message.reply_text(
                f"[{settings.circle_name} ACCESS DENIED]\n"
                "Lu belum terdaftar di sistem. Gunakan /register terlebih dahulu."
            )
            return

        if record["status"] in ("Banned", "Restricted"):
            await update.message.reply_text(
                f"[{settings.circle_name} SECURITY]\n"
                f"Status keanggotaan lu saat ini: {record['status']}. Akses perintah ditolak."
            )
            return

        context.user_data["member"] = dict(record)
        return await func(update, context, *args, **kwargs)

    return wrapper


def require_role(max_allowed_role: str):
    """Validasi hierarki staff berdasarkan role tertinggi yang diizinkan."""
    required_level = ROLE_LEVELS[max_allowed_role]

    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
            tg_user = update.effective_user
            if not tg_user or not update.message:
                return

            record = await get_member_record(tg_user.id)
            if not record:
                await update.message.reply_text(
                    f"[{settings.circle_name} ACCESS DENIED]\n"
                    "Identitas tidak ditemukan di database."
                )
                return

            # Owner dari Railway Variables selalu memiliki akses absolut
            user_level = 1 if tg_user.id == settings.owner_id else (record["hierarchy_level"] or 6)
            if user_level > required_level:
                await update.message.reply_text(
                    f"[{settings.circle_name} PERMISSION DENIED]\n"
                    f"Command ini membutuhkan minimal otoritas {max_allowed_role}."
                )
                return

            context.user_data["member"] = dict(record)
            return await func(update, context, *args, **kwargs)

        return wrapper

    return decorator


async def log_moderation_action(
    context: ContextTypes.DEFAULT_TYPE,
    actor: TgUser,
    action: str,
    target_tg_id: int | None = None,
    details: str = "",
) -> None:
    """Mencatat aktivitas ke tabel moderation_logs dan mengirim notifikasi ke LOG_GROUP_ID."""
    if db.POOL is not None:
        async with db.POOL.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO moderation_logs (target_telegram_id, actor_telegram_id, action, details)
                VALUES ($1, $2, $3, $4)
                """,
                target_tg_id,
                actor.id,
                action,
                details,
            )

    target_line = f"Target ID: <code>{target_tg_id}</code>\n" if target_tg_id else ""
    log_text = (
        f"<b>[{settings.circle_name} AUDIT LOG]</b>\n"
        f"Action: <b>{action}</b>\n"
        f"Staff: {actor.mention_html()} (<code>{actor.id}</code>)\n"
        f"{target_line}"
        f"Detail: {details or '-'}"
    )
    try:
        await context.bot.send_message(
            chat_id=settings.log_group_id,
            text=log_text,
            parse_mode="HTML",
        )
    except Exception:
        # Jangan gagalkan eksekusi utama jika bot sementara gagal mengirim ke log group
        pass
