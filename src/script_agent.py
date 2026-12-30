from __future__ import annotations

import json
import logging
from typing import TypeVar

from google import genai
from pydantic import BaseModel

from .config import Settings
from .models import FactCheckResult, TopicCandidate, VideoScript

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


SCRIPTWRITER_SYSTEM_PROMPT = """\
Kamu adalah kreator edukasi sains & kimia papan atas di TikTok Indonesia (gaya santai, cerdas, penasaran, mudah dipahami orang awam).

Tugasmu menulis naskah video TikTok vertikal (9:16) berdurasi 35-50 detik dalam BAHASA INDONESIA yang natural saat diucapkan (bukan bahasa buku teks yang kaku).

Aturan wajib:
1. Scene 1 (role="hook"): Harus bikin penonton berhenti scroll dalam 3 detik pertama! Pakai pertanyaan mengejutkan, fakta counter-intuitive, atau situasi sehari-hari yang dekat dengan penonton.
2. Scene 2-4 (role="explain"): Jelaskan mekanisme kimianya secara sederhana namun akurat. Sebutkan nama senyawa/reaksi aslinya lalu jelaskan dengan analogi yang gampang dibayangkan.
3. Scene 5 (role="twist"): Berikan fakta tambahan yang mind-blowing atau tips praktis sehari-hari berdasarkan reaksi kimia tadi.
4. Scene terakhir (role="cta"): Tutup cepat dengan ajakan komentar/follow yang natural (contoh: "Pernah ngalamin ini? Tulis di kolom komentar ya!").
5. Panjang narasi per scene: 12-22 kata bahasa Indonesia agar ritme cepat, dinamis, dan tidak membosankan. Hindari singkatan aneh agar TTS membaca dengan mulus (tulis "derajat Celcius" bukan "°C", tulis "H dua O" atau "air" bila perlu agar pelafalan alami).
6. image_prompt (WAJIB bahasa Inggris): Deskripsikan ilustrasi vertikal 9:16 yang sangat menarik secara visual, pencahayaan sinematik, gaya modern 3D science illustration / macro photography, warna cerah kontras tinggi. WAJIB sertakan larangan teks di gambar ("no text, no watermark, no labels, no letters").
7. Keselamatan: Jangan pernah mengajari cara membuat campuran kimia berbahaya di rumah. Jika membahas bahan berbahaya (mis. pemutih + cuka), tekankan larangan kerasnya.
"""


FACT_CHECKER_SYSTEM_PROMPT = """\
Kamu adalah dosen & peneliti kimia senior yang bertugas melakukan fact-checking ketat terhadap naskah TikTok edukasi kimia bahasa Indonesia.

Periksa hal berikut:
1. Akurasi ilmiah: Apakah nama senyawa, sifat kimia, mekanisme reaksi, suhu/pH, dan kesimpulannya benar secara sains?
2. Keselamatan (safety_ok): Apakah kontennya aman dan tidak mendorong eksperimen berbahaya?
3. Kelayakan pelafalan TTS: Pastikan simbol kimia/suhu di narasi mudah dibaca voiceover bahasa Indonesia.

Jika sudah 100% akurat dan aman, set `is_scientifically_accurate=True`, `safety_ok=True`, `issues=[]`, dan `corrected_script=None`.
Jika ada kesalahan sedikit pun, jelaskan di `issues` dan berikan versi perbaikan lengkap di `corrected_script` dengan mempertahankan gaya bahasa TikTok yang seru.
"""


