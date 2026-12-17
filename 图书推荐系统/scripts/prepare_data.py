#!/usr/bin/env python3
"""Build the SQLite database for the Douban book recommendation system.

Input : Douban-books-2020 published CSV files (books, tag files, doulist files).
Output: litrec.db with the same schema consumed by src/recommender.py.

Design decisions
----------------
* A doulist is treated as a "user" and a book inside it as an implicit
  positive interaction (the user collected / favoured that book).
* Only the TOP_N_BOOKS most collected books are kept, so the dense score
  matrices stay small enough for a course-project machine.
* Tag files provide the book-tag matrix used by the tag-profile recommender.
* Doulists/*.csv carry richer metadata (Author, Publisher, Date) than the
  Books_*.csv catalogs, so those fields are joined back into papers.
* Interactions are split 80/20 *per user* (seed=42) so every user has both
  train and test records.
"""

from __future__ import annotations

import csv
import json
import random
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW = PROJECT_ROOT / "data" / "raw"
PROCESSED = PROJECT_ROOT / "data" / "processed"
RESULTS = PROJECT_ROOT / "results"
DB_PATH = PROCESSED / "litrec.db"

TOP_N_BOOKS = 12000
MIN_TAG_BOOKS = 3
TEST_RATIO = 0.20
SEED = 42

PAPER_COLUMNS = [
    "paper_id", "title", "tags", "rating", "votes", "raw_id",
    "author", "publisher", "pub_date", "pub_year",
]


def read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, header: list[str], rows: list[tuple]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def parse_year(value: str) -> int | None:
    """Extract a 4-digit publication year from values like 2004-6-1 / 2005."""
    match = re.search(r"(1[0-9]{3}|20[0-9]{2})", value or "")
    if not match:
        return None
    year = int(match.group(1))
    return year if 1800 <= year <= 2020 else None


