from __future__ import annotations

import argparse
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings, load_settings
from .media_generator import MediaGenerator
from .models import ScenePlan, TopicCandidate, VideoScript
from .script_agent import ChemistryScriptAgent
from .tiktok_uploader import TikTokDraftUploader, run_interactive_oauth_setup
from .topic_manager import TopicManager
from .video_composer import VideoComposer
from .zernio_uploader import ZernioTikTokUploader

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tiktok-kimia-agent")


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].strip("-") or "kimia-video"


def _build_dry_run_script(candidate: TopicCandidate) -> VideoScript:
    return VideoScript(
        topic=candidate.topic,
        category=candidate.category,
        title=f"Fakta Kimia: {candidate.topic[:36]}",
        hook_summary="Pernah penasaran kenapa reaksi kimia sehari-hari ini terjadi?",
        scientific_concepts=["Reaksi kimia sehari-hari", "Struktur molekul"],
        scenes=[
            ScenePlan(
                scene_number=1,
                role="hook",
                narration="Pernah sadar tidak, hal sepele di dapur ini ternyata adalah reaksi kimia super cepat?",
                on_screen_title="FAKTA KIMIA",
                image_prompt="Vibrant 3D chemistry reaction glowing molecules in kitchen, vertical 9:16, no text",
                motion="zoom_in",
            ),
            ScenePlan(
                scene_number=2,
                role="explain",
                narration=f"Topik hari ini adalah {candidate.topic}. Rahasianya ada di perubahan struktur molekulnya.",
                on_screen_title="MEKANISME",
                image_prompt="Close up macro 3D molecular bonds rearranging with neon cyan light, vertical 9:16, no text",
                motion="pan_right",
            ),
            ScenePlan(
                scene_number=3,
                role="explain",
                narration="Saat suhu atau keasaman berubah, elektron langsung berpindah dan membentuk senyawa baru.",
                on_screen_title="PERPINDAHAN ELEKTRON",
                image_prompt="Glowing electron cloud transferring between colorful atoms, vertical 9:16, no text",
                motion="zoom_out",
            ),
            ScenePlan(
                scene_number=4,
                role="cta",
                narration="Keren banget kan ilmu kimia? Tulis di komentar fenomena kimia apa lagi yang mau dibahas!",
                on_screen_title="KOMEN DI BAWAH",
                image_prompt="Colorful glowing chemistry laboratory flasks pastel aesthetic, vertical 9:16, no text",
                motion="pan_left",
            ),
        ],
        caption=f"Ternyata ini rahasia kimia di balik {candidate.topic}! Kamu baru tahu atau sudah pernah dengar?",
        hashtags=["#kimia", "#faktaunik", "#sains", "#edukasi", "#kimiaseharihari"],
    )


