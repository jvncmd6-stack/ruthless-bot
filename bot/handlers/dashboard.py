import html
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import (
    ROLE_LEVELS,
    get_member_record,
    log_moderation_action,
    require_role,
)


def _build_main_dashboard_keyboard() -> InlineKeyboardMarkup:
    """10 Menu Utama Admin Dashboard sesuai dokumentasi Section 09."""
    keyboard = [
        [
            InlineKeyboardButton("01. Member Management", callback_data="dash:members"),
            InlineKeyboardButton("02. Moderation Center", callback_data="dash:mod_center"),
        ],
        [
            InlineKeyboardButton("03. Forbidden Words Filter", callback_data="dash:filter_center"),
            InlineKeyboardButton("04. Warning Management", callback_data="dash:warnings"),
        ],
        [
            InlineKeyboardButton("05. Event Management", callback_data="dash:events"),
            InlineKeyboardButton("06. Announcement Center", callback_data="dash:announcements"),
        ],
        [
            InlineKeyboardButton("07. Activity Analytics", callback_data="dash:analytics"),
            InlineKeyboardButton("08. Staff Management", callback_data="dash:staff"),
        ],
        [
            InlineKeyboardButton("09. Bot Configuration", callback_data="dash:config"),
            InlineKeyboardButton("10. System Logs", callback_data="dash:logs"),
        ],
        [
            InlineKeyboardButton("✖ Close Dashboard", callback_data="dash:close"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def _back_keyboard(extra_buttons: list[list[InlineKeyboardButton]] | None = None) -> InlineKeyboardMarkup:
    rows = extra_buttons[:] if extra_buttons else []
    rows.append([InlineKeyboardButton("« Back to Main Dashboard", callback_data="dash:home")])
    return InlineKeyboardMarkup(rows)


async def _is_authorized_staff(tg_user_id: int) -> bool:
    if tg_user_id == settings.owner_id:
        return True
    record = await get_member_record(tg_user_id)
    if not record:
        return False
    return (record["hierarchy_level"] or 6) <= 5


@require_role("Moderator")
async def dashboard_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Membuka Admin Dashboard interaktif (/dashboard)."""
    if not update.message:
        return

    member = context.user_data["member"]
    text = (
        f"<b>[{settings.circle_name} — COMMAND &amp; ADMIN DASHBOARD]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Operator: <code>{member['member_code']}</code> ({html.escape(member['role_name'])})\n"
        f"System Mode: <b>Centralized PostgreSQL</b>\n\n"
        "Pilih modul kontrol di bawah ini:"
    )
    await update.message.reply_text(
        text,
        reply_markup=_build_main_dashboard_keyboard(),
        parse_mode="HTML",
    )


async def dashboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menangani seluruh interaksi tombol Inline Keyboard Admin Dashboard."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    if not await _is_authorized_staff(query.from_user.id):
        await query.answer("Akses ditolak: Khusus jajaran Staff.", show_alert=True)
        return

    await query.answer()
    action = query.data

    if action == "dash:close":
        await query.delete_message()
        return

    if action == "dash:home":
        record = await get_member_record(query.from_user.id)
        code = record["member_code"] if record else f"{settings.member_id_prefix}-0001"
        role = record["role_name"] if record else "Founder"
        await query.edit_message_text(
            f"<b>[{settings.circle_name} — COMMAND &amp; ADMIN DASHBOARD]</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"Operator: <code>{code}</code> ({html.escape(role)})\n"
            f"System Mode: <b>Centralized PostgreSQL</b>\n\n"
            "Pilih modul kontrol di bawah ini:",
            reply_markup=_build_main_dashboard_keyboard(),
            parse_mode="HTML",
        )
        return

    if db.POOL is None:
        await query.edit_message_text("Database belum terhubung.", reply_markup=_back_keyboard())
        return

    async with db.POOL.acquire() as conn:
        # 01. MEMBER MANAGEMENT
        if action == "dash:members":
            counts = await conn.fetch(
                """
                SELECT COALESCE(m.status, 'Active') AS status, COUNT(*) AS total
                FROM users u
                LEFT JOIN memberships m ON m.user_id = u.id
                GROUP BY COALESCE(m.status, 'Active')
                """
            )
            recent = await conn.fetch(
                "SELECT member_code, display_name FROM users ORDER BY id DESC LIMIT 5"
            )
            stat_lines = [f"• {r['status']}: <b>{r['total']}</b>" for r in counts] or ["• Belum ada data"]
            recent_lines = [
                f"• <code>{r['member_code']}</code> — {html.escape(r['display_name'])}" for r in recent
            ]
            text = (
                f"<b>[01. MEMBER MANAGEMENT]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"<b>Ringkasan Status:</b>\n" + "\n".join(stat_lines) + "\n\n"
                f"<b>5 Anggota Terbaru:</b>\n" + "\n".join(recent_lines) + "\n\n"
                f"<i>Gunakan /whois, /member, atau /setrole untuk pengelolaan detail.</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 02. MODERATION CENTER
        elif action == "dash:mod_center":
            open_reports = await conn.fetchval("SELECT COUNT(*) FROM reports WHERE status = 'Open'")
            restricted_cnt = await conn.fetchval(
                "SELECT COUNT(*) FROM memberships WHERE status IN ('Restricted', 'Banned')"
            )
            recent_reports = await conn.fetch(
                """
                SELECT id, reported_id, reason
                FROM reports
                WHERE status = 'Open'
                ORDER BY created_at DESC
                LIMIT 5
                """
            )
            rep_lines = [
                f"• Report <b>#{r['id']}</b> (Target <code>{r['reported_id']}</code>): {html.escape(r['reason'][:60])}"
                for r in recent_reports
            ] or ["• Tidak ada laporan terbuka."]

            text = (
                f"<b>[02. MODERATION CENTER]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Laporan Terbuka: <b>{open_reports}</b>\n"
                f"• Restricted / Banned: <b>{restricted_cnt}</b>\n\n"
                f"<b>Antrean Laporan Terbaru:</b>\n" + "\n".join(rep_lines) + "\n\n"
                f"<i>Aksi cepat: /warn, /mute, /unmute, /kick, /ban, /lock, /unlock</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 03. FORBIDDEN WORDS FILTER + TOGGLE CEPAT
        elif action in ("dash:filter_center", "dash:toggle_filter", "dash:toggle_antilink"):
            if action == "dash:toggle_filter":
                cur = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'filter_enabled'") or "on"
                nxt = "off" if cur == "on" else "on"
                await conn.execute(
                    """
                    INSERT INTO bot_settings (key, value, updated_at)
                    VALUES ('filter_enabled', $1, NOW())
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                    """,
                    nxt,
                )
                await log_moderation_action(context, query.from_user, "DASH_TOGGLE_FILTER", details=f"Filter -> {nxt.upper()}")

            elif action == "dash:toggle_antilink":
                cur = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'anti_link'") or "on"
                nxt = "off" if cur == "on" else "on"
                await conn.execute(
                    """
                    INSERT INTO bot_settings (key, value, updated_at)
                    VALUES ('anti_link', $1, NOW())
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                    """,
                    nxt,
                )
                await log_moderation_action(context, query.from_user, "DASH_TOGGLE_ANTILINK", details=f"Anti-Link -> {nxt.upper()}")

            f_state = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'filter_enabled'") or "on"
            al_state = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'anti_link'") or "on"
            min_lvl = await conn.fetchval("SELECT value FROM bot_settings WHERE key = 'filter_min_level'") or "1"
            total_words = await conn.fetchval("SELECT COUNT(*) FROM forbidden_words")
            top_cats = await conn.fetch(
                """
                SELECT COALESCE(fc.name, 'General') AS cat, COUNT(fw.id) AS cnt
                FROM forbidden_words fw
                LEFT JOIN filter_categories fc ON fw.category_id = fc.id
                GROUP BY COALESCE(fc.name, 'General')
                ORDER BY cnt DESC
                LIMIT 5
                """
            )
            cat_lines = [f"• {html.escape(r['cat'])}: <b>{r['cnt']}</b> kata" for r in top_cats] or ["• Belum ada kata terdaftar"]

            buttons = [
                [
                    InlineKeyboardButton(
                        f"Toggle Filter ({f_state.upper()})",
                        callback_data="dash:toggle_filter",
                    ),
                    InlineKeyboardButton(
                        f"Toggle Anti-Link ({al_state.upper()})",
                        callback_data="dash:toggle_antilink",
                    ),
                ]
            ]
            text = (
                f"<b>[03. FORBIDDEN WORDS DASHBOARD]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Status Filter: <b>{f_state.upper()}</b>\n"
                f"• Anti-Link Guard: <b>{al_state.upper()}</b>\n"
                f"• Sensitivitas Minimum: <b>Level {min_lvl}</b>\n"
                f"• Total Kata Terlarang: <b>{total_words}</b>\n\n"
                f"<b>Distribusi Kategori:</b>\n" + "\n".join(cat_lines) + "\n\n"
                f"<i>Command: /addword, /delword, /filterlevel, /filterexempt</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(buttons), parse_mode="HTML")

        # 04. WARNING MANAGEMENT
        elif action == "dash:warnings":
            rows = await conn.fetch(
                """
                SELECT u.member_code, u.display_name, COUNT(w.id) AS warn_cnt
                FROM warnings w
                JOIN users u ON w.user_id = u.id
                WHERE w.active = TRUE
                GROUP BY u.member_code, u.display_name
                ORDER BY warn_cnt DESC
                LIMIT 10
                """
            )
            warn_lines = [
                f"• <code>{r['member_code']}</code> {html.escape(r['display_name'])} — "
                f"<b>{r['warn_cnt']}/{settings.max_warnings}</b>"
                for r in rows
            ] or ["• Tidak ada anggota dengan warning aktif."]

            text = (
                f"<b>[04. WARNING MANAGEMENT]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"Batas Maksimal Warning: <b>{settings.max_warnings}</b>\n\n"
                f"<b>Daftar Anggota Terkena Warning:</b>\n" + "\n".join(warn_lines) + "\n\n"
                f"<i>Gunakan /warnings [user] untuk detail atau /unwarn [user] untuk mencabut.</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 05. EVENT MANAGEMENT
        elif action == "dash:events":
            rows = await conn.fetch(
                """
                SELECT e.id, e.title, e.event_time, COUNT(a.id) AS hadir
                FROM events e
                LEFT JOIN attendance a ON a.event_id = e.id
                GROUP BY e.id, e.title, e.event_time
                ORDER BY e.event_time DESC
                LIMIT 6
                """
            )
            ev_lines = [
                f"• <b>#{r['id']}</b> {html.escape(r['title'])} — Hadir: <b>{r['hadir']}</b>"
                for r in rows
            ] or ["• Belum ada event terjadwal."]

            text = (
                f"<b>[05. EVENT MANAGEMENT]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                + "\n".join(ev_lines)
                + "\n\n<i>Buat agenda baru: /event YYYY-MM-DD HH:MM | Judul | Deskripsi</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 06. ANNOUNCEMENT CENTER
        elif action == "dash:announcements":
            rows = await conn.fetch(
                "SELECT id, title, created_at FROM announcements ORDER BY id DESC LIMIT 5"
            )
            ann_lines = [
                f"• <b>#{r['id']}</b> [{r['created_at'].strftime('%d/%m')}] {html.escape(r['title'])}"
                for r in rows
            ] or ["• Belum ada riwayat pengumuman."]

            text = (
                f"<b>[06. ANNOUNCEMENT CENTER]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"<b>5 Pengumuman Terakhir:</b>\n" + "\n".join(ann_lines) + "\n\n"
                f"<i>Kirim pengumuman grup: /announcement Judul | Isi</i>\n"
                f"<i>Kirim DM massal: /broadcast Pesan</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 07. ACTIVITY ANALYTICS
        elif action == "dash:analytics":
            total_users = await conn.fetchval("SELECT COUNT(*) FROM users")
            total_msgs = await conn.fetchval("SELECT COALESCE(SUM(message_count), 0) FROM users")
            total_chars = await conn.fetchval("SELECT COUNT(*) FROM characters")
            total_fc = await conn.fetchval("SELECT COUNT(*) FROM faceclaims")

            text = (
                f"<b>[07. ACTIVITY ANALYTICS]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Total Member: <b>{total_users}</b>\n"
                f"• Total Pesan Tercatat: <b>{total_msgs:,}</b>\n"
                f"• Karakter RP Terdaftar: <b>{total_chars}</b>\n"
                f"• Face Claim Terkunci: <b>{total_fc}</b>\n\n"
                f"<i>Lihat peringkat lengkap via /top atau /activity.</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 08. STAFF MANAGEMENT
        elif action == "dash:staff":
            rows = await conn.fetch(
                """
                SELECT u.member_code, u.display_name, r.name AS role_name
                FROM users u
                JOIN roles r ON u.role_id = r.id
                WHERE r.hierarchy_level <= 5
                ORDER BY r.hierarchy_level ASC, u.id ASC
                """
            )
            staff_lines = [
                f"• <b>{html.escape(r['role_name'])}</b>: <code>{r['member_code']}</code> {html.escape(r['display_name'])}"
                for r in rows
            ] or ["• Belum ada staff."]

            text = (
                f"<b>[08. STAFF MANAGEMENT]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                + "\n".join(staff_lines)
                + "\n\n<i>Ubah jabatan anggota: /setrole [user/ID/kode] [Nama Role]</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 09. BOT CONFIGURATION (100% dari Railway ENV)
        elif action == "dash:config":
            text = (
                f"<b>[09. BOT CONFIGURATION (RAILWAY ENV)]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Circle Name: <b>{html.escape(settings.circle_name)}</b>\n"
                f"• ID Prefix: <code>{settings.member_id_prefix}</code>\n"
                f"• Timezone: <code>{settings.timezone}</code>\n"
                f"• Main Group ID: <code>{settings.main_group_id}</code>\n"
                f"• Log Group ID: <code>{settings.log_group_id}</code>\n"
                f"• Allowed Groups: <b>{len(settings.allowed_group_ids)}</b> grup\n"
                f"• Max Warnings: <b>{settings.max_warnings}</b>\n"
                f"• Default Mute: <b>{settings.default_mute_minutes} menit</b>\n"
                f"• Anti-Flood: <b>{settings.anti_flood_limit} msg / {settings.anti_flood_window_sec}s</b>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 10. SYSTEM LOGS
        elif action == "dash:logs":
            rows = await conn.fetch(
                """
                SELECT action, actor_telegram_id, details, created_at
                FROM moderation_logs
                ORDER BY created_at DESC
                LIMIT 8
                """
            )
            log_lines = [
                f"• [{r['created_at'].strftime('%d/%m %H:%M')}] <b>{r['action']}</b> "
                f"(<code>{r['actor_telegram_id']}</code>)\n  <i>{html.escape((r['details'] or '-')[:70])}</i>"
                for r in rows
            ] or ["• Belum ada log aktivitas."]

            text = (
                f"<b>[10. SYSTEM &amp; AUDIT LOGS]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n" + "\n".join(log_lines)
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")
