import io
import math
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
from bot.config import settings


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Memuat font sistem Linux/Railway (DejaVu) dengan fallback aman."""
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _load_mono_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_ruthless_emblem(draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int) -> None:
    """Menggambar emblem geometris hexagonal dark minimalist dengan aksen crimson."""
    outer_pts = []
    inner_pts = []
    for i in range(6):
        angle = math.radians(60 * i - 30)
        outer_pts.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        inner_pts.append((cx + (radius * 0.72) * math.cos(angle), cy + (radius * 0.72) * math.sin(angle)))

    draw.polygon(outer_pts, fill="#141418", outline="#B91C1C", width=3)
    draw.polygon(inner_pts, outline="#3F3F46", width=2)

    # Monogram garis vertikal & diagonal presisi di tengah emblem
    s = int(radius * 0.36)
    draw.line([(cx - s // 2, cy - s), (cx - s // 2, cy + s)], fill="#F4F4F5", width=4)
    draw.line([(cx - s // 2, cy - s), (cx + s // 2, cy - s // 6)], fill="#F4F4F5", width=4)
    draw.line([(cx + s // 2, cy - s // 6), (cx - s // 2, cy + s // 6)], fill="#F4F4F5", width=4)
    draw.line([(cx - s // 6, cy + s // 6), (cx + s // 2, cy + s)], fill="#DC2626", width=4)


def _truncate_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def generate_member_card(member: dict) -> io.BytesIO:
    """
    Menghasilkan Digital Member Card (PNG) dalam BytesIO.
    Field wajib sesuai dokumentasi Section 08:
    - Ruthless Emblem
    - Member ID (RTH-0001)
    - Display Name
    - Username
    - Role
    - Join Date
    - Membership Status
    """
    width, height = 900, 520
    img = Image.new("RGB", (width, height), color="#09090B")
    draw = ImageDraw.Draw(img)

    # Frame luar & panel dalam
    draw.rounded_rectangle([(18, 18), (width - 18, height - 18)], radius=24, fill="#0F0F13", outline="#27272A", width=2)
    draw.rectangle([(18, 18), (28, height - 18)], fill="#B91C1C")  # Aksen garis crimson di sisi kiri

    # Garis grid tipis latar belakang (underground aesthetic)
    for gx in range(60, width - 30, 60):
        draw.line([(gx, 20), (gx, height - 20)], fill="#131318", width=1)
    for gy in range(60, height - 30, 60):
        draw.line([(30, gy), (width - 20, gy)], fill="#131318", width=1)

    # Fonts
    font_brand = _load_font(26, bold=True)
    font_sub = _load_mono_font(14, bold=False)
    font_label = _load_mono_font(13, bold=True)
    font_name = _load_font(34, bold=True)
    font_value = _load_font(20, bold=True)
    font_code = _load_mono_font(22, bold=True)
    font_status = _load_mono_font(15, bold=True)

    # Header: Emblem + Circle Name + Tagline
    _draw_ruthless_emblem(draw, cx=92, cy=92, radius=42)
    draw.text((154, 58), settings.circle_name.upper(), fill="#FAFAFA", font=font_brand)
    draw.text((154, 94), "PRIVATE CIRCLE // DIGITAL IDENTITY CARD", fill="#71717A", font=font_sub)

    # Badge Member ID di pojok kanan atas
    member_code = str(member.get("member_code", f"{settings.member_id_prefix}-0000"))
    code_w = int(draw.textlength(member_code, font=font_code)) + 36
    badge_x1 = width - 48 - code_w
    draw.rounded_rectangle(
        [(badge_x1, 56), (width - 48, 108)],
        radius=10,
        fill="#18181B",
        outline="#B91C1C",
        width=2,
    )
    draw.text((badge_x1 + 18, 69), member_code, fill="#F87171", font=font_code)

    # Garis pemisah header
    draw.line([(52, 152), (width - 48, 152)], fill="#27272A", width=2)

    # Identitas Utama: Display Name & Username
    display_name = _truncate_text(draw, str(member.get("display_name", "Member")), font_name, max_width=520)
    raw_username = member.get("username")
    username_text = f"@{raw_username}" if raw_username else "NO_USERNAME"

    draw.text((54, 174), "DISPLAY NAME", fill="#71717A", font=font_label)
    draw.text((54, 196), display_name, fill="#FFFFFF", font=font_name)
    draw.text((54, 242), username_text, fill="#A1A1AA", font=font_sub)

    # Badge Membership Status di kanan tengah
    status = str(member.get("status", "Active")).upper()
    status_palette = {
        "ACTIVE": ("#052E16", "#22C55E", "#4ADE80"),
        "ON LEAVE": ("#422006", "#EAB308", "#FACC15"),
        "INACTIVE": ("#18181B", "#52525B", "#A1A1AA"),
        "RESTRICTED": ("#431407", "#F97316", "#FB923C"),
        "BANNED": ("#450A0A", "#EF4444", "#F87171"),
    }
    bg_col, border_col, txt_col = status_palette.get(status, ("#18181B", "#52525B", "#E4E4E7"))
    st_text = f"● {status}"
    st_w = int(draw.textlength(st_text, font=font_status)) + 32
    st_x1 = width - 48 - st_w
    draw.rounded_rectangle([(st_x1, 192), (width - 48, 234)], radius=8, fill=bg_col, outline=border_col, width=2)
    draw.text((st_x1 + 16, 204), st_text, fill=txt_col, font=font_status)

    # Garis pemisah metadata
    draw.line([(52, 292), (width - 48, 292)], fill="#27272A", width=1)

    # Kolom Bawah: Role, Join Date, & Activity
    role_name = _truncate_text(draw, str(member.get("role_name", "Member")).upper(), font_value, max_width=260)
    joined_at = member.get("joined_at")
    if isinstance(joined_at, datetime):
        join_str = joined_at.strftime("%d %b %Y").upper()
    else:
        join_str = str(joined_at or "-")

    msg_count = int(member.get("message_count", 0))

    # Kolom 1: ROLE
    draw.text((54, 318), "CIRCLE ROLE", fill="#71717A", font=font_label)
    draw.text((54, 342), role_name, fill="#F4F4F5", font=font_value)

    # Kolom 2: JOIN DATE
    draw.text((365, 318), "JOIN DATE", fill="#71717A", font=font_label)
    draw.text((365, 342), join_str, fill="#F4F4F5", font=font_value)

    # Kolom 3: ACTIVITY
    draw.text((620, 318), "ACTIVITY LOG", fill="#71717A", font=font_label)
    draw.text((620, 342), f"{msg_count:,} MSGS", fill="#F4F4F5", font=font_value)

    # Footer bar
    draw.line([(52, 412), (width - 48, 412)], fill="#27272A", width=1)
    draw.text((54, 434), "ONE CIRCLE. ONE STANDARD. NO UNNECESSARY NOISE.", fill="#52525B", font=font_label)
    serial_footer = f"AUTH // {member_code}"
    sf_w = draw.textlength(serial_footer, font=font_label)
    draw.text((width - 48 - sf_w, 434), serial_footer, fill="#71717A", font=font_label)

    buf = io.BytesIO()
    buf.name = f"{member_code}.png"
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf
