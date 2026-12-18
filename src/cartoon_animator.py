from __future__ import annotations

import logging
import math
import struct
import subprocess
import wave
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

OUTLINE = (24, 34, 56)


def detect_cartoon_theme(text: str) -> str:
    """Pilih tema latar & properti kartun otomatis berdasarkan topik/narasi."""
    low = text.lower()
    if any(k in low for k in ("kolam", "kaporit", "pac", "renang", "lumut", "tawas", "klorin", "air jernih", "filter air")):
        return "pool"
    if any(k in low for k in ("sabun", "detergen", "laundry", "cuci", "busa", "texapon", "surfaktan", "pewangi", "shampo", "karbol", "pembersih", "slS".lower())):
        return "soap"
    if any(k in low for k in ("makanan", "dapur", "minuman", "soda kue", "citrun", "asam sitrat", "pengawet", "cuka", "garam", "kopi", "teh", "buah", "bawang", "roti", "gula")):
        return "food"
    if any(k in low for k in ("industri", "pabrik", "limbah", "pelarut", "hcl", "naoh", "soda api", "coating", "cat", "resin", "logam", "besi", "karat", "oli", "solvent")):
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

    if theme == "pool":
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
    theme = detect_cartoon_theme(topic_text)
    mood = detect_scene_mood(scene_index, total_scenes)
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
                # Horizontal 1920x1080: Hero prop on left-center, Prof. Kimi on right-center
                _draw_animated_hero_prop(draw, int(width * 0.30), int(height * 0.44), 1.0, t, theme, pal)
                _draw_prof_kimi_mascot(draw, int(width * 0.72), int(height * 0.76), 0.95, t, envelope[f], mood, pal)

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
