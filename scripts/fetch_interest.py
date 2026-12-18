"""Monthly Google search interest per beauty brand, for the GitHub Pages site.

Writes data/interest.json. Run by .github/workflows/fetch-interest.yml (weekly);
can also be run locally:  python scripts/fetch_interest.py

How the numbers are built
-------------------------
* Source: Google Trends "interest over time", past 12 months, category
  44 (Beauty & Fitness) so that ambiguous names ("Fresh", "MAC") are read
  in a beauty context. Ambiguous names also get a disambiguating query.
* Google scales every request 0-100 on its own, and allows only 5 terms
  per request. To put ~70 brands on one scale, every request contains the
  same anchor brand plus 4 others; each request is rescaled so the
  anchor's 12-month series matches the first request's.
* Index: 100 = the anchor brand's average weekly interest over the
  12 months. A brand at 250 drew about 2.5x the anchor's searches.
* Weekly points are averaged into calendar months. The current month is
  marked partial.
* Google rounds to whole numbers, so brands far smaller than the anchor
  lose precision; those are flagged "low_precision".

Google Trends has no public API; this calls the same endpoints the
website uses. If a request is refused (HTTP 429), the script waits and
retries, and any brand it still cannot fetch keeps its previous values.
"""
import json
import os
import random
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "interest.json")

GEOS = ["US", "CA"]
TIMEFRAME = "today 12-m"
CATEGORY = 44  # Beauty & Fitness
ANCHOR = "Clinique"
BATCH = 4  # + anchor = 5 terms, Google's maximum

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


def load_previous() -> Optional[dict]:
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main() -> int:
    names = [n for n in BRANDS if n != ANCHOR]
    anchor_q = BRANDS[ANCHOR][0]
    previous = load_previous()
    client = Trends()
    now_key = datetime.now(timezone.utc).strftime("%Y-%m")
    out = {"generated_at": int(time.time()), "anchor": ANCHOR, "timeframe": TIMEFRAME,
           "category": "Beauty & Fitness (44)", "months": [], "partial_months": [], "geos": {}, "errors": []}

    for geo in GEOS:
        print(f"== {geo}", flush=True)
        ref_anchor_sum = None
        raw: Dict[str, dict] = {}
        for i in range(0, len(names), BATCH):
            chunk = names[i:i + BATCH]
            queries = [anchor_q] + [BRANDS[n][0] for n in chunk]
            try:
                res = client.interest(queries, geo)
            except Exception as exc:  # keep going; failed brands keep previous values
                msg = f"{geo} {chunk}: {exc}"
                print("   ", msg, flush=True)
                out["errors"].append(msg)
                continue
            anchor_series = res[anchor_q]
            a_sum = sum(p["v"] for p in anchor_series)
            a_peak = max(p["v"] for p in anchor_series)
            if ref_anchor_sum is None:
                ref_anchor_sum = a_sum
                raw[ANCHOR] = {"points": anchor_series, "scale": 1.0, "peak": a_peak, "anchor_peak": a_peak}
            scale = ref_anchor_sum / a_sum if a_sum else None
            for n in chunk:
                pts = res[BRANDS[n][0]]
                raw[n] = {"points": pts, "scale": scale, "peak": max(p["v"] for p in pts), "anchor_peak": a_peak}
            print(f"    {', '.join(chunk)}  (anchor peak {a_peak}, scale {scale and round(scale, 3)})", flush=True)
            time.sleep(random.uniform(8, 15))

        if ANCHOR not in raw:
            out["errors"].append(f"{geo}: no data at all")
            if previous and geo in previous.get("geos", {}):
                out["geos"][geo] = previous["geos"][geo]
            continue

        anchor_mean = sum(p["v"] for p in raw[ANCHOR]["points"]) / len(raw[ANCHOR]["points"])
        geo_out = {}
        for name, r in raw.items():
            if r["scale"] is None:
                continue
            months = monthly(r["points"])
            keys = sorted(months)
            if not out["months"]:
                out["months"] = keys
                out["partial_months"] = [k for k in keys if months[k]["partial"] or k == now_key]
            geo_out[name] = {
                "query": BRANDS[name][0],
                "cats": BRANDS[name][1],
                "monthly": [round(100 * months[k]["mean"] * r["scale"] / anchor_mean, 1) if k in months else None
                            for k in out["months"]],
                "low_precision": r["peak"] < 5 or r["anchor_peak"] < 10,
            }
        # brands that failed this run keep their previous values
        if previous and geo in previous.get("geos", {}):
            for name, val in previous["geos"][geo].items():
                if name not in geo_out and previous.get("months") == out["months"]:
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
