import html
import random
from datetime import datetime
from zoneinfo import ZoneInfo
from telegram import Update
from telegram.ext import ContextTypes
from bot import database as db
from bot.config import settings
from bot.utils.permissions import require_member, resolve_target_member

_DAILY_PROMPTS = [
    "Satu prinsip hidup yang nggak pernah lu langgar sampai hari ini?",
    "Hal paling berisiko yang pernah lu ambil dan ternyata berhasil?",
    "Kalau lu harus mulai dari nol besok pagi, skill pertama apa yang lu pakai?",
    "Kebiasaan kecil apa yang paling ngubah produktivitas lu tahun ini?",
    "Keputusan tersulit yang pernah lu buat demi menjaga harga diri?",
]

_QUESTIONS = [
    "Lebih milih punya koneksi luas tapi dangkal, atau 3 orang yang loyal sampai mati?",
    "Apa red flag terbesar dari seseorang yang baru lu kenal?",
    "Momen apa yang bikin lu sadar kalau lu udah dewasa secara mental?",
    "Lebih baik ditakuti karena tegas atau disukai karena selalu mengalah?",
    "Apa target terbesar lu dalam 6 bulan ke depan yang belum lu ceritain ke siapa pun?",
]

_TRUTHS = [
    "Siapa orang terakhir yang lu kepoin profilnya diam-diam?",
    "Apa kebohongan terbesar yang pernah lu bilang demi nutupin kesalahan sendiri?",
    "Hal apa yang paling bikin lu insecure tapi selalu lu tutupin dengan sikap dingin?",
    "Pernah nggak lu nyesel ninggalin seseorang yang sebenarnya tulus?",
    "Apa rahasia di circle ini yang cuma lu doang yang tahu?",
]

_DARES = [
    "Kirim voice note 5 detik di grup utama bilang: 'Gue siap tunduk pada standar circle.'",
    "Ganti bio Telegram lu selama 2 jam menjadi: 'Under surveillance.'",
    "Tag satu anggota di grup dan kasih pujian paling jujur tanpa basa-basi.",
    "Kirim screenshot halaman terakhir chat atau catatan di HP lu (sensor hal sensitif).",
    "Ketik satu pengakuan jujur tentang kesan pertama lu waktu masuk ke grup ini.",
]

_QUOTES = [
    "\"Discipline is choosing between what you want now and what you want most.\"",
    "\"Move in silence. Let results make the noise.\"",
    "\"A man's word is his bond; break it once and your value drops to zero.\"",
    "\"Respect is earned in the dark when nobody is watching.\"",
    "\"Keep your circle tight, your standards high, and your emotions under control.\"",
]

_ROASTS = [
    "Gaya udah kayak bos mafia, padahal saldo e-wallet sering minta dikasihani.",
    "Online 24 jam, tapi kontribusi di grup kayak sinyal di basement.",
    "Terlalu sibuk jaga image dingin sampai lupa cara mulai obrolan yang berbobot.",
    "Aura misteriusnya dapet, sayangnya cuma misterius pas ditagih kehadiran.",
    "Ngomongnya soal strategi tingkat tinggi, tapi jadwal tidur aja masih berantakan.",
]


@require_member
async def daily_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    day_index = datetime.now(ZoneInfo(settings.timezone)).timetuple().tm_yday
    prompt_text = _DAILY_PROMPTS[day_index % len(_DAILY_PROMPTS)]
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — DAILY BRIEFING PROMPT]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{html.escape(prompt_text)}",
        parse_mode="HTML",
    )


@require_member
async def question_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    q = random.choice(_QUESTIONS)
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — RANDOM INQUIRY]</b>\n{html.escape(q)}",
        parse_mode="HTML",
    )


@require_member
async def truth_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    t = random.choice(_TRUTHS)
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — TRUTH]</b>\n{html.escape(t)}",
        parse_mode="HTML",
    )


@require_member
async def dare_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    d = random.choice(_DARES)
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — DARE]</b>\n{html.escape(d)}",
        parse_mode="HTML",
    )


@require_member
async def poll_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Format: /poll Pertanyaan | Opsi 1 | Opsi 2 | Opsi 3"""
    if not update.message or not update.effective_chat:
        return

    raw = " ".join(context.args).strip()
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if len(parts) < 3 or len(parts) > 11:
        await update.message.reply_text(
            "Format: <code>/poll Pertanyaan | Opsi 1 | Opsi 2 [| Opsi 3..10]</code>",
            parse_mode="HTML",
        )
        return

    question = parts[0][:300]
    options = [opt[:100] for opt in parts[1:]]

    sent_poll = await context.bot.send_poll(
        chat_id=update.effective_chat.id,
        question=f"[{settings.circle_name}] {question}",
        options=options,
        is_anonymous=False,
        allows_multiple_answers=False,
    )
    context.chat_data["last_poll_id"] = sent_poll.message_id


@require_member
async def vote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengarahkan anggota ke polling aktif terbaru di grup."""
    if not update.message:
        return

    poll_msg_id = context.chat_data.get("last_poll_id")
    if not poll_msg_id:
        await update.message.reply_text("Belum ada polling aktif di sesi ini. Buat dengan <code>/poll</code>.", parse_mode="HTML")
        return

    await update.message.reply_text(
        "Silakan pilih opsi langsung pada polling di atas.",
        reply_to_message_id=poll_msg_id,
    )