class ChemistryScriptAgent:
    """Agen AI untuk brainstorming topik, menulis naskah TikTok, dan fact-checking kimia."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = genai.Client(api_key=settings.gemini_api_key)

    def _call_structured(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_model: type[T],
    ) -> T:
        fallback_chain = [
            self.settings.gemini_text_model,
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-4-hydrogen",
        ]
        # Hilangkan duplikat sambil mempertahankan urutan prioritas
        models_to_try = list(dict.fromkeys(m for m in fallback_chain if m))
        last_exc: Exception | None = None

        for model_name in models_to_try:
            try:
                logger.info("Memanggil Gemini text model: %s", model_name)
                interaction = self.client.interactions.create(
                    model=model_name,
                    system_instruction=system_instruction,
                    input=prompt,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": response_model.model_json_schema(),
                    },
                )
                raw_text = interaction.output_text
                if not raw_text:
                    raise RuntimeError(f"Model {model_name} mengembalikan output kosong.")
                return response_model.model_validate_json(raw_text)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning(
                    "Model %s gagal (%s). Mencoba model cadangan berikutnya...",
                    model_name,
                    exc,
                )

        assert last_exc is not None
        raise last_exc

    def brainstorm_fresh_topic(self, category: str, used_topics: list[str]) -> TopicCandidate:
        """Menghasilkan 1 topik kimia baru yang belum pernah dibahas sebelumnya."""
        used_list = "\n".join(f"- {t}" for t in used_topics[-60:]) or "- (belum ada)"
        prompt = (
            f"Buat 1 ide topik TikTok edukasi kimia sehari-hari untuk kategori `{category}` "
            "yang sangat menarik bagi audiens umum Indonesia (makanan, skincare, barang rumah tangga, atau fenomena unik).\n\n"
            f"Daftar topik yang SUDAH pernah dipakai (JANGAN ulangi atau terlalu mirip):\n{used_list}\n\n"
            "Berikan topik yang spesifik, punya sudut pandang kimia nyata, dan berpotensi viral."
        )
        return self._call_structured(
            system_instruction=(
                "Kamu adalah ahli strategi konten sains TikTok Indonesia. "
                "Selalu berikan topik kimia yang faktual, relevan dengan kehidupan sehari-hari, dan aman."
            ),
            prompt=prompt,
            response_model=TopicCandidate,
        )

    def generate_script(self, candidate: TopicCandidate) -> VideoScript:
        """Pass 1: Menulis naskah video TikTok kimia lengkap."""
        prompt = (
            f"Buat naskah video TikTok kimia berbahasa Indonesia sebanyak {self.settings.target_scenes} scene.\n"
            f"Kategori: {candidate.category}\n"
            f"Topik: {candidate.topic}\n"
            f"Sudut pandang kimia utama: {candidate.angle}\n\n"
            "Pastikan:\n"
            "- Jumlah scene tepat sesuai permintaan.\n"
            "- Scene 1 adalah hook, scene terakhir adalah cta.\n"
            "- Setiap on_screen_title sangat singkat (maksimal 4 kata) atau menarik perhatian.\n"
            "- Setiap image_prompt dalam bahasa Inggris, rasio vertikal 9:16, visual memukau, tanpa teks apa pun.\n"
            "- Caption TikTok singkat, memancing komentar, dan hashtag relevan dalam bahasa Indonesia (mis. #kimia #faktaunik #edukasi #sains #belajar)."
        )
        logger.info("Menulis naskah untuk topik: %s", candidate.topic)
        return self._call_structured(
            system_instruction=SCRIPTWRITER_SYSTEM_PROMPT,
            prompt=prompt,
            response_model=VideoScript,
        )

    def fact_check_and_refine(self, script: VideoScript) -> VideoScript:
        """Pass 2: Verifikasi akurasi sains & keamanan, otomatis revisi jika ada koreksi."""
        prompt = (
            "Lakukan fact-check dan audit keamanan terhadap naskah video TikTok kimia berikut:\n\n"
            f"{json.dumps(script.model_dump(), ensure_ascii=False, indent=2)}"
        )
        logger.info("Menjalankan Fact-Checker Agent untuk: %s", script.title)
        review = self._call_structured(
            system_instruction=FACT_CHECKER_SYSTEM_PROMPT,
            prompt=prompt,
            response_model=FactCheckResult,
        )

        if review.is_scientifically_accurate and review.safety_ok:
            logger.info("Fact-check LOLOS tanpa revisi.")
            return script

        logger.warning("Fact-check menemukan isu: %s", "; ".join(review.issues))
        if review.corrected_script is not None:
            logger.info("Menggunakan naskah hasil perbaikan Fact-Checker Agent.")
            return review.corrected_script

        # Auto-rewrite menjadi versi edukasi industri B2B & K3 yang 100% aman untuk kebijakan TikTok
        logger.info("Fact-Checker tidak menyertakan revisi; membuat ulang versi edukasi B2B aman...")
        rewrite_prompt = (
            "Tulis ulang naskah video TikTok kimia berikut agar 100% AMAN dari pelanggaran kebijakan TikTok "
            "dan tetap edukatif untuk audiens industri B2B.\n"
            f"Isu yang wajib diperbaiki: {'; '.join(review.issues)}\n\n"
            "Aturan wajib versi revisi:\n"
            "- Ubah gaya bahasa dari jualan langsung bahan B3 menjadi EDUKASI fungsi industri resmi B2B, "
            "standar keselamatan kerja (APD/K3), legalitas izin edar, dan larangan keras penyalahgunaan untuk makanan/konsumsi.\n"
            "- Pertahankan jumlah scene yang sama, bahasa Indonesia menarik, dan CTA lembut untuk info produk resmi B2B di dwimandirikimia.co.id.\n\n"
            f"Naskah awal:\n{json.dumps(script.model_dump(), ensure_ascii=False, indent=2)}"
        )
        return self._call_structured(
            system_instruction=SCRIPTWRITER_SYSTEM_PROMPT,
            prompt=rewrite_prompt,
            response_model=VideoScript,
        )

    def create_verified_script(self, candidate: TopicCandidate) -> VideoScript:
        draft = self.generate_script(candidate)
        return self.fact_check_and_refine(draft)
