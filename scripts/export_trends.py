"""Fetch Google Trends "Trending Now" terms with the existing scraper in utils.py
and save them to data/trends.json for the GitHub Pages site.

Run by .github/workflows/fetch-trends.yml on a schedule; can also be run locally:
    python scripts/export_trends.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import create_session, fetch_google_trending_page  # noqa: E402

OUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "trends.json")


def main() -> None:
    session = create_session()
    payload = {"generated_at": int(time.time()), "geos": {}}
    for geo in ("US", "CA"):
        terms = fetch_google_trending_page(session, geo=geo)
        payload["geos"][geo] = terms[:200]
        print(f"{geo}: {len(terms)} terms")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
