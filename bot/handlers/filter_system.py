import html
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from telegram import ChatPermissions, Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.handlers.dashboard import get_dynamic_setting, set_dynamic_setting
from bot.utils.permissions import (
    ROLE_LEVELS,
    get_member_record,
    log_moderation_action,
    require_role,
)

# Buffer in-memory untuk Anti-Flood & Anti-Repeated Messages (per user_id)
_USER_MSG_TIMESTAMPS: dict[int, deque[float]] = defaultdict(deque)
_USER_LAST_TEXT: dict[int, tuple[str, int]] = {}

# Mapping leetspeak & karakter substitusi umum Bahasa Indonesia / Inggris
_LEET_MAP = str.maketrans({
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "6": "g",
    "7": "t",
    "8": "b",
    "9": "g",
    "@": "a",
    "$": "s",
    "!": "i",
    "+": "t",
    "*": "",
    ".": "",
    "-": "",
    "_": "",
})

_URL_PATTERN = re.compile(
    r"(https?://|t\.me/|www\.|[a-zA-Z0-9-]+\.(com|net|org|id|xyz|io|me|gg))",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    lowered = text.lower().translate(_LEET_MAP)
    collapsed_spaces = re.sub(r"(?<=\b[a-z])\s+(?=[a-z]\b)", "", lowered)
    cleaned = re.sub(r"[^a-z0-9\s]", " ", collapsed_spaces)
    return re.sub(r"\s+", " ", cleaned).strip()


async def _is_exempted(conn, tg_user_id: int, role_name: str, text_norm: str) -> bool:
    if tg_user_id == settings.owner_id:
        return True

    rows = await conn.fetch("SELECT exemption_type, target_value FROM filter_exemptions")
    for r in rows:
        etype = r["exemption_type"]
        val = r["target_value"]
        if etype == "user" and val == str(tg_user_id):
            return True
        if etype == "role" and val.lower() == role_name.lower():
            return True
        if etype == "word" and val.lower() in text_norm:
            return True
    return False


async def _apply_escalation(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    conn,
    member_record,
    level: int,
    category: str,
    matched_word: str,
    is_directed: bool,
) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return

    tg_user = update.effective_user
    chat_id = update.effective_chat.id

    auto_delete = (await get_dynamic_setting(conn, "filter_auto_delete")) == "on"
    notify_admin = (await get_dynamic_setting(conn, "filter_notify_admin")) == "on"

    effective_level = min(4, level + 1) if (is_directed and level < 4) else level

    if effective_level >= 2 and auto_delete:
        try:
            await update.message.delete()
        except Exception:
            pass

    active_warns = int(
        await conn.fetchval(
            "SELECT COUNT(*) FROM warnings WHERE user_id = $1 AND active = TRUE",
            member_record["id"],
        )
        or 0
    )

    if effective_level == 1:
        await log_moderation_action(
            context,
            tg_user,
            "FILTER_MILD_DETECTED",
            target_tg_id=tg_user.id,
            details=f"Level 1 | Kategori: {category} | Kata: {matched_word}",
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"<b>{settings.circle_name} SECURITY NOTICE</b>\n"
                "Watch your language.\n"
                "Pesan lu terdeteksi mengandung ungkapan yang kurang sesuai dengan standar circle.\n\n"
                f"Violation: <b>{active_warns:02d}/{settings.max_warnings:02d}</b>\n"
                "Status: <b>Verbal Reminder</b>"
            ),
            parse_mode="HTML",
        )
        return

    reason = f"[Auto-Filter L{effective_level}] {category} ({matched_word})"
    await conn.execute(
        """
        INSERT INTO warnings (user_id, issued_by, category, level, reason)
        VALUES ($1, $2, $3, $4, $5)
        """,
        member_record["id"],
        settings.owner_id,
        category,
        effective_level,
        reason,
    )

    new_warns = active_warns + 1
    remaining = max(0, settings.max_warnings - new_warns)
    action_label = "Warning Issued"

    if effective_level == 4 or (new_warns == settings.max_warnings - 1 and settings.max_warnings > 1):
        until = datetime.now(timezone.utc) + timedelta(minutes=settings.default_mute_minutes)
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=tg_user.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until,
            )
            action_label = f"Warning + Temporary Mute ({settings.default_mute_minutes}m)"
        except Exception:
            action_label = "Warning Issued (Mute gagal: cek izin admin)"
    elif new_warns >= settings.max_warnings:
        action_label = "MAX THRESHOLD REACHED — Admin Review Required"

    if notify_admin or effective_level >= 3:
        await log_moderation_action(
            context,
            tg_user,
            f"FILTER_ALERT_L{effective_level}",
            target_tg_id=tg_user.id,
            details=(
                f"{member_record['member_code']} | Kategori: {category} | "
                f"Warns: {new_warns}/{settings.max_warnings} | {action_label}"
            ),
        )

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"<b>{settings.circle_name} MODERATION ALERT</b>\n"
            "Your message has been removed.\n"
            "Pelanggaran terhadap aturan komunikasi telah terdeteksi.\n\n"
            f"Target: <b>{html.escape(member_record['display_name'])}</b> (<code>{member_record['member_code']}</code>)\n"
            f"Violation: <b>{html.escape(category)}</b> (Level {effective_level})\n"
            f"Action: <b>{action_label}</b>\n"
            f"Remaining Warnings: <b>{remaining}</b> ({new_warns}/{settings.max_warnings})"
        ),
        parse_mode="HTML",
    )


