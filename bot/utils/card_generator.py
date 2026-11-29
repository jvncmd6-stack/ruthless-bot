import io
import math
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont, ImageOps
from bot.config import settings


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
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


def _truncate_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    clean = " ".join(text.split())
    if draw.textlength(clean, font=font) <= max_width:
        return clean
    while len(clean) > 1 and draw.textlength(clean + "…", font=font) > max_width:
        clean = clean[:-1]
    return clean + "…"


def _create_obsidian_canvas(width: int, height: int) -> Image.Image:
    """Membuat kanvas dark obsidian dengan radial glow halus di sudut kanan atas."""
    base = Image.new("RGBA", (width, height), (8, 8, 11, 255))
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    # Subtle crimson ambient glow di kanan atas
    glow_cx, glow_cy = width - 180, 120
    for r in range(380, 0, -10):
        alpha = int(28 * (1 - r / 380) ** 2)
        odraw.ellipse(
            [(glow_cx - r, glow_cy - r), (glow_cx + r, glow_cy + r)],
            fill=(185, 28, 28, alpha),
        )

    # Subtle steel glow di kiri bawah
    steel_cx, steel_cy = 160, height - 90
    for r in range(300, 0, -10):
        alpha = int(18 * (1 - r / 300) ** 2)
        odraw.ellipse(
            [(steel_cx - r, steel_cy - r), (steel_cx + r, steel_cy + r)],
            fill=(63, 63, 70, alpha),
        )

    return Image.alpha_composite(base, overlay)


