# Beauty Brand Trend Index

**Live site:** https://aubrie-bot.github.io/beauty-scraper/

Tracks consumer interest and media attention for ~70 Sephora and Ulta beauty brands in the US and
Canada, month by month. Two indicators are kept side by side because they measure different things:

| Indicator | Source | What it measures | Refresh |
|---|---|---|---|
| **Search interest** | Google Trends, past 12 months | Consumer demand | Weekly |
| **Media mentions** | RSS feeds of ~20 beauty and fashion publications | Editorial and PR attention | Daily |

Comparing them separates brands with organic demand (searched a lot, little coverage) from
media-driven ones (heavy coverage, modest search).

## How the numbers are built

**Search interest** (`scripts/fetch_interest.py`)
- Google Trends scales every request to 0–100 and compares at most five terms, so ~70 brands cannot
  be compared directly. Every request includes the same anchor brand (Clinique), and each request is
  rescaled so the anchor's series matches. Index 100 = the anchor's 12-month average.
- Brands far smaller than the anchor would be rounded to 0 by Google. They get a second pass against
  a smaller "bridge" brand whose index is already known.
- Queries run inside Google's Beauty & Fitness category; names that are common words or fashion
  houses use a qualified term (e.g. "rhode skin"), which undercounts them somewhat.
- Weekly points are averaged into calendar months; the current month is marked partial.

**Media mentions** (`scripts/fetch_media.py`)
- An article counts once per brand it mentions in its headline, summary or text.
- Ambiguous names only count in a brand context: "Rhode" excludes "Rhode Island", "Fresh" requires a
  product name, "e.l.f." does not match "Elf on the Shelf". The patterns are unit-tested.
- RSS feeds only list recent articles, so history accumulates daily from the collection start date.

**Trending now** (`utils.py`, original version of this project)
Matches brands against today's Google Trends trending searches. Beauty brands rarely trend, so this
view usually falls back to a fixed monitoring list; the site says so explicitly instead of presenting
it as a ranking.

## Methodological decisions and what was rejected

- **Google Trends topics were tested and dropped.** Topic matches were inconsistent: a single product
  for some brands, an entire fashion or corporate group for others. Measuring every brand the same
  way mattered more than the extra coverage topics give.
- **Substring matching was replaced with whole-word matching**, after "Benefit Cosmetics" was found
  to count as "IT Cosmetics".
- **The original HTML scraper captured page menus, not trends** (the page is rendered with JavaScript).
  Trending terms now come from Google's Trending RSS feed.

## Limitations

- Search interest is relative, not a count of searches or sales.
- Small brands, especially in Canada, still have low precision and are flagged on the site.
- A simultaneous spike across many brands in April 2026 (US) looks like a Google data artifact and
  should not be read as real demand.
- Three publications block automated access (Byrdie, InStyle, Beauty Independent), and media history
  before the collection start is limited to feeds that can be paged back.

## Repo layout

```
app.py, utils.py           original Streamlit app (trending-now ranking)
scripts/fetch_interest.py  monthly Google search interest   -> data/interest.json
scripts/fetch_media.py     beauty-media mentions             -> data/media.json
scripts/export_trends.py   today's trending searches         -> data/trends.json
.github/workflows/         scheduled jobs that refresh data/
gh-pages branch            the static site
```

## How this was built (AI assistance)

I used AI assistants for much of the implementation and want to be transparent about it.

- **My work:** the goal (which brands, which markets, what "trending" should mean), the choice to
  measure consumer demand and media attention separately, and the judgment calls on what the site
  should and should not claim.
- **AI-assisted:** the original Streamlit app was drafted with an AI coding assistant. The static
  site, the scheduled data jobs, the anchor-and-bridge normalization and the media-matching patterns
  were built with Claude (Anthropic) in an iterative review loop: I questioned results that did not
  look right (for example, IT Cosmetics ranking first), and the fixes came out of those reviews.
- **Verification:** brand-matching rules have unit tests, and each data run was checked for
  implausible values before publishing (one run with a reference brand near zero was caught and
  discarded).
