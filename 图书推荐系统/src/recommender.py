#!/usr/bin/env python3
"""Sparse recommenders for the Douban-books-2020 book recommendation system.

Algorithms: popularity, UserCF, ItemCF, tag-profile content, hybrid.
Book entities are stored in the `papers` table to reuse the atomic schema.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
from scipy import sparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "data" / "processed" / "litrec.db"


def keep_top_k(matrix: sparse.csr_matrix, k: int) -> sparse.csr_matrix:
    """Keep the k largest non-zero values in each row of a CSR matrix."""
    matrix = matrix.tocsr()
    rows, cols, data = [], [], []
    for row in range(matrix.shape[0]):
        start, end = matrix.indptr[row], matrix.indptr[row + 1]
        if start == end:
            continue
        values = matrix.data[start:end]
        indices = matrix.indices[start:end]
        if len(values) > k:
            chosen = np.argpartition(values, -k)[-k:]
            values, indices = values[chosen], indices[chosen]
        rows.extend([row] * len(indices))
        cols.extend(indices.tolist())
        data.extend(values.tolist())
    return sparse.csr_matrix(
        (np.asarray(data, dtype=np.float32), (np.asarray(rows), np.asarray(cols))),
        shape=matrix.shape,
    )


def row_normalize_max(matrix: sparse.csr_matrix | np.ndarray) -> sparse.csr_matrix:
    """Scale each row so its maximum absolute value is <= 1."""
    if sparse.issparse(matrix):
        matrix = matrix.tocsr().astype(np.float32)
        row_max = np.asarray(matrix.max(axis=1).todense()).ravel()
    else:
        matrix = np.asarray(matrix, dtype=np.float32)
        row_max = np.max(np.abs(matrix), axis=1)
    row_max = np.where(row_max > 0, row_max, 1.0)
    if sparse.issparse(matrix):
        inv = sparse.diags(1.0 / row_max, format="csr")
        return (inv @ matrix).tocsr()
    return matrix / row_max[:, None]


class BookRecommender:
    """Build popularity, UserCF, ItemCF, tag-profile and hybrid recommenders."""

    def __init__(self, db_path: Path | str = DEFAULT_DB, neighbor_k: int = 40):
        self.db_path = Path(db_path)
        self.neighbor_k = neighbor_k
        self._load_data()
        self._build_matrices()

    def _load_data(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            interactions = conn.execute(
                "SELECT user_id, paper_id, split FROM user_interactions"
            ).fetchall()
            paper_tags = conn.execute("SELECT paper_id, tag_id FROM paper_tags").fetchall()
            max_paper = conn.execute("SELECT MAX(paper_id) FROM papers").fetchone()[0]
            max_tag = conn.execute("SELECT MAX(tag_id) FROM tags").fetchone()[0]
        finally:
            conn.close()

        self.n_items = int(max_paper) + 1
        self.n_tags = int(max_tag) + 1
        self.n_users = max(int(row[0]) for row in interactions) + 1

        train_rows = [r for r in interactions if r[2] == "train"]
        test_rows = [r for r in interactions if r[2] == "test"]

        def to_csr(rows):
            if not rows:
                return sparse.csr_matrix((self.n_users, self.n_items), dtype=np.float32)
            users = np.asarray([r[0] for r in rows], dtype=np.int32)
            items = np.asarray([r[1] for r in rows], dtype=np.int32)
            values = np.ones(len(rows), dtype=np.float32)
            return sparse.csr_matrix(
                (values, (users, items)), shape=(self.n_users, self.n_items), dtype=np.float32
            )

        self.train = to_csr(train_rows).tocsr()
        self.test = to_csr(test_rows).tocsr()
        self.seen = (self.train + self.test).tocsr()
        self.seen.data[:] = 1.0

        paper_ids = np.asarray([r[0] for r in paper_tags], dtype=np.int32)
        tag_ids = np.asarray([r[1] for r in paper_tags], dtype=np.int32)
        values = np.ones(len(paper_tags), dtype=np.float32)
        self.item_tag = sparse.csr_matrix(
            (values, (paper_ids, tag_ids)), shape=(self.n_items, self.n_tags), dtype=np.float32
        )

        self.popularity = np.asarray(self.train.sum(axis=0)).ravel().astype(np.float32)

    def _build_matrices(self) -> None:
        # UserCF: cosine similarity over user-book interactions.
        user_norm = np.sqrt(np.asarray(self.train.multiply(self.train).sum(axis=1)).ravel())
        user_norm[user_norm == 0] = 1.0
        inv_user = sparse.diags(1.0 / user_norm, format="csr")
        user_sim = inv_user @ (self.train @ self.train.T) @ inv_user
        user_sim.setdiag(0)
        user_sim.eliminate_zeros()
        self.user_sim = keep_top_k(user_sim.tocsr(), self.neighbor_k)

        # ItemCF: cosine similarity over book co-collection.
        item_norm = np.sqrt(np.asarray(self.train.multiply(self.train).sum(axis=0)).ravel())
        item_norm[item_norm == 0] = 1.0
        inv_item = sparse.diags(1.0 / item_norm, format="csr")
        item_sim = inv_item @ (self.train.T @ self.train) @ inv_item
        item_sim.setdiag(0)
        item_sim.eliminate_zeros()
        self.item_sim = keep_top_k(item_sim.tocsr(), self.neighbor_k)

        # Tag profile: user -> tag preference -> book.
        self.user_tag = row_normalize_max(self.train @ self.item_tag)
        self.user_tag_scores = row_normalize_max(self.user_tag @ self.item_tag.T)

        self.user_scores = row_normalize_max(self.user_sim @ self.train)
        self.item_scores = row_normalize_max(self.train @ self.item_sim)

        popularity_score = row_normalize_max(np.tile(self.popularity, (self.n_users, 1)))
        self.scores = {
            "popularity": popularity_score,
            "usercf": self.user_scores,
            "itemcf": self.item_scores,
            "tag": self.user_tag_scores,
            "hybrid": row_normalize_max(
                0.05 * popularity_score
                + 0.55 * self.user_scores
                + 0.25 * self.item_scores
                + 0.15 * self.user_tag_scores
            ),
        }

    def _score_row(self, user_id: int, method: str) -> np.ndarray:
        score = self.scores[method]
        if sparse.issparse(score):
            row = score.getrow(user_id).toarray().ravel()
        else:
            row = score[user_id]
        return np.asarray(row, dtype=np.float32)

    def recommend(
        self,
        user_id: int,
        k: int = 10,
        method: str = "hybrid",
        exclude_train: bool = True,
        exclude_seen: bool = False,
    ) -> list[tuple[int, float]]:
        """Return top-k book IDs and scores for an existing user."""
        if method not in self.scores:
            raise ValueError(f"Unknown method: {method}")
        if user_id < 0 or user_id >= self.n_users:
            return []

        scores = self._score_row(user_id, method)
        exclude = set()
        if exclude_seen:
            exclude.update(int(x) for x in self.seen.getrow(user_id).indices)
        elif exclude_train:
            exclude.update(int(x) for x in self.train.getrow(user_id).indices)

        candidates = [(int(i), float(scores[i])) for i in np.argsort(-scores)[: k * 5]]
        candidates = [(i, s) for i, s in candidates if i not in exclude and s > 0]
        candidates.sort(key=lambda item: item[1], reverse=True)
        candidates = candidates[:k]

        if len(candidates) < k:
            for vid in np.argsort(-self.popularity):
                vid = int(vid)
                if vid in exclude or any(vid == c[0] for c in candidates):
                    continue
                candidates.append((vid, 0.0))
                if len(candidates) >= k:
                    break
        return candidates

    def recommend_by_tags(self, tag_ids: list[int], k: int = 10) -> list[tuple[int, float]]:
        """Cold-start recommendation for a new user based on selected tags."""
        valid = [int(t) for t in tag_ids if 0 <= int(t) < self.n_tags]
        if not valid:
            return [(int(i), 0.0) for i in np.argsort(-self.popularity)[:k]]
        tag_vector = np.zeros((1, self.n_tags), dtype=np.float32)
        tag_vector[0, valid] = 1.0
        scores = (sparse.csr_matrix(tag_vector) @ self.item_tag.T).toarray().ravel()
        scores = row_normalize_max(scores.reshape(1, -1)).ravel()
        ranked = np.argsort(-scores)[:k]
        return [(int(i), float(scores[i])) for i in ranked if scores[i] > 0]

    def get_paper_info(self, paper_id: int) -> dict:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT paper_id,title,tags,rating,votes,raw_id,"
                "author,publisher,pub_date,pub_year FROM papers WHERE paper_id=?",
                (paper_id,),
            ).fetchone()
            if row is None:
                return {"paper_id": paper_id, "title": f"图书 {paper_id}", "tags": "",
                        "rating": 0.0, "votes": 0, "raw_id": "",
                        "author": "", "publisher": "", "pub_date": "", "pub_year": None}
            return dict(row)
        finally:
            conn.close()

    def get_paper_tags(self, paper_id: int, limit: int = 8) -> list[dict]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT t.tag_id, t.tag_name
                FROM paper_tags pt JOIN tags t ON t.tag_id = pt.tag_id
                WHERE pt.paper_id = ?
                ORDER BY t.tag_name
                LIMIT ?
                """,
                (paper_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()


if __name__ == "__main__":
    model = BookRecommender()
    print("users/items/tags:", model.n_users, model.n_items, model.n_tags)
    print("hybrid rec for user 0:", model.recommend(0, k=5, method="hybrid"))
    print("cold start tags [1,2,3]:", model.recommend_by_tags([1, 2, 3], k=3))