def _draw_ruthless_emblem(draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int) -> None:
    """Menggambar emblem hexagonal presisi dengan double-bezel & monogram crimson."""
    outer_pts = []
    mid_pts = []
    for i in range(6):
        angle = math.radians(60 * i - 30)
        outer_pts.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        mid_pts.append((cx + (radius * 0.78) * math.cos(angle), cy + (radius * 0.78) * math.sin(angle)))

    draw.polygon(outer_pts, fill=(18, 18, 23, 255), outline=(220, 38, 38, 255), width=3)
    draw.polygon(mid_pts, outline=(63, 63, 70, 255), width=2)

    s = int(radius * 0.36)
    draw.line([(cx - s // 2, cy - s), (cx - s // 2, cy + s)], fill=(250, 250, 250, 255), width=4)
    draw.line([(cx - s // 2, cy - s), (cx + s // 2, cy - s // 6)], fill=(250, 250, 250, 255), width=4)
    draw.line([(cx + s // 2, cy - s // 6), (cx - s // 2, cy + s // 6)], fill=(250, 250, 250, 255), width=4)
    draw.line([(cx - s // 6, cy + s // 6), (cx + s // 2, cy + s)], fill=(239, 68, 68, 255), width=4)


def _paste_circular_avatar(
    canvas: Image.Image,
    avatar_bytes: bytes | None,
    fallback_initials: str,
    x: int,
    y: int,
    size: int,
) -> None:
    """Merender foto profil Telegram berbentuk lingkaran HD dengan ring metalik & crimson."""
    draw = ImageDraw.Draw(canvas)

    # Ring luar crimson & bezel dalam
    draw.ellipse([(x - 6, y - 6), (x + size + 6, y + size + 6)], outline=(185, 28, 28, 255), width=3)
    draw.ellipse([(x - 2, y - 2), (x + size + 2, y + size + 2)], fill=(24, 24, 27, 255), outline=(82, 82, 91, 255), width=2)

    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.ellipse([(0, 0), (size - 1, size - 1)], fill=255)

    avatar_img: Image.Image | None = None
    if avatar_bytes:
        try:
            opened = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
            avatar_img = ImageOps.fit(opened, (size, size), method=Image.Resampling.LANCZOS)
        except Exception:
            avatar_img = None

    if avatar_img is None:
        avatar_img = Image.new("RGBA", (size, size), (24, 24, 29, 255))
        adraw = ImageDraw.Draw(avatar_img)
        f_init = _load_font(int(size * 0.36), bold=True)
        tw = adraw.textlength(fallback_initials, font=f_init)
        adraw.text(
            ((size - tw) / 2, size * 0.28),
            fallback_initials,
            fill=(228, 228, 231, 255),
            font=f_init,
        )

    canvas.paste(avatar_img, (x, y), mask)


def generate_member_card(
    member: dict,
    avatar_bytes: bytes | None = None,
    character_name: str | None = None,
) -> io.BytesIO:
    """
    Premium Digital Member Card (1200x700 px HD):
    - Ruthless Emblem + Circle Branding
    - Circular Telegram Profile Photo + Metallic Crimson Bezel
    - Member ID (RTH-0001)
    - Display Name, Username, & Bio / RP Character Badge
    - Role, Join Date, Activity Counter, & Membership Status
    """
    width, height = 1200, 700
    canvas = _create_obsidian_canvas(width, height)
    draw = ImageDraw.Draw(canvas)

    # Outer chassis & inner hairline border
    draw.rounded_rectangle(
        [(22, 22), (width - 22, height - 22)],
        radius=28,
        fill=(13, 13, 17, 235),
        outline=(45, 45, 53, 255),
        width=2,
    )
    draw.rounded_rectangle(
        [(30, 30), (width - 30, height - 30)],
        radius=22,
        outline=(28, 28, 34, 255),
        width=1,
    )

    # Crimson accent bar kiri
    draw.rounded_rectangle([(22, 90), (32, height - 90)], radius=4, fill=(220, 38, 38, 255))

    # Micro grid & diagonal security lines
    for gx in range(70, width - 40, 50):
        draw.line([(gx, 32), (gx, height - 32)], fill=(19, 19, 25, 180), width=1)
    for gy in range(70, height - 40, 50):
        draw.line([(32, gy), (width - 32, gy)], fill=(19, 19, 25, 180), width=1)

    # Typography
    font_brand = _load_font(32, bold=True)
    font_sub = _load_mono_font(15, bold=False)
    font_label = _load_mono_font(14, bold=True)
    font_name = _load_font(42, bold=True)
    font_bio = _load_font(18, bold=False)
    font_val = _load_font(24, bold=True)
    font_code = _load_mono_font(26, bold=True)
    font_badge = _load_mono_font(16, bold=True)

    # Header: Emblem & Circle Title
    _draw_ruthless_emblem(draw, cx=104, cy=102, radius=46)
    draw.text((172, 66), settings.circle_name.upper(), fill=(250, 250, 250, 255), font=font_brand)
    draw.text((172, 108), "PRIVATE CIRCLE // VERIFIED DIGITAL CREDENTIAL", fill=(113, 113, 122, 255), font=font_sub)

    # Member ID Plate di kanan atas
    member_code = str(member.get("member_code", f"{settings.member_id_prefix}-0000"))
    code_w = int(draw.textlength(member_code, font=font_code)) + 44
    plate_x1 = width - 64 - code_w
    draw.rounded_rectangle(
        [(plate_x1, 64), (width - 64, 126)],
        radius=12,
        fill=(20, 20, 25, 255),
        outline=(220, 38, 38, 255),
        width=2,
    )
    draw.text((plate_x1 + 22, 80), member_code, fill=(248, 113, 113, 255), font=font_code)

    # Divider 1
    draw.line([(64, 168), (width - 64, 168)], fill=(39, 39, 42, 255), width=2)

    # Avatar Telegram (Kiri Tengah)
    raw_name = str(member.get("display_name", "Member"))
    initials = "".join([part[0].upper() for part in raw_name.split()[:2]]) or "R"
    _paste_circular_avatar(canvas, avatar_bytes, initials, x=72, y=200, size=176)
    draw = ImageDraw.Draw(canvas)

    # Identitas Utama di samping Avatar
    info_x = 286
    max_name_w = 590
    display_name = _truncate_text(draw, raw_name, font_name, max_width=max_name_w)
    raw_username = member.get("username")
    username_str = f"@{raw_username}" if raw_username else "UNLINKED_HANDLE"

    draw.text((info_x, 196), "OPERATIVE / DISPLAY NAME", fill=(113, 113, 122, 255), font=font_label)
    draw.text((info_x, 220), display_name, fill=(255, 255, 255, 255), font=font_name)
    draw.text((info_x, 274), username_str, fill=(161, 161, 170, 255), font=font_sub)

    # Bio / RP Character Subtitle
    bio_raw = str(member.get("bio") or "").strip()
    if character_name:
        sub_line = f"RP Persona: {character_name}" + (f" — {bio_raw}" if bio_raw else "")
    else:
        sub_line = bio_raw if bio_raw else "Standard operative dossier — verified clearance."

    sub_trimmed = _truncate_text(draw, sub_line, font_bio, max_width=840)
    draw.rounded_rectangle(
        [(info_x, 312), (width - 64, 362)],
        radius=10,
        fill=(20, 20, 26, 255),
        outline=(39, 39, 46, 255),
        width=1,
    )
    draw.text((info_x + 16, 326), sub_trimmed, fill=(212, 212, 216, 255), font=font_bio)

    # Membership Status Pill di pojok kanan atas blok profil
    status = str(member.get("status", "Active")).upper()
    palette = {
        "ACTIVE": ((6, 46, 22, 255), (34, 197, 94, 255), (74, 222, 128, 255)),
        "ON LEAVE": ((66, 32, 6, 255), (234, 179, 8, 255), (250, 204, 21, 255)),
        "INACTIVE": ((24, 24, 27, 255), (82, 82, 91, 255), (161, 161, 170, 255)),
        "RESTRICTED": ((67, 20, 7, 255), (249, 115, 22, 255), (251, 146, 60, 255)),
        "BANNED": ((69, 10, 10, 255), (239, 68, 68, 255), (248, 113, 113, 255)),
    }
    bg_c, bd_c, tx_c = palette.get(status, ((24, 24, 27, 255), (82, 82, 91, 255), (228, 228, 231, 255)))
    st_label = f"● {status}"
    st_w = int(draw.textlength(st_label, font=font_badge)) + 36
    st_x1 = width - 64 - st_w
    draw.rounded_rectangle([(st_x1, 214), (width - 64, 262)], radius=10, fill=bg_c, outline=bd_c, width=2)
    draw.text((st_x1 + 18, 228), st_label, fill=tx_c, font=font_badge)

    # Divider 2
    draw.line([(64, 412), (width - 64, 412)], fill=(39, 39, 42, 255), width=2)

    # 3 Data Cards Bawah: Role, Join Date, Activity
    role_name = _truncate_text(draw, str(member.get("role_name", "Member")).upper(), font_val, max_width=320)
    joined_at = member.get("joined_at")
    join_str = joined_at.strftime("%d %b %Y").upper() if isinstance(joined_at, datetime) else str(joined_at or "-")
    msg_count = int(member.get("message_count", 0))

    boxes = [
        (64, 438, 444, 558, "HIERARCHY CLEARANCE", role_name),
        (468, 438, 796, 558, "INDUCTION DATE", join_str),
        (820, 438, width - 64, 558, "TRANSMISSION LOG", f"{msg_count:,} MSGS"),
    ]
    for bx1, by1, bx2, by2, lbl, val in boxes:
        draw.rounded_rectangle(
            [(bx1, by1), (bx2, by2)],
            radius=14,
            fill=(18, 18, 24, 255),
            outline=(38, 38, 46, 255),
            width=1,
        )
        draw.text((bx1 + 22, by1 + 22), lbl, fill=(113, 113, 122, 255), font=font_label)
        draw.text((bx1 + 22, by1 + 56), val, fill=(244, 244, 245, 255), font=font_val)

    # Footer Bar
    draw.line([(64, 592), (width - 64, 592)], fill=(39, 39, 42, 255), width=1)
    draw.text(
        (64, 616),
        "ONE CIRCLE. ONE STANDARD. NO UNNECESSARY NOISE.",
        fill=(82, 82, 91, 255),
        font=font_label,
    )
    serial_text = f"CREDENTIAL HASH // {member_code}-VERIFIED"
    sw = draw.textlength(serial_text, font=font_label)
    draw.text((width - 64 - sw, 616), serial_text, fill=(113, 113, 122, 255), font=font_label)

    final_rgb = canvas.convert("RGB")
    buf = io.BytesIO()
    buf.name = f"{member_code}_PREMIUM.png"
    final_rgb.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf
