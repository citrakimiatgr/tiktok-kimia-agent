from __future__ import annotations

import logging
import math
import struct
import subprocess
import wave
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

OUTLINE = (24, 34, 56)


def detect_cartoon_theme(text: str, mood: str = "") -> str:
    """Pilih adegan animasi kartun spesifik (18 storyboard) mengikuti kalimat yang sedang dibicarakan."""
    low = text.lower()
    # 1. Prioritas aksi spesifik per adegan (supaya tiap adegan dalam 1 video berubah visualnya!)
    if mood == "celebrate" or any(
        k in low for k in ("tokopedia", "subscribe", "dwimandirikimia", "katalog", "pesan", "belanja", "order", "follow", "komentar")
    ):
        return "cta_shop"
    if any(
        k in low for k in ("bahaya", "jangan", "hindari", "kesalahan", "beracun", "iritasi", "sarung tangan", "masker", "apd", "peringatan", "dilarang")
    ):
        return "safety_warning"
    if any(
        k in low for k in ("simpan", "penyimpanan", "awet", "tutup rapat", "sejuk", "kering", "matahari", "lembap", "wadah", "gudang")
    ):
        return "storage"
    if any(
        k in low for k in ("takaran", "dosis", "gelas ukur", "timbangan", "uji coba", "presisi", "kadar", "takar", "melarutkan", "larutkan")
    ):
        return "dosage"

    # 2. Adegan Sejarah Kimia, Peraih Nobel Kimia, Tabel Periodik, & Inovasi Modern
    if any(
        k in low for k in ("tabel periodik", "mendeleev", "unsur", "radium", "polonium", "galium", "nobelium", "nomor atom", "puzzle", "simbol kimia")
    ):
        return "periodic_table"
    if any(
        k in low for k in ("baterai", "lithium", "hp", "cas", "crispr", "dna", "genetik", "penisilin", "antibiotik", "bakteri", "virus", "sel", "gen")
    ):
        return "battery_dna"
    if any(
        k in low for k in ("nobel", "curie", "penghargaan", "hadiah nobel", "peraih", "medali", "ilmuwan", "pionir", "hodgkin", "haber", "bosch", "penemu")
    ):
        return "nobel_medal"
    if any(
        k in low for k in ("sejarah", "abad", "tahun 1", "babilonia", "kuno", "zaman", "dulu", "masa lalu", "awal mula", "perkin", "dinamit", "1869", "1856", "1908", "2800", "kisah", "asal-usul")
    ):
        return "history_timeline"

    # 3. Adegan fakta sains & topik kimia spesifik
    if any(k in low for k in ("kembang api", "warna-warni", "stronsium", "barium", "elektron", "nyala", "eksoterm", "ledakan", "kilatan")):
        return "fireworks"
    if any(k in low for k in ("emas", "karat", "besi", "logam", "oksidasi", "keropos", "aqua regia", "korosi")):
        return "rust_gold"
    if any(k in low for k in ("hujan", "petrichor", "geosmin", "bau tanah")):
        return "rain_petrichor"
    if any(k in low for k in ("es batu", "mengapung", "membeku", "titik beku", "es krim", "es puter", "salju", "kristal heksagonal")):
        return "ice_cold"
    if any(k in low for k in ("parfum", "pewangi", "fiksatif", "wangi", "harum", "aroma", "semprot")):
        return "perfume"
    if any(k in low for k in ("kolam", "kaporit", "pac", "renang", "lumut", "tawas", "klorin", "kloramin", "air jernih", "filter air")):
        return "pool"
    if any(k in low for k in ("sabun", "detergen", "laundry", "cuci", "busa", "texapon", "surfaktan", "misel", "minyak", "lemak", "shampo", "karbol", "pembersih", "sls")):
        return "soap"
    if any(k in low for k in ("makanan", "dapur", "minuman", "soda kue", "citrun", "asam sitrat", "pengawet", "cuka", "cabai", "pedas", "capsaicin", "bawang", "kopi", "teh", "susu")):
        return "food"
    if any(k in low for k in ("industri", "pabrik", "limbah", "pelarut", "hcl", "naoh", "soda api", "coating", "cat", "resin", "oli", "solvent", "drum", "umkm")):
        return "industry"
    return "lab"


def detect_scene_mood(scene_index: int, total_scenes: int) -> str:
    if scene_index <= 0:
        return "excited"
    if total_scenes > 1 and scene_index >= total_scenes - 1:
        return "celebrate"
    return "explain" if scene_index % 2 == 1 else "experiment"


