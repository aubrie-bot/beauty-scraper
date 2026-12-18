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

import xml.etree.ElementTree as ET  # noqa: E402

from utils import create_session, fetch_google_trending_page, sanitize_text, dedupe_strings  # noqa: E402

RSS_URL = "https://trends.google.com/trending/rss?geo={geo}"


def fetch_trending_rss(session, geo):
    """Real trending searches from Google's official Trending Now RSS feed.

    The HTML page used by utils.fetch_google_trending_page is rendered with
    JavaScript, so a plain requests + BeautifulSoup fetch only sees menu text.
    The RSS feed carries the actual trend titles plus related news headlines.
    """
    resp = session.get(RSS_URL.format(geo=geo), timeout=20)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    terms = []
    for item in root.iter("item"):
        title = item.findtext("title")
        if title:
            terms.append(sanitize_text(title, 120))
        for child in item.iter():  # news titles sit inside <ht:news_item>
            if child.tag.endswith("news_item_title") and child.text:
                terms.append(sanitize_text(child.text, 120))
    return dedupe_strings([t for t in terms if t])

OUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "trends.json")


def main() -> None:
    session = create_session()
    payload = {"generated_at": int(time.time()), "geos": {}}
    for geo in ("US", "CA"):
        try:
            terms = fetch_trending_rss(session, geo)
            source = "rss"
        except Exception as exc:  # fall back to the original HTML scraper
            print(f"{geo}: RSS failed ({exc}); using HTML scraper")
            terms = fetch_google_trending_page(session, geo=geo)
            source = "html"
        payload["geos"][geo] = terms[:200]
        payload.setdefault("source", {})[geo] = source
        print(f"{geo}: {len(terms)} terms via {source}")

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