async def monitor_group_messages(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Middleware pemantau pesan grup untuk activity counter, anti-flood, anti-link, dan forbidden words."""
    if not update.message or not update.effective_chat or not update.effective_user:
        return
    if update.effective_chat.type == "private" or update.effective_user.is_bot:
        return
    if db.POOL is None:
        return

    tg_user = update.effective_user
    chat_id = update.effective_chat.id
    raw_text = update.message.text or update.message.caption or ""

    member_record = await get_member_record(tg_user.id)

    async with db.POOL.acquire() as conn:
        if member_record:
            await conn.execute(
                "UPDATE users SET message_count = message_count + 1, username = $1 WHERE id = $2",
                tg_user.username,
                member_record["id"],
            )

        role_name = member_record["role_name"] if member_record else "Member"
        role_lvl = 1 if tg_user.id == settings.owner_id else ROLE_LEVELS.get(role_name, 6)
        is_staff = role_lvl <= 5

        # 1. ANTI-FLOOD
        if not is_staff:
            now = time.monotonic()
            dq = _USER_MSG_TIMESTAMPS[tg_user.id]
            dq.append(now)
            while dq and (now - dq[0]) > settings.anti_flood_window_sec:
                dq.popleft()

            if len(dq) > settings.anti_flood_limit:
                dq.clear()
                try:
                    await update.message.delete()
                    until = datetime.now(timezone.utc) + timedelta(minutes=settings.default_mute_minutes)
                    await context.bot.restrict_chat_member(
                        chat_id=chat_id,
                        user_id=tg_user.id,
                        permissions=ChatPermissions(can_send_messages=False),
                        until_date=until,
                    )
                except Exception:
                    pass

                await log_moderation_action(
                    context,
                    tg_user,
                    "AUTO_ANTI_FLOOD",
                    target_tg_id=tg_user.id,
                    details=f"Melebihi {settings.anti_flood_limit} pesan dalam {settings.anti_flood_window_sec} detik.",
                )
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"<b>{settings.circle_name} ANTI-FLOOD</b>\n"
                        f"{tg_user.mention_html()} dibatasi sementara selama "
                        f"<b>{settings.default_mute_minutes} menit</b> karena spam/flood."
                    ),
                    parse_mode="HTML",
                )
                return

        if not raw_text:
            return

        # 2. ANTI-LINK
        anti_link = (await get_dynamic_setting(conn, "anti_link")) == "on"
        if anti_link and not is_staff and _URL_PATTERN.search(raw_text):
            try:
                await update.message.delete()
            except Exception:
                pass
            await log_moderation_action(
                context,
                tg_user,
                "AUTO_ANTI_LINK",
                target_tg_id=tg_user.id,
                details="Mengirim tautan eksternal tanpa otoritas staff.",
            )
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    f"<b>{settings.circle_name} SECURITY NOTICE</b>\n"
                    f"{tg_user.mention_html()}, tautan eksternal tidak diizinkan tanpa izin admin."
                ),
                parse_mode="HTML",
            )
            return

        # 3. ANTI-REPEATED MESSAGES
        norm_text = _normalize_text(raw_text)
        if not is_staff and len(norm_text) >= 4:
            prev_text, rep_count = _USER_LAST_TEXT.get(tg_user.id, ("", 0))
            if norm_text == prev_text:
                rep_count += 1
                _USER_LAST_TEXT[tg_user.id] = (norm_text, rep_count)
                if rep_count >= 3:
                    try:
                        await update.message.delete()
                    except Exception:
                        pass
                    return
            else:
                _USER_LAST_TEXT[tg_user.id] = (norm_text, 1)

        # 4. FORBIDDEN WORDS DETECTION
        filter_enabled = (await get_dynamic_setting(conn, "filter_enabled")) == "on"
        if not filter_enabled or not member_record:
            return

        if await _is_exempted(conn, tg_user.id, role_name, norm_text):
            return

        min_sensitivity = int(await get_dynamic_setting(conn, "filter_min_level"))
        badwords = await conn.fetch(
            """
            SELECT fw.word, fw.level, COALESCE(fc.name, 'General Violation') AS category
            FROM forbidden_words fw
            LEFT JOIN filter_categories fc ON fw.category_id = fc.id
            WHERE fw.level >= $1
            ORDER BY fw.level DESC
            """,
            min_sensitivity,
        )

        if not badwords:
            return

        is_directed = bool(
            (update.message.reply_to_message and update.message.reply_to_message.from_user)
            or ("@" in raw_text)
        )

        for row in badwords:
            target_word = _normalize_text(row["word"])
            if not target_word:
                continue
            pattern = rf"(?:^|\s){re.escape(target_word)}(?:$|\s)"
            if re.search(pattern, norm_text):
                await _apply_escalation(
                    update=update,
                    context=context,
                    conn=conn,
                    member_record=member_record,
                    level=int(row["level"]),
                    category=row["category"],
                    matched_word=row["word"],
                    is_directed=is_directed,
                )
                break


# ==============================================================================
# 3.2 AUTOMATIC DETECTION COMMANDS + BULK IMPORT (/importwords)
# ==============================================================================


@require_role("Administrator")
async def filter_toggle_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    arg = context.args[0].lower() if context.args else ""
    if arg not in ("on", "off"):
        await update.message.reply_text("Format: <code>/filter on</code> atau <code>/filter off</code>", parse_mode="HTML")
        return

    async with db.POOL.acquire() as conn:
        await set_dynamic_setting(conn, "filter_enabled", arg)

    await log_moderation_action(context, update.effective_user, "FILTER_TOGGLE", details=f"Status: {arg.upper()}")
    await update.message.reply_text(
        f"Sistem filter kata terlarang diatur ke: <b>{arg.upper()}</b>",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def filterstatus_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        enabled = await get_dynamic_setting(conn, "filter_enabled")
        min_lvl = await get_dynamic_setting(conn, "filter_min_level")
        auto_del = await get_dynamic_setting(conn, "filter_auto_delete")
        anti_link = await get_dynamic_setting(conn, "anti_link")
        word_total = await conn.fetchval("SELECT COUNT(*) FROM forbidden_words")
        exempt_total = await conn.fetchval("SELECT COUNT(*) FROM filter_exemptions")

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — FILTER SYSTEM STATUS]</b>\n"
        f"• Filter Engine: <b>{enabled.upper()}</b>\n"
        f"• Minimum Sensitivity: <b>Level {min_lvl}</b>\n"
        f"• Auto-Delete Message: <b>{auto_del.upper()}</b>\n"
        f"• Anti-Link Guard: <b>{anti_link.upper()}</b>\n"
        f"• Anti-Flood Rule: <b>{settings.anti_flood_limit} msg / {settings.anti_flood_window_sec}s</b>\n"
        f"• Max Warnings: <b>{settings.max_warnings}</b> (Mute: {settings.default_mute_minutes}m)\n"
        f"• Registered Badwords: <b>{word_total}</b>\n"
        f"• Active Exemptions: <b>{exempt_total}</b>",
        parse_mode="HTML",
    )


@require_role("Moderator")
async def badwords_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT fw.word, fw.level, COALESCE(fc.name, 'General') AS category
            FROM forbidden_words fw
            LEFT JOIN filter_categories fc ON fw.category_id = fc.id
            ORDER BY fw.level DESC, fw.word ASC
            LIMIT 100
            """
        )

    if not rows:
        await update.message.reply_text(
            "Daftar kata terlarang masih kosong. Gunakan <code>/addword</code> atau <code>/importwords</code>.",
            parse_mode="HTML",
        )
        return

    lines = [f"<b>[{settings.circle_name} — FORBIDDEN WORDS ({len(rows)})]</b>\n"]
    for r in rows:
        lines.append(f"• <code>{html.escape(r['word'])}</code> — L{r['level']} [{html.escape(r['category'])}]")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_role("Administrator")