def compute_audio_envelope(audio_path: Optional[Path], num_frames: int, fps: int) -> list[float]:
    """Hitung amplop volume audio per frame (0.0..1.0) untuk animasi bibir berbicara."""
    if audio_path and audio_path.exists() and audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                nch = wf.getnchannels()
                sw = wf.getsampwidth()
                rate = wf.getframerate()
                nframes = wf.getnframes()
                if sw == 2 and rate > 0 and nframes > 0:
                    raw = wf.readframes(nframes)
                    total_samples = len(raw) // (2 * nch)
                    samples_per_frame = max(1, int(rate / max(1, fps)))
                    env: list[float] = []
                    for f in range(num_frames):
                        s0 = f * samples_per_frame
                        if s0 >= total_samples:
                            env.append(0.0)
                            continue
                        s1 = min(total_samples, s0 + samples_per_frame)
                        step = max(1, (s1 - s0) // 48)
                        acc = 0.0
                        cnt = 0
                        for idx in range(s0, s1, step):
                            val = struct.unpack_from("<h", raw, idx * 2 * nch)[0]
                            acc += abs(val)
                            cnt += 1
                        avg = (acc / max(1, cnt)) / 32768.0
                        env.append(min(1.0, avg * 5.2))
                    return env
        except Exception:
            pass

    # Fallback ritme bicara alami (misal untuk MP3)
    env = []
    for f in range(num_frames):
        t = f / max(1, fps)
        phrase = 0.5 + 0.5 * math.sin(2.0 * math.pi * 0.65 * t)
        syllable = 0.5 + 0.5 * math.sin(2.0 * math.pi * 4.8 * t + 0.7 * math.sin(2.0 * math.pi * 1.3 * t))
        val = phrase * syllable
        env.append(val if val > 0.18 else 0.0)
    return env


def _theme_palette(theme: str) -> dict[str, tuple[int, int, int]]:
    palettes = {
        "nobel_medal": {
            "sky_top": (18, 24, 68),
            "sky_bot": (67, 56, 148),
            "accent": (250, 204, 21),
            "accent2": (253, 224, 71),
            "desk": (15, 23, 42),
            "desk_top": (250, 204, 21),
            "liquid": (250, 204, 21),
        },
        "history_timeline": {
            "sky_top": (69, 26, 3),
            "sky_bot": (161, 98, 7),
            "accent": (254, 240, 138),
            "accent2": (251, 146, 60),
            "desk": (45, 20, 6),
            "desk_top": (251, 191, 36),
            "liquid": (251, 191, 36),
        },
        "periodic_table": {
            "sky_top": (19, 32, 74),
            "sky_bot": (13, 148, 136),
            "accent": (45, 212, 191),
            "accent2": (250, 204, 21),
            "desk": (15, 23, 42),
            "desk_top": (45, 212, 191),
            "liquid": (45, 212, 191),
        },
        "battery_dna": {
            "sky_top": (15, 23, 66),
            "sky_bot": (6, 128, 145),
            "accent": (52, 211, 153),
            "accent2": (56, 189, 248),
            "desk": (10, 25, 47),
            "desk_top": (52, 211, 153),
            "liquid": (52, 211, 153),
        },
        "fireworks": {
            "sky_top": (12, 16, 48),
            "sky_bot": (49, 26, 94),
            "accent": (250, 204, 21),
            "accent2": (244, 114, 182),
            "desk": (15, 23, 42),
            "desk_top": (167, 139, 250),
            "liquid": (244, 114, 182),
        },
        "safety_warning": {
            "sky_top": (127, 29, 29),
            "sky_bot": (217, 119, 6),
            "accent": (250, 204, 21),
            "accent2": (239, 68, 68),
            "desk": (69, 10, 10),
            "desk_top": (250, 204, 21),
            "liquid": (250, 204, 21),
        },
        "storage": {
            "sky_top": (6, 78, 59),
            "sky_bot": (16, 185, 129),
            "accent": (52, 211, 153),
            "accent2": (250, 204, 21),
            "desk": (6, 55, 42),
            "desk_top": (110, 231, 183),
            "liquid": (52, 211, 153),
        },
        "dosage": {
            "sky_top": (22, 78, 99),
            "sky_bot": (14, 165, 233),
            "accent": (56, 189, 248),
            "accent2": (52, 211, 153),
            "desk": (12, 45, 72),
            "desk_top": (125, 211, 252),
            "liquid": (56, 189, 248),
        },
        "cta_shop": {
            "sky_top": (29, 78, 216),
            "sky_bot": (16, 185, 129),
            "accent": (250, 204, 21),
            "accent2": (244, 114, 182),
            "desk": (15, 23, 42),
            "desk_top": (250, 204, 21),
            "liquid": (52, 211, 153),
        },
        "rust_gold": {
            "sky_top": (67, 20, 7),
            "sky_bot": (180, 83, 9),
            "accent": (250, 204, 21),
            "accent2": (251, 146, 60),
            "desk": (41, 18, 8),
            "desk_top": (250, 204, 21),
            "liquid": (250, 204, 21),
        },
        "rain_petrichor": {
            "sky_top": (30, 58, 95),
            "sky_bot": (71, 133, 158),
            "accent": (52, 211, 153),
            "accent2": (125, 211, 252),
            "desk": (15, 42, 48),
            "desk_top": (52, 211, 153),
            "liquid": (56, 189, 248),
        },
        "ice_cold": {
            "sky_top": (12, 74, 110),
            "sky_bot": (186, 230, 253),
            "accent": (56, 189, 248),
            "accent2": (255, 255, 255),
            "desk": (8, 47, 73),
            "desk_top": (186, 230, 253),
            "liquid": (125, 211, 252),
        },
        "perfume": {
            "sky_top": (88, 28, 135),
            "sky_bot": (219, 39, 119),
            "accent": (244, 114, 182),
            "accent2": (250, 204, 21),
            "desk": (59, 7, 100),
            "desk_top": (249, 168, 212),
            "liquid": (244, 114, 182),
        },
        "pool": {
            "sky_top": (14, 116, 178),
            "sky_bot": (103, 219, 245),
            "accent": (56, 189, 248),
            "accent2": (250, 204, 21),
            "desk": (12, 74, 110),
            "desk_top": (34, 211, 238),
            "liquid": (56, 217, 245),
        },
        "soap": {
            "sky_top": (37, 99, 235),
            "sky_bot": (147, 217, 255),
            "accent": (244, 114, 182),
            "accent2": (52, 211, 153),
            "desk": (30, 58, 138),
            "desk_top": (125, 211, 252),
            "liquid": (244, 114, 182),
        },
        "food": {
            "sky_top": (194, 65, 12),
            "sky_bot": (253, 186, 116),
            "accent": (250, 204, 21),
            "accent2": (74, 222, 128),
            "desk": (124, 45, 18),
            "desk_top": (251, 146, 60),
            "liquid": (250, 204, 21),
        },
        "industry": {
            "sky_top": (30, 41, 89),
            "sky_bot": (59, 130, 246),
            "accent": (251, 191, 36),
            "accent2": (56, 189, 248),
            "desk": (15, 23, 42),
            "desk_top": (71, 85, 105),
            "liquid": (251, 146, 60),
        },
        "lab": {
            "sky_top": (28, 37, 96),
            "sky_bot": (37, 150, 190),
            "accent": (52, 211, 153),
            "accent2": (250, 204, 21),
            "desk": (20, 34, 64),
            "desk_top": (56, 189, 248),
            "liquid": (52, 211, 153),
        },
    }
    return palettes.get(theme, palettes["lab"])


def _build_static_backdrop(width: int, height: int, theme: str) -> Image.Image:
    """Render latar kartun statis sekali per scene agar render 24fps sangat cepat."""
    pal = _theme_palette(theme)
    img = Image.new("RGB", (width, height), pal["sky_top"])
    draw = ImageDraw.Draw(img)

    top_c = pal["sky_top"]
    bot_c = pal["sky_bot"]
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(top_c[0] * (1 - t) + bot_c[0] * t)
        g = int(top_c[1] * (1 - t) + bot_c[1] * t)
        b = int(top_c[2] * (1 - t) + bot_c[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    is_vertical = height > width

    # Soft cartoon background clouds / bokeh circles
    circles = [
        (0.14, 0.14, 0.16),
        (0.86, 0.18, 0.20),
        (0.22, 0.48, 0.12),
        (0.82, 0.52, 0.15),
    ]
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for cx_f, cy_f, rad_f in circles:
        cx, cy = int(width * cx_f), int(height * cy_f)
        rad = int(min(width, height) * rad_f)
        od.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(255, 255, 255, 26))

    # Theme-specific static cartoon scenery
    if theme == "lab":
        # Cartoon shelf on top-left & top-right with cute reagent bottles
        shelf_y = int(height * (0.26 if is_vertical else 0.30))
        od.rounded_rectangle(
            [int(width * 0.05), shelf_y, int(width * 0.36), shelf_y + 18],
            radius=9,
            fill=(15, 23, 42, 130),
        )
        bottle_colors = [(52, 211, 153, 180), (251, 191, 36, 180), (244, 114, 182, 180)]
        for i, col in enumerate(bottle_colors):
            bx = int(width * 0.09) + i * 74
            od.rounded_rectangle([bx, shelf_y - 62, bx + 42, shelf_y], radius=12, fill=col, outline=(24, 34, 56, 180), width=3)
            od.rectangle([bx + 12, shelf_y - 78, bx + 30, shelf_y - 60], fill=(226, 232, 240, 200))
    elif theme == "pool":
        # Cartoon sun in upper-right
        sx, sy, sr = int(width * 0.84), int(height * 0.15), int(min(width, height) * 0.09)
        od.ellipse([sx - sr - 20, sy - sr - 20, sx + sr + 20, sy + sr + 20], fill=(254, 240, 138, 60))
        od.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(250, 204, 21, 220))
    elif theme == "industry":
        # Subtle hex / technical grid lines
        step = 90
        for x in range(0, width, step):
            od.line([(x, 0), (x, height)], fill=(255, 255, 255, 16), width=2)
        for y in range(0, height, step):
            od.line([(0, y), (width, y)], fill=(255, 255, 255, 16), width=2)

    # Cartoon lab desk / stage floor
    desk_y = int(height * (0.69 if is_vertical else 0.76))
    od.rectangle([0, desk_y, width, height], fill=(*pal["desk"], 235))
    od.rectangle([0, desk_y, width, desk_y + 22], fill=(*pal["desk_top"], 255))
    od.line([(0, desk_y), (width, desk_y)], fill=(*OUTLINE, 255), width=5)

    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img


def _draw_sparkle(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color: tuple[int, int, int]) -> None:
    if size <= 2:
        return
    pts = [
        (cx, cy - size),
        (cx + size // 3, cy - size // 3),
        (cx + size, cy),
        (cx + size // 3, cy + size // 3),
        (cx, cy + size),
        (cx - size // 3, cy + size // 3),
        (cx - size, cy),
        (cx - size // 3, cy - size // 3),
    ]
    draw.polygon(pts, fill=color, outline=OUTLINE)


def _draw_animated_hero_prop(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    scale: float,
    t: float,
    theme: str,
    pal: dict[str, tuple[int, int, int]],
) -> None:
    """Gambar properti kartun animasi besar di area atas-tengah sesuai topik."""
    s = scale
    bob = int(math.sin(t * 2.8) * 14 * s)
    cy = cy + bob

    if theme == "nobel_medal":
        # Radiant rotating sunburst rays behind gleaming golden Nobel Prize medal!
        for ray in range(12):
            ang = t * 0.7 + ray * (2.0 * math.pi / 12.0)
            x1 = cx + int(math.cos(ang) * 70 * s)
            y1 = cy + int(math.sin(ang) * 70 * s)
            x2 = cx + int(math.cos(ang) * 185 * s)
            y2 = cy + int(math.sin(ang) * 185 * s)
            draw.line([(x1, y1), (x2, y2)], fill=(253, 224, 71), width=max(4, int(9 * s)))
        # Royal blue medal ribbon on top
        rib_pts = [
            (cx - int(68 * s), cy - int(155 * s)),
            (cx - int(18 * s), cy - int(155 * s)),
            (cx + int(10 * s), cy - int(55 * s)),
            (cx - int(35 * s), cy - int(55 * s)),
        ]
        rib_pts2 = [
            (cx + int(68 * s), cy - int(155 * s)),
            (cx + int(18 * s), cy - int(155 * s)),
            (cx - int(10 * s), cy - int(55 * s)),
            (cx + int(35 * s), cy - int(55 * s)),
        ]
        draw.polygon(rib_pts, fill=(37, 99, 235), outline=OUTLINE)
        draw.polygon(rib_pts2, fill=(29, 78, 216), outline=OUTLINE)
        # Pulsing golden Nobel medallion
        pulse = 1.0 + 0.05 * math.sin(t * 4.5)
        mr = int(106 * s * pulse)
        draw.ellipse([cx - mr, cy - mr + int(12 * s), cx + mr, cy + mr + int(12 * s)], fill=(250, 204, 21), outline=OUTLINE, width=7)
        ir = int(82 * s * pulse)
        draw.ellipse([cx - ir, cy - ir + int(12 * s), cx + ir, cy + ir + int(12 * s)], fill=(234, 179, 8), outline=(254, 240, 138), width=5)
        # Bold star emblem inside medal
        _draw_sparkle(draw, cx, cy + int(12 * s), int(54 * s * pulse), (255, 251, 235))
        # Floating celebration stars around medal
        for i in range(4):
            ang = t * 1.4 + i * (math.pi / 2.0)
            sx = cx + int(math.cos(ang) * 165 * s)
            sy = cy + int(math.sin(ang) * 115 * s)
            _draw_sparkle(draw, sx, sy, int((18 + 6 * math.sin(t * 6 + i)) * s), (254, 240, 138))

    elif theme == "history_timeline":
        # Glowing vintage parchment scroll + animated ticking history clock + milestone dots!
        sw, sh = int(175 * s), int(102 * s)
        # Parchment body
        draw.rounded_rectangle([cx - sw, cy - sh, cx + sw, cy + sh], radius=20, fill=(254, 243, 199), outline=OUTLINE, width=6)
        # Left & right rolled scroll cylinders
        for side in (-1, 1):
            rx = cx + side * sw
            draw.rounded_rectangle([rx - int(22 * s), cy - sh - int(14 * s), rx + int(22 * s), cy + sh + int(14 * s)], radius=16, fill=(217, 119, 6), outline=OUTLINE, width=5)
        # Animated timeline line & 4 glowing milestone nodes inside scroll
        ty = cy + int(18 * s)
        draw.line([(cx - int(125 * s), ty), (cx + int(125 * s), ty)], fill=(146, 64, 14), width=6)
        active_node = int(t * 1.6) % 4
        node_cols = [(239, 68, 68), (56, 189, 248), (52, 211, 153), (250, 204, 21)]
        for i in range(4):
            nx = cx - int(105 * s) + i * int(70 * s)
            nr = int((22 if i == active_node else 14) * s)
            draw.ellipse([nx - nr, ty - nr, nx + nr, ty + nr], fill=node_cols[i], outline=OUTLINE, width=4)
        # Decorative ancient script lines above timeline
        for row in range(2):
            ly = cy - int(55 * s) + row * int(26 * s)
            draw.line([(cx - int(115 * s), ly), (cx + int(85 * s) - row * int(35 * s), ly)], fill=(180, 83, 9), width=6)
        # Animated ticking pocket watch floating at upper right
        wx, wy, wr = cx + int(148 * s), cy - int(96 * s), int(54 * s)
        draw.ellipse([wx - wr, wy - wr, wx + wr, wy + wr], fill=(250, 204, 21), outline=OUTLINE, width=5)
        draw.ellipse([wx - wr + 10, wy - wr + 10, wx + wr - 10, wy + wr - 10], fill=(255, 255, 255), outline=OUTLINE, width=3)
        h_ang = t * 1.2
        m_ang = t * 5.0
        draw.line([(wx, wy), (wx + int(math.cos(h_ang) * wr * 0.45), wy + int(math.sin(h_ang) * wr * 0.45))], fill=OUTLINE, width=6)
        draw.line([(wx, wy), (wx + int(math.cos(m_ang) * wr * 0.68), wy + int(math.sin(m_ang) * wr * 0.68))], fill=(239, 68, 68), width=4)

    elif theme == "periodic_table":
        # 6 vibrant animated bouncing periodic table element tiles!
        tiles = [
            ("Ra", "88", (52, 211, 153)),
            ("Au", "79", (250, 204, 21)),
            ("Cl", "17", (56, 189, 248)),
            ("Li", "3", (244, 114, 182)),
            ("C", "6", (167, 139, 250)),
            ("No", "102", (251, 146, 60)),
        ]
        tw = int(92 * s)
        th = int(98 * s)
        gap_x = int(114 * s)
        gap_y = int(118 * s)
        sym_font = _load_thumb_font(max(16, int(36 * s)))
        num_font = _load_thumb_font(max(11, int(17 * s)))
        for idx, (sym, num, col) in enumerate(tiles):
            col_i = idx % 3
            row_i = idx // 3
            wave_y = int(math.sin(t * 4.2 + idx * 0.85) * 12 * s)
            tx = cx + (col_i - 1) * gap_x
            ty = cy + (row_i * gap_y) - int(55 * s) + wave_y
            draw.rounded_rectangle([tx - tw // 2, ty - th // 2, tx + tw // 2, ty + th // 2], radius=16, fill=col, outline=OUTLINE, width=5)
            draw.text((tx - tw // 2 + int(10 * s), ty - th // 2 + int(6 * s)), num, fill=OUTLINE, font=num_font)
            sb = draw.textbbox((0, 0), sym, font=sym_font)
            sw_txt = sb[2] - sb[0]
            draw.text((tx - sw_txt // 2, ty - int(14 * s)), sym, fill=(255, 255, 255), font=sym_font, stroke_width=3, stroke_fill=OUTLINE)

    elif theme == "battery_dna":
        # Left: animated twisting colorful DNA double helix; Right: glowing charging Lithium-Ion battery!
        dx_c = cx - int(115 * s)
        helix_h = int(195 * s)
        rung_cols = [(244, 114, 182), (56, 189, 248), (250, 204, 21), (52, 211, 153)]
        for i in range(9):
            frac = i / 8.0
            yy = cy - helix_h // 2 + int(frac * helix_h)
            phase = frac * math.pi * 2.2 + t * 3.4
            x_off = int(math.sin(phase) * 52 * s)
            draw.line([(dx_c - x_off, yy), (dx_c + x_off, yy)], fill=rung_cols[i % 4], width=max(4, int(7 * s)))
            r1 = int((11 + 3 * math.cos(phase)) * s)
            r2 = int((11 - 3 * math.cos(phase)) * s)
            draw.ellipse([dx_c - x_off - r1, yy - r1, dx_c - x_off + r1, yy + r1], fill=(56, 189, 248), outline=OUTLINE, width=3)
            draw.ellipse([dx_c + x_off - r2, yy - r2, dx_c + x_off + r2, yy + r2], fill=(244, 114, 182), outline=OUTLINE, width=3)

        # Right: glowing animated charging Lithium-Ion battery
        bx_c = cx + int(108 * s)
        bw, bh = int(76 * s), int(112 * s)
        # Battery terminal cap
        draw.rounded_rectangle([bx_c - int(32 * s), cy - bh - int(22 * s), bx_c + int(32 * s), cy - bh + int(6 * s)], radius=8, fill=(226, 232, 240), outline=OUTLINE, width=5)
        # Battery body
        draw.rounded_rectangle([bx_c - bw, cy - bh, bx_c + bw, cy + bh], radius=22, fill=(15, 23, 42), outline=OUTLINE, width=6)
        # Animated rising green charge bars (1..4)
        bars = 1 + int((t * 1.8) % 4)
        bar_h = int(38 * s)
        for b in range(bars):
            by_bot = cy + bh - int(16 * s) - b * int(48 * s)
            bar_col = (52, 211, 153) if bars >= 3 else (250, 204, 21)
            draw.rounded_rectangle([bx_c - bw + int(16 * s), by_bot - bar_h, bx_c + bw - int(16 * s), by_bot], radius=10, fill=bar_col, outline=OUTLINE, width=3)
        # Glowing yellow lightning bolt overlay
        bolt = [
            (bx_c + int(8 * s), cy - int(55 * s)),
            (bx_c - int(26 * s), cy + int(4 * s)),
            (bx_c + int(2 * s), cy + int(4 * s)),
            (bx_c - int(12 * s), cy + int(56 * s)),
            (bx_c + int(28 * s), cy - int(6 * s)),
            (bx_c + int(0 * s), cy - int(6 * s)),
        ]
        draw.polygon(bolt, fill=(250, 204, 21), outline=OUTLINE)

    elif theme == "fireworks":
        # 3 animated colorful fireworks bursting in the night sky!
        bursts = [
            (cx - int(155 * s), cy - int(40 * s), (239, 68, 68), 0.0),
            (cx + int(10 * s), cy - int(85 * s), (52, 211, 153), 0.33),
            (cx + int(165 * s), cy - int(25 * s), (250, 204, 21), 0.66),
        ]
        for bx, by, col, offset in bursts:
            phase = (t * 0.85 + offset) % 1.0
            rad = int((20 + phase * 115) * s)
            for ray in range(12):
                ang = ray * (2.0 * math.pi / 12.0) + phase * 0.25
                x1 = bx + int(math.cos(ang) * rad * 0.35)
                y1 = by + int(math.sin(ang) * rad * 0.35)
                x2 = bx + int(math.cos(ang) * rad)
                y2 = by + int(math.sin(ang) * rad)
                draw.line([(x1, y1), (x2, y2)], fill=col, width=max(3, int(6 * s)))
                draw.ellipse([x2 - 6, y2 - 6, x2 + 6, y2 + 6], fill=(255, 255, 255))
            draw.ellipse([bx - 12, by - 12, bx + 12, by + 12], fill=(255, 255, 255))

    elif theme == "safety_warning":
        # Pulsing yellow hazard triangle + crossed danger badge + protective shield
        pulse = 1.0 + 0.08 * math.sin(t * 7.5)
        tr = int(125 * s * pulse)
        tri = [(cx, cy - tr), (cx + int(tr * 1.1), cy + int(tr * 0.85)), (cx - int(tr * 1.1), cy + int(tr * 0.85))]
        draw.polygon(tri, fill=(250, 204, 21), outline=OUTLINE)
        draw.line(tri + [tri[0]], fill=OUTLINE, width=8)
        # Bold exclamation mark inside triangle
        draw.rounded_rectangle([cx - int(14 * s), cy - int(52 * s), cx + int(14 * s), cy + int(22 * s)], radius=8, fill=OUTLINE)
        draw.ellipse([cx - int(16 * s), cy + int(34 * s), cx + int(16 * s), cy + int(66 * s)], fill=OUTLINE)
        # Rising warning vapor clouds on sides
        for side in (-1, 1):
            phase = (t * 0.9 + (0.5 if side == 1 else 0.0)) % 1.0
            vx = cx + side * int(170 * s)
            vy = cy + int(40 * s) - int(phase * 120 * s)
            vr = int((24 + phase * 16) * s)
            draw.ellipse([vx - vr, vy - vr, vx + vr, vy + vr], fill=(254, 202, 202), outline=(239, 68, 68), width=4)

    elif theme == "storage":
        # Neat cartoon storage cabinet/shelf with sealed bottles + green safe checkmark
        sw = int(210 * s)
        draw.rounded_rectangle([cx - sw, cy + int(75 * s), cx + sw, cy + int(105 * s)], radius=12, fill=(120, 53, 15), outline=OUTLINE, width=5)
        b_cols = [(56, 189, 248), (52, 211, 153), (250, 204, 21)]
        for i, col in enumerate(b_cols):
            bx = cx - int(130 * s) + i * int(105 * s)
            by = cy - int(35 * s)
            draw.rounded_rectangle([bx, by, bx + int(70 * s), cy + int(75 * s)], radius=16, fill=col, outline=OUTLINE, width=5)
            draw.rounded_rectangle([bx + int(14 * s), by - int(22 * s), bx + int(56 * s), by + int(6 * s)], radius=8, fill=(241, 245, 249), outline=OUTLINE, width=4)
            draw.rectangle([bx + int(10 * s), by + int(30 * s), bx + int(60 * s), by + int(64 * s)], fill=(255, 255, 255), outline=OUTLINE, width=3)
        # Animated green checkmark badge floating above
        chk_r = int((46 + 5 * math.sin(t * 5.0)) * s)
        chx, chy = cx + int(155 * s), cy - int(80 * s)
        draw.ellipse([chx - chk_r, chy - chk_r, chx + chk_r, chy + chk_r], fill=(34, 197, 94), outline=OUTLINE, width=5)
        draw.line([(chx - int(20 * s), chy + int(2 * s)), (chx - int(4 * s), chy + int(18 * s)), (chx + int(24 * s), chy - int(16 * s))], fill=(255, 255, 255), width=8)

    elif theme == "dosage":
        # Animated graduated measuring beaker filling up + precision pipette dripping drops!
        bw, bh = int(95 * s), int(125 * s)
        draw.rounded_rectangle([cx - bw, cy - bh // 2, cx + bw, cy + bh], radius=22, fill=(224, 247, 255), outline=OUTLINE, width=6)
        fill_frac = 0.35 + 0.45 * (0.5 + 0.5 * math.sin(t * 2.2))
        liq_top = cy + bh - int((bh * 1.35) * fill_frac)
        draw.rounded_rectangle([cx - bw + 8, liq_top, cx + bw - 8, cy + bh - 8], radius=14, fill=(56, 189, 248))
        # Measurement graduation ticks
        for tick in range(5):
            ty = cy - bh // 2 + int((tick + 1) * (bh * 1.25 / 5.5))
            draw.line([(cx - bw + 12, ty), (cx - bw + int(44 * s), ty)], fill=OUTLINE, width=4)
        # Pipette above dripping animated drop
        py = cy - bh // 2 - int(78 * s)
        draw.rounded_rectangle([cx - 16, py - 35, cx + 16, py + 15], radius=10, fill=(239, 68, 68), outline=OUTLINE, width=4)
        draw.polygon([(cx - 10, py + 15), (cx + 10, py + 15), (cx, py + 48)], fill=(241, 245, 249), outline=OUTLINE)
        drop_p = (t * 1.6) % 1.0
        dy = py + 52 + int(drop_p * (liq_top - (py + 52)))
        draw.ellipse([cx - 10, dy - 12, cx + 10, dy + 12], fill=(56, 189, 248), outline=OUTLINE, width=3)

    elif theme == "cta_shop":
        # Bouncing cartoon shopping cart + ringing golden bell + colorful confetti!
        cart_y = cy + int(math.sin(t * 5.5) * 14 * s)
        cw, ch = int(120 * s), int(85 * s)
        draw.polygon([(cx - cw, cart_y - ch // 2), (cx + cw, cart_y - ch // 2), (cx + int(cw * 0.8), cart_y + ch // 2), (cx - int(cw * 0.8), cart_y + ch // 2)], fill=(34, 197, 94), outline=OUTLINE)
        draw.line([(cx - cw, cart_y - ch // 2), (cx + cw, cart_y - ch // 2), (cx + int(cw * 0.8), cart_y + ch // 2), (cx - int(cw * 0.8), cart_y + ch // 2), (cx - cw, cart_y - ch // 2)], fill=OUTLINE, width=6)
        # Handle & wheels
        draw.line([(cx - cw, cart_y - ch // 2), (cx - cw - int(32 * s), cart_y - ch // 2 - int(34 * s))], fill=OUTLINE, width=7)
        for wx in (cx - int(55 * s), cx + int(55 * s)):
            draw.ellipse([wx - 22, cart_y + ch // 2 + 4, wx + 22, cart_y + ch // 2 + 48], fill=(250, 204, 21), outline=OUTLINE, width=5)
        # Confetti particles fluttering
        conf_cols = [(250, 204, 21), (244, 114, 182), (56, 189, 248), (52, 211, 153)]
        for i in range(8):
            phase = (t * 0.7 + i * 0.14) % 1.0
            px = cx + int(math.sin(t * 3.0 + i * 1.9) * 200 * s)
            py = cy - int(140 * s) + int(phase * 250 * s)
            draw.rectangle([px - 9, py - 9, px + 9, py + 9], fill=conf_cols[i % 4], outline=OUTLINE, width=2)

    elif theme == "rust_gold":
        # Left: rusty brown iron bar; Right: gleaming gold bar with animated sparkles!
        lx, rx = cx - int(130 * s), cx + int(130 * s)
        # Rusty bar
        draw.rounded_rectangle([lx - int(85 * s), cy - int(45 * s), lx + int(85 * s), cy + int(55 * s)], radius=18, fill=(154, 52, 18), outline=OUTLINE, width=6)
        for sp in range(5):
            sx = lx - int(55 * s) + sp * int(26 * s)
            sy = cy + int(math.sin(sp * 2.1) * 20 * s)
            draw.ellipse([sx - 10, sy - 10, sx + 10, sy + 10], fill=(124, 45, 18))
        # Shiny gold bar
        draw.polygon([(rx - int(90 * s), cy + int(55 * s)), (rx - int(65 * s), cy - int(45 * s)), (rx + int(65 * s), cy - int(45 * s)), (rx + int(90 * s), cy + int(55 * s))], fill=(250, 204, 21), outline=OUTLINE)
        draw.line([(rx - int(90 * s), cy + int(55 * s)), (rx - int(65 * s), cy - int(45 * s)), (rx + int(65 * s), cy - int(45 * s)), (rx + int(90 * s), cy + int(55 * s)), (rx - int(90 * s), cy + int(55 * s))], fill=OUTLINE, width=6)
        _draw_sparkle(draw, rx + int(55 * s), cy - int(58 * s), int((22 + 8 * math.sin(t * 6.0)) * s), (255, 255, 255))
        _draw_sparkle(draw, rx - int(60 * s), cy - int(25 * s), int((16 + 6 * math.cos(t * 6.0)) * s), (255, 255, 255))

    elif theme == "rain_petrichor":
        # Cute cartoon rain cloud + animated falling raindrops + rising green aroma waves!
        cy_c = cy - int(65 * s)
        for dx, dy, r in [(-75, 12, 48), (0, -14, 62), (78, 12, 46)]:
            draw.ellipse([cx + int(dx * s) - int(r * s), cy_c + int(dy * s) - int(r * s), cx + int(dx * s) + int(r * s), cy_c + int(dy * s) + int(r * s)], fill=(226, 232, 240), outline=OUTLINE, width=5)
        for i in range(6):
            phase = (t * 1.1 + i * 0.21) % 1.0
            rx = cx - int(110 * s) + i * int(44 * s)
            ry = cy_c + int(55 * s) + int(phase * 140 * s)
            draw.ellipse([rx - 7, ry - 12, rx + 7, ry + 12], fill=(56, 189, 248), outline=OUTLINE, width=3)
        # Rising petrichor aroma bubbles
        for i in range(3):
            phase = (t * 0.7 + i * 0.33) % 1.0
            ax = cx - int(80 * s) + i * int(80 * s) + int(math.sin(t * 4.0 + i) * 14 * s)
            ay = cy + int(115 * s) - int(phase * 95 * s)
            draw.ellipse([ax - 12, ay - 12, ax + 12, ay + 12], fill=(52, 211, 153), outline=OUTLINE, width=3)

    elif theme == "ice_cold":
        # Bobbing glossy ice cube floating on blue water + falling snowflakes
        ice_y = cy - int(15 * s) + int(math.sin(t * 3.2) * 12 * s)
        ir = int(75 * s)
        draw.rounded_rectangle([cx - ir, ice_y - ir, cx + ir, ice_y + ir], radius=22, fill=(224, 242, 254), outline=OUTLINE, width=6)
        draw.line([(cx - int(45 * s), ice_y - int(40 * s)), (cx - int(15 * s), ice_y - int(10 * s))], fill=(255, 255, 255), width=8)
        # Cold water wave below
        draw.rounded_rectangle([cx - int(220 * s), cy + int(35 * s), cx + int(220 * s), cy + int(115 * s)], radius=24, fill=(14, 165, 233), outline=OUTLINE, width=5)
        for i in range(6):
            phase = (t * 0.65 + i * 0.18) % 1.0
            sx = cx - int(170 * s) + i * int(68 * s)
            sy = cy - int(140 * s) + int(phase * 170 * s)
            _draw_sparkle(draw, sx, sy, int(14 * s), (255, 255, 255))

    elif theme == "perfume":
        # Cute perfume bottle spraying sparkling scent particles!
        pw, ph = int(85 * s), int(105 * s)
        draw.rounded_rectangle([cx - pw - int(40 * s), cy - ph // 2, cx + pw - int(40 * s), cy + ph], radius=28, fill=(244, 114, 182), outline=OUTLINE, width=6)
        draw.rectangle([cx - 64, cy - ph // 2 - 36, cx - 16, cy - ph // 2], fill=(250, 204, 21), outline=OUTLINE, width=5)
        for i in range(7):
            phase = (t * 1.1 + i * 0.15) % 1.0
            px = cx + int(10 * s) + int(phase * 220 * s)
            py = cy - ph // 2 - 18 + int(math.sin(i * 1.7) * phase * 95 * s)
            pr = int((10 + (1.0 - phase) * 12) * s)
            draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(254, 240, 138) if i % 2 == 0 else (249, 168, 212), outline=OUTLINE, width=2)

    elif theme == "pool":
        # Animated cartoon water pool splash + pH drops
        wave_w = int(340 * s)
        wave_h = int(120 * s)
        # Water body
        pts = [(cx - wave_w, cy + wave_h)]
        for i in range(17):
            wx = cx - wave_w + int(i * (2 * wave_w) / 16)
            wy = cy + int(math.sin(t * 4.0 + i * 0.75) * 18 * s)
            pts.append((wx, wy))
        pts.append((cx + wave_w, cy + wave_h))
        draw.polygon(pts, fill=(14, 165, 233), outline=OUTLINE)
        # Foam crest highlight
        for i in range(0, 16, 2):
            wx = cx - wave_w + int(i * (2 * wave_w) / 16)
            wy = cy + int(math.sin(t * 4.0 + i * 0.75) * 18 * s)
            draw.ellipse([wx - 16, wy - 10, wx + 16, wy + 10], fill=(224, 242, 254))
        # Cute cartoon water droplet character smiling
        dx, dy = cx, cy - int(95 * s) + int(math.sin(t * 3.5) * 10 * s)
        r = int(58 * s)
        drop_pts = [(dx, dy - int(r * 1.45)), (dx + r, dy), (dx, dy + r), (dx - r, dy)]
        draw.polygon(drop_pts, fill=(56, 189, 248))
        draw.ellipse([dx - r, dy - int(r * 0.55), dx + r, dy + r], fill=(56, 189, 248), outline=OUTLINE, width=5)
        draw.ellipse([dx - int(r * 0.45), dy - int(r * 0.15), dx - int(r * 0.2), dy + int(r * 0.1)], fill=(255, 255, 255))
        # Cute eyes on droplet
        draw.ellipse([dx - 20, dy + 6, dx - 8, dy + 22], fill=OUTLINE)
        draw.ellipse([dx + 8, dy + 6, dx + 20, dy + 22], fill=OUTLINE)
        draw.arc([dx - 14, dy + 22, dx + 14, dy + 38], start=15, end=165, fill=OUTLINE, width=4)

    elif theme == "soap":
        # Cartoon soap bottle + rising iridescent soap bubbles
        bw, bh = int(110 * s), int(155 * s)
        draw.rounded_rectangle(
            [cx - bw, cy - bh // 2, cx + bw, cy + bh],
            radius=int(36 * s),
            fill=(244, 114, 182),
            outline=OUTLINE,
            width=6,
        )
        # White label on bottle
        draw.rounded_rectangle(
            [cx - int(bw * 0.72), cy - int(bh * 0.12), cx + int(bw * 0.72), cy + int(bh * 0.58)],
            radius=int(18 * s),
            fill=(255, 255, 255),
            outline=OUTLINE,
            width=4,
        )
        # Pump neck
        draw.rectangle([cx - 26, cy - bh // 2 - 42, cx + 26, cy - bh // 2], fill=(226, 232, 240), outline=OUTLINE, width=5)
        draw.rounded_rectangle([cx - 18, cy - bh // 2 - 64, cx + 68, cy - bh // 2 - 38], radius=12, fill=(56, 189, 248), outline=OUTLINE, width=5)
        # Floating soap bubbles around bottle
        for idx in range(7):
            phase = (t * 0.55 + idx * 0.17) % 1.0
            bx = cx + int(math.sin(t * 2.2 + idx * 1.4) * 190 * s)
            by = cy + int(90 * s) - int(phase * 310 * s)
            br = int((22 + (idx % 3) * 14) * s)
            draw.ellipse([bx - br, by - br, bx + br, by + br], fill=(224, 242, 254), outline=(56, 189, 248), width=4)
            draw.ellipse([bx - br // 2, by - br // 2, bx - br // 6, by - br // 6], fill=(255, 255, 255))

    elif theme == "food":
        # Cartoon sparkling jar + warm rising steam + golden crystals
        jw, jh = int(105 * s), int(135 * s)
        draw.rounded_rectangle([cx - jw, cy - jh // 2, cx + jw, cy + jh], radius=int(32 * s), fill=(254, 243, 199), outline=OUTLINE, width=6)
        draw.rounded_rectangle([cx - jw + 14, cy + 8, cx + jw - 14, cy + jh - 14], radius=int(20 * s), fill=(250, 204, 21))
        # Lid
        draw.rounded_rectangle([cx - int(jw * 0.85), cy - jh // 2 - 34, cx + int(jw * 0.85), cy - jh // 2 + 6], radius=14, fill=(239, 68, 68), outline=OUTLINE, width=5)
        # Rising cartoon steam curls
        for i in (-1, 0, 1):
            phase = (t * 0.8 + (i + 1) * 0.3) % 1.0
            sx = cx + i * int(62 * s) + int(math.sin(t * 4.0 + i) * 14 * s)
            sy = cy - jh // 2 - 48 - int(phase * 110 * s)
            sr = int((18 + phase * 14) * s)
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255), outline=(251, 146, 60), width=3)

    elif theme == "industry":
        # Cartoon chemical tank + rotating animated gear + pressure gauge
        tw, th = int(125 * s), int(145 * s)
        draw.rounded_rectangle([cx - tw, cy - th // 2, cx + tw, cy + th], radius=int(28 * s), fill=(59, 130, 246), outline=OUTLINE, width=6)
        draw.rectangle([cx - tw, cy - 10, cx + tw, cy + 28], fill=(251, 191, 36), outline=OUTLINE, width=4)
        # Animated pressure gauge
        gr = int(48 * s)
        draw.ellipse([cx - gr, cy - th // 2 - gr, cx + gr, cy - th // 2 + gr], fill=(255, 255, 255), outline=OUTLINE, width=5)
        angle = -math.pi * 0.75 + (0.5 + 0.5 * math.sin(t * 3.0)) * math.pi * 1.1
        nx = cx + int(math.cos(angle) * gr * 0.72)
        ny = (cy - th // 2) + int(math.sin(angle) * gr * 0.72)
        draw.line([(cx, cy - th // 2), (nx, ny)], fill=(239, 68, 68), width=6)
        draw.ellipse([cx - 8, cy - th // 2 - 8, cx + 8, cy - th // 2 + 8], fill=OUTLINE)
        # Orbiting cartoon gear on right
        gx, gy, gr2 = cx + int(175 * s), cy - int(40 * s), int(42 * s)
        for tooth in range(8):
            a = t * 1.8 + tooth * (math.pi / 4.0)
            tx = gx + int(math.cos(a) * (gr2 + 12))
            ty = gy + int(math.sin(a) * (gr2 + 12))
            draw.ellipse([tx - 12, ty - 12, tx + 12, ty + 12], fill=(251, 191, 36), outline=OUTLINE, width=3)
        draw.ellipse([gx - gr2, gy - gr2, gx + gr2, gy + gr2], fill=(251, 191, 36), outline=OUTLINE, width=5)
        draw.ellipse([gx - 16, gy - 16, gx + 16, gy + 16], fill=(30, 41, 89), outline=OUTLINE, width=4)

    else:
        # Lab default: Giant glowing cartoon Erlenmeyer flask + orbiting atom
        neck_w = int(42 * s)
        base_w = int(145 * s)
        top_y = cy - int(125 * s)
        mid_y = cy - int(45 * s)
        bot_y = cy + int(125 * s)
        flask_pts = [
            (cx - neck_w, top_y),
            (cx + neck_w, top_y),
            (cx + neck_w, mid_y),
            (cx + base_w, bot_y),
            (cx - base_w, bot_y),
            (cx - neck_w, mid_y),
        ]
        draw.polygon(flask_pts, fill=(224, 247, 255), outline=OUTLINE)
        # Animated liquid inside flask
        liq_y = cy + int(22 * s) + int(math.sin(t * 3.5) * 8 * s)
        frac = (liq_y - mid_y) / max(1, bot_y - mid_y)
        liq_half_w = int(neck_w + (base_w - neck_w) * max(0.0, min(1.0, frac))) - 8
        liq_pts = [
            (cx - liq_half_w, liq_y),
            (cx + liq_half_w, liq_y),
            (cx + base_w - 10, bot_y - 8),
            (cx - base_w + 10, bot_y - 8),
        ]
        draw.polygon(liq_pts, fill=pal["liquid"])
        # Bold outline over flask
        draw.line(flask_pts + [flask_pts[0]], fill=OUTLINE, width=7, joint="curve")
        # Rim
        draw.rounded_rectangle([cx - neck_w - 14, top_y - 14, cx + neck_w + 14, top_y + 10], radius=10, fill=(241, 245, 249), outline=OUTLINE, width=5)
        # Gloss highlight on glass
        draw.line([(cx - int(80 * s), cy + int(85 * s)), (cx - int(44 * s), cy - int(15 * s))], fill=(255, 255, 255), width=8)
        # Fizzing bubbles rising out of flask
        for idx in range(6):
            phase = (t * 0.7 + idx * 0.19) % 1.0
            bx = cx + int(math.sin(t * 3.0 + idx * 1.7) * (28 + phase * 55) * s)
            by = top_y + int(20 * s) - int(phase * 150 * s)
            br = int((12 + (idx % 3) * 7) * s)
            draw.ellipse([bx - br, by - br, bx + br, by + br], fill=pal["accent2"], outline=OUTLINE, width=3)

    # Orbiting mini cartoon atom on the side (universal chemistry touch)
    ax, ay = cx - int(240 * s), cy - int(60 * s)
    if ax > 70:
        draw.ellipse([ax - 54, ay - 22, ax + 54, ay + 22], outline=(255, 255, 255), width=3)
        draw.ellipse([ax - 22, ay - 54, ax + 22, ay + 54], outline=(255, 255, 255), width=3)
        draw.ellipse([ax - 14, ay - 14, ax + 14, ay + 14], fill=pal["accent2"], outline=OUTLINE, width=3)
        e1x = ax + int(math.cos(t * 3.8) * 54)
        e1y = ay + int(math.sin(t * 3.8) * 22)
        draw.ellipse([e1x - 8, e1y - 8, e1x + 8, e1y + 8], fill=(56, 189, 248), outline=OUTLINE, width=2)
        e2x = ax + int(math.cos(t * 3.1 + 1.5) * 22)
        e2y = ay + int(math.sin(t * 3.1 + 1.5) * 54)
        draw.ellipse([e2x - 8, e2y - 8, e2x + 8, e2y + 8], fill=(244, 114, 182), outline=OUTLINE, width=2)


def _draw_prof_kimi_mascot(
    draw: ImageDraw.ImageDraw,
    cx: int,
    base_y: int,
    scale: float,
    t: float,
    mouth_open: float,
    mood: str,
    pal: dict[str, tuple[int, int, int]],
) -> None:
    """Gambar karakter kartun maskot ilmuwan DMK ('Prof. Kimi') dengan animasi penuh."""
    s = scale
    bounce = int(math.sin(t * 4.2) * 8 * s)
    cy = base_y + bounce

    # Soft shadow on desk
    draw.ellipse(
        [cx - int(155 * s), base_y - int(22 * s), cx + int(155 * s), base_y + int(22 * s)],
        fill=(15, 23, 42),
    )

    # --- Body: White Lab Coat ---
    coat_top = cy - int(225 * s)
    coat_bot = cy + int(8 * s)
    coat_w = int(135 * s)
    draw.rounded_rectangle(
        [cx - coat_w, coat_top, cx + coat_w, coat_bot],
        radius=int(48 * s),
        fill=(248, 250, 252),
        outline=OUTLINE,
        width=6,
    )
    # Inner blue shirt V-neck + cute tie
    draw.polygon(
        [
            (cx - int(44 * s), coat_top),
            (cx + int(44 * s), coat_top),
            (cx, coat_top + int(95 * s)),
        ],
        fill=(37, 99, 235),
        outline=OUTLINE,
    )
    draw.polygon(
        [
            (cx - int(12 * s), coat_top + int(18 * s)),
            (cx + int(12 * s), coat_top + int(18 * s)),
            (cx + int(16 * s), coat_top + int(82 * s)),
            (cx, coat_top + int(102 * s)),
            (cx - int(16 * s), coat_top + int(82 * s)),
        ],
        fill=(250, 204, 21),
        outline=OUTLINE,
    )
    # Lab coat lapels
    draw.polygon(
        [
            (cx - int(44 * s), coat_top),
            (cx - int(74 * s), coat_top + int(34 * s)),
            (cx - int(18 * s), coat_top + int(96 * s)),
        ],
        fill=(226, 232, 240),
        outline=OUTLINE,
    )
    draw.polygon(
        [
            (cx + int(44 * s), coat_top),
            (cx + int(74 * s), coat_top + int(34 * s)),
            (cx + int(18 * s), coat_top + int(96 * s)),
        ],
        fill=(226, 232, 240),
        outline=OUTLINE,
    )
    # Pocket with colorful pens
    px = cx + int(42 * s)
    py = coat_top + int(108 * s)
    draw.rounded_rectangle([px, py, px + int(56 * s), py + int(54 * s)], radius=10, fill=(226, 232, 240), outline=OUTLINE, width=4)
    draw.line([(px + 14, py - 14), (px + 14, py + 4)], fill=(239, 68, 68), width=7)
    draw.line([(px + 30, py - 18), (px + 30, py + 4)], fill=(56, 189, 248), width=7)

    # --- Animated Left & Right Arms ---
    wave_ang = math.sin(t * 7.0) * 0.45
    # Left arm (character's right, viewer's left)
    l_shoulder = (cx - coat_w + int(12 * s), coat_top + int(52 * s))
    if mood in ("excited", "celebrate"):
        # Raised waving arm!
        l_hand = (
            l_shoulder[0] - int((85 + math.sin(t * 7.5) * 28) * s),
            l_shoulder[1] - int((95 + math.cos(t * 7.5) * 18) * s),
        )
    else:
        # Expressive gesturing arm
        l_hand = (
            l_shoulder[0] - int((78 + math.sin(t * 3.8) * 16) * s),
            l_shoulder[1] + int((35 + math.cos(t * 3.8) * 20) * s),
        )
    draw.line([l_shoulder, l_hand], fill=OUTLINE, width=int(42 * s))
    draw.line([l_shoulder, l_hand], fill=(248, 250, 252), width=int(30 * s))
    draw.ellipse([l_hand[0] - int(24 * s), l_hand[1] - int(24 * s), l_hand[0] + int(24 * s), l_hand[1] + int(24 * s)], fill=(255, 218, 185), outline=OUTLINE, width=5)

    # Right arm (viewer's right) — holds bubbling mini flask or waves
    r_shoulder = (cx + coat_w - int(12 * s), coat_top + int(52 * s))
    if mood == "celebrate":
        r_hand = (
            r_shoulder[0] + int((85 + math.cos(t * 7.5) * 24) * s),
            r_shoulder[1] - int((95 + math.sin(t * 7.5) * 18) * s),
        )
    else:
        r_hand = (
            r_shoulder[0] + int((86 + math.sin(t * 4.0) * 14) * s),
            r_shoulder[1] - int((25 + math.cos(t * 4.0) * 14) * s),
        )
    draw.line([r_shoulder, r_hand], fill=OUTLINE, width=int(42 * s))
    draw.line([r_shoulder, r_hand], fill=(248, 250, 252), width=int(30 * s))
    draw.ellipse([r_hand[0] - int(24 * s), r_hand[1] - int(24 * s), r_hand[0] + int(24 * s), r_hand[1] + int(24 * s)], fill=(255, 218, 185), outline=OUTLINE, width=5)

    # Mini bubbling test tube in right hand when explaining/experimenting
    if mood in ("explain", "experiment"):
        fx, fy = r_hand[0] + int(6 * s), r_hand[1] - int(32 * s)
        draw.rounded_rectangle([fx - 18, fy - 58, fx + 18, fy + 26], radius=16, fill=(224, 247, 255), outline=OUTLINE, width=4)
        draw.rounded_rectangle([fx - 13, fy - 12, fx + 13, fy + 21], radius=11, fill=pal["liquid"])
        b_phase = (t * 1.4) % 1.0
        draw.ellipse([fx - 7, fy - 64 - int(b_phase * 42), fx + 7, fy - 50 - int(b_phase * 42)], fill=pal["accent2"], outline=OUTLINE, width=2)

    # --- Head ---
    head_r = int(124 * s)
    head_y = coat_top - int(102 * s) + int(math.sin(t * 4.2 + 0.5) * 4 * s)

    # Ears
    draw.ellipse([cx - head_r - int(18 * s), head_y - int(16 * s), cx - head_r + int(22 * s), head_y + int(32 * s)], fill=(255, 206, 172), outline=OUTLINE, width=5)
    draw.ellipse([cx + head_r - int(22 * s), head_y - int(16 * s), cx + head_r + int(18 * s), head_y + int(32 * s)], fill=(255, 206, 172), outline=OUTLINE, width=5)

    # Face circle
    draw.ellipse([cx - head_r, head_y - head_r, cx + head_r, head_y + head_r], fill=(255, 222, 194), outline=OUTLINE, width=6)

    # Cute cartoon hair on top
    hair_color = (30, 41, 59)
    draw.chord([cx - head_r - 6, head_y - head_r - 12, cx + head_r + 6, head_y + int(12 * s)], start=185, end=355, fill=hair_color, outline=OUTLINE, width=6)
    # Stylish cartoon hair tufts
    tufts = [
        (cx - int(55 * s), head_y - head_r - int(18 * s), int(46 * s)),
        (cx, head_y - head_r - int(32 * s), int(54 * s)),
        (cx + int(56 * s), head_y - head_r - int(16 * s), int(44 * s)),
    ]
    for tx, ty, tr in tufts:
        draw.ellipse([tx - tr, ty - tr // 2, tx + tr, ty + tr], fill=hair_color, outline=OUTLINE, width=5)

    # Blue safety goggles resting on forehead (iconic scientist look!)
    gy = head_y - int(66 * s)
    draw.line([(cx - head_r + 4, gy), (cx + head_r - 4, gy)], fill=(37, 99, 235), width=int(18 * s))
    for side in (-1, 1):
        gx = cx + side * int(46 * s)
        draw.rounded_rectangle([gx - int(38 * s), gy - int(28 * s), gx + int(38 * s), gy + int(28 * s)], radius=18, fill=(125, 211, 252), outline=OUTLINE, width=5)
        draw.line([(gx - int(20 * s), gy - int(12 * s)), (gx - int(4 * s), gy + int(12 * s))], fill=(255, 255, 255), width=6)

    # --- Eyes (with natural blinking every ~2.8s) ---
    blink_cycle = t % 2.8
    is_blinking = blink_cycle > 2.66
    eye_y = head_y + int(4 * s)
    for side in (-1, 1):
        ex = cx + side * int(44 * s)
        if is_blinking:
            draw.arc([ex - int(24 * s), eye_y - int(8 * s), ex + int(24 * s), eye_y + int(18 * s)], start=195, end=345, fill=OUTLINE, width=6)
        else:
            # Big expressive anime/cartoon eyes
            draw.ellipse([ex - int(25 * s), eye_y - int(28 * s), ex + int(25 * s), eye_y + int(28 * s)], fill=(255, 255, 255), outline=OUTLINE, width=5)
            pupil_dx = int(math.sin(t * 1.4) * 5 * s)
            draw.ellipse([ex - int(14 * s) + pupil_dx, eye_y - int(16 * s), ex + int(14 * s) + pupil_dx, eye_y + int(16 * s)], fill=OUTLINE)
            # Shiny eye catchlights
            draw.ellipse([ex - int(9 * s) + pupil_dx, eye_y - int(12 * s), ex - int(1 * s) + pupil_dx, eye_y - int(4 * s)], fill=(255, 255, 255))
            draw.ellipse([ex + int(3 * s) + pupil_dx, eye_y + int(3 * s), ex + int(8 * s) + pupil_dx, eye_y + int(8 * s)], fill=(255, 255, 255))

    # Cute rosy cheeks
    draw.ellipse([cx - int(86 * s), head_y + int(24 * s), cx - int(52 * s), head_y + int(44 * s)], fill=(253, 164, 175))
    draw.ellipse([cx + int(52 * s), head_y + int(24 * s), cx + int(86 * s), head_y + int(44 * s)], fill=(253, 164, 175))

    # --- Lip-synced Animated Mouth ---
    my = head_y + int(56 * s)
    if mouth_open > 0.22:
        mh = int((12 + mouth_open * 24) * s)
        mw = int((26 + mouth_open * 12) * s)
        draw.rounded_rectangle([cx - mw, my - mh // 2, cx + mw, my + mh], radius=int(18 * s), fill=(159, 18, 57), outline=OUTLINE, width=5)
        # Cute tongue & teeth
        draw.rectangle([cx - mw + 8, my - mh // 2 + 3, cx + mw - 8, my - mh // 2 + 12], fill=(255, 255, 255))
        draw.ellipse([cx - mw // 2, my + 2, cx + mw // 2, my + mh - 3], fill=(251, 113, 133))
    else:
        # Friendly cartoon smile
        draw.arc([cx - int(28 * s), my - int(12 * s), cx + int(28 * s), my + int(20 * s)], start=15, end=165, fill=OUTLINE, width=6)

    # Mood comic icon next to head
    if mood == "excited":
        bx, by = cx + head_r + int(48 * s), head_y - int(72 * s) + int(math.sin(t * 6.0) * 8 * s)
        draw.ellipse([bx - 36, by - 36, bx + 36, by + 36], fill=(250, 204, 21), outline=OUTLINE, width=5)
        draw.rectangle([bx - 6, by - 20, bx + 6, by + 4], fill=OUTLINE)
        draw.ellipse([bx - 7, by + 11, bx + 7, by + 25], fill=OUTLINE)
    elif mood == "celebrate":
        _draw_sparkle(draw, cx - head_r - int(45 * s), head_y - int(60 * s), int((24 + 8 * math.sin(t * 7.0)) * s), (250, 204, 21))
        _draw_sparkle(draw, cx + head_r + int(45 * s), head_y - int(75 * s), int((28 + 8 * math.cos(t * 7.0)) * s), (52, 211, 153))


def render_cartoon_scene_clip(
    output_mp4: Path,
    audio_path: Path,
    duration_sec: float,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 24,
    topic_text: str = "",
    scene_index: int = 0,
    total_scenes: int = 4,
    overlay_png: Optional[Path] = None,
    add_bottom_scrim: bool = True,
    pad_audio_sec: float = 0.0,
    ffmpeg_bin: str = "ffmpeg",
) -> Path:
    """Render satu klip MP4 kartun 2D beranimasi penuh langsung via pipe ke FFmpeg (cepat & hemat RAM)."""
    mood = detect_scene_mood(scene_index, total_scenes)
    theme = detect_cartoon_theme(topic_text, mood=mood)
    pal = _theme_palette(theme)
    is_vertical = height > width

    num_frames = max(fps, int(round(duration_sec * fps)))
    envelope = compute_audio_envelope(audio_path, num_frames, fps)
    backdrop = _build_static_backdrop(width, height, theme)

    # Pre-load optional transparent overlay (e.g., DMK brand pill + headline + CTA bar)
    overlay_img: Optional[Image.Image] = None
    if overlay_png and overlay_png.exists():
        overlay_img = Image.open(overlay_png).convert("RGBA")
        if overlay_img.size != (width, height):
            overlay_img = overlay_img.resize((width, height), Image.Resampling.LANCZOS)

    # Optional subtle bottom gradient scrim for TikTok ASS captions
    scrim_img: Optional[Image.Image] = None
    if add_bottom_scrim and overlay_img is None:
        scrim_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim_img)
        grad_start = int(height * 0.64)
        for y in range(grad_start, height):
            alpha = int(175 * ((y - grad_start) / max(1, height - grad_start)))
            sd.line([(0, y), (width, y)], fill=(8, 15, 32, alpha))

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    af_parts = []
    if pad_audio_sec > 0.0:
        af_parts.append(f"apad=pad_dur={pad_audio_sec:.2f}")
    af_parts.append("aresample=44100")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-i",
        str(audio_path),
        "-af",
        ",".join(af_parts),
        "-t",
        f"{duration_sec:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-b:a",
        "128k",
        str(output_mp4),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for f in range(num_frames):
            t = f / float(fps)
            frame = backdrop.copy()
            draw = ImageDraw.Draw(frame)

            # Animated floating background chemistry bubbles/particles for lively cartoon feel
            for bp_i in range(6):
                b_phase = (t * 0.28 + bp_i * 0.17) % 1.0
                bx = int(width * (0.08 + bp_i * 0.17)) + int(math.sin(t * 1.8 + bp_i * 1.3) * 22)
                by = int(height * (0.85 - b_phase * 0.78))
                br = 10 + (bp_i % 3) * 6
                draw.ellipse([bx - br, by - br, bx + br, by + br], outline=(255, 255, 255), width=2)

            # Twinkling background sparkles
            for sp_i in range(5):
                sx = int(width * (0.12 + sp_i * 0.19))
                sy = int(height * (0.18 + (sp_i % 2) * 0.12)) + int(math.sin(t * 2.5 + sp_i) * 14)
                sz = int(10 + 10 * (0.5 + 0.5 * math.sin(t * 4.5 + sp_i * 1.3)))
                _draw_sparkle(draw, sx, sy, sz, (254, 240, 138))

            if is_vertical:
                # Vertical 1080x1920: Hero prop on upper stage, Prof. Kimi standing on desk at center-lower
                _draw_animated_hero_prop(draw, width // 2, int(height * 0.29), 0.95, t, theme, pal)
                _draw_prof_kimi_mascot(draw, width // 2, int(height * 0.69), 1.0, t, envelope[f], mood, pal)
            else:
                # Horizontal 16:9 (1280x720 or 1920x1080): scale proportionally to height, keep clear of left headline
                h_scale = (height / 1080.0) * 0.85
                _draw_animated_hero_prop(draw, int(width * 0.30), int(height * 0.35), h_scale, t, theme, pal)
                _draw_prof_kimi_mascot(draw, int(width * 0.78), int(height * 0.69), h_scale * 0.94, t, envelope[f], mood, pal)

            if scrim_img is not None:
                frame.paste(scrim_img, (0, 0), scrim_img)
            if overlay_img is not None:
                frame.paste(overlay_img, (0, 0), overlay_img)

            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()

    stderr_bytes = proc.stderr.read() if proc.stderr else b""
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f"FFmpeg cartoon render gagal (code {ret}): {stderr_bytes.decode('utf-8', errors='ignore')[-800:]}")

    logger.info("Scene kartun %d selesai dirender (tema=%s, mood=%s, %d frame).", scene_index + 1, theme, mood, num_frames)
    return output_mp4


def _load_thumb_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def _wrap_thumb_lines(text: str, max_chars: int, max_lines: int = 3) -> list[str]:
    clean = text.replace("|", " ").strip()
    words = clean.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) > max_chars and cur:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
        else:
            cur = cand
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines[:max_lines]


def render_cartoon_thumbnail(
    output_path: Path,
    title: str,
    *,
    aspect_ratio: str = "16:9",
    badge_text: str = "FAKTA KIMIA SERU!",
    subtitle_text: str = "PT DWI MANDIRI KIMIA • PROF. KIMI",
) -> Path:
    """Buat thumbnail YouTube/Shorts/Reels bergaya kartun mencolok, kontras tinggi, & menarik klik."""
    is_vertical = aspect_ratio == "9:16"
    width, height = (1080, 1920) if is_vertical else (1280, 720)
    theme = detect_cartoon_theme(title)
    pal = _theme_palette(theme)

    img = _build_static_backdrop(width, height, theme).convert("RGBA")

    # 1. Comic radial sunburst rays behind the focal area for high-CTR visual punch
    rays = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    ray_cx = int(width * (0.50 if is_vertical else 0.74))
    ray_cy = int(height * (0.52 if is_vertical else 0.50))
    radius = int(max(width, height) * 1.15)
    num_rays = 16
    for i in range(num_rays):
        if i % 2 != 0:
            continue
        a1 = (2.0 * math.pi * i) / num_rays
        a2 = (2.0 * math.pi * (i + 0.65)) / num_rays
        pts = [
            (ray_cx, ray_cy),
            (ray_cx + int(math.cos(a1) * radius), ray_cy + int(math.sin(a1) * radius)),
            (ray_cx + int(math.cos(a2) * radius), ray_cy + int(math.sin(a2) * radius)),
        ]
        rd.polygon(pts, fill=(255, 255, 255, 26))
    img = Image.alpha_composite(img, rays).convert("RGB")
    draw = ImageDraw.Draw(img)

    # 2. Draw Hero Cartoon Prop + Large Expressive Prof. Kimi Mascot
    if is_vertical:
        _draw_animated_hero_prop(draw, width // 2, int(height * 0.27), 1.05, 0.4, theme, pal)
        _draw_prof_kimi_mascot(draw, width // 2, int(height * 0.69), 1.15, 0.35, 0.75, "excited", pal)
    else:
        _draw_animated_hero_prop(draw, int(width * 0.85), int(height * 0.25), 0.56, 0.4, theme, pal)
        _draw_prof_kimi_mascot(draw, int(width * 0.74), int(height * 0.80), 0.92, 0.35, 0.75, "excited", pal)

    # 3. Sparkles around mascot
    _draw_sparkle(draw, int(width * 0.56), int(height * 0.16), 24, (250, 204, 21))
    _draw_sparkle(draw, int(width * 0.93), int(height * 0.44), 20, (250, 204, 21))

    # 4. Dark translucent panel behind headline so text pops with 100% contrast
    panel = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    if is_vertical:
        pd.rounded_rectangle(
            [48, int(height * 0.72), width - 48, height - 90],
            radius=40,
            fill=(10, 18, 38, 225),
            outline=(250, 204, 21, 255),
            width=6,
        )
    else:
        # Left dark gradient vignette for bold YouTube 16:9 headline
        for x in range(int(width * 0.64)):
            alpha = int(210 * (1.0 - (x / max(1, width * 0.64)) ** 1.6))
            pd.line([(x, 0), (x, height)], fill=(8, 15, 34, alpha))
    img.paste(panel, (0, 0), panel)
    draw = ImageDraw.Draw(img)

    # 5. Vibrant Top Badge Pill
    badge_font = _load_thumb_font(int(width * (0.036 if is_vertical else 0.025)))
    bx = 76 if is_vertical else 52
    by = 110 if is_vertical else 44
    b_box = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw = (b_box[2] - b_box[0]) + 46
    bh = (b_box[3] - b_box[1]) + 24
    draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=bh // 2, fill=(239, 68, 68), outline=(255, 255, 255), width=4)
    draw.text((bx + 23, by + 9), badge_text, fill=(255, 255, 255), font=badge_font)

    # 6. Giant Click-Worthy Outlined Headline
    head_font = _load_thumb_font(int(width * (0.072 if is_vertical else 0.056)))
    lines = _wrap_thumb_lines(title.upper(), max_chars=17 if is_vertical else 18, max_lines=3)
    hx = 82 if is_vertical else 52
    hy = int(height * 0.745) if is_vertical else 142
    step_y = int(width * (0.088 if is_vertical else 0.070))

    for i, line in enumerate(lines):
        fill_color = (250, 204, 21) if i == 0 else (255, 255, 255)
        # Drop shadow + thick dark comic stroke
        draw.text((hx + 5, hy + 6), line, fill=(10, 15, 28), font=head_font)
        draw.text(
            (hx, hy),
            line,
            fill=fill_color,
            font=head_font,
            stroke_width=8,
            stroke_fill=(15, 23, 42),
        )
        hy += step_y

    # 7. Crisp Bottom Brand Strip
    sub_font = _load_thumb_font(int(width * (0.028 if is_vertical else 0.021)))
    sy = height - 148 if is_vertical else height - 76
    s_box = draw.textbbox((0, 0), subtitle_text, font=sub_font)
    sw = (s_box[2] - s_box[0]) + 36
    sh = (s_box[3] - s_box[1]) + 20
    draw.rounded_rectangle([hx, sy, hx + sw, sy + sh], radius=14, fill=(2, 132, 199), outline=(255, 255, 255), width=3)
    draw.text((hx + 18, sy + 8), subtitle_text, fill=(255, 255, 255), font=sub_font)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")
    return output_path
