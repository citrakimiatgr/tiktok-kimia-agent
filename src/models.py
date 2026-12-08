from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TopicCandidate(BaseModel):
    category: str = Field(..., description="Kategori konten kimia (mis. kimia_makanan, kimia_skincare)")
    topic: str = Field(..., description="Judul/ide topik utama dalam bahasa Indonesia")
    angle: str = Field(..., description="Sudut pandang atau mekanisme kimia utama yang dibahas")


class ScenePlan(BaseModel):
    scene_number: int = Field(..., ge=1, description="Urutan scene mulai dari 1")
    role: Literal["hook", "explain", "twist", "cta"] = Field(
        ..., description="Peran scene dalam struktur storytelling TikTok"
    )
    narration: str = Field(
        ...,
        description="Teks narasi bahasa Indonesia yang natural, singkat, diucapkan dalam 4-8 detik",
    )
    on_screen_title: str = Field(
        ...,
        description="Headline pendek 2-5 kata untuk badge visual di atas layar (opsional kosong jika tidak perlu)",
    )
    image_prompt: str = Field(
        ...,
        description=(
            "Prompt bahasa Inggris detail untuk menghasilkan ilustrasi vertikal 9:16 yang sinematik, "
            "berwarna hidup, edukatif, tanpa teks/tulisan di dalam gambar"
        ),
    )
    motion: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"] = Field(
        default="zoom_in",
        description="Gerakan kamera halus (Ken Burns) untuk FFmpeg",
    )


class VideoScript(BaseModel):
    topic: str = Field(..., description="Topik utama video")
    category: str = Field(..., description="Kategori topik")
    title: str = Field(..., description="Judul pendek video dalam bahasa Indonesia")
    hook_summary: str = Field(..., description="Ringkasan hook 3 detik pertama")
    scientific_concepts: list[str] = Field(
        ..., min_length=1, description="Daftar senyawa, rumus, atau konsep kimia akurat yang dibahas"
    )
    scenes: list[ScenePlan] = Field(..., min_length=4, max_length=8, description="Urutan scene video")
    caption: str = Field(
        ..., description="Caption TikTok bahasa Indonesia yang memancing komentar (maks 250 karakter)"
    )
    hashtags: list[str] = Field(
        ..., min_length=4, max_length=8, description="Hashtag relevan tanpa tanda # atau dengan tanda #"
    )

    def formatted_caption(self) -> str:
        clean_tags = [tag if tag.startswith("#") else f"#{tag}" for tag in self.hashtags]
        return f"{self.caption.strip()}\n\n{' '.join(clean_tags)}"


class FactCheckResult(BaseModel):
    is_scientifically_accurate: bool = Field(
        ..., description="True jika seluruh klaim kimia, rumus, dan mekanisme sudah akurat dan aman"
    )
    safety_ok: bool = Field(
        ..., description="True jika tidak mendorong eksperimen rumah berbahaya tanpa peringatan keselamatan"
    )
    issues: list[str] = Field(
        default_factory=list, description="Daftar koreksi ilmiah jika ada ketidakakuratan"
    )
    corrected_script: VideoScript | None = Field(
        default=None,
        description="Versi VideoScript yang sudah diperbaiki jika ada masalah akurasi atau keselamatan",
    )


class GeneratedSceneMedia(BaseModel):
    scene_number: int
    narration: str
    on_screen_title: str
    motion: str
    image_path: str
    audio_path: str
    duration_sec: float
    word_timings: list[dict[str, float | str]] = Field(default_factory=list)
