#!/usr/bin/env python3
"""Capture system screenshots for the course design report."""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = PROJECT_ROOT / "screenshots"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:5000")
    parser.add_argument("--out_dir", type=Path, default=DEFAULT_OUT)
    return parser.parse_args()


def shot(page, out_dir: Path, name: str) -> None:
    path = out_dir / name
    page.screenshot(path=str(path), full_page=True)
    print(f"Saved {path}")


def main() -> None:
    args = parse_args()
    out_dir: Path = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel="msedge")
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        page.goto(args.base, wait_until="networkidle")
        shot(page, out_dir, "01_guest_home.png")

        page.goto(f"{args.base}/login", wait_until="networkidle")
        shot(page, out_dir, "02_login.png")
        page.fill("#user_id", "0")
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")
        shot(page, out_dir, "03_personalized_recommendation.png")

        page.goto(f"{args.base}/cold_start", wait_until="networkidle")
        checkboxes = page.locator('input[name="tags"]')
        for i in range(min(4, checkboxes.count())):
            checkboxes.nth(i).check()
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")
        shot(page, out_dir, "04_cold_start_result.png")

        page.goto(f"{args.base}/search?q=小说", wait_until="networkidle")
        shot(page, out_dir, "05_search_result.png")

        # 24 = 追风筝的人，作者字段下有多本图书，可展示完整的图书档案与同作者关联
        page.goto(f"{args.base}/paper/24", wait_until="networkidle")
        shot(page, out_dir, "06_paper_detail.png")

        page.goto(f"{args.base}/admin", wait_until="networkidle")
        shot(page, out_dir, "07_system_overview.png")

        browser.close()


if __name__ == "__main__":
    main()
