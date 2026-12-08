from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from .config import Settings
from .models import GeneratedSceneMedia

logger = logging.getLogger(__name__)

SCENE_PAD_SEC = 0.20


def _format_ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_sec = total_cs // 100
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour}:{minute:02d}:{sec:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape path untuk argumen filter `ass=` FFmpeg (lintas Windows & Linux)."""
    normalized = path.resolve().as_posix()
    normalized = normalized.replace(":", r"\:")
    normalized = normalized.replace("'", r"\'")
    return normalized


def build_ass_subtitles(
    scenes: list[GeneratedSceneMedia],
    output_ass_path: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    words_per_group: int = 3,
) -> Path:
    """Membuat file subtitle ASS gaya TikTok karaoke (highlight kuning) di zona aman TikTok."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,DejaVu Sans,68,&H00FFFFFF,&H0000E6FF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,90,170,460,1
Style: Badge,DejaVu Sans,46,&H00141414,&H00FFFFFF,&H0000E6FF,&H0000E6FF,-1,0,0,0,100,100,1,0,3,18,0,8,90,150,240,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    timeline_offset = 0.0

    for scene in scenes:
        scene_total = scene.duration_sec + SCENE_PAD_SEC

        # Badge judul singkat di area atas (aman dari header TikTok)
        if scene.on_screen_title.strip():
            badge_start = _format_ass_time(timeline_offset)
            badge_end = _format_ass_time(timeline_offset + scene_total)
            badge_text = _escape_ass_text(scene.on_screen_title.strip().upper())
            events.append(f"Dialogue: 1,{badge_start},{badge_end},Badge,,0,0,0,,{badge_text}")

        # Subtitle karaoke 3 kata per chunk dengan sorotan kata aktif warna kuning (#FFE600 -> &H00E6FF di BGR ASS)
        timings = scene.word_timings
        for idx in range(0, len(timings), words_per_group):
            group = timings[idx : idx + words_per_group]
            if not group:
                continue
            for active_i, active_word in enumerate(group):
                w_start = timeline_offset + float(active_word["start"])
                w_end = timeline_offset + float(active_word["end"])
                if w_end <= w_start:
                    w_end = w_start + 0.12

                styled_tokens: list[str] = []
                for j, item in enumerate(group):
                    token = _escape_ass_text(str(item["word"]).upper())
                    if j == active_i:
                        styled_tokens.append(r"{\c&H00E6FF&\fscx108\fscy108}" + token + r"{\c&HFFFFFF&\fscx100\fscy100}")
                    else:
                        styled_tokens.append(token)

                line_text = " ".join(styled_tokens)
                events.append(
                    f"Dialogue: 2,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Caption,,0,0,0,,{line_text}"
                )

        timeline_offset += scene_total

    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    output_ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return output_ass_path


def _ken_burns_filter(motion: str, frames: int, width: int, height: int, fps: int) -> str:
    """Filter zoompan halus (resolusi kerja 2x agar gerakan bebas jitter)."""
    work_w, work_h = width * 2, height * 2
    denom = max(frames - 1, 1)

    if motion == "zoom_out":
        z_expr = f"1.12-0.12*on/{denom}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_left":
        z_expr = "1.10"
        x_expr = f"(iw-iw/zoom)*(1-on/{denom})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.10"
        x_expr = f"(iw-iw/zoom)*(on/{denom})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # zoom_in default
        z_expr = f"1.0+0.12*on/{denom}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    return (
        f"scale={work_w}:{work_h}:force_original_aspect_ratio=increase,"
        f"crop={work_w}:{work_h},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
        "drawbox=x=0:y=ih*0.62:w=iw:h=ih*0.38:color=black@0.38:t=fill,"
        "format=yuv420p"
    )


