#!/usr/bin/env python3
"""Run offline experiments and generate comparison plots for book recommendation."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# 中文字体
plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "SimSun"]
plt.rcParams["axes.unicode_minus"] = False

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from recommender import DEFAULT_DB, BookRecommender  # noqa: E402

METHODS = ["popularity", "usercf", "itemcf", "tag", "hybrid"]
METHOD_LABELS = {
    "popularity": "热门推荐", "usercf": "UserCF", "itemcf": "ItemCF",
    "tag": "标签画像", "hybrid": "混合推荐",
}
COLORS = {
    "popularity": "#999999", "usercf": "#4C78A8", "itemcf": "#F58518",
    "tag": "#54A24B", "hybrid": "#E45756",
}
KS = [5, 10, 20]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db_path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--result_dir", type=Path, default=PROJECT_ROOT / "results")
    return parser.parse_args()


def evaluate(args: argparse.Namespace) -> None:
    result_dir: Path = args.result_dir.resolve()
    result_dir.mkdir(parents=True, exist_ok=True)

    model = BookRecommender(args.db_path)
    records = []
    coverage = {m: {k: set() for k in KS} for m in METHODS}

    evaluated_users = 0
    for user_id in range(model.n_users):
        test_items = {int(i) for i in model.test.getrow(user_id).indices}
        if not test_items:
            continue
        evaluated_users += 1
        for method in METHODS:
            for k in KS:
                recs = model.recommend(user_id, k=k, method=method, exclude_train=True)
                rec_ids = [vid for vid, _ in recs]
                hits = len(set(rec_ids) & test_items)
                precision = hits / k
                recall = hits / len(test_items)
                f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
                coverage[method][k].update(rec_ids)
                records.append({
                    "method": method, "k": k, "user_id": user_id, "hits": hits,
                    "precision": precision, "recall": recall, "f1": f1,
                })
        if evaluated_users % 400 == 0:
            print(f"已评估 {evaluated_users} 个用户", flush=True)

    summary = {}
    for method in METHODS:
        summary[method] = {}
        for k in KS:
            rows = [r for r in records if r["method"] == method and r["k"] == k]
            summary[method][k] = {
                "precision": sum(r["precision"] for r in rows) / len(rows),
                "recall": sum(r["recall"] for r in rows) / len(rows),
                "f1": sum(r["f1"] for r in rows) / len(rows),
                "coverage": len(coverage[method][k]) / model.n_items,
            }

    with (result_dir / "evaluation_results.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["method", "k", "user_id", "hits", "precision", "recall", "f1"]
        )
        writer.writeheader()
        writer.writerows(records)

    (result_dir / "evaluation_summary.json").write_text(
        json.dumps({
            "evaluated_users": evaluated_users, "methods": METHODS, "ks": KS,
            "summary": summary,
        }, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    plot_metrics(summary, result_dir)
    print(json.dumps({"evaluated_users": evaluated_users, "summary": summary}, ensure_ascii=False, indent=2))


def plot_metrics(summary: dict, result_dir: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    for ax, metric in zip(axes, ["precision", "recall", "f1"]):
        for method in METHODS:
            ax.plot(KS, [summary[method][k][metric] for k in KS], marker="o",
                    label=METHOD_LABELS[method], color=COLORS[method])
        ax.set_title(f"{metric.upper()} @ K")
        ax.set_xlabel("K")
        ax.set_ylabel(metric)
        ax.grid(alpha=0.25)
    axes[-1].legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(result_dir / "fig1_metrics_by_k.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    for method in METHODS:
        ax.plot(KS, [summary[method][k]["coverage"] for k in KS], marker="o",
                label=METHOD_LABELS[method], color=COLORS[method])
    ax.set_title("覆盖率 Coverage @ K")
    ax.set_xlabel("K")
    ax.set_ylabel("Coverage")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(result_dir / "fig2_coverage_by_k.png", dpi=160)
    plt.close(fig)

    k = 10
    metrics = ["precision", "recall", "f1", "coverage"]
    x = np.arange(len(metrics))
    width = 0.15
    fig, ax = plt.subplots(figsize=(10, 5))
    for offset, method in enumerate(METHODS):
        values = [summary[method][k][m] for m in metrics]
        ax.bar(x + (offset - 2) * width, values, width,
               label=METHOD_LABELS[method], color=COLORS[method])
    ax.set_title("各算法在 K=10 时的对比")
    ax.set_xticks(x)
    ax.set_xticklabels([m.upper() for m in metrics])
    ax.grid(axis="y", alpha=0.25)
    ax.legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(result_dir / "fig3_algorithm_comparison_k10.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    evaluate(parse_args())
