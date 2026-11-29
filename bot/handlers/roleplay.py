import html
import json
import random
from telegram import Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import require_member, resolve_target_member

_RP_STARTERS = [
    "Hujan deras mengguyur distrik pelabuhan saat pintu ruang rapat rahasia diketuk tiga kali tepat pukul 02.00 dini hari.",
    "Sebuah amplop hitam tanpa nama tergeletak di atas meja kerjamu, berisi foto lokasi pertemuan malam ini.",
    "Lampu gedung utama mendadak padam selama sepuluh detik—dan saat menyala kembali, satu berkas penting telah lenyap.",
    "Di lantai teratas gedung tua kota, dua pihak yang lama berseteru akhirnya duduk di meja yang sama tanpa pengawal.",
    "Pesan terenkripsi masuk ke ponselmu: 'Jangan percaya siapa pun di ruangan ini sampai fajar tiba.'",
]


@require_member
async def character_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /character Nama Karakter | Bio / Latar Belakang Karakter"""
    if not update.message or db.POOL is None:
        return

    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text(
            "Format: <code>/character Nama Karakter | Bio atau Latar Belakang</code>\n"
            "Contoh: <code>/character Damian Vance | Mantan konsultan intelijen berusia 29 tahun.</code>",
            parse_mode="HTML",
        )
        return

    char_name, char_bio = [p.strip() for p in raw.split("|", 1)]
    if not char_name or len(char_name) > 100:
        await update.message.reply_text("Nama karakter wajib diisi (maksimal 100 karakter).")
        return

    member = context.user_data["member"]
    async with db.POOL.acquire() as conn:
        existing_id = await conn.fetchval("SELECT id FROM characters WHERE user_id = $1", member["id"])
        if existing_id:
            await conn.execute(
                "UPDATE characters SET char_name = $1, bio = $2 WHERE id = $3",
                char_name,
                char_bio,
                existing_id,
            )
            status_msg = "Profil karakter diperbarui"
        else:
            await conn.execute(
                "INSERT INTO characters (user_id, char_name, bio) VALUES ($1, $2, $3)",
                member["id"],
                char_name,
                char_bio,
            )
            status_msg = "Profil karakter dibuat"

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — RP CHARACTER DOSSIER]</b>\n"
        f"Status: <b>{status_msg}</b>\n"
        f"• Owner: <code>{member['member_code']}</code>\n"
        f"• Character: <b>{html.escape(char_name)}</b>\n"
        f"• Bio: <i>{html.escape(char_bio)}</i>",
        parse_mode="HTML",
    )


@require_member
async def mycharacter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args) or context.user_data["member"]
    async with db.POOL.acquire() as conn:
        char = await conn.fetchrow(
            "SELECT id, char_name, bio, relations FROM characters WHERE user_id = $1",
            target["id"],
        )
        fc = await conn.fetchval("SELECT face_name FROM faceclaims WHERE user_id = $1", target["id"])

    if not char:
        await update.message.reply_text(
            f"<code>{target['member_code']}</code> belum membuat karakter RP. Gunakan <code>/character</code>.",
            parse_mode="HTML",
        )
        return

    relations_raw = char["relations"]
    relations_dict = json.loads(relations_raw) if isinstance(relations_raw, str) else (relations_raw or {})
    rel_lines = [f"  - <b>{html.escape(k)}</b>: {html.escape(v)}" for k, v in relations_dict.items()]
    rel_block = "\n".join(rel_lines) if rel_lines else "  - Belum ada relasi terdaftar."

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — CHARACTER SHEET]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Handler: <code>{target['member_code']}</code> ({html.escape(target['display_name'])})\n"
        f"• Character Name: <b>{html.escape(char['char_name'])}</b>\n"
        f"• Face Claim: <b>{html.escape(fc or 'Unclaimed')}</b>\n"
        f"• Bio: <i>{html.escape(char['bio'] or '-')}</i>\n"
        f"• Relations:\n{rel_block}",
        parse_mode="HTML",
    )


@require_member
async def claim_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengklaim face claim secara eksklusif agar tidak dipakai ganda."""
    if not update.message or db.POOL is None:
        return

    face_name = " ".join(context.args).strip()
    if not face_name or len(face_name) > 100:
        await update.message.reply_text("Format: <code>/claim [Nama Face Claim / Visual]</code>", parse_mode="HTML")
        return

    member = context.user_data["member"]
    async with db.POOL.acquire() as conn:
        taken_by = await conn.fetchrow(
            """
            SELECT u.member_code, f.face_name
            FROM faceclaims f
            JOIN users u ON f.user_id = u.id
            WHERE LOWER(f.face_name) = LOWER($1) AND f.user_id != $2
            """,
            face_name,
            member["id"],
        )
        if taken_by:
            await update.message.reply_text(
                f"Face claim <b>{html.escape(taken_by['face_name'])}</b> sudah diklaim oleh "
                f"<code>{taken_by['member_code']}</code>.",
                parse_mode="HTML",
            )
            return

        char_id = await conn.fetchval("SELECT id FROM characters WHERE user_id = $1", member["id"])
        await conn.execute(
            """
            INSERT INTO faceclaims (user_id, character_id, face_name, claimed_at)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (user_id) DO UPDATE SET
                character_id = EXCLUDED.character_id,
                face_name = EXCLUDED.face_name,
                claimed_at = NOW()
            """,
            member["id"],
            char_id,
            face_name,
        )

    await update.message.reply_text(
        f"Face claim <b>{html.escape(face_name)}</b> resmi dikunci untuk <code>{member['member_code']}</code>.",
        parse_mode="HTML",
    )


