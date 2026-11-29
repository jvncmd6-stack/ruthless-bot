import html
from datetime import datetime, timedelta, timezone
from telegram import ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import (
    get_member_record,
    log_moderation_action,
    require_role,
)

# Registry kunci pengaturan dinamis yang dapat diubah langsung di PC bot (/dashboard & /setconfig)
DYNAMIC_CONFIG_DEFAULTS: dict[str, str] = {
    "filter_enabled": "on",
    "filter_min_level": "1",
    "filter_auto_delete": "on",
    "filter_notify_admin": "on",
    "anti_link": "on",
    "verification_gate": "on",
    "auto_daily": "on",
    "auto_backup": "on",
    "inactive_days_limit": "14",
}


async def get_dynamic_setting(conn, key: str) -> str:
    default_val = DYNAMIC_CONFIG_DEFAULTS.get(key, "")
    val = await conn.fetchval("SELECT value FROM bot_settings WHERE key = $1", key)
    return val if val is not None else default_val


async def set_dynamic_setting(conn, key: str, value: str) -> None:
    await conn.execute(
        """
        INSERT INTO bot_settings (key, value, updated_at)
        VALUES ($1, $2, NOW())
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """,
        key,
        value,
    )


def _build_main_dashboard_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("01. Member Management", callback_data="dash:members"),
            InlineKeyboardButton("02. Moderation & Reports", callback_data="dash:mod_center"),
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
            InlineKeyboardButton("09. Bot Control & Automation", callback_data="dash:config"),
            InlineKeyboardButton("10. System Logs", callback_data="dash:logs"),
        ],
        [
            InlineKeyboardButton("✖ Close Control Panel", callback_data="dash:close"),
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
    """Membuka Admin Dashboard interaktif (optimal di Private Chat / PC bot)."""
    if not update.message:
        return

    member = context.user_data["member"]
    chat_scope = "Private Control Channel" if update.effective_chat and update.effective_chat.type == "private" else "Group View"
    text = (
        f"<b>[{settings.circle_name} — COMMAND &amp; CONTROL DASHBOARD]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Operator: <code>{member['member_code']}</code> ({html.escape(member['role_name'])})\n"
        f"• Session: <b>{chat_scope}</b>\n"
        f"• Storage: <b>Centralized PostgreSQL</b>\n\n"
        "Pilih modul kendali di bawah ini:"
    )
    await update.message.reply_text(
        text,
        reply_markup=_build_main_dashboard_keyboard(),
        parse_mode="HTML",
    )


async def dashboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menangani seluruh interaksi tombol Inline Keyboard Admin Dashboard di PC maupun grup."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    if not await _is_authorized_staff(query.from_user.id):
        await query.answer("Akses ditolak: Khusus jajaran Staff.", show_alert=True)
        return

    action = query.data
    if action == "dash:close":
        await query.answer("Dashboard ditutup.")
        await query.delete_message()
        return

    if action == "dash:home":
        await query.answer()
        record = await get_member_record(query.from_user.id)
        code = record["member_code"] if record else f"{settings.member_id_prefix}-0001"
        role = record["role_name"] if record else "Founder"
        await query.edit_message_text(
            f"<b>[{settings.circle_name} — COMMAND &amp; CONTROL DASHBOARD]</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"• Operator: <code>{code}</code> ({html.escape(role)})\n"
            f"• Storage: <b>Centralized PostgreSQL</b>\n\n"
            "Pilih modul kendali di bawah ini:",
            reply_markup=_build_main_dashboard_keyboard(),
            parse_mode="HTML",
        )
        return

    if db.POOL is None:
        await query.answer("Database tidak terhubung.", show_alert=True)
        return

    async with db.POOL.acquire() as conn:
        # 01. MEMBER MANAGEMENT
        if action == "dash:members":
            await query.answer()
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
                f"<i>Command PC: /whois, /member, /card, /setrole</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 02. MODERATION CENTER + RESOLUSI REPORT INTERAKTIF
        elif action == "dash:mod_center" or action.startswith("dash:rep_"):
            if action.startswith("dash:rep_"):
                # Format: dash:rep_warn:12 | dash:rep_mute:12 | dash:rep_dismiss:12
                cmd_part, rep_id_str = action.split(":", 2)[1:]
                rep_id = int(rep_id_str)
                rep_row = await conn.fetchrow(
                    "SELECT id, reported_id, reason, status FROM reports WHERE id = $1",
                    rep_id,
                )
                if not rep_row or rep_row["status"] != "Open":
                    await query.answer("Laporan sudah diselesaikan sebelumnya.", show_alert=True)
                else:
                    target_rec = await get_member_record(rep_row["reported_id"])
                    if cmd_part == "rep_warn" and target_rec:
                        await conn.execute(
                            """
                            INSERT INTO warnings (user_id, issued_by, category, level, reason)
                            VALUES ($1, $2, 'Report Resolution', 2, $3)
                            """,
                            target_rec["id"],
                            query.from_user.id,
                            f"[Report #{rep_id}] {rep_row['reason']}",
                        )
                        await conn.execute(
                            "UPDATE reports SET status = 'Resolved (Warned)', resolved_by = $1 WHERE id = $2",
                            query.from_user.id,
                            rep_id,
                        )
                        await log_moderation_action(
                            context,
                            query.from_user,
                            f"REPORT_WARN #{rep_id}",
                            target_tg_id=rep_row["reported_id"],
                            details=rep_row["reason"],
                        )
                        await query.answer(f"Report #{rep_id}: Warning diberikan ke target.", show_alert=True)

                    elif cmd_part == "rep_mute":
                        until = datetime.now(timezone.utc) + timedelta(minutes=settings.default_mute_minutes)
                        try:
                            await context.bot.restrict_chat_member(
                                chat_id=settings.main_group_id,
                                user_id=rep_row["reported_id"],
                                permissions=ChatPermissions(can_send_messages=False),
                                until_date=until,
                            )
                        except Exception:
                            pass
                        if target_rec:
                            await conn.execute(
                                "UPDATE memberships SET status = 'Restricted', updated_by = $1, updated_at = NOW() WHERE user_id = $2",
                                query.from_user.id,
                                target_rec["id"],
                            )
                        await conn.execute(
                            "UPDATE reports SET status = 'Resolved (Muted)', resolved_by = $1 WHERE id = $2",
                            query.from_user.id,
                            rep_id,
                        )
                        await log_moderation_action(
                            context,
                            query.from_user,
                            f"REPORT_MUTE #{rep_id}",
                            target_tg_id=rep_row["reported_id"],
                            details=f"Mute {settings.default_mute_minutes}m | {rep_row['reason']}",
                        )
                        await query.answer(f"Report #{rep_id}: Target di-mute {settings.default_mute_minutes}m.", show_alert=True)

                    else:
                        await conn.execute(
                            "UPDATE reports SET status = 'Dismissed', resolved_by = $1 WHERE id = $2",
                            query.from_user.id,
                            rep_id,
                        )
                        await log_moderation_action(
                            context,
                            query.from_user,
                            f"REPORT_DISMISSED #{rep_id}",
                            target_tg_id=rep_row["reported_id"],
                        )
                        await query.answer(f"Report #{rep_id} ditutup (Dismissed).", show_alert=True)
            else:
                await query.answer()

            open_reports = await conn.fetchval("SELECT COUNT(*) FROM reports WHERE status = 'Open'")
            restricted_cnt = await conn.fetchval(
                "SELECT COUNT(*) FROM memberships WHERE status IN ('Restricted', 'Banned')"
            )
            recent_reports = await conn.fetch(
                """
                SELECT id, reported_id, reason
                FROM reports
                WHERE status = 'Open'
                ORDER BY created_at ASC
                LIMIT 3
                """
            )
            rep_lines = []
            action_buttons: list[list[InlineKeyboardButton]] = []
            for r in recent_reports:
                rep_lines.append(
                    f"• Report <b>#{r['id']}</b> (Target <code>{r['reported_id']}</code>): "
                    f"{html.escape(r['reason'][:65])}"
                )
                action_buttons.append(
                    [
                        InlineKeyboardButton(f"Warn #{r['id']}", callback_data=f"dash:rep_warn:{r['id']}"),
                        InlineKeyboardButton(f"Mute #{r['id']}", callback_data=f"dash:rep_mute:{r['id']}"),
                        InlineKeyboardButton(f"Dismiss #{r['id']}", callback_data=f"dash:rep_dismiss:{r['id']}"),
                    ]
                )
            if not rep_lines:
                rep_lines = ["• Tidak ada laporan terbuka."]

            text = (
                f"<b>[02. MODERATION &amp; REPORT CENTER]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Laporan Terbuka: <b>{open_reports}</b>\n"
                f"• Restricted / Banned: <b>{restricted_cnt}</b>\n\n"
                f"<b>Resolusi Cepat Laporan Masuk:</b>\n" + "\n".join(rep_lines)
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(action_buttons), parse_mode="HTML")

        # 03. FORBIDDEN WORDS FILTER + UBAH SENSITIVITAS LEVEL 1-4
        elif action in (
            "dash:filter_center",
            "dash:toggle_filter",
            "dash:toggle_antilink",
            "dash:toggle_autodel",
        ) or action.startswith("dash:set_lvl:"):
            if action == "dash:toggle_filter":
                cur = await get_dynamic_setting(conn, "filter_enabled")
                nxt = "off" if cur == "on" else "on"
                await set_dynamic_setting(conn, "filter_enabled", nxt)
                await log_moderation_action(context, query.from_user, "PC_FILTER_TOGGLE", details=f"Filter -> {nxt.upper()}")
                await query.answer(f"Filter diubah ke {nxt.upper()}")

            elif action == "dash:toggle_antilink":
                cur = await get_dynamic_setting(conn, "anti_link")
                nxt = "off" if cur == "on" else "on"
                await set_dynamic_setting(conn, "anti_link", nxt)
                await log_moderation_action(context, query.from_user, "PC_ANTILINK_TOGGLE", details=f"Anti-Link -> {nxt.upper()}")
                await query.answer(f"Anti-Link diubah ke {nxt.upper()}")

            elif action == "dash:toggle_autodel":
                cur = await get_dynamic_setting(conn, "filter_auto_delete")
                nxt = "off" if cur == "on" else "on"
                await set_dynamic_setting(conn, "filter_auto_delete", nxt)
                await log_moderation_action(context, query.from_user, "PC_AUTODEL_TOGGLE", details=f"Auto-Delete -> {nxt.upper()}")
                await query.answer(f"Auto-Delete diubah ke {nxt.upper()}")

            elif action.startswith("dash:set_lvl:"):
                lvl = action.split(":")[-1]
                if lvl in ("1", "2", "3", "4"):
                    await set_dynamic_setting(conn, "filter_min_level", lvl)
                    await log_moderation_action(context, query.from_user, "PC_FILTER_LEVEL", details=f"Min Level -> {lvl}")
                    await query.answer(f"Sensitivitas diubah ke Level {lvl}")
            else:
                await query.answer()

            f_state = await get_dynamic_setting(conn, "filter_enabled")
            al_state = await get_dynamic_setting(conn, "anti_link")
            ad_state = await get_dynamic_setting(conn, "filter_auto_delete")
            min_lvl = await get_dynamic_setting(conn, "filter_min_level")
            total_words = await conn.fetchval("SELECT COUNT(*) FROM forbidden_words")

            lvl_buttons = [
                InlineKeyboardButton(
                    f"{'● ' if min_lvl == str(i) else ''}Level {i}",
                    callback_data=f"dash:set_lvl:{i}",
                )
                for i in range(1, 5)
            ]
            buttons = [
                [
                    InlineKeyboardButton(f"Filter: {f_state.upper()}", callback_data="dash:toggle_filter"),
                    InlineKeyboardButton(f"Anti-Link: {al_state.upper()}", callback_data="dash:toggle_antilink"),
                    InlineKeyboardButton(f"Auto-Del: {ad_state.upper()}", callback_data="dash:toggle_autodel"),
                ],
                lvl_buttons,
            ]
            text = (
                f"<b>[03. FORBIDDEN WORDS CONTROL]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Status Filter: <b>{f_state.upper()}</b>\n"
                f"• Anti-Link Guard: <b>{al_state.upper()}</b>\n"
                f"• Auto-Delete Pelanggaran: <b>{ad_state.upper()}</b>\n"
                f"• Sensitivitas Minimum: <b>Level {min_lvl}</b>\n"
                f"• Total Kata Terlarang: <b>{total_words}</b>\n\n"
                f"<i>Pilih tombol level di bawah untuk mengubah sensitivitas secara instan:</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(buttons), parse_mode="HTML")

        # 04. WARNING MANAGEMENT
        elif action == "dash:warnings":
            await query.answer()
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
                f"<i>Gunakan /warnings [user] atau /unwarn [user].</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 05. EVENT MANAGEMENT
        elif action == "dash:events":
            await query.answer()
            rows = await conn.fetch(
                """
                SELECT e.id, e.title, COUNT(a.id) AS hadir
                FROM events e
                LEFT JOIN attendance a ON a.event_id = e.id
                GROUP BY e.id, e.title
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
                + "\n\n<i>Jadwalkan event dari PC: /event YYYY-MM-DD HH:MM | Judul | Deskripsi</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 06. ANNOUNCEMENT CENTER
        elif action == "dash:announcements":
            await query.answer()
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
                f"<i>Kirim dari PC ke Grup: /announcement Judul | Isi</i>\n"
                f"<i>Kirim DM massal ke semua member: /broadcast Pesan</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 07. ACTIVITY ANALYTICS
        elif action == "dash:analytics":
            await query.answer()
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
                f"• Face Claim Terkunci: <b>{total_fc}</b>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 08. STAFF MANAGEMENT
        elif action == "dash:staff":
            await query.answer()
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
                + "\n\n<i>Ubah jabatan dari PC: /setrole [user/ID/kode] [Nama Role]</i>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")

        # 09. BOT CONTROL & AUTOMATION (SEMUA BISA DIUBAH DI PC BOT)
        elif action in (
            "dash:config",
            "dash:toggle_vgate",
            "dash:toggle_autodaily",
            "dash:toggle_autobackup",
        ):
            toggle_map = {
                "dash:toggle_vgate": ("verification_gate", "Verification Gate"),
                "dash:toggle_autodaily": ("auto_daily", "Auto Daily Briefing"),
                "dash:toggle_autobackup": ("auto_backup", "Auto Weekly Backup"),
            }
            if action in toggle_map:
                cfg_key, label = toggle_map[action]
                cur = await get_dynamic_setting(conn, cfg_key)
                nxt = "off" if cur == "on" else "on"
                await set_dynamic_setting(conn, cfg_key, nxt)
                await log_moderation_action(context, query.from_user, f"PC_TOGGLE_{cfg_key.upper()}", details=f"{label} -> {nxt.upper()}")
                await query.answer(f"{label} diatur ke {nxt.upper()}")
            else:
                await query.answer()

            vg_state = await get_dynamic_setting(conn, "verification_gate")
            ad_state = await get_dynamic_setting(conn, "auto_daily")
            ab_state = await get_dynamic_setting(conn, "auto_backup")
            inact_days = await get_dynamic_setting(conn, "inactive_days_limit")

            buttons = [
                [
                    InlineKeyboardButton(f"Verification Gate: {vg_state.upper()}", callback_data="dash:toggle_vgate"),
                ],
                [
                    InlineKeyboardButton(f"Auto-Daily: {ad_state.upper()}", callback_data="dash:toggle_autodaily"),
                    InlineKeyboardButton(f"Auto-Backup: {ab_state.upper()}", callback_data="dash:toggle_autobackup"),
                ],
            ]
            text = (
                f"<b>[09. BOT CONTROL &amp; AUTOMATION (PC PANEL)]</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"<b>Dynamic Automation Settings:</b>\n"
                f"• Verification Gate (New Member): <b>{vg_state.upper()}</b>\n"
                f"• Auto Daily Briefing (08:00): <b>{ad_state.upper()}</b>\n"
                f"• Auto Weekly Backup (Sunday): <b>{ab_state.upper()}</b>\n"
                f"• Batas Hari Inaktif: <b>{inact_days} hari</b>\n\n"
                f"<b>Railway Environment Variables:</b>\n"
                f"• Circle: <b>{html.escape(settings.circle_name)}</b> (<code>{settings.member_id_prefix}</code>)\n"
                f"• Timezone: <code>{settings.timezone}</code>\n"
                f"• Max Warnings: <b>{settings.max_warnings}</b> | Mute: <b>{settings.default_mute_minutes}m</b>\n"
                f"• Anti-Flood: <b>{settings.anti_flood_limit} msg / {settings.anti_flood_window_sec}s</b>\n\n"
                f"<i>Ubah nilai angka/teks dari PC:</i> <code>/setconfig inactive_days_limit 7</code>"
            )
            await query.edit_message_text(text, reply_markup=_back_keyboard(buttons), parse_mode="HTML")

        # 10. SYSTEM LOGS
        elif action == "dash:logs":
            await query.answer()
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
