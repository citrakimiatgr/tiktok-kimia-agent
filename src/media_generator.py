from __future__ import annotations

import asyncio
import base64
import logging
import math
import subprocess
import time
import wave
from pathlib import Path

from google import genai
from PIL import Image, ImageDraw, ImageFilter

from .config import Settings
from .models import GeneratedSceneMedia, ScenePlan, VideoScript

logger = logging.getLogger(__name__)

VISUAL_STYLE_SUFFIX = (
    " Vertical 9:16 framing, modern vibrant 3D science illustration mixed with macro cinematic photography, "
    "dramatic studio lighting, rich colors, ultra sharp, clean composition suitable for TikTok educational video. "
    "Strictly NO text, NO letters, NO numbers, NO watermarks, NO labels inside the image."
)


def _retry(fn, attempts: int = 3, base_delay: float = 2.0):
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt == attempts:
                raise
            delay = base_delay * (2 ** (attempt - 1))
            logger.warning("Percobaan %d gagal (%s), mengulang dalam %.1f detik...", attempt, exc, delay)
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def measure_audio_duration(audio_path: Path) -> float:
    """Mengukur durasi audio secara akurat (wave stdlib untuk WAV, ffprobe untuk format lain)."""
    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate > 0:
                    return frames / float(rate)
        except wave.Error:
            pass

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


def estimate_word_timings(text: str, duration_sec: float) -> list[dict[str, float | str]]:
    """Menghitung estimasi timing tiap kata secara proporsional terhadap panjang kata & jeda tanda baca."""
    words = [w for w in text.strip().split() if w]
    if not words:
        return []

    weights: list[float] = []
    for word in words:
        base = max(len(word.strip(".,!?;:\"'()")), 2)
        pause_bonus = 2.2 if word[-1] in ".!?" else (1.1 if word[-1] in ",;:" else 0.0)
        weights.append(base + pause_bonus)

    total_weight = sum(weights)
    usable_duration = max(duration_sec - 0.10, 0.5)
    timings: list[dict[str, float | str]] = []
    cursor = 0.05

    for word, weight in zip(words, weights):
        span = usable_duration * (weight / total_weight)
        start = cursor
        end = min(duration_sec, start + span)
        timings.append({"word": word, "start": round(start, 3), "end": round(end, 3)})
        cursor = end

    return timings