async def addword_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/addword [kata] [level 1-4] [kategori]</code>\n"
            "Contoh: <code>/addword sampah 2 Insults</code>",
            parse_mode="HTML",
        )
        return

    word = context.args[0].strip().lower()
    level = 2
    category_name = "Profanity"

    if len(context.args) >= 2 and context.args[1].isdigit():
        level = max(1, min(4, int(context.args[1])))
        if len(context.args) >= 3:
            category_name = " ".join(context.args[2:]).strip()
    elif len(context.args) >= 2:
        category_name = " ".join(context.args[1:]).strip()

    async with db.POOL.acquire() as conn:
        cat_id = await conn.fetchval(
            """
            INSERT INTO filter_categories (name, default_level)
            VALUES ($1, $2)
            ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
            RETURNING id
            """,
            category_name,
            level,
        )
        await conn.execute(
            """
            INSERT INTO forbidden_words (word, category_id, level, created_by)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (word) DO UPDATE SET level = EXCLUDED.level, category_id = EXCLUDED.category_id
            """,
            word,
            cat_id,
            level,
            update.effective_user.id,
        )

    await log_moderation_action(
        context,
        update.effective_user,
        "ADD_BADWORD",
        details=f"Kata: '{word}' | Level {level} | Kategori: {category_name}",
    )
    await update.message.reply_text(
        f"Kata <code>{html.escape(word)}</code> ditambahkan (Level <b>{level}</b> — {html.escape(category_name)}).",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def importwords_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Impor massal kata terlarang di PC bot via:
    1. Reply file .txt berisi daftar baris: kata|level|kategori (atau cukup kata per baris)
    2. Teks multi-baris langsung setelah /importwords
    """
    if not update.message or not update.effective_user or db.POOL is None:
        return

    raw_lines: list[str] = []

    # Cek jika membalas dokumen .txt
    if (
        update.message.reply_to_message
        and update.message.reply_to_message.document
    ):
        doc = update.message.reply_to_message.document
        if doc.file_size and doc.file_size > 512_000:
            await update.message.reply_text("Ukuran file maksimal 500 KB.")
            return
        tg_file = await context.bot.get_file(doc.file_id)
        file_bytes = await tg_file.download_as_bytearray()
        raw_lines = file_bytes.decode("utf-8", errors="ignore").splitlines()
    else:
        full_text = update.message.text or ""
        parts = full_text.split(None, 1)
        if len(parts) > 1:
            raw_lines = parts[1].splitlines()

    if not raw_lines:
        await update.message.reply_text(
            "<b>Format Impor Massal (Bisa via PC Bot):</b>\n"
            "1. Balas file <code>.txt</code> dengan perintah <code>/importwords</code>, atau\n"
            "2. Kirim teks multi-baris:\n"
            "<code>/importwords\n"
            "kata1|2|Profanity\n"
            "kata2|3|Harassment\n"
            "kata3</code>",
            parse_mode="HTML",
        )
        return

    imported_count = 0
    async with db.POOL.acquire() as conn:
        async with conn.transaction():
            for line in raw_lines:
                clean = line.strip()
                if not clean or clean.startswith("#"):
                    continue

                cols = [c.strip() for c in clean.split("|")]
                word = cols[0].lower()
                if not word or len(word) > 120:
                    continue

                level = int(cols[1]) if (len(cols) >= 2 and cols[1].isdigit()) else 2
                level = max(1, min(4, level))
                cat_name = cols[2] if (len(cols) >= 3 and cols[2]) else "Profanity"

                cat_id = await conn.fetchval(
                    """
                    INSERT INTO filter_categories (name, default_level)
                    VALUES ($1, $2)
                    ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                    RETURNING id
                    """,
                    cat_name,
                    level,
                )
                await conn.execute(
                    """
                    INSERT INTO forbidden_words (word, category_id, level, created_by)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (word) DO UPDATE SET level = EXCLUDED.level, category_id = EXCLUDED.category_id
                    """,
                    word,
                    cat_id,
                    level,
                    update.effective_user.id,
                )
                imported_count += 1

    await log_moderation_action(
        context,
        update.effective_user,
        "BULK_IMPORT_BADWORDS",
        details=f"Berhasil mengimpor {imported_count} kata terlarang.",
    )
    await update.message.reply_text(
        f"Impor selesai: <b>{imported_count}</b> kata terlarang berhasil disimpan ke PostgreSQL.",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def delword_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if not context.args:
        await update.message.reply_text("Format: <code>/delword [kata]</code>", parse_mode="HTML")
        return

    word = context.args[0].strip().lower()
    async with db.POOL.acquire() as conn:
        deleted = await conn.fetchval("DELETE FROM forbidden_words WHERE LOWER(word) = $1 RETURNING word", word)

    if not deleted:
        await update.message.reply_text("Kata tersebut tidak ditemukan di daftar filter.")
        return

    await log_moderation_action(context, update.effective_user, "DEL_BADWORD", details=f"Kata dihapus: '{word}'")
    await update.message.reply_text(f"Kata <code>{html.escape(word)}</code> dihapus dari filter.", parse_mode="HTML")


@require_role("Moderator")
async def wordlist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT fc.name, fc.default_level, COUNT(fw.id) AS total
            FROM filter_categories fc
            LEFT JOIN forbidden_words fw ON fw.category_id = fc.id
            GROUP BY fc.id, fc.name, fc.default_level
            ORDER BY fc.default_level DESC, fc.name ASC
            """
        )

    if not rows:
        await update.message.reply_text("Belum ada kategori kata terlarang.")
        return

    lines = [f"<b>[{settings.circle_name} — FILTER CATEGORIES]</b>\n"]
    for r in rows:
        lines.append(f"• <b>{html.escape(r['name'])}</b> (Default L{r['default_level']}) — {r['total']} kata")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_role("Administrator")
