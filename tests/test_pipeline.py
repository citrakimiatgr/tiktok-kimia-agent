from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.media_generator import estimate_word_timings
from src.models import GeneratedSceneMedia, ScenePlan, TopicCandidate, VideoScript
from src.tiktok_uploader import calculate_chunks
from src.topic_manager import TopicManager
from src.video_composer import build_ass_subtitles


def test_topic_manager_rotates_and_avoids_duplicates(tmp_path: Path) -> None:
    seeds_path = tmp_path / "seeds.json"
    history_path = tmp_path / "history.json"
    seeds_path.write_text(
        json.dumps(
            {
                "categories": ["kimia_makanan", "kimia_skincare"],
                "seeds": [
                    {"category": "kimia_makanan", "topic": "Reaksi Maillard", "angle": "Gula + asam amino"},
                    {"category": "kimia_skincare", "topic": "Oksidasi Vitamin C", "angle": "Cahaya & oksigen"},
                ],
            }
        ),
        encoding="utf-8",
    )

    mgr = TopicManager(seeds_path, history_path)

    first, idx1 = mgr.pick_next_topic()
    assert first.category == "kimia_makanan"
    assert idx1 == 0
    mgr.record_video(
        category_index=idx1,
        topic=first.topic,
        category=first.category,
        title="Title 1",
        caption="Cap 1",
        video_path="output/1.mp4",
    )

    second, idx2 = mgr.pick_next_topic()
    assert second.category == "kimia_skincare"
    assert idx2 == 1
    mgr.record_video(
        category_index=idx2,
        topic=second.topic,
        category=second.category,
        title="Title 2",
        caption="Cap 2",
        video_path="output/2.mp4",
    )

    # Semua seed habis -> harus memanggil brainstorm_fn
    called = []

    def fake_brainstorm(category: str, used: list[str]) -> TopicCandidate:
        called.append((category, used))
        return TopicCandidate(category=category, topic="Topik Baru AI", angle="Sudut pandang baru")

    third, _ = mgr.pick_next_topic(brainstorm_fn=fake_brainstorm)
    assert third.topic == "Topik Baru AI"
    assert len(called) == 1
    assert "Reaksi Maillard" in called[0][1]


def test_tiktok_chunk_calculation_rules() -> None:
    # Video kecil (< 10 MB) -> 1 chunk penuh
    chunk_size, ranges = calculate_chunks(3_500_000)
    assert chunk_size == 3_500_000
    assert ranges == [(0, 3_499_999)]

    # Video 25 MB -> 2 chunk (10 MB + 15 MB gabungan remainder sesuai spesifikasi TikTok)
    chunk_size2, ranges2 = calculate_chunks(25_000_000, preferred_chunk_size=10_000_000)
    assert chunk_size2 == 10_000_000
    assert ranges2 == [(0, 9_999_999), (10_000_000, 24_999_999)]

    with pytest.raises(ValueError):
        calculate_chunks(0)


def test_ass_subtitle_generation(tmp_path: Path) -> None:
    narration = "Kenapa bawang merah bikin mata perih?"
    timings = estimate_word_timings(narration, 3.6)
    assert len(timings) == 6
    assert timings[0]["start"] >= 0
    assert timings[-1]["end"] <= 3.6

    scenes = [
        GeneratedSceneMedia(
            scene_number=1,
            narration=narration,
            on_screen_title="FAKTA DAPUR",
            motion="zoom_in",
            image_path="scene_01.png",
            audio_path="scene_01.wav",
            duration_sec=3.6,
            word_timings=timings,
        )
    ]
    ass_path = tmp_path / "subtitles.ass"
    build_ass_subtitles(scenes, ass_path)
    content = ass_path.read_text(encoding="utf-8")

    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content
    assert "FAKTA DAPUR" in content
    assert r"{\c&H00E6FF&\fscx108\fscy108}KENAPA" in content


def test_video_script_formatted_caption() -> None:
    script = VideoScript(
        topic="Test",
        category="kimia_makanan",
        title="Judul Test",
        hook_summary="Hook",
        scientific_concepts=["Asam sitrat"],
        scenes=[
            ScenePlan(
                scene_number=i,
                role="hook" if i == 1 else ("cta" if i == 4 else "explain"),
                narration="Narasi contoh singkat untuk pengujian.",
                on_screen_title="JUDUL",
                image_prompt="Clean chemistry art vertical 9:16 no text",
                motion="zoom_in",
            )
            for i in range(1, 5)
        ],
        caption="Pernah ngalamin ini di dapur?",
        hashtags=["kimia", "#faktaunik", "sains", "#edukasi"],
    )
    formatted = script.formatted_caption()
    assert formatted.startswith("Pernah ngalamin ini di dapur?")
    assert "#kimia #faktaunik #sains #edukasi" in formatted