@require_member
async def unclaim_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    member = context.user_data["member"]
    async with db.POOL.acquire() as conn:
        removed = await conn.fetchval(
            "DELETE FROM faceclaims WHERE user_id = $1 RETURNING face_name",
            member["id"],
        )

    if not removed:
        await update.message.reply_text("Lu tidak memiliki face claim aktif untuk dilepas.")
        return

    await update.message.reply_text(
        f"Face claim <b>{html.escape(removed)}</b> telah dilepas dari <code>{member['member_code']}</code>.",
        parse_mode="HTML",
    )


@require_member
async def claims_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT f.face_name, u.member_code, u.display_name, c.char_name
            FROM faceclaims f
            JOIN users u ON f.user_id = u.id
            LEFT JOIN characters c ON f.character_id = c.id
            ORDER BY f.face_name ASC
            """
        )

    if not rows:
        await update.message.reply_text("Daftar face claim masih kosong.")
        return

    lines = [f"<b>[{settings.circle_name} — REGISTERED FACE CLAIMS ({len(rows)})]</b>\n"]
    for r in rows:
        char_info = f" ({html.escape(r['char_name'])})" if r["char_name"] else ""
        lines.append(
            f"• <b>{html.escape(r['face_name'])}</b> — <code>{r['member_code']}</code>{char_info}"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


@require_member
async def plot_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengumumkan pencarian partner plot RP di grup utama."""
    if not update.message:
        return

    plot_desc = " ".join(context.args).strip()
    if not plot_desc:
        await update.message.reply_text(
            "Format: <code>/plot [Genre / Premis plot yang dicari]</code>",
            parse_mode="HTML",
        )
        return

    member = context.user_data["member"]
    uname = f"@{member['username']}" if member["username"] else html.escape(member["display_name"])
    await context.bot.send_message(
        chat_id=settings.main_group_id,
        text=(
            f"<b>[{settings.circle_name} — RP PLOT REQUEST]</b>\n"
            f"Handler: <code>{member['member_code']}</code> ({uname})\n"
            f"Premis: {html.escape(plot_desc)}"
        ),
        parse_mode="HTML",
    )


