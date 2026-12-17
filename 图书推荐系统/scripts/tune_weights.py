#!/usr/bin/env python3
"""Grid-search the hybrid weights on the Douban book dataset."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from recommender import BookRecommender, row_normalize_max  # noqa: E402

KS = [5, 10, 20]
CANDIDATES = [
    (0.35, 0.30, 0.25, 0.10),
    (0.10, 0.55, 0.20, 0.15),
    (0.05, 0.60, 0.20, 0.15),
    (0.05, 0.55, 0.25, 0.15),
    (0.10, 0.50, 0.25, 0.15),
    (0.05, 0.65, 0.15, 0.15),
    (0.00, 0.60, 0.25, 0.15),
    (0.10, 0.60, 0.20, 0.10),
    (0.05, 0.50, 0.30, 0.15),
    (0.00, 0.50, 0.35, 0.15),
]


def main() -> None:
    model = BookRecommender()
    users = []
    for u in range(model.n_users):
        items = {int(i) for i in model.test.getrow(u).indices}
        if items:
            users.append((u, items))
    print("evaluated users:", len(users))

    pop = model.scores["popularity"]
    ucf = model.scores["usercf"]
    icf = model.scores["itemcf"]
    tag = model.scores["tag"]

    results = []
    for weights in CANDIDATES:
        model.scores["hybrid"] = row_normalize_max(
            weights[0] * pop + weights[1] * ucf + weights[2] * icf + weights[3] * tag
        )
        agg = {k: {"p": 0.0, "r": 0.0, "f": 0.0, "cover": set()} for k in KS}
        for u, test_items in users:
            for k in KS:
                recs = model.recommend(u, k=k, method="hybrid", exclude_train=True)
                ids = [vid for vid, _ in recs]
                hits = len(set(ids) & test_items)
                p, r = hits / k, hits / len(test_items)
                f = 2 * p * r / (p + r) if p + r else 0.0
                agg[k]["p"] += p
                agg[k]["r"] += r
                agg[k]["f"] += f
                agg[k]["cover"].update(ids)
        n = len(users)
        line = {
            "weights": weights,
            "f1_10": agg[10]["f"] / n,
            "p_10": agg[10]["p"] / n,
            "r_10": agg[10]["r"] / n,
            "cover_10": len(agg[10]["cover"]) / model.n_items,
            "f1_20": agg[20]["f"] / n,
            "cover_20": len(agg[20]["cover"]) / model.n_items,
        }
        results.append(line)
        print(f"{weights}  P@10={line['p_10']:.4f} R@10={line['r_10']:.4f} "
              f"F1@10={line['f1_10']:.4f} C@10={line['cover_10']:.4f} "
              f"F1@20={line['f1_20']:.4f} C@20={line['cover_20']:.4f}", flush=True)

    best = max(results, key=lambda x: x["f1_10"] + x["f1_20"])
    print("\nBEST:", best)


if __name__ == "__main__":
    main()