@require_member
async def confess_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mengirim confession anonim ke MAIN_GROUP_ID dan menghapus jejak pengirim di grup."""
    if not update.message or not update.effective_user:
        return

    confession = " ".join(context.args).strip()
    if not confession:
        await update.message.reply_text("Format: <code>/confess [Isi pesan anonim]</code>", parse_mode="HTML")
        return

    if update.effective_chat and update.effective_chat.type != "private":
        try:
            await update.message.delete()
        except Exception:
            pass

    formatted = (
        f"<b>[{settings.circle_name} — ANONYMOUS CONFESSION]</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>\"{html.escape(confession)}\"</i>"
    )
    await context.bot.send_message(chat_id=settings.main_group_id, text=formatted, parse_mode="HTML")


@require_member
async def quote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    q = random.choice(_QUOTES)
    await update.message.reply_text(f"<b>[{settings.circle_name} — ARCHIVE QUOTE]</b>\n<i>{html.escape(q)}</i>", parse_mode="HTML")


@require_member
async def ship_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Memasangkan dua anggota secara acak atau berdasarkan argumen."""
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.member_code, u.display_name
            FROM users u
            JOIN memberships m ON m.user_id = u.id
            WHERE m.status = 'Active'
            ORDER BY RANDOM()
            LIMIT 2
            """
        )

    if len(rows) < 2:
        await update.message.reply_text("Minimal dibutuhkan 2 anggota aktif untuk pairing.")
        return

    p1, p2 = rows[0], rows[1]
    score = random.randint(15, 100)
    bar_filled = score // 10
    bar = "█" * bar_filled + "░" * (10 - bar_filled)

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — COMPATIBILITY INDEX]</b>\n"
        f"• <b>{html.escape(p1['display_name'])}</b> (<code>{p1['member_code']}</code>)\n"
        f"• <b>{html.escape(p2['display_name'])}</b> (<code>{p2['member_code']}</code>)\n\n"
        f"Synergy: <code>[{bar}] {score}%</code>",
        parse_mode="HTML",
    )


@require_member
async def roast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    target = await resolve_target_member(update, context.args) or context.user_data["member"]
    roast_line = random.choice(_ROASTS)
    await update.message.reply_text(
        f"<b>[{settings.circle_name} — ROAST]</b>\n"
        f"Target: <b>{html.escape(target['display_name'])}</b> (<code>{target['member_code']}</code>)\n"
        f"{html.escape(roast_line)}",
        parse_mode="HTML",
    )


@require_member
async def rank_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    target = await resolve_target_member(update, context.args) or context.user_data["member"]
    async with db.POOL.acquire() as conn:
        rank_pos = await conn.fetchval(
            """
            SELECT COUNT(*) + 1
            FROM users
            WHERE message_count > (SELECT message_count FROM users WHERE id = $1)
            """,
            target["id"],
        )
        total_users = await conn.fetchval("SELECT COUNT(*) FROM users")

    await update.message.reply_text(
        f"<b>[{settings.circle_name} — ACTIVITY RANKING]</b>\n"
        f"• Member: <b>{html.escape(target['display_name'])}</b> (<code>{target['member_code']}</code>)\n"
        f"• Rank: <b>#{rank_pos}</b> dari {total_users} anggota\n"
        f"• Total Messages: <b>{target['message_count']:,}</b>",
        parse_mode="HTML",
    )


@require_member
async def top_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or db.POOL is None:
        return

    async with db.POOL.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.member_code, u.display_name, u.message_count, r.name AS role_name
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            ORDER BY u.message_count DESC, u.id ASC
            LIMIT 10
            """
        )

    if not rows:
        await update.message.reply_text("Belum ada data peringkat aktivitas.")
        return

    lines = [f"<b>[{settings.circle_name} — TOP 10 ACTIVE MEMBERS]</b>\n"]
    for idx, r in enumerate(rows, start=1):
        lines.append(
            f"<b>#{idx:02d}</b> | <code>{r['member_code']}</code> "
            f"<b>{html.escape(r['display_name'])}</b> — {r['message_count']:,} msgs"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")
