from __future__ import annotations

import hashlib
import logging
import secrets
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

from .config import Settings

logger = logging.getLogger(__name__)

TIKTOK_AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TIKTOK_CREATOR_INFO_URL = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
TIKTOK_DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
TIKTOK_INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
TIKTOK_STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"

DEFAULT_CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB (aturan TikTok: 5 MB - 64 MB)


def calculate_chunks(video_size: int, preferred_chunk_size: int = DEFAULT_CHUNK_SIZE) -> tuple[int, list[tuple[int, int]]]:
    """Menghitung ukuran chunk & daftar (start_byte, end_byte) inklusif sesuai spesifikasi TikTok API v2.

    Aturan TikTok:
    - Jika video <= preferred_chunk_size (atau <= 5 MB): 1 chunk penuh.
    - Jika lebih besar: chunk terakhir menggabungkan sisa byte (< preferred_chunk_size),
      sehingga total_chunk_count = video_size // chunk_size dan tidak pernah ada chunk mini < 5 MB.
    """
    if video_size <= 0:
        raise ValueError("Ukuran file video harus lebih besar dari 0 byte.")

    if video_size <= preferred_chunk_size:
        return video_size, [(0, video_size - 1)]

    chunk_size = preferred_chunk_size
    total_chunks = video_size // chunk_size
    ranges: list[tuple[int, int]] = []

    for idx in range(total_chunks):
        start = idx * chunk_size
        end = (video_size - 1) if idx == total_chunks - 1 else (start + chunk_size - 1)
        ranges.append((start, end))

    return chunk_size, ranges