class MediaGenerator:
    """Menghasilkan gambar vertikal 9:16 dan voiceover bahasa Indonesia untuk setiap scene."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: genai.Client | None = None
        self._tts_client: genai.Client | None = None
        self._image_quota_exhausted: bool = False
        self._tts_quota_exhausted: bool = False

    @property
    def client(self) -> genai.Client:
        if self._client is None:
            self._client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options={"timeout": 30000},
            )
        return self._client

    @property
    def tts_client(self) -> genai.Client:
        if self._tts_client is None:
            self._tts_client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options={"api_version": "v1beta", "timeout": 30000},
            )
        return self._tts_client

    @staticmethod
    def _is_quota_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(k in msg for k in ("429", "resource_exhausted", "too many requests", "quota", "billing"))

    def generate_scene_image(self, scene: ScenePlan, output_path: Path) -> Path:
        if self.settings.image_provider != "gemini" or self._image_quota_exhausted:
            logger.info("Membuat visual grafis molekul 9:16 untuk scene %d...", scene.scene_number)
            self._create_science_art_image(scene, output_path)
            return output_path

        prompt = f"{scene.image_prompt.strip()}{VISUAL_STYLE_SUFFIX}"
        models_to_try = list(
            dict.fromkeys(
                [
                    self.settings.gemini_image_model,
                    "gemini-3.1-flash-lite-image",
                ]
            )
        )

        for model_name in models_to_try:
            logger.info("Generate gambar scene %d dengan %s...", scene.scene_number, model_name)
            try:
                interaction = self.client.interactions.create(
                    model=model_name,
                    input=prompt,
                    response_format={
                        "type": "image",
                        "aspect_ratio": "9:16",
                        "image_size": "1K",
                    },
                )
                if not interaction.output_image or not interaction.output_image.data:
                    raise RuntimeError(f"Scene {scene.scene_number}: {model_name} tidak mengembalikan output_image.")
                image_bytes = base64.b64decode(interaction.output_image.data)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(image_bytes)
                return output_path
            except Exception as exc:  # noqa: BLE001
                logger.warning("Image model %s gagal (%s).", model_name, exc)
                if self._is_quota_error(exc):
                    self._image_quota_exhausted = True
                    logger.warning(
                        "Kuota Gemini Image Free Tier tidak tersedia (429). "
                        "Beralih ke generator visual grafis molekul 9:16."
                    )
                    break

        self._create_science_art_image(scene, output_path)
        return output_path

    def generate_scene_audio_gemini(
        self, scene: ScenePlan, output_path: Path
    ) -> tuple[Path, float, list[dict[str, float | str]]]:
        if self._tts_quota_exhausted:
            return self.generate_scene_audio_edge(scene, output_path)

        models_to_try = list(
            dict.fromkeys(
                [
                    self.settings.gemini_tts_model,
                    "gemini-3.8-flash-tts",
                ]
            )
        )
        last_exc: Exception | None = None

        for model_name in models_to_try:
            logger.info(
                "Generate voiceover scene %d dengan %s (voice=%s)...",
                scene.scene_number,
                model_name,
                self.settings.gemini_tts_voice,
            )
            try:
                interaction = self.tts_client.interactions.create(
                    model=model_name,
                    input=[
                        {
                            "type": "user_input",
                            "content": [
                                {
                                    "type": "text",
                                    "text": scene.narration,
                                    "annotations": [
                                        {
                                            "type": "speech_metadata",
                                            "style": (
                                                "energetic, friendly, articulate Indonesian science educator "
                                                "for short-form TikTok video, natural conversational intonation"
                                            ),
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    response_format={"type": "audio"},
                    generation_config={
                        "speech_config": [{"voice": self.settings.gemini_tts_voice}],
                    },
                )
                if not interaction.output_audio or not interaction.output_audio.data:
                    raise RuntimeError(f"Scene {scene.scene_number}: {model_name} tidak mengembalikan output_audio.")
                wav_bytes = base64.b64decode(interaction.output_audio.data)
                wav_path = output_path.with_suffix(".wav")
                wav_path.parent.mkdir(parents=True, exist_ok=True)
                wav_path.write_bytes(wav_bytes)

                duration = measure_audio_duration(wav_path)
                timings = estimate_word_timings(scene.narration, duration)
                return wav_path, duration, timings
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Gemini TTS %s gagal (%s).", model_name, exc)
                if self._is_quota_error(exc):
                    self._tts_quota_exhausted = True
                    break

        logger.warning("Beralih otomatis ke Edge-TTS Bahasa Indonesia (%s).", last_exc)
        return self.generate_scene_audio_edge(scene, output_path)

    def generate_scene_audio_gtts(
        self, scene: ScenePlan, output_path: Path
    ) -> tuple[Path, float, list[dict[str, float | str]]]:
        """Fallback TTS Bahasa Indonesia yang stabil 100% di IP datacenter VPS (gratis)."""
        from gtts import gTTS

        raw_mp3 = output_path.with_name(output_path.stem + "_raw.mp3")
        final_mp3 = output_path.with_suffix(".mp3")
        final_mp3.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Generate voiceover scene %d dengan gTTS Bahasa Indonesia...", scene.scene_number)

        def _call():
            tts = gTTS(text=scene.narration, lang="id", tld="co.id", slow=False)
            tts.save(str(raw_mp3))

        _retry(_call, attempts=3, base_delay=1.5)

        # Percepat halus 1.12x agar ritme bicara lebih energik untuk TikTok
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(raw_mp3),
                "-filter:a",
                "atempo=1.12",
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(final_mp3),
            ],
            check=True,
        )
        raw_mp3.unlink(missing_ok=True)

        duration = measure_audio_duration(final_mp3)
        timings = estimate_word_timings(scene.narration, duration)
        return final_mp3, duration, timings

    def generate_scene_audio_edge(
        self, scene: ScenePlan, output_path: Path
    ) -> tuple[Path, float, list[dict[str, float | str]]]:
        import edge_tts  # Lazy import so edge-tts is only needed when selected

        mp3_path = output_path.with_suffix(".mp3")
        mp3_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info(
            "Generate voiceover scene %d dengan Edge-TTS (%s)...",
            scene.scene_number,
            self.settings.edge_tts_voice,
        )

        async def _synthesize(voice_name: str) -> list[dict[str, float | str]]:
            communicate = edge_tts.Communicate(
                text=scene.narration,
                voice=voice_name,
                rate="+6%",
            )
            timings: list[dict[str, float | str]] = []
            with mp3_path.open("wb") as audio_file:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio_file.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        start_sec = chunk["offset"] / 10_000_000.0
                        dur_sec = chunk["duration"] / 10_000_000.0
                        timings.append(
                            {
                                "word": chunk["text"],
                                "start": round(start_sec, 3),
                                "end": round(start_sec + dur_sec, 3),
                            }
                        )
            return timings

        alt_voice = (
            "id-ID-GadisNeural"
            if self.settings.edge_tts_voice != "id-ID-GadisNeural"
            else "id-ID-ArdiNeural"
        )
        attempts = [
            (self.settings.edge_tts_voice, 0.0),
            (self.settings.edge_tts_voice, 2.5),
            (alt_voice, 3.0),
        ]
        last_exc: Exception | None = None
        for voice_name, delay_sec in attempts:
            if delay_sec > 0:
                time.sleep(delay_sec)
            try:
                word_timings = asyncio.run(_synthesize(voice_name))
                if mp3_path.exists() and mp3_path.stat().st_size > 100:
                    duration = measure_audio_duration(mp3_path)
                    if not word_timings:
                        word_timings = estimate_word_timings(scene.narration, duration)
                    return mp3_path, duration, word_timings
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Edge-TTS (%s) gagal sementara: %s", voice_name, exc)

        logger.warning("Semua percobaan Edge-TTS gagal (%s). Mencoba fallback gTTS / Gemini TTS...", last_exc)
        try:
            return self.generate_scene_audio_gtts(scene, output_path)
        except Exception as gtts_exc:  # noqa: BLE001
            logger.warning("gTTS fallback gagal (%s). Beralih ke Gemini TTS...", gtts_exc)
            return self.generate_scene_audio_gemini(scene, output_path)

    def generate_all_media(
        self, script: VideoScript, work_dir: Path, *, dry_run: bool = False
    ) -> list[GeneratedSceneMedia]:
        media_dir = work_dir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        results: list[GeneratedSceneMedia] = []

        for scene in script.scenes:
            prefix = f"scene_{scene.scene_number:02d}"
            img_path = media_dir / f"{prefix}.png"
            audio_base = media_dir / prefix

            if dry_run:
                self._create_placeholder_image(scene, img_path)
                audio_path, duration, timings = self._create_placeholder_audio(scene, audio_base)
            else:
                self.generate_scene_image(scene, img_path)
                if self.settings.tts_provider == "gtts":
                    audio_path, duration, timings = self.generate_scene_audio_gtts(scene, audio_base)
                elif self.settings.tts_provider == "edge":
                    audio_path, duration, timings = self.generate_scene_audio_edge(scene, audio_base)
                else:
                    audio_path, duration, timings = self.generate_scene_audio_gemini(scene, audio_base)

            results.append(
                GeneratedSceneMedia(
                    scene_number=scene.scene_number,
                    narration=scene.narration,
                    on_screen_title=scene.on_screen_title,
                    motion=scene.motion,
                    image_path=str(img_path),
                    audio_path=str(audio_path),
                    duration_sec=duration,
                    word_timings=timings,
                )
            )

        return results

    @staticmethod
    def _create_science_art_image(scene: ScenePlan, output_path: Path) -> None:
        """Generator visual grafis molekul & orbital kimia 9:16 (bebas kuota & tajam)."""
        palettes = [
            ((10, 20, 48), (0, 140, 190), (0, 238, 255), (255, 230, 0)),
            ((28, 12, 58), (123, 44, 191), (224, 170, 255), (0, 245, 212)),
            ((8, 42, 40), (16, 152, 130), (100, 255, 218), (255, 209, 102)),
            ((52, 16, 30), (190, 56, 72), (255, 183, 3), (251, 133, 0)),
            ((14, 28, 56), (37, 99, 235), (56, 189, 248), (163, 230, 53)),
            ((32, 18, 50), (192, 38, 211), (244, 114, 182), (250, 204, 21)),
        ]
        c_top, c_bot, accent1, accent2 = palettes[(scene.scene_number - 1) % len(palettes)]
        width, height = 1080, 1920

        img = Image.new("RGBA", (width, height))
        draw = ImageDraw.Draw(img)
        for y in range(height):
            t = y / float(height - 1)
            r = int(c_top[0] * (1 - t) + c_bot[0] * t)
            g = int(c_top[1] * (1 - t) + c_bot[1] * t)
            b = int(c_top[2] * (1 - t) + c_bot[2] * t)
            draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

        # Lapisan cahaya lembut (glow orbs)
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        cx, cy = width // 2, int(height * 0.44)
        gdraw.ellipse((cx - 340, cy - 340, cx + 340, cy + 340), fill=(*accent1, 65))
        gdraw.ellipse((cx - 180, cy - 220, cx + 260, cy + 220), fill=(*accent2, 55))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=85))
        img = Image.alpha_composite(img, glow)

        # Jaringan kisi heksagonal (cincin benzena) & struktur molekul di tengah
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        hex_r = 120
        for row in range(-2, 4):
            for col in range(-2, 4):
                hx = int(cx + col * hex_r * 1.5 + (scene.scene_number * 25) % 80)
                hy = int(cy + row * hex_r * math.sqrt(3) + (col % 2) * (hex_r * math.sqrt(3) / 2))
                pts = [
                    (hx + hex_r * math.cos(math.radians(60 * k)), hy + hex_r * math.sin(math.radians(60 * k)))
                    for k in range(6)
                ]
                odraw.polygon(pts, outline=(255, 255, 255, 36), width=3)

        # Cincin orbital elektron
        for idx, (rx, ry, ang) in enumerate([(330, 145, 25), (330, 145, -35), (270, 270, 0)]):
            pts = []
            for deg in range(0, 365, 5):
                rad = math.radians(deg)
                x0 = rx * math.cos(rad)
                y0 = ry * math.sin(rad)
                ar = math.radians(ang + scene.scene_number * 18)
                xr = cx + x0 * math.cos(ar) - y0 * math.sin(ar)
                yr = cy + x0 * math.sin(ar) + y0 * math.cos(ar)
                pts.append((xr, yr))
            odraw.line(pts, fill=(*accent1, 145 if idx < 2 else 95), width=5)

        # Molekul pusat & atom terikat
        atom_offsets = [
            (0, 0, 74, accent2),
            (-215, -130, 46, accent1),
            (220, -110, 52, (255, 255, 255)),
            (-165, 195, 42, (255, 255, 255)),
            (195, 180, 48, accent1),
        ]
        for dx, dy, _, _ in atom_offsets[1:]:
            odraw.line([(cx, cy), (cx + dx, cy + dy)], fill=(255, 255, 255, 185), width=10)
        for dx, dy, r_atom, color in atom_offsets:
            ax, ay = cx + dx, cy + dy
            odraw.ellipse((ax - r_atom, ay - r_atom, ax + r_atom, ay + r_atom), fill=(*color, 235), outline=(255, 255, 255, 240), width=5)
            # Highlight mengkilap pada bola atom
            odraw.ellipse((ax - r_atom * 0.55, ay - r_atom * 0.55, ax - r_atom * 0.1, ay - r_atom * 0.1), fill=(255, 255, 255, 190))

        img = Image.alpha_composite(img, overlay).convert("RGB")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG")

    @staticmethod
    def _create_placeholder_image(scene: ScenePlan, output_path: Path) -> None:
        MediaGenerator._create_science_art_image(scene, output_path)

    @staticmethod
    def _create_placeholder_audio(
        scene: ScenePlan, output_base: Path
    ) -> tuple[Path, float, list[dict[str, float | str]]]:
        wav_path = output_base.with_suffix(".wav")
        words = scene.narration.split()
        duration = max(2.5, min(6.5, len(words) * 0.32))
        sample_rate = 24000
        num_frames = int(sample_rate * duration)
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"\x00\x00" * num_frames)
        return wav_path, duration, estimate_word_timings(scene.narration, duration)
