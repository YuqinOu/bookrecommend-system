#!/usr/bin/env python3
"""生成课程设计报告用的系统架构图（中文）。"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "SimSun"]
plt.rcParams["axes.unicode_minus"] = False

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def box(ax, x, y, w, h, title, subtitle, color):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.02",
        linewidth=1.2, edgecolor=color, facecolor="white"))
    ax.text(x + 0.2, y + h - 0.3, title, fontsize=11, color=color, weight="bold")
    ax.text(x + 0.2, y + 0.35, subtitle, fontsize=9, color="#475569")


def main() -> None:
    fig, ax = plt.subplots(figsize=(11, 6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 6.2)
    ax.axis("off")

    layers = [
        (0.5, 4.6, 10, 1.2, "用户交互层", "用户登录 / 兴趣标签选择 / 图书搜索 / 收藏", "#2563eb"),
        (0.5, 3.1, 10, 1.2, "应用层（Flask B/S 架构）", "首页推荐 / 冷启动 / 图书检索 / 详情 / 系统概览", "#0f766e"),
        (0.5, 1.6, 10, 1.2, "推荐算法层", "热门推荐 / UserCF / ItemCF / 标签画像 / 混合推荐", "#d97706"),
        (0.5, 0.1, 10, 1.2, "数据层（SQLite + Douban-books-2020）", "用户 / 图书 / 类别标签 / 阅读交互 / 训练测试划分", "#7c3aed"),
    ]
    for x, y, w, h, title, subtitle, color in layers:
        box(ax, x, y, w, h, title, subtitle, color)

    for y1, y2 in [(4.6, 4.3), (3.1, 2.8), (1.6, 1.3)]:
        ax.add_patch(FancyArrowPatch((5.5, y1), (5.5, y2), arrowstyle="->", mutation_scale=12, color="#64748b"))
        ax.add_patch(FancyArrowPatch((5.7, y2), (5.7, y1), arrowstyle="->", mutation_scale=12, color="#64748b"))

    ax.set_title("个性化图书推荐系统架构图", fontsize=15, pad=12)
    fig.tight_layout()
    out = PROJECT_ROOT / "results" / "system_architecture.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=180, bbox_inches="tight")
    plt.close(fig)
    print(f"已保存 {out}")


if __name__ == "__main__":
    main()
