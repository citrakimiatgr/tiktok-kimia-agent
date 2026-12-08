from __future__ import annotations

import asyncio
import base64
import logging
import subprocess
import time
import wave
from pathlib import Path

from google import genai
from PIL import Image, ImageDraw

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

    @property
    def client(self) -> genai.Client:
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    @property
    def tts_client(self) -> genai.Client:
        if self._tts_client is None:
            self._tts_client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options={"api_version": "v1beta"},
            )
        return self._tts_client

    def generate_scene_image(self, scene: ScenePlan, output_path: Path) -> Path:
        prompt = f"{scene.image_prompt.strip()}{VISUAL_STYLE_SUFFIX}"
        models_to_try = list(
            dict.fromkeys(
                [
                    self.settings.gemini_image_model,
                    "gemini-3.1-flash-lite-image",
                    "gemini-3-pro-image",
                ]
            )
        )
        last_exc: Exception | None = None

        for model_name in models_to_try:
            logger.info("Generate gambar scene %d dengan %s...", scene.scene_number, model_name)

            def _call(m: str = model_name):
                interaction = self.client.interactions.create(
                    model=m,
                    input=prompt,
                    response_format={
                        "type": "image",
                        "aspect_ratio": "9:16",
                        "image_size": "1K",
                    },
                )
                if not interaction.output_image or not interaction.output_image.data:
                    raise RuntimeError(f"Scene {scene.scene_number}: {m} tidak mengembalikan output_image.")
                return base64.b64decode(interaction.output_image.data)

            try:
                image_bytes = _retry(_call, attempts=2, base_delay=2.0)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(image_bytes)
                return output_path
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Image model %s gagal (%s), mencoba fallback...", model_name, exc)

        assert last_exc is not None
        raise last_exc

    def generate_scene_audio_gemini(
        self, scene: ScenePlan, output_path: Path
    ) -> tuple[Path, float, list[dict[str, float | str]]]:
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

            def _call(m: str = model_name):
                interaction = self.tts_client.interactions.create(
                    model=m,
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
                    raise RuntimeError(f"Scene {scene.scene_number}: {m} tidak mengembalikan output_audio.")
                return base64.b64decode(interaction.output_audio.data)

            try:
                wav_bytes = _retry(_call, attempts=2, base_delay=2.0)
                wav_path = output_path.with_suffix(".wav")
                wav_path.parent.mkdir(parents=True, exist_ok=True)
                wav_path.write_bytes(wav_bytes)

                duration = measure_audio_duration(wav_path)
                timings = estimate_word_timings(scene.narration, duration)
                return wav_path, duration, timings
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Gemini TTS %s gagal (%s), mencoba fallback...", model_name, exc)

        logger.warning("Semua Gemini TTS sibuk/gagal (%s). Beralih otomatis ke Edge-TTS Bahasa Indonesia.", last_exc)
        return self.generate_scene_audio_edge(scene, output_path)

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

        async def _synthesize() -> list[dict[str, float | str]]:
            communicate = edge_tts.Communicate(
                text=scene.narration,
                voice=self.settings.edge_tts_voice,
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

        word_timings = asyncio.run(_synthesize())
        duration = measure_audio_duration(mp3_path)
        if not word_timings:
            word_timings = estimate_word_timings(scene.narration, duration)
        return mp3_path, duration, word_timings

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
                if self.settings.tts_provider == "edge":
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
    def _create_placeholder_image(scene: ScenePlan, output_path: Path) -> None:
        palettes = [
            ((15, 32, 65), (0, 180, 216)),
            ((35, 18, 68), (157, 78, 221)),
            ((14, 58, 52), (46, 196, 182)),
            ((65, 22, 32), (247, 127, 0)),
        ]
        c1, c2 = palettes[(scene.scene_number - 1) % len(palettes)]
        width, height = 768, 1376
        img = Image.new("RGB", (width, height))
        draw = ImageDraw.Draw(img)
        for y in range(height):
            t = y / float(height - 1)
            r = int(c1[0] * (1 - t) + c2[0] * t)
            g = int(c1[1] * (1 - t) + c2[1] * t)
            b = int(c1[2] * (1 - t) + c2[2] * t)
            draw.line([(0, y), (width, y)], fill=(r, g, b))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG")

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
