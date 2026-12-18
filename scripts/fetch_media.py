"""Count how often beauty media mention each brand, month by month.

Writes:
  data/media_articles.json  - every article seen (deduplicated store, last 13 months)
  data/media.json           - monthly counts per brand and region, plus recent headlines (read by the site)

Run daily by .github/workflows/fetch-media.yml; locally:  python scripts/fetch_media.py [--backfill]

Method
------
* Sources are the RSS feeds of beauty and fashion publications (see FEEDS).
  A feed that fails is skipped and reported; the rest still count.
* RSS only lists recent articles, so history is built up day by day.
  WordPress-based feeds can also be paged back in time (--backfill).
* An article counts once per brand it mentions in its title, summary or
  (when the feed includes it) body text.
* Names that are ordinary words ("Fresh", "Merit", "MAC") only count in a
  brand context; see PATTERNS.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import feedparser
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_PATH = os.path.join(ROOT, "data", "media_articles.json")
OUT_PATH = os.path.join(ROOT, "data", "media.json")
KEEP_DAYS = 400
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# (name, region, feed URL, WordPress-style paging supported)
FEEDS = [
    ("Allure", "US", "https://www.allure.com/feed/rss", False),
    ("Vogue", "US", "https://www.vogue.com/feed/rss", False),
    ("Glamour", "US", "https://www.glamour.com/feed/rss", False),
    ("Teen Vogue", "US", "https://www.teenvogue.com/feed/rss", False),
    ("Byrdie", "US", "https://www.byrdie.com/rss", False),
    ("InStyle", "US", "https://www.instyle.com/rss", False),
    ("Refinery29", "US", "https://www.refinery29.com/en-us/beauty/rss.xml", False),
    ("ELLE", "US", "https://www.elle.com/rss/beauty.xml/", False),
    ("Harper's Bazaar", "US", "https://www.harpersbazaar.com/rss/beauty.xml/", False),
    ("Cosmopolitan", "US", "https://www.cosmopolitan.com/rss/style-beauty.xml/", False),
    ("Women's Health", "US", "https://www.womenshealthmag.com/rss/beauty.xml/", False),
    ("Who What Wear", "US", "https://www.whowhatwear.com/rss", False),
    ("Into The Gloss", "US", "https://intothegloss.com/feed/", True),
    ("WWD Beauty", "US", "https://wwd.com/beauty-industry-news/feed/", True),
    ("Beauty Independent", "US", "https://www.beautyindependent.com/feed/", True),
    ("Glossy", "US", "https://www.glossy.co/beauty/feed/", True),
    ("Coveteur", "US", "https://coveteur.com/feeds/feed.rss", False),
    ("Fashionista", "US", "https://fashionista.com/.rss/excerpt/beauty", False),
    ("FASHION Magazine", "CA", "https://fashionmagazine.com/feed/", True),
    ("Chatelaine", "CA", "https://chatelaine.com/feed/", True),
    ("ELLE Canada", "CA", "https://www.ellecanada.com/feed/", True),
    ("The Kit", "CA", "https://thekit.ca/feed/", True),
    ("Flare", "CA", "https://www.flare.com/feed/", True),
]

# Brand -> (regex, case-sensitive?, categories). Same brand list as the search-interest job.
P = lambda s: r"(?<![\w-])" + s + r"(?![\w-])"
PATTERNS = {
    "Rare Beauty": (P(r"Rare Beauty"), False, "M"),
    "Fenty Beauty": (P(r"Fenty(?: Beauty| Skin)?"), False, "MS"),
    "NARS": (P(r"NARS"), True, "M"),
    "Charlotte Tilbury": (P(r"Charlotte Tilbury"), False, "MS"),
    "MAC": (P(r"(?:MAC Cosmetics|M·A·C|MAC (?:Lipstick|Studio|Retro|Ruby|Lip|Strobe|Fix\+|Prep|Pro|Squirt|Powder|Mineralize|Velvet|Lustreglass|Viva Glam))"), False, "M"),
    "Urban Decay": (P(r"Urban Decay"), False, "M"),
    "Too Faced": (P(r"Too Faced"), False, "M"),
    "Tarte": (P(r"Tarte"), True, "M"),
    "Benefit Cosmetics": (P(r"(?:Benefit Cosmetics|Benefit's|Benefit (?:Brow|Hoola|Benetint|POREfessional|They're Real|Precisely|Gimme|Roller|Fan Fest|BADgal))"), False, "M"),
    "Clinique": (P(r"Clinique"), False, "MS"),
    "Estée Lauder": (P(r"Est[ée]e Lauder"), False, "MS"),
    "Lancôme": (P(r"Lanc[ôo]me"), False, "MS"),
    "Maybelline": (P(r"Maybelline"), False, "M"),
    "L'Oréal": (P(r"L['’]Or[ée]al"), False, "MS"),
    "Revlon": (P(r"Revlon"), False, "M"),
    "NYX": (P(r"NYX"), False, "M"),
    "e.l.f.": (r"(?<![\w.])(?:e\.l\.f\.?|ELF Cosmetics|elf Cosmetics)(?!\w)", False, "MS"),
    "CeraVe": (P(r"CeraVe"), False, "S"),
    "The Ordinary": (r"(?<!of )(?<!Beyond )" + P(r"The Ordinary"), True, "S"),
    "Paula's Choice": (P(r"Paula['’]s Choice"), False, "S"),
    "Drunk Elephant": (P(r"Drunk Elephant"), False, "S"),
    "Tatcha": (P(r"Tatcha"), False, "S"),
    "Glossier": (P(r"Glossier"), False, "MS"),
    "Tower 28": (P(r"Tower ?28"), False, "M"),
    "Kosas": (P(r"Kosas"), False, "M"),
    "Patrick Ta": (P(r"Patrick Ta"), True, "M"),
    "Makeup by Mario": (P(r"Makeup by Mario"), False, "M"),
    "Natasha Denona": (P(r"Natasha Denona"), False, "M"),
    "Huda Beauty": (P(r"Huda Beauty"), False, "M"),
    "Anastasia Beverly Hills": (P(r"(?:Anastasia Beverly Hills|ABH)"), True, "M"),
    "Morphe": (P(r"Morphe"), False, "M"),
    "Laura Mercier": (P(r"Laura Mercier"), False, "M"),
    "Bobbi Brown": (P(r"Bobbi Brown"), False, "M"),
    "Dior Beauty": (P(r"Dior"), True, "MS"),
    "Chanel Beauty": (P(r"Chanel"), True, "MS"),
    "YSL Beauty": (P(r"(?:YSL|Yves Saint Laurent)"), True, "M"),
    "Tom Ford Beauty": (P(r"Tom Ford"), True, "M"),
    "Hourglass": (P(r"Hourglass (?:Cosmetics|Ambient|Vanish|Unreal|Veil|Phantom|Arch|Caution|Equilibrium|Confession|Scattered|Curator|Ghost|Retouch|Airbrush|Vanish)"), False, "M"),
    "ColourPop": (P(r"Colou?rPop"), False, "M"),
    "IT Cosmetics": (P(r"IT Cosmetics"), True, "M"),
    "Fresh": (P(r"Fresh (?:Beauty|Sugar|Soy|Rose|Black Tea|Kombucha|Lotus|Vitamin Nectar|Umbrian|Crème Ancienne|Creme Ancienne|Peony)"), True, "S"),
    "Laneige": (P(r"Laneige"), False, "S"),
    "Innisfree": (P(r"Innisfree"), False, "S"),
    "COSRX": (P(r"COSRX"), False, "S"),
    "Rhode": (P(r"Rhode(?! Island)"), True, "MS"),
    "Saie": (P(r"Saie"), True, "M"),
    "Merit": (P(r"(?:Merit Beauty|Merit['’]s|Merit (?:Flush|Bronze|Day Glow|Solo|Signature|Minimalist|Shade Slick|Clean Lash|Great Skin|Retinol|Brow))"), True, "M"),
    "Armani Beauty": (P(r"(?:Armani Beauty|Giorgio Armani Beauty|Armani (?:Luminous|Lip|Power Fabric|Neo Nude|My Way|Acqua))"), False, "M"),
    "Haus Labs": (P(r"Haus Labs"), False, "M"),
    "Milk Makeup": (P(r"Milk Makeup"), False, "M"),
    "Beautyblender": (P(r"Beauty ?blender"), False, "M"),
    "bareMinerals": (P(r"bare ?Minerals"), False, "M"),
    "Ami Colé": (P(r"Ami Col[ée]"), False, "M"),
    "Biossance": (P(r"Biossance"), False, "S"),
    "belif": (P(r"belif"), False, "S"),
    "Beauty of Joseon": (P(r"Beauty of Joseon"), False, "S"),
    "Supergoop!": (P(r"Supergoop!?"), False, "S"),
    "Shiseido": (P(r"Shiseido"), False, "S"),
    "Sol de Janeiro": (P(r"Sol de Janeiro"), False, "S"),
    "Pat McGrath Labs": (P(r"Pat McGrath"), False, "M"),
    "Tula": (P(r"Tula(?: Skincare|['’]s| Skin)"), True, "S"),
    "Ahava": (P(r"Ahava"), False, "S"),
    "Algenist": (P(r"Algenist"), False, "S"),
    "ANUA": (P(r"Anua"), False, "S"),
    "Aquaphor": (P(r"Aquaphor"), False, "S"),
    "Ardell": (P(r"Ardell"), True, "M"),
    "OUAI": (P(r"OUAI"), False, "S"),
    "about-face": (r"(?:about-face (?:Beauty|Eye Paint|Matte Fluid|Light Lock|Shadow|Lip)|Halsey['’]s about-face)", False, "M"),
}
COMPILED = {b: re.compile(p, 0 if cs else re.IGNORECASE) for b, (p, cs, _) in PATTERNS.items()}


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def fetch_feed(session: requests.Session, url: str) -> Optional[feedparser.FeedParserDict]:
    try:
        r = session.get(url, timeout=25)
    except requests.RequestException as exc:
        print(f"    error {url}: {exc}")
        return None
    if r.status_code != 200:
        print(f"    HTTP {r.status_code} {url}")
        return None
    parsed = feedparser.parse(r.content)
    return parsed if parsed.entries else None


def entry_record(e, source: str, geo: str) -> Optional[dict]:
    link = e.get("link") or e.get("id")
    if not link:
        return None
    ts = e.get("published_parsed") or e.get("updated_parsed")
    if not ts:
        return None
    dt = datetime(*ts[:6], tzinfo=timezone.utc)
    body = " ".join(c.get("value", "") for c in e.get("content", []) if isinstance(c, dict))
    text = clean(" ".join([e.get("title", ""), e.get("summary", ""), body]))
    brands = sorted(b for b, rx in COMPILED.items() if rx.search(text))
    return {"id": hashlib.sha1(link.encode()).hexdigest()[:16], "d": dt.strftime("%Y-%m-%d"),
            "s": source, "g": geo, "t": clean(e.get("title", ""))[:200], "u": link, "b": brands}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", type=int, default=0, help="pages to walk back on WordPress feeds")
    args = ap.parse_args()

    try:
        with open(STORE_PATH, encoding="utf-8") as f:
            store: Dict[str, dict] = {a["id"]: a for a in json.load(f)}
    except (OSError, ValueError):
        store = {}
    before = len(store)

    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"})
    status = []
    for name, geo, url, paged in FEEDS:
        pages = max(1, args.backfill) if paged else 1
        got = new = 0
        for page in range(1, pages + 1):
            u = url if page == 1 else f"{url}{'&' if '?' in url else '?'}paged={page}"
            feed = fetch_feed(s, u)
            if not feed:
                break
            for e in feed.entries:
                rec = entry_record(e, name, geo)
                if not rec:
                    continue
                got += 1
                if rec["id"] not in store:
                    store[rec["id"]] = rec
                    new += 1
            time.sleep(1)
        status.append({"name": name, "geo": geo, "ok": got > 0, "items": got, "new": new})
        print(f"  {name:20s} {geo}  items {got:4d}  new {new:4d}", flush=True)

    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    articles = sorted((a for a in store.values() if a["d"] >= cutoff), key=lambda a: a["d"], reverse=True)
    os.makedirs(os.path.dirname(STORE_PATH), exist_ok=True)
    with open(STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(articles, f, ensure_ascii=False, separators=(",", ":"))

    # Aggregate per month / region
    months: Dict[str, dict] = defaultdict(lambda: {"total": defaultdict(int), "brands": defaultdict(lambda: defaultdict(int)),
                                                    "sources": defaultdict(set)})
    headlines: Dict[str, Dict[str, List[dict]]] = defaultdict(lambda: defaultdict(list))
    for a in articles:
        m = months[a["d"][:7]]
        for geo in (a["g"], "ALL"):
            m["total"][geo] += 1
            m["sources"][geo].add(a["s"])
            for b in a["b"]:
                m["brands"][geo][b] += 1
        for b in a["b"]:
            for geo in (a["g"], "ALL"):
                if len(headlines[geo][b]) < 5:
                    headlines[geo][b].append({"t": a["t"], "u": a["u"], "s": a["s"], "d": a["d"]})

    first_seen = min((a["d"] for a in articles), default=None)
    out = {
        "generated_at": int(time.time()),
        "first_article": first_seen,
        "collection_started": None,
        "feeds": status,
        "brands": {b: {"cats": c} for b, (_, _, c) in PATTERNS.items()},
        "months": {k: {"total": dict(v["total"]),
                       "sources": {g: sorted(x) for g, x in v["sources"].items()},
                       "brands": {g: dict(x) for g, x in v["brands"].items()}}
                   for k, v in sorted(months.items())},
        "headlines": {g: dict(x) for g, x in headlines.items()},
    }
    prev = None
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    out["collection_started"] = (prev or {}).get("collection_started") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    ok = sum(1 for x in status if x["ok"])
    print(f"Feeds OK {ok}/{len(FEEDS)}; articles stored {len(articles)} (+{len(store) - before} new)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