class TikTokDraftUploader:
    """Mengunggah video MP4 langsung ke TikTok Inbox/Draft via Content Posting API v2."""

    def __init__(self, settings: Settings, timeout_sec: int = 60) -> None:
        self.settings = settings
        self.timeout_sec = timeout_sec

    def refresh_access_token(self) -> tuple[str, str | None]:
        """Menukar refresh_token menjadi access_token baru yang aktif."""
        if not self.settings.tiktok_refresh_token:
            if self.settings.tiktok_access_token:
                logger.warning("Menggunakan TIKTOK_ACCESS_TOKEN langsung tanpa refresh_token.")
                return self.settings.tiktok_access_token, None
            raise ValueError("TIKTOK_REFRESH_TOKEN kosong.")

        logger.info("Memperbarui TikTok OAuth access token...")
        resp = requests.post(
            TIKTOK_TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_key": self.settings.tiktok_client_key,
                "client_secret": self.settings.tiktok_client_secret,
                "grant_type": "refresh_token",
                "refresh_token": self.settings.tiktok_refresh_token,
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        payload = resp.json()

        access_token = payload.get("access_token")
        if not access_token:
            raise RuntimeError(f"Gagal refresh token TikTok: {payload}")

        new_refresh = payload.get("refresh_token")
        if new_refresh and new_refresh != self.settings.tiktok_refresh_token:
            logger.warning(
                "TikTok merotasi refresh_token. Pastikan memperbarui TIKTOK_REFRESH_TOKEN jika token lama kedaluwarsa."
            )
        return access_token, new_refresh

    def _init_inbox_upload(
        self,
        access_token: str,
        video_size: int,
        chunk_size: int,
        total_chunk_count: int,
    ) -> tuple[str, str]:
        resp = requests.post(
            TIKTOK_INBOX_INIT_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": video_size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": total_chunk_count,
                }
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        body = resp.json()
        err = body.get("error", {})
        if err.get("code") not in (None, "", "ok"):
            raise RuntimeError(f"TikTok inbox init ditolak: {err}")

        data = body.get("data", {})
        publish_id = data.get("publish_id")
        upload_url = data.get("upload_url")
        if not publish_id or not upload_url:
            raise RuntimeError(f"Respons TikTok inbox init tidak lengkap: {body}")
        return publish_id, upload_url

    def _upload_chunks(
        self,
        video_path: Path,
        upload_url: str,
        video_size: int,
        ranges: list[tuple[int, int]],
    ) -> None:
        with video_path.open("rb") as f:
            for idx, (start, end) in enumerate(ranges, start=1):
                length = end - start + 1
                f.seek(start)
                chunk_data = f.read(length)
                logger.info(
                    "Mengunggah chunk %d/%d (bytes %d-%d/%d)...",
                    idx,
                    len(ranges),
                    start,
                    end,
                    video_size,
                )
                resp = requests.put(
                    upload_url,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Length": str(length),
                        "Content-Range": f"bytes {start}-{end}/{video_size}",
                    },
                    data=chunk_data,
                    timeout=max(self.timeout_sec, 120),
                )
                if resp.status_code not in (200, 201, 206):
                    raise RuntimeError(
                        f"Upload chunk {idx} gagal (HTTP {resp.status_code}): {resp.text[:300]}"
                    )

    def _poll_status(
        self, access_token: str, publish_id: str, max_wait_sec: int = 120, interval_sec: int = 5
    ) -> str:
        deadline = time.time() + max_wait_sec
        last_status = "PROCESSING_UPLOAD"

        while time.time() < deadline:
            resp = requests.post(
                TIKTOK_STATUS_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json; charset=UTF-8",
                },
                json={"publish_id": publish_id},
                timeout=self.timeout_sec,
            )
            resp.raise_for_status()
            body = resp.json()
            data = body.get("data", {})
            last_status = data.get("status", "UNKNOWN")
            logger.info("Status upload TikTok (%s): %s", publish_id, last_status)

            if last_status in ("SEND_TO_USER_INBOX", "PROCESSING_COMPLETE", "PUBLISH_COMPLETE"):
                return last_status
            if last_status == "FAILED":
                fail_reason = data.get("fail_reason", "unknown")
                raise RuntimeError(f"TikTok gagal memproses video: {fail_reason}")

            time.sleep(interval_sec)

        logger.warning("Polling selesai setelah %d detik dengan status terakhir: %s", max_wait_sec, last_status)
        return last_status

    def _query_creator_info(self, access_token: str) -> dict:
        """Memanggil creator_info/query (wajib sebelum Direct Post sesuai aturan TikTok API v2)."""
        resp = requests.post(
            TIKTOK_CREATOR_INFO_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        body = resp.json()
        err = body.get("error", {})
        if err.get("code") not in (None, "", "ok"):
            raise RuntimeError(f"TikTok creator_info gagal: {err}")
        return body.get("data", {})

    def _init_direct_post(
        self,
        access_token: str,
        *,
        caption: str,
        privacy_level: str,
        video_size: int,
        chunk_size: int,
        total_chunk_count: int,
    ) -> tuple[str, str]:
        creator = self._query_creator_info(access_token)
        allowed_privacy = creator.get("privacy_level_options", [])
        chosen_privacy = privacy_level
        if allowed_privacy and chosen_privacy not in allowed_privacy:
            chosen_privacy = "SELF_ONLY" if "SELF_ONLY" in allowed_privacy else allowed_privacy[0]
            logger.warning(
                "Privacy level %s tidak tersedia di creator_info (%s); menggunakan %s.",
                privacy_level,
                allowed_privacy,
                chosen_privacy,
            )

        resp = requests.post(
            TIKTOK_DIRECT_INIT_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "post_info": {
                    "title": caption.strip()[:2200],
                    "privacy_level": chosen_privacy,
                    "disable_duet": bool(creator.get("duet_disabled", False)),
                    "disable_comment": bool(creator.get("comment_disabled", False)),
                    "disable_stitch": bool(creator.get("stitch_disabled", False)),
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": video_size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": total_chunk_count,
                },
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        body = resp.json()
        err = body.get("error", {})
        if err.get("code") not in (None, "", "ok"):
            raise RuntimeError(f"TikTok Direct Post ditolak: {err}")

        data = body.get("data", {})
        publish_id = data.get("publish_id")
        upload_url = data.get("upload_url")
        if not publish_id or not upload_url:
            raise RuntimeError(f"Respons TikTok Direct Post init tidak lengkap: {body}")
        return publish_id, upload_url

    def upload_video_direct(self, video_path: Path, caption: str) -> dict[str, str | int]:
        """Auto-publish langsung ke profil TikTok via Direct Post API v2 (scope: video.publish)."""
        if not video_path.exists():
            raise FileNotFoundError(f"File video tidak ditemukan: {video_path}")

        self.settings.validate_for_tiktok_upload()
        video_size = video_path.stat().st_size
        chunk_size, ranges = calculate_chunks(video_size)

        access_token, _ = self.refresh_access_token()
        publish_id, upload_url = self._init_direct_post(
            access_token=access_token,
            caption=caption,
            privacy_level=self.settings.tiktok_privacy_level,
            video_size=video_size,
            chunk_size=chunk_size,
            total_chunk_count=len(ranges),
        )
        self._upload_chunks(video_path, upload_url, video_size, ranges)
        final_status = self._poll_status(access_token, publish_id)

        return {
            "mode": "direct",
            "publish_id": publish_id,
            "status": final_status,
            "video_size": video_size,
        }

    def upload_video(self, video_path: Path, caption: str = "") -> dict[str, str | int]:
        """Mengunggah video sesuai TIKTOK_UPLOAD_MODE (`direct` atau `inbox`), dengan fallback aman ke `inbox`."""
        if self.settings.tiktok_upload_mode == "direct":
            try:
                logger.info(
                    "Mengunggah video via TikTok Direct Post (privacy=%s)...",
                    self.settings.tiktok_privacy_level,
                )
                return self.upload_video_direct(video_path, caption=caption)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Direct Post gagal (%s). Fallback otomatis ke mode Inbox/Draft agar jadwal harian tetap jalan.",
                    exc,
                )

        result = self.upload_video_to_inbox(video_path)
        result["mode"] = "inbox"
        return result

    def upload_video_to_inbox(self, video_path: Path) -> dict[str, str | int]:
        """Menjalankan alur lengkap upload video MP4 ke TikTok Inbox (Draft)."""
        if not video_path.exists():
            raise FileNotFoundError(f"File video tidak ditemukan: {video_path}")

        self.settings.validate_for_tiktok_upload()
        video_size = video_path.stat().st_size
        chunk_size, ranges = calculate_chunks(video_size)

        access_token, _ = self.refresh_access_token()
        publish_id, upload_url = self._init_inbox_upload(
            access_token=access_token,
            video_size=video_size,
            chunk_size=chunk_size,
            total_chunk_count=len(ranges),
        )
        self._upload_chunks(video_path, upload_url, video_size, ranges)
        final_status = self._poll_status(access_token, publish_id)

        return {
            "publish_id": publish_id,
            "status": final_status,
            "video_size": video_size,
        }


def run_interactive_oauth_setup(settings: Settings) -> None:
    """Helper satu kali di komputer lokal untuk mendapatkan TIKTOK_REFRESH_TOKEN."""
    if not settings.tiktok_client_key or not settings.tiktok_client_secret:
        raise ValueError("Isi TIKTOK_CLIENT_KEY dan TIKTOK_CLIENT_SECRET di file .env terlebih dahulu.")

    parsed = urllib.parse.urlparse(settings.tiktok_redirect_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 8765
    state = secrets.token_urlsafe(16)
    code_verifier = secrets.token_hex(32)
    # TikTok Desktop Login Kit v2 mensyaratkan PKCE code_challenge dalam format HEX SHA-256
    code_challenge = hashlib.sha256(code_verifier.encode("ascii")).hexdigest()

    params = urllib.parse.urlencode(
        {
            "client_key": settings.tiktok_client_key,
            "scope": "user.info.basic,video.upload,video.publish",
            "response_type": "code",
            "redirect_uri": settings.tiktok_redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    auth_url = f"{TIKTOK_AUTH_URL}?{params}"
    captured: dict[str, str] = {}

    class _CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            captured["code"] = query.get("code", [""])[0]
            captured["state"] = query.get("state", [""])[0]
            captured["error"] = query.get("error", [""])[0]

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<h2>Otorisasi TikTok diterima!</h2><p>Anda dapat menutup tab ini dan kembali ke terminal.</p>"
            )

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    print("\n=== Setup OAuth TikTok (Scope: video.upload / Draft Inbox) ===")
    print("Buka URL berikut di browser jika tidak terbuka otomatis:\n")
    print(auth_url)
    print(f"\nMenunggu callback di {settings.tiktok_redirect_uri} ...")
    webbrowser.open(auth_url)

    server = HTTPServer((host, port), _CallbackHandler)
    server.handle_request()
    server.server_close()

    if captured.get("error"):
        raise RuntimeError(f"Otorisasi TikTok dibatalkan/gagal: {captured['error']}")
    if captured.get("state") != state or not captured.get("code"):
        raise RuntimeError("State OAuth tidak cocok atau kode otorisasi kosong.")

    resp = requests.post(
        TIKTOK_TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": settings.tiktok_client_key,
            "client_secret": settings.tiktok_client_secret,
            "code": captured["code"],
            "grant_type": "authorization_code",
            "redirect_uri": settings.tiktok_redirect_uri,
            "code_verifier": code_verifier,
        },
        timeout=30,
    )
    resp.raise_for_status()
    token_data = resp.json()
    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise RuntimeError(f"Tidak menemukan refresh_token pada respons TikTok: {token_data}")

    print("\nBerhasil! Simpan nilai berikut ke file `.env` dan GitHub Repository Secrets:")
    print(f"TIKTOK_REFRESH_TOKEN={refresh_token}")
    print("\nCatatan: Jangan pernah meng-commit token ini ke Git.")
