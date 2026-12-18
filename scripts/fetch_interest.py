"""Monthly Google search interest per beauty brand, for the GitHub Pages site.

Writes data/interest.json. Run by .github/workflows/fetch-interest.yml (weekly);
can also be run locally:  python scripts/fetch_interest.py

How the numbers are built
-------------------------
* Source: Google Trends "interest over time", past 12 months, category
  44 (Beauty & Fitness), so that ambiguous names are read in a beauty
  context. Every brand is measured as a search term; names that are common
  words or fashion houses get a qualified term ("rhode skin", "dior beauty"),
  which undercounts somewhat. (Topic entities were tested and rejected.)
* Google scales every request 0-100 on its own, and allows only 5 terms
  per request. To put ~70 brands on one scale, every request contains the
  same anchor brand plus 4 others; each request is rescaled so the
  anchor's 12-month series matches the first request's.
* Index: 100 = the anchor brand's average weekly interest over the
  12 months. A brand at 250 drew about 2.5x the anchor's searches.
* Weekly points are averaged into calendar months. The current month is
  marked partial.
* Google rounds to whole numbers, so brands far smaller than the anchor
  would round to 0. They get a second pass against a smaller "bridge"
  brand whose index is known from the first pass. Brands still tiny after
  that are flagged "low_precision".

Google Trends has no public API; this calls the same endpoints the
website uses. If a request is refused (HTTP 429), the script waits and
retries, and any brand it still cannot fetch keeps its previous values.
"""
import json
import os
import random
import re
import sys
import unicodedata
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "interest.json")
TOPICS_PATH = os.path.join(ROOT, "data", "brand_topics.json")

GEOS = ["US", "CA"]
TIMEFRAME = "today 12-m"
CATEGORY = 44  # Beauty & Fitness
ANCHOR = "Clinique"
BATCH = 4  # + anchor = 5 terms, Google's maximum
USE_TOPICS = False  # see note in main()

# name shown on the site -> (search query, categories)
# M = makeup, S = skincare. Queries are disambiguated where the bare name
# is a common word or a fashion house.
BRANDS: Dict[str, tuple] = {
    "Rare Beauty": ("rare beauty", "M"),
    "Fenty Beauty": ("fenty beauty", "MS"),
    "NARS": ("nars", "M"),
    "Charlotte Tilbury": ("charlotte tilbury", "MS"),
    "MAC": ("mac cosmetics", "M"),
    "Urban Decay": ("urban decay", "M"),
    "Too Faced": ("too faced", "M"),
    "Tarte": ("tarte", "M"),
    "Benefit Cosmetics": ("benefit cosmetics", "M"),
    "Clinique": ("clinique", "MS"),
    "Estée Lauder": ("estee lauder", "MS"),
    "Lancôme": ("lancome", "MS"),
    "Maybelline": ("maybelline", "M"),
    "L'Oréal": ("l'oreal", "MS"),
    "Revlon": ("revlon", "M"),
    "NYX": ("nyx", "M"),
    "e.l.f.": ("elf cosmetics", "MS"),
    "CeraVe": ("cerave", "S"),
    "The Ordinary": ("the ordinary", "S"),
    "Paula's Choice": ("paula's choice", "S"),
    "Drunk Elephant": ("drunk elephant", "S"),
    "Tatcha": ("tatcha", "S"),
    "Glossier": ("glossier", "MS"),
    "Tower 28": ("tower 28", "M"),
    "Kosas": ("kosas", "M"),
    "Patrick Ta": ("patrick ta", "M"),
    "Makeup by Mario": ("makeup by mario", "M"),
    "Natasha Denona": ("natasha denona", "M"),
    "Huda Beauty": ("huda beauty", "M"),
    "Anastasia Beverly Hills": ("anastasia beverly hills", "M"),
    "Morphe": ("morphe", "M"),
    "Laura Mercier": ("laura mercier", "M"),
    "Bobbi Brown": ("bobbi brown", "M"),
    "Dior Beauty": ("dior beauty", "MS"),
    "Chanel Beauty": ("chanel beauty", "MS"),
    "YSL Beauty": ("ysl beauty", "M"),
    "Tom Ford Beauty": ("tom ford beauty", "M"),
    "Hourglass": ("hourglass cosmetics", "M"),
    "ColourPop": ("colourpop", "M"),
    "IT Cosmetics": ("it cosmetics", "M"),
    "Fresh": ("fresh skincare", "S"),
    "Laneige": ("laneige", "S"),
    "Innisfree": ("innisfree", "S"),
    "COSRX": ("cosrx", "S"),
    "Rhode": ("rhode skin", "MS"),
    "Saie": ("saie", "M"),
    "Merit": ("merit beauty", "M"),
    "Armani Beauty": ("armani beauty", "M"),
    "Haus Labs": ("haus labs", "M"),
    "Milk Makeup": ("milk makeup", "M"),
    "Beautyblender": ("beautyblender", "M"),
    "bareMinerals": ("bareminerals", "M"),
    "Ami Colé": ("ami cole", "M"),
    "Biossance": ("biossance", "S"),
    "belif": ("belif", "S"),
    "Beauty of Joseon": ("beauty of joseon", "S"),
    "Supergoop!": ("supergoop", "S"),
    "Shiseido": ("shiseido", "S"),
    "Sol de Janeiro": ("sol de janeiro", "S"),
    "Pat McGrath Labs": ("pat mcgrath", "M"),
    "Tula": ("tula skincare", "S"),
    "Ahava": ("ahava", "S"),
    "Algenist": ("algenist", "S"),
    "ANUA": ("anua", "S"),
    "Aquaphor": ("aquaphor", "S"),
    "Ardell": ("ardell", "M"),
    "OUAI": ("ouai", "S"),
    "about-face": ("about face makeup", "M"),
}