class VideoComposer:
    """Merakit gambar, voiceover, subtitle ASS karaoke, dan BGM menjadi MP4 vertikal 1080x1920."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _run_ffmpeg(self, args: list[str]) -> None:
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
        logger.debug("Menjalankan FFmpeg: %s", " ".join(cmd))
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg gagal (code {result.returncode}): {result.stderr}")

    def compose(
        self,
        scenes: list[GeneratedSceneMedia],
        work_dir: Path,
        output_mp4_path: Path,
    ) -> Path:
        if not scenes:
            raise ValueError("Daftar scene kosong, tidak bisa merakit video.")

        clips_dir = work_dir / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        clip_paths: list[Path] = []

        w = self.settings.video_width
        h = self.settings.video_height
        fps = self.settings.video_fps

        # 1. Render tiap scene dengan efek Ken Burns & audio masing-masing
        for scene in scenes:
            duration = scene.duration_sec + SCENE_PAD_SEC
            frames = max(1, int(round(duration * fps)))
            clip_path = clips_dir / f"clip_{scene.scene_number:02d}.mp4"
            vf = _ken_burns_filter(scene.motion, frames, w, h, fps)

            logger.info("Merender scene %d (%.2f detik, gerak=%s)...", scene.scene_number, duration, scene.motion)
            self._run_ffmpeg(
                [
                    "-loop",
                    "1",
                    "-i",
                    scene.image_path,
                    "-i",
                    scene.audio_path,
                    "-vf",
                    vf,
                    "-af",
                    f"apad=pad_dur={SCENE_PAD_SEC:.2f},aresample=44100",
                    "-t",
                    f"{duration:.3f}",
                    "-r",
                    str(fps),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "medium",
                    "-crf",
                    "20",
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
                    str(clip_path),
                ]
            )
            clip_paths.append(clip_path)

        # 2. Gabungkan seluruh clip menjadi 1 video master tanpa subtitle dulu
        concat_list = clips_dir / "concat.txt"
        concat_lines = [f"file '{p.resolve().as_posix()}'" for p in clip_paths]
        concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        merged_path = clips_dir / "merged_no_sub.mp4"
        self._run_ffmpeg(
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(merged_path),
            ]
        )

        # 3. Buat subtitle ASS gaya karaoke TikTok
        ass_path = work_dir / "subtitles.ass"
        build_ass_subtitles(scenes, ass_path, width=w, height=h)
        escaped_ass = _escape_ffmpeg_filter_path(ass_path)

        # 4. Burn-in subtitle + opsional mix musik latar (BGM) + optimasi TikTok (+faststart)
        output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
        bgm_file = Path(self.settings.bgm_path) if self.settings.bgm_path else None

        if bgm_file and bgm_file.exists():
            logger.info("Menambahkan subtitle dan musik latar (%s)...", bgm_file.name)
            vol = max(0.02, min(0.35, self.settings.bgm_volume))
            self._run_ffmpeg(
                [
                    "-i",
                    str(merged_path),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(bgm_file),
                    "-filter_complex",
                    (
                        f"[0:v]ass='{escaped_ass}'[vout];"
                        f"[1:a]volume={vol:.2f}[bgm];"
                        "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                    ),
                    "-map",
                    "[vout]",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "libx264",
                    "-profile:v",
                    "high",
                    "-level",
                    "4.1",
                    "-preset",
                    "medium",
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-ar",
                    "44100",
                    "-b:a",
                    "128k",
                    "-movflags",
                    "+faststart",
                    str(output_mp4_path),
                ]
            )
        else:
            logger.info("Menambahkan subtitle karaoke ke video final...")
            self._run_ffmpeg(
                [
                    "-i",
                    str(merged_path),
                    "-vf",
                    f"ass='{escaped_ass}'",
                    "-c:v",
                    "libx264",
                    "-profile:v",
                    "high",
                    "-level",
                    "4.1",
                    "-preset",
                    "medium",
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(output_mp4_path),
                ]
            )

        logger.info("Video final selesai dirakit: %s", output_mp4_path)
        return output_mp4_path