@require_member
async def looking_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menandai anggota sedang terbuka untuk interaksi RP."""
    if not update.message:
        return

    note = " ".join(context.args).strip() or "Terbuka untuk interaksi bebas / slow-burn RP."
    member = context.user_data["member"]
    uname = f"@{member['username']}" if member["username"] else html.escape(member["display_name"])

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — LOOKING FOR INTERACTION]</b>\n"
        f"• Member: <code>{member['member_code']}</code> ({uname})\n"
        f"• Status: <i>{html.escape(note)}</i>",
        parse_mode="HTML",
    )


@require_member
async def starter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    starter_text = random.choice(_RP_STARTERS)
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — RP SCENE STARTER]</b>\n"
        f"<i>{html.escape(starter_text)}</i>",
        parse_mode="HTML",
    )


@require_member
async def scene_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /scene Lokasi & Waktu | Narasi pembuka scene"""
    if not update.message:
        return

    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text(
            "Format: <code>/scene Lokasi &amp; Waktu | Narasi pembuka scene</code>",
            parse_mode="HTML",
        )
        return

    setting_info, narration = [p.strip() for p in raw.split("|", 1)]
    member = context.user_data["member"]

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — ACTIVE SCENE]</b>\n"
        f"📍 <b>{html.escape(setting_info.upper())}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{html.escape(narration)}\n\n"
        f"<i>Initiated by {member['member_code']}</i>",
        parse_mode="HTML",
    )


@require_member
async def relationship_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /relationship Nama Target Karakter | Status Relasi (misal: Rival / Partner / Mentor)"""
    if not update.message or db.POOL is None:
        return

    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text(
            "Format: <code>/relationship Nama Karakter Target | Status Relasi</code>",
            parse_mode="HTML",
        )
        return

    target_char, rel_status = [p.strip() for p in raw.split("|", 1)]
    member = context.user_data["member"]

    async with db.POOL.acquire() as conn:
        row = await conn.fetchrow("SELECT id, char_name, relations FROM characters WHERE user_id = $1", member["id"])
        if not row:
            await update.message.reply_text("Buat karakter dulu dengan <code>/character</code>.", parse_mode="HTML")
            return

        current_rel = row["relations"]
        rel_dict = json.loads(current_rel) if isinstance(current_rel, str) else (current_rel or {})
        rel_dict[target_char] = rel_status

        await conn.execute(
            "UPDATE characters SET relations = $1::jsonb WHERE id = $2",
            json.dumps(rel_dict),
            row["id"],
        )

    await update.message.reply_text(
        f"Relasi karakter <b>{html.escape(row['char_name'])}</b> dengan "
        f"<b>{html.escape(target_char)}</b> ditetapkan sebagai: <b>{html.escape(rel_status)}</b>.",
        parse_mode="HTML",
    )


@require_member
async def archive_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Menyimpan kutipan scene atau plot penting ke arsip sistem (reply pesan atau ketik teks)."""
    if not update.message or db.POOL is None:
        return

    member = context.user_data["member"]
    replied_text = (
        (update.message.reply_to_message.text or update.message.reply_to_message.caption)
        if update.message.reply_to_message
        else ""
    )
    arg_text = " ".join(context.args).strip()
    archive_body = (replied_text or arg_text).strip()

    if not archive_body:
        await update.message.reply_text(
            "Balas pesan scene RP dengan <code>/archive</code> atau ketik <code>/archive [Judul - Ringkasan]</code>.",
            parse_mode="HTML",
        )
        return

    async with db.POOL.acquire() as conn:
        arc_id = await conn.fetchval(
            """
            INSERT INTO notifications (event_type, recipient_id, payload)
            VALUES ('RP_ARCHIVE', $1, $2)
            RETURNING id
            """,
            member["id"],
            archive_body[:2000],
        )

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — RP ARCHIVE SAVED #{arc_id}]</b>\n"
        f"Disimpan oleh <code>{member['member_code']}</code>.",
        parse_mode="HTML",
    )