def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)

    # --- 1. Book metadata -------------------------------------------------
    books: dict[str, dict] = {}
    for row in read_csv(RAW / "Books_1.csv"):
        book_key = (row.get("ID") or "").strip()
        title = (row.get("Title") or "").strip()
        if not book_key or not title:
            continue
        try:
            rating = float(row.get("Rating") or 0)
        except ValueError:
            rating = 0.0
        try:
            votes = int(float(row.get("Votes") or 0))
        except ValueError:
            votes = 0
        books[book_key] = {"title": title, "rating": rating, "votes": votes}
    print("books metadata:", len(books))

    # --- 2. Doulists as users ---------------------------------------------
    doulist_names: dict[str, str] = {}
    for row in read_csv(RAW / "Doulists_info.csv"):
        key = (row.get("Doulist ID") or "").strip()
        if key:
            doulist_names[key] = (row.get("Doulist name") or "").replace("&amp;", "&").strip()

    # Author / Publisher / Date only exist in the doulist detail files.
    book_meta: dict[str, dict] = {}
    doulist_files = sorted((RAW / "Doulists").glob("Doulist_*.csv"))
    doulists: list[tuple[str, str, list[str]]] = []
    collect_count: Counter = Counter()
    for path in doulist_files:
        doulist_id = path.stem.replace("Doulist_", "")
        ids = []
        for row in read_csv(path):
            key = (row.get("ID") or "").strip()
            if key and key in books:
                ids.append(key)
                # richer metadata from the doulist file when available
                title = (row.get("Title") or "").strip()
                if title and not books[key]["title"]:
                    books[key]["title"] = title
                if key not in book_meta:
                    book_meta[key] = {
                        "author": (row.get("Author") or "").strip(),
                        "publisher": (row.get("Publisher") or "").strip(),
                        "pub_date": (row.get("Date") or "").strip(),
                    }
                else:
                    current = book_meta[key]
                    for field, column in (("author", "Author"),
                                          ("publisher", "Publisher"),
                                          ("pub_date", "Date")):
                        value = (row.get(column) or "").strip()
                        if not current[field] and value:
                            current[field] = value
        ids = list(dict.fromkeys(ids))
        doulists.append((doulist_id, doulist_names.get(doulist_id, f"书单 {doulist_id}"), ids))
        collect_count.update(ids)
    print("doulists:", len(doulists), "raw interactions:", sum(len(x[2]) for x in doulists))
    print("books with doulist metadata:", len(book_meta))

    # --- 3. Keep the most collected books ---------------------------------
    ranked = collect_count.most_common()
    selected = [book_key for book_key, _ in ranked[:TOP_N_BOOKS]]
    book_to_pid = {key: idx for idx, key in enumerate(selected)}
    n_items = len(selected)
    print("selected books:", n_items, "covered interactions:",
          sum(v for _, v in ranked[:TOP_N_BOOKS]))

    # --- 4. Tags ----------------------------------------------------------
    tag_files = sorted((RAW / "Tags").glob("*.csv"))
    tag_to_books: dict[str, set[str]] = {}
    for path in tag_files:
        tag_name = path.stem.strip()
        keys = set()
        for row in read_csv(path):
            key = (row.get("ID") or "").strip()
            if key in book_to_pid:
                keys.add(key)
        if len(keys) >= MIN_TAG_BOOKS:
            tag_to_books[tag_name] = keys
    tag_names = sorted(tag_to_books.keys())
    tag_to_tid = {name: idx for idx, name in enumerate(tag_names)}
    print("tags:", len(tag_names), "book-tag links:",
          sum(len(v) for v in tag_to_books.values()))

    paper_tags: list[tuple[int, int]] = []
    pid_tags: dict[int, list[str]] = defaultdict(list)
    for tag_name, keys in tag_to_books.items():
        tid = tag_to_tid[tag_name]
        for key in keys:
            pid = book_to_pid[key]
            paper_tags.append((pid, tid))
            pid_tags[pid].append(tag_name)
    paper_tags.sort()

    # --- 5. Interactions and split ----------------------------------------
    rng = random.Random(SEED)
    interactions: list[tuple[int, int, str]] = []
    user_names: list[str] = []
    for user_id, (doulist_id, name, ids) in enumerate(doulists):
        user_names.append(name)
        pid_list = [book_to_pid[key] for key in ids if key in book_to_pid]
        rng.shuffle(pid_list)
        n_test = max(1, int(round(len(pid_list) * TEST_RATIO)))
        test_set = set(pid_list[:n_test])
        for pid in pid_list:
            interactions.append((user_id, pid, "test" if pid in test_set else "train"))
    train_n = sum(1 for r in interactions if r[2] == "train")
    test_n = len(interactions) - train_n
    print("interactions:", len(interactions), "train:", train_n, "test:", test_n)

    # --- 6. SQLite ---------------------------------------------------------
    def paper_row(key: str) -> tuple:
        meta = book_meta.get(key, {})
        pub_date = meta.get("pub_date", "")
        return (
            book_to_pid[key], books[key]["title"],
            " / ".join(sorted(pid_tags[book_to_pid[key]])),
            books[key]["rating"], books[key]["votes"], key,
            meta.get("author", ""), meta.get("publisher", ""),
            pub_date, parse_year(pub_date),
        )

    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(
            """
            CREATE TABLE papers (
                paper_id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                tags TEXT,
                rating REAL,
                votes INTEGER,
                raw_id TEXT,
                author TEXT,
                publisher TEXT,
                pub_date TEXT,
                pub_year INTEGER
            );
            CREATE TABLE tags (
                tag_id INTEGER PRIMARY KEY,
                tag_name TEXT NOT NULL,
                book_count INTEGER
            );
            CREATE TABLE paper_tags (
                paper_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL
            );
            CREATE TABLE user_interactions (
                user_id INTEGER NOT NULL,
                paper_id INTEGER NOT NULL,
                split TEXT NOT NULL
            );
            CREATE TABLE users (user_id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE INDEX idx_pt_paper ON paper_tags(paper_id);
            CREATE INDEX idx_ui_user ON user_interactions(user_id);
            CREATE INDEX idx_papers_author ON papers(author);
            CREATE INDEX idx_papers_publisher ON papers(publisher);
            """
        )
        conn.executemany(
            "INSERT INTO papers VALUES (?,?,?,?,?,?,?,?,?,?)",
            [paper_row(key) for key in selected],
        )
        conn.executemany(
            "INSERT INTO tags VALUES (?,?,?)",
            [(tag_to_tid[name], name, len(tag_to_books[name])) for name in tag_names],
        )
        conn.executemany("INSERT INTO paper_tags VALUES (?,?)", paper_tags)
        conn.executemany("INSERT INTO user_interactions VALUES (?,?,?)", interactions)
        conn.executemany("INSERT INTO users VALUES (?,?)", list(enumerate(user_names)))
        conn.executemany(
            "INSERT INTO meta VALUES (?,?)",
            [
                ("dataset", "Douban-books-2020"),
                ("source", "https://github.com/yuzhounh/Douban-books-2020"),
                ("top_n_books", str(TOP_N_BOOKS)),
                ("test_ratio", str(TEST_RATIO)),
                ("seed", str(SEED)),
                ("positive_feedback", "book appears in a doulist (implicit collect)"),
                ("book_metadata_fields", "author, publisher, pub_date from Doulists/*.csv"),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    # --- 7. CSV exports and stats -----------------------------------------
    rows = [paper_row(key) for key in selected]
    write_csv(PROCESSED / "papers.csv", PAPER_COLUMNS, rows)
    write_csv(PROCESSED / "tags.csv", ["tag_id", "tag_name", "book_count"],
              [(tag_to_tid[n], n, len(tag_to_books[n])) for n in tag_names])
    write_csv(PROCESSED / "paper_tags.csv", ["paper_id", "tag_id"], paper_tags)
    write_csv(PROCESSED / "user_interactions.csv",
              ["user_id", "paper_id", "split"], interactions)

    with_author = sum(1 for r in rows if r[6])
    with_publisher = sum(1 for r in rows if r[7])
    with_pub_date = sum(1 for r in rows if r[8])
    with_year = sum(1 for r in rows if r[9])
    years = [r[9] for r in rows if r[9]]

    stats = {
        "dataset": "Douban-books-2020",
        "users_doulists": len(doulists),
        "books_selected": n_items,
        "books_in_metadata": len(books),
        "tags": len(tag_names),
        "book_tag_links": len(paper_tags),
        "interactions": len(interactions),
        "train": train_n,
        "test": test_n,
        "test_ratio": TEST_RATIO,
        "seed": SEED,
        "top_n_books": TOP_N_BOOKS,
        "min_tag_books": MIN_TAG_BOOKS,
        "books_with_author": with_author,
        "books_with_publisher": with_publisher,
        "books_with_pub_date": with_pub_date,
        "books_with_pub_year": with_year,
        "unique_authors": len({r[6] for r in rows if r[6]}),
        "unique_publishers": len({r[7] for r in rows if r[7]}),
        "pub_year_min": min(years) if years else None,
        "pub_year_max": max(years) if years else None,
        "sample_titles": [books[k]["title"] for k in selected[:8]],
        "sample_tags": tag_names[:15],
    }
    (RESULTS / "data_prep_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("written:", DB_PATH)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
