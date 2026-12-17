#!/usr/bin/env python3
"""One-off: reword the reused framework from short-video to book scenario."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = [ROOT / "src", ROOT / "web", ROOT / "scripts"]

# Longest / most specific first.
RULES = [
    ("short-video recommendation system", "book recommendation system"),
    ("Short-video recommendation system", "Book recommendation system"),
    ("short-video", "book"),
    ("Short-video", "Book"),
    ("user-video interactions", "user-book interactions"),
    ("user-video interaction", "user-book interaction"),
    ("video co-watching", "book co-collection"),
    ("user -> tag preference -> video", "user -> tag preference -> book"),
    ("Video entities", "Book entities"),
    ("VideoRecommender", "BookRecommender"),
    ("VIDEOREC_SECRET", "BOOKREC_SECRET"),
    ("course-design-videorec-2026", "course-design-bookrec-2026"),
    ("KuaiRec 快手短视频", "豆瓣图书"),
    ("KuaiRec 快手", "豆瓣图书"),
    ("KuaiRec", "Douban-books-2020"),
    ("快手短视频", "豆瓣图书"),
    ("快手", "豆瓣"),
    ("短视频推荐系统", "图书推荐系统"),
    ("短视频", "图书"),
    ("视频", "图书"),
    ("观看", "阅读"),
    ("播放", "阅读"),
    ("video IDs", "book IDs"),
    ("video ID", "book ID"),
    ("video", "book"),
    ("Video", "Book"),
]


def main() -> None:
    changed = []
    for folder in TARGETS:
        for path in folder.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".html", ".css"}:
                continue
            if path.name in {"adapt_text.py", "prepare_data.py"}:
                continue
            text = path.read_text(encoding="utf-8")
            original = text
            for old, new in RULES:
                text = text.replace(old, new)
            if text != original:
                path.write_text(text, encoding="utf-8")
                changed.append(str(path.relative_to(ROOT)))
    print("rewritten files:", len(changed))
    for name in changed:
        print("  ", name)


if __name__ == "__main__":
    main()
