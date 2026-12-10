from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    # Directories
    project_root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    output_dir: Path = PROJECT_ROOT / "output"
    topic_seeds_path: Path = PROJECT_ROOT / "data" / "topic_seeds.json"
    history_path: Path = PROJECT_ROOT / "data" / "history.json"

    # Gemini API
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_text_model: str = os.getenv("GEMINI_TEXT_MODEL") or "gemini-3.5-flash-lite"
    gemini_image_model: str = os.getenv("GEMINI_IMAGE_MODEL") or "gemini-nano-banana-2.1"
    gemini_tts_model: str = os.getenv("GEMINI_TTS_MODEL") or "gemini-3.8-flash-lite-tts"

    # TTS & Visual Provider
    # Pilihan image_provider: "procedural" (gratis, instan, grafis molekul 9:16) atau "gemini" (butuh billing AI Studio)
    image_provider: str = (os.getenv("IMAGE_PROVIDER") or "procedural").strip().lower()
    tts_provider: str = (os.getenv("TTS_PROVIDER") or "edge").strip().lower()
    gemini_tts_voice: str = os.getenv("GEMINI_TTS_VOICE", "Puck")
    edge_tts_voice: str = os.getenv("EDGE_TTS_VOICE", "id-ID-ArdiNeural")

    # TikTok Content Posting API v2
    tiktok_client_key: str = os.getenv("TIKTOK_CLIENT_KEY", "")
    tiktok_client_secret: str = os.getenv("TIKTOK_CLIENT_SECRET", "")
    tiktok_redirect_uri: str = os.getenv("TIKTOK_REDIRECT_URI") or "http://localhost:8765/callback"
    tiktok_refresh_token: str = os.getenv("TIKTOK_REFRESH_TOKEN", "")
    tiktok_access_token: str = os.getenv("TIKTOK_ACCESS_TOKEN", "")
    # Pilihan: "zernio" (auto-publish PUBLIK via Zernio), "direct" (TikTok Direct Post), atau "inbox" (Draft)
    tiktok_upload_mode: str = (os.getenv("TIKTOK_UPLOAD_MODE") or "zernio").strip().lower()
    # Pilihan: PUBLIC_TO_EVERYONE, MUTUAL_FOLLOW_FRIENDS, FOLLOWER_OF_CREATOR, SELF_ONLY
    tiktok_privacy_level: str = (os.getenv("TIKTOK_PRIVACY_LEVEL") or "PUBLIC_TO_EVERYONE").strip().upper()

    # Zernio API (Auto-Publish Publik TikTok tanpa tunggu audit TikTok)
    zernio_api_key: str = os.getenv("ZERNIO_API_KEY", "")
    zernio_tiktok_account_id: str = os.getenv("ZERNIO_TIKTOK_ACCOUNT_ID", "")

    # Video specs (TikTok 9:16 vertical)
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30
    target_scenes: int = int(os.getenv("TARGET_SCENES") or "6")
    bgm_path: str = os.getenv("BGM_PATH", "")
    bgm_volume: float = float(os.getenv("BGM_VOLUME") or "0.10")

    def validate_for_generation(self) -> None:
        if not self.gemini_api_key:
            raise ValueError(
                "GEMINI_API_KEY belum diisi. Salin .env.example ke .env dan masukkan API key dari Google AI Studio."
            )

    def validate_for_tiktok_upload(self) -> None:
        if not self.tiktok_client_key or not self.tiktok_client_secret:
            raise ValueError("TIKTOK_CLIENT_KEY dan TIKTOK_CLIENT_SECRET wajib diisi untuk upload TikTok.")
        if not self.tiktok_refresh_token and not self.tiktok_access_token:
            raise ValueError(
                "TIKTOK_REFRESH_TOKEN belum diisi. Jalankan `python -m src.main --setup-tiktok-auth` terlebih dahulu."
            )


def load_settings() -> Settings:
    """Memuat ulang Settings dari environment saat runtime."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_text_model=os.getenv("GEMINI_TEXT_MODEL") or "gemini-3.5-flash-lite",
        gemini_image_model=os.getenv("GEMINI_IMAGE_MODEL") or "gemini-nano-banana-2.1",
        gemini_tts_model=os.getenv("GEMINI_TTS_MODEL") or "gemini-3.8-flash-lite-tts",
        image_provider=(os.getenv("IMAGE_PROVIDER") or "procedural").strip().lower(),
        tts_provider=(os.getenv("TTS_PROVIDER") or "edge").strip().lower(),
        gemini_tts_voice=os.getenv("GEMINI_TTS_VOICE") or "Puck",
        edge_tts_voice=os.getenv("EDGE_TTS_VOICE") or "id-ID-ArdiNeural",
        tiktok_client_key=os.getenv("TIKTOK_CLIENT_KEY", ""),
        tiktok_client_secret=os.getenv("TIKTOK_CLIENT_SECRET", ""),
        tiktok_redirect_uri=os.getenv("TIKTOK_REDIRECT_URI") or "http://localhost:8765/callback",
        tiktok_refresh_token=os.getenv("TIKTOK_REFRESH_TOKEN", ""),
        tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", ""),
        tiktok_upload_mode=(os.getenv("TIKTOK_UPLOAD_MODE") or "zernio").strip().lower(),
        tiktok_privacy_level=(os.getenv("TIKTOK_PRIVACY_LEVEL") or "PUBLIC_TO_EVERYONE").strip().upper(),
        zernio_api_key=os.getenv("ZERNIO_API_KEY", ""),
        zernio_tiktok_account_id=os.getenv("ZERNIO_TIKTOK_ACCOUNT_ID", ""),
        target_scenes=int(os.getenv("TARGET_SCENES") or "6"),
        bgm_path=os.getenv("BGM_PATH", ""),
        bgm_volume=float(os.getenv("BGM_VOLUME") or "0.10"),
    )