async def filterlevel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if not context.args or context.args[0] not in ("1", "2", "3", "4"):
        await update.message.reply_text(
            "Format: <code>/filterlevel [1-4]</code>\n"
            "1 = Deteksi semua (Mild–Critical) | 4 = Hanya Critical",
            parse_mode="HTML",
        )
        return

    lvl = context.args[0]
    async with db.POOL.acquire() as conn:
        await set_dynamic_setting(conn, "filter_min_level", lvl)

    await log_moderation_action(context, update.effective_user, "FILTER_SENSITIVITY", details=f"Min Level: {lvl}")
    await update.message.reply_text(f"Sensitivitas minimum filter diatur ke <b>Level {lvl}</b>.", parse_mode="HTML")


@require_role("Administrator")
async def filteraction_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if len(context.args) < 2 or context.args[0].lower() not in ("delete", "notify", "antilink") or context.args[1].lower() not in ("on", "off"):
        await update.message.reply_text(
            "Format: <code>/filteraction [delete|notify|antilink] [on|off]</code>",
            parse_mode="HTML",
        )
        return

    target = context.args[0].lower()
    state = context.args[1].lower()
    key_map = {
        "delete": "filter_auto_delete",
        "notify": "filter_notify_admin",
        "antilink": "anti_link",
    }

    async with db.POOL.acquire() as conn:
        await set_dynamic_setting(conn, key_map[target], state)

    await log_moderation_action(context, update.effective_user, "FILTER_ACTION_CFG", details=f"{target} -> {state}")
    await update.message.reply_text(
        f"Konfigurasi <b>{target}</b> diatur ke <b>{state.upper()}</b>.",
        parse_mode="HTML",
    )