BASE = "https://trends.google.com/trends/api"

# Name to type into Google's topic search when it differs from the display name.
TOPIC_LOOKUP = {"e.l.f.": "e.l.f. Cosmetics", "MAC": "MAC Cosmetics", "Dior Beauty": "Dior",
                "Chanel Beauty": "Chanel", "YSL Beauty": "Yves Saint Laurent Beauté",
                "Tom Ford Beauty": "Tom Ford Beauty", "Fresh": "Fresh beauty",
                "Rhode": "Rhode Skin", "Merit": "Merit Beauty", "Tula": "Tula Skincare",
                "Pat McGrath Labs": "Pat McGrath Labs", "Hourglass": "Hourglass Cosmetics",
                "Benefit Cosmetics": "Benefit Cosmetics", "Armani Beauty": "Giorgio Armani Beauty"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


class Trends:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        self._warm()

    def _warm(self) -> None:
        # Sets the NID cookie Google expects on API calls.
        try:
            self.s.get("https://trends.google.com/trends/explore?geo=US", timeout=20)
        except requests.RequestException:
            pass

    def _get(self, url: str, params: dict) -> dict:
        delay = 60
        for attempt in range(5):
            r = self.s.get(url, params=params, timeout=30)
            if r.status_code == 200:
                text = r.text
                return json.loads(text[text.index("{"):])
            if r.status_code in (429, 503):
                print(f"    HTTP {r.status_code}; waiting {delay}s (attempt {attempt + 1})", flush=True)
                time.sleep(delay + random.uniform(0, 15))
                delay = min(delay * 2, 600)
                self._warm()
                continue
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        raise RuntimeError("gave up after repeated 429s")

    def interest(self, queries: List[str], geo: str) -> Dict[str, List[dict]]:
        req = {"comparisonItem": [{"keyword": q, "geo": geo, "time": TIMEFRAME} for q in queries],
               "category": CATEGORY, "property": ""}
        explore = self._get(f"{BASE}/explore", {"hl": "en-US", "tz": "0", "req": json.dumps(req)})
        widget = next(w for w in explore["widgets"] if w["id"] == "TIMESERIES")
        time.sleep(random.uniform(1.5, 3))
        data = self._get(f"{BASE}/widgetdata/multiline",
                         {"hl": "en-US", "tz": "0", "req": json.dumps(widget["request"]), "token": widget["token"]})
        rows = data["default"]["timelineData"]
        return {q: [{"t": int(row["time"]), "v": row["value"][i], "partial": bool(row.get("isPartial"))}
                    for row in rows] for i, q in enumerate(queries)}


def monthly(points: List[dict]) -> Dict[str, dict]:
    """Average weekly points into calendar months (a week belongs to the month of its midpoint)."""
    buckets: Dict[str, List[float]] = defaultdict(list)
    partial: Dict[str, bool] = defaultdict(bool)
    for p in points:
        mid = datetime.fromtimestamp(p["t"], tz=timezone.utc) + timedelta(days=3)
        key = mid.strftime("%Y-%m")
        buckets[key].append(p["v"])
        partial[key] |= p["partial"]
    return {k: {"mean": sum(v) / len(v), "weeks": len(v), "partial": partial[k]} for k, v in buckets.items()}


def load_json(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


TOPIC_TYPE_HINTS = ("cosmetic", "beauty", "makeup", "skin", "brand", "company", "manufacturer",
                    "fashion", "perfume", "fragrance", "retail", "product")


def resolve_topics(client: "Trends") -> Dict[str, Optional[dict]]:
    """Map each brand to a Google Trends topic (Knowledge Graph entity) where one clearly exists.

    Topics count every search about the brand, whatever the wording, and are not
    confused with ordinary words. Results are cached in data/brand_topics.json;
    edit that file to override a choice (set a brand to null to force a plain search term).
    """
    cache = load_json(TOPICS_PATH) or {}
    changed = False
    for name in BRANDS:
        if name in cache:
            continue
        lookup = TOPIC_LOOKUP.get(name, name)
        try:
            res = client._get(f"{BASE}/autocomplete/{requests.utils.quote(lookup)}", {"hl": "en-US", "tz": "0"})
        except Exception as exc:
            print(f"    topic lookup failed for {name}: {exc}", flush=True)
            continue
        want = norm(lookup)
        pick = None
        for t in res.get("default", {}).get("topics", []):
            title, typ = t.get("title", ""), t.get("type", "")
            nt = norm(title)
            if (nt in (want, norm(name)) or nt.startswith(norm(name)) or want.startswith(nt)) and nt \
                    and any(h in typ.lower() for h in TOPIC_TYPE_HINTS):
                pick = {"mid": t["mid"], "title": title, "type": typ}
                break
        cache[name] = pick
        changed = True
        print(f"    topic {name!r}: {pick and (pick['title'] + ' — ' + pick['type'])}", flush=True)
        time.sleep(random.uniform(1.5, 3))
    if changed:
        os.makedirs(os.path.dirname(TOPICS_PATH), exist_ok=True)
        with open(TOPICS_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1, sort_keys=True)
    return cache


def run_batches(client, geo, anchor_key, keys, errors):
    """Query `keys` in groups of 4, each with `anchor_key`. Returns raw series per key plus each batch's anchor series."""
    out = {}
    for i in range(0, len(keys), BATCH):
        chunk = keys[i:i + BATCH]
        try:
            res = client.interest([anchor_key] + chunk, geo)
        except Exception as exc:
            errors.append(f"{geo} {chunk}: {exc}")
            print(f"    {geo} {chunk}: {exc}", flush=True)
            continue
        a = res[anchor_key]
        for k in chunk:
            out[k] = {"raw": res[k], "anchor_raw": a}
        print(f"    {len(chunk)} terms vs anchor (anchor peak {max(p['v'] for p in a)})", flush=True)
        time.sleep(random.uniform(8, 15))
    return out


def main() -> int:
    previous = load_json(OUT_PATH)
    client = Trends()
    # Topics were tried and rejected: Google's best topic match was often a single product
    # ("COSRX" -> one cleanser) or a whole fashion/corporate group ("Chanel", "L'Oréal"),
    # and mixing topics with search terms makes brands incomparable. Every brand uses a
    # search term, so all brands are measured the same way.
    topics: Dict[str, Optional[dict]] = {}
    if USE_TOPICS:
        print("== resolving topics", flush=True)
        topics = resolve_topics(client)
    key_of = {n: (topics[n]["mid"] if topics.get(n) else BRANDS[n][0]) for n in BRANDS}
    now_key = datetime.now(timezone.utc).strftime("%Y-%m")
    out = {"generated_at": int(time.time()), "anchor": ANCHOR, "timeframe": TIMEFRAME,
           "category": "Beauty & Fitness (44)", "months": [], "partial_months": [], "geos": {}, "errors": []}

    for geo in GEOS:
        print(f"== {geo}: pass 1 (anchor {ANCHOR})", flush=True)
        a_key = key_of[ANCHOR]
        others = [n for n in BRANDS if n != ANCHOR]
        p1 = run_batches(client, geo, a_key, [key_of[n] for n in others], out["errors"])
        if not p1:
            out["errors"].append(f"{geo}: no data at all")
            if previous and geo in previous.get("geos", {}):
                out["geos"][geo] = previous["geos"][geo]
            continue

        # Reference anchor series = the first batch's; each batch is rescaled to it.
        ref = next(iter(p1.values()))["anchor_raw"]
        ref_sum = sum(p["v"] for p in ref)
        anchor_mean = ref_sum / len(ref)
        weekly: Dict[str, List[dict]] = {}   # brand -> [{t, v(index), partial}]
        peak: Dict[str, int] = {}
        weekly[ANCHOR] = [{**p, "v": 100 * p["v"] / anchor_mean} for p in ref]
        peak[ANCHOR] = max(p["v"] for p in ref)
        for n in others:
            r = p1.get(key_of[n])
            if not r:
                continue
            a_sum = sum(p["v"] for p in r["anchor_raw"])
            if not a_sum:
                continue
            f = (ref_sum / a_sum) * 100 / anchor_mean
            weekly[n] = [{**p, "v": p["v"] * f} for p in r["raw"]]
            peak[n] = max(p["v"] for p in r["raw"])

        # Pass 2: brands Google rounded to near zero are re-measured against a smaller
        # "bridge" brand whose own index is known precisely from pass 1.
        low = [n for n in weekly if n != ANCHOR and peak[n] < 10]
        mean_idx = {n: sum(p["v"] for p in w) / len(w) for n, w in weekly.items()}
        bridges = [n for n in weekly if n not in low and n != ANCHOR and 8 <= mean_idx[n] <= 40 and peak[n] >= 20]
        bridge = min(bridges, key=lambda n: abs(mean_idx[n] - 15)) if bridges else None
        if low and bridge:
            print(f"== {geo}: pass 2 ({len(low)} small brands vs bridge {bridge})", flush=True)
            b_key = key_of[bridge]
            b_idx_sum = sum(p["v"] for p in weekly[bridge])
            p2 = run_batches(client, geo, b_key, [key_of[n] for n in low], out["errors"])
            for n in low:
                r = p2.get(key_of[n])
                if not r:
                    continue
                b_raw_sum = sum(p["v"] for p in r["anchor_raw"])
                if not b_raw_sum:
                    continue
                f = b_idx_sum / b_raw_sum
                weekly[n] = [{**p, "v": p["v"] * f} for p in r["raw"]]
                peak[n] = max(p["v"] for p in r["raw"])
        out.setdefault("bridges", {})[geo] = bridge

        geo_out = {}
        for name, w in weekly.items():
            months = monthly(w)
            if not out["months"]:
                out["months"] = sorted(months)
                out["partial_months"] = [k for k in out["months"] if months[k]["partial"] or k == now_key]
            t = topics.get(name)
            geo_out[name] = {
                "query": BRANDS[name][0],
                "topic": t and {"title": t["title"], "type": t["type"]},
                "cats": BRANDS[name][1],
                "monthly": [round(months[k]["mean"], 1) if k in months else None for k in out["months"]],
                "low_precision": peak[name] < 5,
            }
        if previous and geo in previous.get("geos", {}) and previous.get("months") == out["months"]:
            for name, val in previous["geos"][geo].items():
                if name not in geo_out:
                    geo_out[name] = {**val, "stale": True}
        out["geos"][geo] = geo_out

    if not out["geos"]:
        print("No data fetched; leaving the previous file untouched.")
        return 1
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"Wrote {OUT_PATH}; errors: {len(out['errors'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