def _write_github_step_summary(
    *,
    script: VideoScript,
    video_path: Path,
    upload_result: dict | None,
) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    if upload_result:
        mode = upload_result.get("mode")
        if mode == "zernio_public":
            mode_label = "Auto-Publish PUBLIK Langsung ke TikTok (via Zernio)"
        elif mode == "direct":
            mode_label = "Auto-Publish Langsung (TikTok Direct Post)"
        else:
            mode_label = "Terkirim ke TikTok Draft/Inbox"
        status_text = f"{mode_label} (`publish_id`: `{upload_result['publish_id']}`, status: `{upload_result['status']}`)"
    else:
        status_text = "Video selesai dibuat (upload TikTok dilewati)"
    lines = [
        f"## Video Kimia Harian Siap: {script.title}",
        "",
        f"- **Kategori:** `{script.category}`",
        f"- **Topik:** {script.topic}",
        f"- **File MP4:** `{video_path.name}`",
        f"- **Status TikTok:** {status_text}",
        "",
        "### Caption & Hashtag (Salin saat Publish dari Draft TikTok)",
        "```text",
        script.formatted_caption(),
        "```",
        "",
        "### Konsep Kimia Terverifikasi",
        *[f"- {concept}" for concept in script.scientific_concepts],
    ]
    with Path(summary_path).open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def run_daily_pipeline(
    settings: Settings,
    *,
    custom_topic: str | None = None,
    skip_upload: bool = False,
    dry_run: bool = False,
) -> Path:
    topic_mgr = TopicManager(settings.topic_seeds_path, settings.history_path)

    if not dry_run:
        settings.validate_for_generation()
        script_agent = ChemistryScriptAgent(settings)
        candidate, cat_idx = topic_mgr.pick_next_topic(
            custom_topic=custom_topic,
            brainstorm_fn=script_agent.brainstorm_fresh_topic,
        )
        script = script_agent.create_verified_script(candidate)
    else:
        logger.info("Mode --dry-run aktif: menggunakan naskah dan media placeholder tanpa memanggil API.")
        candidate, cat_idx = topic_mgr.pick_next_topic(custom_topic=custom_topic)
        script = _build_dry_run_script(candidate)

    date_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = _slugify(script.title)
    work_dir = settings.output_dir / f"{date_tag}_{slug}"
    work_dir.mkdir(parents=True, exist_ok=True)

    # Simpan metadata naskah & caption siap salin
    (work_dir / "script.json").write_text(
        json.dumps(script.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (work_dir / "caption.txt").write_text(script.formatted_caption() + "\n", encoding="utf-8")

    # Generate visual + voiceover
    media_gen = MediaGenerator(settings)
    scene_media = media_gen.generate_all_media(script, work_dir, dry_run=dry_run)

    # Rakit video MP4 9:16
    output_mp4 = work_dir / f"{date_tag}_{slug}.mp4"
    composer = VideoComposer(settings)
    composer.compose(scene_media, work_dir, output_mp4)

    # Upload ke TikTok Inbox / Draft
    upload_result: dict | None = None
    final_status = "dry_run" if dry_run else "generated_only"
    if not skip_upload and not dry_run:
        if settings.zernio_api_key and settings.tiktok_upload_mode in ("zernio", "direct", "auto"):
            zernio = ZernioTikTokUploader(settings)
            upload_result = zernio.publish_video(output_mp4, caption=script.formatted_caption())
            final_status = str(upload_result.get("status", "published"))
            logger.info("Video berhasil AUTO-PUBLISH PUBLIK ke TikTok via Zernio!")
        else:
            uploader = TikTokDraftUploader(settings)
            upload_result = uploader.upload_video(output_mp4, caption=script.formatted_caption())
            final_status = str(upload_result.get("status", "uploaded"))
            if upload_result.get("mode") == "direct":
                logger.info("Video berhasil AUTO-PUBLISH langsung ke profil TikTok via Direct Post!")
            else:
                logger.info(
                    "Video berhasil masuk ke TikTok Draft/Inbox! Buka notifikasi aplikasi TikTok Anda untuk 1-klik Publish."
                )
    else:
        logger.info("Upload TikTok dilewati. File video tersedia di: %s", output_mp4)

    if not dry_run:
        topic_mgr.record_video(
            category_index=cat_idx,
            topic=script.topic,
            category=script.category,
            title=script.title,
            caption=script.formatted_caption(),
            video_path=str(output_mp4.relative_to(settings.project_root).as_posix()),
            publish_id=str(upload_result["publish_id"]) if upload_result else None,
            status=final_status,
        )

    _write_github_step_summary(script=script, video_path=output_mp4, upload_result=upload_result)
    logger.info("=== SELESAI === Caption siap salin:\n%s", script.formatted_caption())
    return output_mp4


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AI Agent harian untuk membuat & upload video edukasi kimia TikTok bahasa Indonesia."
    )
    parser.add_argument(
        "--topic",
        type=str,
        default=None,
        help="Gunakan topik kimia kustom alih-alih rotasi otomatis harian.",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Buat video lengkap dengan Gemini API tetapi jangan upload ke TikTok dulu.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Uji coba pipeline & FFmpeg tanpa memanggil Gemini API atau TikTok API.",
    )
    parser.add_argument(
        "--setup-tiktok-auth",
        action="store_true",
        help="Jalankan wizard OAuth TikTok satu kali untuk mendapatkan TIKTOK_REFRESH_TOKEN.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = load_settings()

    if args.setup_tiktok_auth:
        run_interactive_oauth_setup(settings)
        return

    run_daily_pipeline(
        settings,
        custom_topic=args.topic,
        skip_upload=args.skip_upload,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