@require_role("Administrator")
async def filterexempt_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    if len(context.args) < 3 or context.args[0].lower() not in ("add", "del") or context.args[1].lower() not in ("user", "role", "word"):
        await update.message.reply_text(
            "Format: <code>/filterexempt [add|del] [user|role|word] [nilai]</code>\n"
            "Contoh: <code>/filterexempt add role Moderator</code>",
            parse_mode="HTML",
        )
        return

    op = context.args[0].lower()
    etype = context.args[1].lower()
    val = " ".join(context.args[2:]).strip()

    async with db.POOL.acquire() as conn:
        if op == "add":
            await conn.execute(
                """
                INSERT INTO filter_exemptions (exemption_type, target_value, created_by)
                VALUES ($1, $2, $3)
                """,
                etype,
                val,
                update.effective_user.id,
            )
            msg = f"Pengecualian ditambahkan: <b>{etype}</b> = <code>{html.escape(val)}</code>"
        else:
            await conn.execute(
                "DELETE FROM filter_exemptions WHERE exemption_type = $1 AND LOWER(target_value) = LOWER($2)",
                etype,
                val,
            )
            msg = f"Pengecualian dihapus: <b>{etype}</b> = <code>{html.escape(val)}</code>"

    await log_moderation_action(context, update.effective_user, "FILTER_EXEMPT", details=f"{op} {etype}: {val}")
    await update.message.reply_text(msg, parse_mode="HTML")


