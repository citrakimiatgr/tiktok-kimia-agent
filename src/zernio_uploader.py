from __future__ import annotations

import logging
from pathlib import Path

import requests

from .config import Settings

logger = logging.getLogger(__name__)

ZERNIO_API_BASE = "https://zernio.com/api/v1"


class ZernioTikTokUploader:
    """Auto-publish video MP4 langsung ke profil PUBLIK TikTok melalui Zernio API v1."""

    def __init__(self, settings: Settings, timeout_sec: int = 120) -> None:
        self.settings = settings
        self.timeout_sec = timeout_sec

    def _headers(self) -> dict[str, str]:
        if not self.settings.zernio_api_key:
            raise ValueError("ZERNIO_API_KEY belum diisi.")
        return {
            "Authorization": f"Bearer {self.settings.zernio_api_key}",
            "Content-Type": "application/json",
        }

    def resolve_tiktok_account_id(self) -> str:
        """Menggunakan ZERNIO_TIKTOK_ACCOUNT_ID atau otomatis mendeteksi akun TikTok pertama di Zernio."""
        if self.settings.zernio_tiktok_account_id:
            return self.settings.zernio_tiktok_account_id

        logger.info("Mencari akun TikTok yang terhubung di Zernio...")
        resp = requests.get(
            f"{ZERNIO_API_BASE}/accounts",
            headers=self._headers(),
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        payload = resp.json()

        accounts = payload if isinstance(payload, list) else payload.get("accounts", payload.get("data", []))
        for acc in accounts:
            if str(acc.get("platform", "")).lower() == "tiktok":
                acc_id = acc.get("_id") or acc.get("id") or acc.get("accountId")
                if acc_id:
                    logger.info("Menemukan akun TikTok Zernio: %s (%s)", acc.get("username", ""), acc_id)
                    return str(acc_id)

        raise RuntimeError(
            "Belum ada akun TikTok yang terhubung di Zernio. Hubungkan akun TikTok Anda di dashboard Zernio terlebih dahulu."
        )

    def _upload_media_file(self, video_path: Path) -> str:
        """Step 1 & 2: Ambil presigned URL dari Zernio lalu PUT binary MP4 ke object storage."""
        logger.info("Meminta presigned upload URL dari Zernio untuk %s...", video_path.name)
        presign_resp = requests.post(
            f"{ZERNIO_API_BASE}/media/presign",
            headers=self._headers(),
            json={
                "filename": video_path.name,
                "contentType": "video/mp4",
            },
            timeout=self.timeout_sec,
        )
        presign_resp.raise_for_status()
        presign_data = presign_resp.json()
        upload_url = presign_data.get("uploadUrl")
        public_url = presign_data.get("publicUrl")
        if not upload_url or not public_url:
            raise RuntimeError(f"Respons presign Zernio tidak lengkap: {presign_data}")

        video_bytes = video_path.read_bytes()
        logger.info("Mengunggah %d byte MP4 ke Zernio storage...", len(video_bytes))
        put_resp = requests.put(
            upload_url,
            headers={"Content-Type": "video/mp4"},
            data=video_bytes,
            timeout=max(self.timeout_sec, 180),
        )
        put_resp.raise_for_status()
        return str(public_url)

    def publish_video(self, video_path: Path, caption: str) -> dict[str, str | int]:
        """Step 3: Publish langsung video + caption ke profil Publik TikTok via Zernio."""
        if not video_path.exists():
            raise FileNotFoundError(f"File video tidak ditemukan: {video_path}")

        account_id = self.resolve_tiktok_account_id()
        public_url = self._upload_media_file(video_path)

        privacy = self.settings.tiktok_privacy_level or "PUBLIC_TO_EVERYONE"
        logger.info("Mempublikasikan video ke TikTok via Zernio (account=%s, privacy=%s)...", account_id, privacy)

        post_resp = requests.post(
            f"{ZERNIO_API_BASE}/posts",
            headers=self._headers(),
            json={
                "content": caption.strip()[:2200],
                "mediaItems": [
                    {
                        "type": "video",
                        "url": public_url,
                    }
                ],
                "platforms": [
                    {
                        "platform": "tiktok",
                        "accountId": account_id,
                    }
                ],
                "publishNow": True,
                "tiktokSettings": {
                    "privacy_level": privacy,
                    "allow_comment": True,
                    "allow_duet": True,
                    "allow_stitch": True,
                    "video_cover_timestamp_ms": 600,
                    "content_preview_confirmed": True,
                    "express_consent_given": True,
                },
            },
            timeout=self.timeout_sec,
        )
        if post_resp.status_code >= 400:
            raise RuntimeError(f"Zernio publish gagal (HTTP {post_resp.status_code}): {post_resp.text[:500]}")

        body = post_resp.json()
        post_obj = body.get("post", body.get("data", body))
        post_id = str(post_obj.get("_id") or post_obj.get("id") or "zernio_post")
        status = str(post_obj.get("status") or "published")

        return {
            "mode": "zernio_public",
            "publish_id": post_id,
            "status": status,
            "video_size": video_path.stat().st_size,
        }
