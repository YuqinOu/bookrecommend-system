#!/usr/bin/env python3
"""Flask application for the book recommendation system."""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, session, url_for

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from recommender import DEFAULT_DB, BookRecommender  # noqa: E402

app = Flask(__name__)
app.secret_key = os.environ.get("BOOKREC_SECRET", "course-design-bookrec-2026")
MODEL = BookRecommender(DEFAULT_DB)

ALGORITHMS = [
    ("hybrid", "混合推荐"),
    ("tag", "标签画像推荐"),
    ("usercf", "UserCF 协同过滤"),
    ("itemcf", "ItemCF 协同过滤"),
    ("popularity", "热门推荐"),
]

ALGORITHM_INFO = {
    "hybrid": ("融合用户行为、图书标签画像与热度信息，在准确率和覆盖率间取得平衡。", "0.55 UserCF + 0.25 ItemCF + 0.15 标签画像 + 0.05 热度"),
    "tag": ("依据用户阅读图书的类别标签构建兴趣画像，按标签相似度排序。", "适合兴趣明确的用户，可缓解新用户冷启动。"),
    "usercf": ("寻找兴趣相近的用户，将其阅读过的图书推荐给目标用户。", "基于用户—图书交互矩阵计算余弦相似度。"),
    "itemcf": ("计算图书之间的共现相似度，由已阅读图书推荐相近内容。", "覆盖度最高，能发现长尾图书。"),
    "popularity": ("按全站阅读次数排序，作为对照的基准算法。", "无需用户画像，用于对比个性化算法效果。"),
}


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DEFAULT_DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def collected_ids() -> set[int]:
    return {int(i) for i in session.get("collected", [])}


def filter_collected(recs):
    collected = collected_ids()
    return [(vid, score) for vid, score in recs if vid not in collected]


def decorate(recs):
    results = []
    for rank, (vid, score) in enumerate(recs, start=1):
        info = MODEL.get_paper_info(vid)
        info["score"] = round(float(score), 4)
        info["tags"] = MODEL.get_paper_tags(vid, limit=6)
        info["rank"] = rank
        results.append(info)
    return results


def top_popular(k: int = 10):
    order = MODEL.popularity.argsort()[::-1][:k]
    return [(int(i), float(MODEL.popularity[i])) for i in order]


@app.context_processor
def inject_common() -> dict:
    return {
        "algorithms": ALGORITHMS,
        "logged_in": session.get("user_id") is not None,
        "user_id": session.get("user_id"),
    }