@require_role("Moderator")
async def filterlogs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT action, target_telegram_id, details, created_at
            FROM moderation_logs
            WHERE action LIKE 'FILTER_%' OR action LIKE 'AUTO_%'
            ORDER BY created_at DESC
            LIMIT 10
            """
        )

    if not rows:
        await update.message.reply_text("Belum ada riwayat deteksi otomatis.")
        return

    lines = [f"<b>[{settings.circle_name} — AUTO-FILTER DETECTION LOGS]</b>\n"]
    for r in rows:
        ts = r["created_at"].strftime("%d/%m %H:%M")
        lines.append(f"• [{ts}] <b>{r['action']}</b> — {html.escape(r['details'] or '-')}")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_role("Head Administrator")
async def resetfilter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        await set_dynamic_setting(conn, "filter_enabled", "on")
        await set_dynamic_setting(conn, "filter_min_level", "1")
        await set_dynamic_setting(conn, "filter_auto_delete", "on")
        await set_dynamic_setting(conn, "filter_notify_admin", "on")
        await set_dynamic_setting(conn, "anti_link", "on")

    await log_moderation_action(context, update.effective_user, "FILTER_RESET", details="Konfigurasi filter dikembalikan ke default.")
    await update.message.reply_text("Konfigurasi sistem filter berhasil di-reset ke pengaturan standar.")
