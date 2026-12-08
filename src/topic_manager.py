from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .models import TopicCandidate


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", text.lower())).strip()


class TopicManager:
    """Mengelola rotasi kategori kimia harian dan mencegah topik duplikat."""

    def __init__(self, seeds_path: Path, history_path: Path) -> None:
        self.seeds_path = seeds_path
        self.history_path = history_path

    def load_seeds(self) -> dict:
        with self.seeds_path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def load_history(self) -> dict:
        if not self.history_path.exists():
            return {"last_category_index": -1, "videos": []}
        with self.history_path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def save_history(self, history: dict) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        with self.history_path.open("w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)

    def get_used_topics(self, history: dict | None = None) -> list[str]:
        hist = history if history is not None else self.load_history()
        return [item["topic"] for item in hist.get("videos", []) if item.get("topic")]

    def pick_next_topic(
        self,
        custom_topic: str | None = None,
        brainstorm_fn: Callable[[str, list[str]], TopicCandidate] | None = None,
    ) -> tuple[TopicCandidate, int]:
        """Memilih topik berikutnya. Jika bank seed habis, otomatis brainstorm via AI."""
        seeds_data = self.load_seeds()
        history = self.load_history()
        categories: list[str] = seeds_data.get("categories", ["kimia_sehari_hari"])
        seeds: list[dict] = seeds_data.get("seeds", [])

        next_cat_idx = (history.get("last_category_index", -1) + 1) % len(categories)
        next_category = categories[next_cat_idx]

        if custom_topic:
            return (
                TopicCandidate(
                    category="custom",
                    topic=custom_topic.strip(),
                    angle="Penjelasan kimia sehari-hari yang menarik, akurat, dan mudah dipahami",
                ),
                next_cat_idx,
            )

        used_topics = self.get_used_topics(history)
        used_norm = {_normalize(t) for t in used_topics}

        # 1. Cari seed yang belum terpakai pada kategori giliran hari ini
        for seed in seeds:
            if seed["category"] == next_category and _normalize(seed["topic"]) not in used_norm:
                return TopicCandidate(**seed), next_cat_idx

        # 2. Jika kategori hari ini habis, cari seed tersisa di kategori lain
        for seed in seeds:
            if _normalize(seed["topic"]) not in used_norm:
                return TopicCandidate(**seed), next_cat_idx

        # 3. Jika seluruh bank seed sudah pernah dibuat, gunakan AI untuk brainstorm topik baru
        if brainstorm_fn is not None:
            fresh = brainstorm_fn(next_category, used_topics)
            return fresh, next_cat_idx

        raise RuntimeError(
            "Semua topik di data/topic_seeds.json sudah terpakai dan fungsi brainstorm AI tidak tersedia."
        )

    def record_video(
        self,
        *,
        category_index: int,
        topic: str,
        category: str,
        title: str,
        caption: str,
        video_path: str,
        publish_id: str | None = None,
        status: str = "generated",
    ) -> None:
        history = self.load_history()
        history["last_category_index"] = category_index
        history.setdefault("videos", []).append(
            {
                "date_utc": datetime.now(timezone.utc).isoformat(),
                "category": category,
                "topic": topic,
                "title": title,
                "caption": caption,
                "video_path": video_path,
                "publish_id": publish_id,
                "status": status,
            }
        )
        self.save_history(history)