@app.route("/")
def index():
    user_id = session.get("user_id")
    method = request.args.get("method", "hybrid")
    if method not in {m for m, _ in ALGORITHMS}:
        method = "hybrid"

    if user_id is not None:
        recs = filter_collected(
            MODEL.recommend(int(user_id), k=6, method=method, exclude_seen=True)
        )
        method_name = dict(ALGORITHMS).get(method, "混合推荐")
        title = f"为用户 {user_id} 生成的{method_name}结果"
    else:
        recs = filter_collected(top_popular(6))
        title = "热门图书推荐（登录后可获得个性化推荐）"

    db = get_db()
    tag_cloud = db.execute(
        """
        SELECT t.tag_id, t.tag_name, COUNT(*) AS paper_count
        FROM paper_tags pt JOIN tags t ON t.tag_id = pt.tag_id
        GROUP BY t.tag_id, t.tag_name
        ORDER BY paper_count DESC
        LIMIT 14
        """
    ).fetchall()
    train_count = db.execute("SELECT COUNT(*) FROM user_interactions WHERE split='train'").fetchone()[0]
    test_count = db.execute("SELECT COUNT(*) FROM user_interactions WHERE split='test'").fetchone()[0]

    meta_row = db.execute(
        "SELECT COUNT(DISTINCT author), COUNT(DISTINCT publisher), MIN(pub_year), MAX(pub_year) "
        "FROM papers WHERE author <> ''"
    ).fetchone()

    algo = ALGORITHM_INFO.get(method, ALGORITHM_INFO["hybrid"])
    return render_template(
        "index.html",
        book_meta={
            "authors": meta_row[0],
            "publishers": meta_row[1],
            "year_min": meta_row[2],
            "year_max": meta_row[3],
        },
        title=title,
        papers=decorate(recs),
        method=method,
        tag_cloud=tag_cloud,
        algo_desc=algo[0],
        algo_detail=algo[1],
        stats={
            "users": MODEL.n_users,
            "papers": MODEL.n_items,
            "tags": MODEL.n_tags,
            "interactions": int(MODEL.train.nnz + MODEL.test.nnz),
            "train": train_count,
            "test": test_count,
        },
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        raw = request.form.get("user_id", "").strip()
        try:
            user_id = int(raw)
        except ValueError:
            error = "请输入数字用户 ID。"
        else:
            if 0 <= user_id < MODEL.n_users:
                session["user_id"] = user_id
                session["collected"] = []
                return redirect(url_for("index"))
            error = f"用户 ID 必须在 0 到 {MODEL.n_users - 1} 之间。"
    return render_template("login.html", error=error, max_user=MODEL.n_users - 1)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/cold_start", methods=["GET", "POST"])
def cold_start():
    db = get_db()
    popular_tags = db.execute(
        """
        SELECT t.tag_id, t.tag_name, COUNT(*) AS paper_count
        FROM paper_tags pt JOIN tags t ON t.tag_id = pt.tag_id
        GROUP BY t.tag_id, t.tag_name
        ORDER BY paper_count DESC
        LIMIT 40
        """
    ).fetchall()

    selected = []
    recs = []
    preset = request.args.get("tag", "").strip()
    if request.method == "GET" and preset.isdigit():
        selected = [int(preset)]
    if request.method == "POST":
        try:
            selected = [int(value) for value in request.form.getlist("tags")]
        except ValueError:
            selected = []
        if selected:
            recs = filter_collected(MODEL.recommend_by_tags(selected, k=12))
        else:
            session["cold_error"] = "请至少选择一个兴趣标签。"

    error = session.pop("cold_error", None)
    return render_template(
        "cold_start.html",
        popular_tags=popular_tags,
        selected=selected,
        papers=decorate(recs),
        error=error,
    )


@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    results = []
    if query:
        pattern = f"%{query}%"
        rows = get_db().execute(
            """
            SELECT paper_id, title, tags, author, publisher, pub_date, rating
            FROM papers
            WHERE title LIKE ? OR tags LIKE ? OR author LIKE ? OR publisher LIKE ?
            ORDER BY votes DESC, paper_id
            LIMIT 50
            """,
            (pattern, pattern, pattern, pattern),
        ).fetchall()
        results = [dict(row) for row in rows]
    return render_template("search.html", query=query, papers=results)


@app.route("/paper/<int:paper_id>")
def paper_detail(paper_id: int):
    if paper_id < 0 or paper_id >= MODEL.n_items:
        abort(404)
    info = MODEL.get_paper_info(paper_id)
    tags = MODEL.get_paper_tags(paper_id, limit=20)
    related = filter_collected(MODEL.recommend_by_tags([t["tag_id"] for t in tags], k=6))
    related = [vid for vid in related if vid[0] != paper_id]

    same_author = []
    if info.get("author"):
        rows = get_db().execute(
            "SELECT paper_id FROM papers WHERE author = ? AND paper_id <> ? "
            "ORDER BY votes DESC LIMIT 4",
            (info["author"], paper_id),
        ).fetchall()
        same_author = decorate([(row[0], 0.0) for row in rows])
        for item in same_author:
            item.pop("score", None)
    return render_template("paper.html", paper=info, tags=tags,
                           related=decorate(related), same_author=same_author)


@app.route("/collect/<int:paper_id>")
def collect(paper_id: int):
    if session.get("user_id") is None:
        return redirect(url_for("login"))
    collected = collected_ids()
    collected.add(paper_id)
    session["collected"] = sorted(collected)
    return redirect(request.referrer or url_for("index"))


@app.route("/admin")
def admin():
    db = get_db()
    stats = {
        "users": db.execute("SELECT COUNT(*) FROM meta WHERE key='users'").fetchone()[0] or MODEL.n_users,
        "papers": db.execute("SELECT COUNT(*) FROM papers").fetchone()[0],
        "tags": db.execute("SELECT COUNT(*) FROM tags").fetchone()[0],
        "train": db.execute("SELECT COUNT(*) FROM user_interactions WHERE split='train'").fetchone()[0],
        "test": db.execute("SELECT COUNT(*) FROM user_interactions WHERE split='test'").fetchone()[0],
    }
    stats["users"] = MODEL.n_users
    tag_cloud = db.execute(
        """
        SELECT t.tag_name, COUNT(*) AS paper_count
        FROM paper_tags pt JOIN tags t ON t.tag_id = pt.tag_id
        GROUP BY t.tag_name
        ORDER BY paper_count DESC
        LIMIT 30
        """
    ).fetchall()
    meta_row = db.execute(
        """
        SELECT COUNT(DISTINCT author), COUNT(DISTINCT publisher),
               MIN(pub_year), MAX(pub_year),
               SUM(CASE WHEN author <> '' THEN 1 ELSE 0 END),
               SUM(CASE WHEN publisher <> '' THEN 1 ELSE 0 END),
               SUM(CASE WHEN pub_date <> '' THEN 1 ELSE 0 END)
        FROM papers
        """
    ).fetchone()
    book_meta = {
        "authors": meta_row[0],
        "publishers": meta_row[1],
        "year_min": meta_row[2],
        "year_max": meta_row[3],
        "with_author": meta_row[4],
        "with_publisher": meta_row[5],
        "with_pub_date": meta_row[6],
        "total": stats["papers"],
    }
    top_authors = db.execute(
        "SELECT author, COUNT(*) AS n FROM papers WHERE author <> '' "
        "GROUP BY author ORDER BY n DESC, author LIMIT 12"
    ).fetchall()
    top_publishers = db.execute(
        "SELECT publisher, COUNT(*) AS n FROM papers WHERE publisher <> '' "
        "GROUP BY publisher ORDER BY n DESC, publisher LIMIT 12"
    ).fetchall()
    return render_template("admin.html", stats=stats, tag_cloud=tag_cloud,
                           book_meta=book_meta, top_authors=top_authors,
                           top_publishers=top_publishers)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
