# Brickonomy

A self-hosted, BrickEconomy-style LEGO value tracker that lives inside this
repo and builds on its existing BrickLink scraper and `PriceAnalyzer`.

- **Three price sources, no API keys**: BrickLink (the repo's existing Selenium
  scraper, the only one with real sale history), **eBay** and **BrickOwl**
  (both current asks) —
  all plain scraping.
- **Real price history**: every scan appends snapshots to `brickonomy.db`
  instead of overwriting, so every set gets a price-over-time chart.
- **One official value**: BrickLink's six-month *sold* average together with
  what its sellers ask now. Sales lead (70% with 10 or more, 60% with 3–9, half
  with fewer); the listings' part is the median of the cheaper half of complete
  listings, and it takes at least two. Every item page shows the calculation.
  eBay and BrickOwl are still scraped and shown side by side, and still power
  the "cheapest right now" panel, but they do not move the valuation: eBay asks
  run 2–3× over what the same set sells for and the gap does not close. After a
  change to this rule run `python -m brickonomy.rebase` once, so the price
  history follows it too.
- **Growth & forecast**: growth vs retail, annualized CAGR, and a 2y/5y trend
  forecast with retirement-phase adjustment (±20% band — a trend estimate,
  not financial advice).
- **Parts inventory & part-out value**: the exact parts list from the
  BrickLink set page plus the part-out total from its POV page.
- **Portfolio & wishlist**: seeded from your BrickEconomy CSV export; import
  more via CSV / BrickLink wanted-list XML / plain set lists; edit rows inline.
  Wanted items get their own list with live "best offer" pricing.
- **Deals**: every live listing priced under the official value after fees,
  rated (good / excellent / great invest) exactly like the analyzer's sniper.
- **Themes**: per-theme totals, average growth per year and best performer.
- **Instant search** in the header, over the whole catalog.
- **Configurable currency**: ILS / USD / EUR / GBP, ECB rates via
  frankfurter.app (no key), with cached and hardcoded fallbacks.

## Quick start

**Not a developer?** Double-click **`run.bat`** in the repo root (Windows) or
run `./run.sh` (macOS/Linux) — it creates the environment, installs
everything, seeds the database, imports the full catalog and opens the
browser. Prices are collected with `scan.bat` / `./scan.sh`. The step-by-step
guide is [`QUICKSTART.md`](../QUICKSTART.md).

By hand:

```bash
pip install -r brickonomy/requirements.txt

# 1. Seed the catalog, and your portfolio from your own BrickEconomy export.
#    Keep that file and brickonomy.db out of git: this repository is public.
#    To commit scanned prices, run `python -m brickonomy.publicdb`, which
#    writes data/brickonomy.db without the portfolio.
python -m brickonomy.importer --csv path/to/your-export.csv

# 2. Start the web app
uvicorn brickonomy.web.app:app --reload
# open http://127.0.0.1:8000
```

Refresh prices from the header button, the Refresh & Sources page, or the CLI:

```bash
python -m brickonomy.refresh --item 75192       # one set
python -m brickonomy.refresh --scope portfolio  # everything you own
python -m brickonomy.refresh --scope stale      # only sets older than the TTL
```

Cron example (daily 06:00):

```
0 6 * * * cd /path/to/repo && python -m brickonomy.refresh --scope stale
```

## The full LEGO catalog (every set ever released)

```bash
python -m brickonomy.rebrickable            # ~23,000 sets
python -m brickonomy.rebrickable --minifigs # + ~15,000 minifigs
```

Rebrickable publishes the whole catalog as daily CSV dumps — free, no key.
After importing, the Sets page and the header search cover every set that
exists, like BrickLink or BrickEconomy. Catalog rows carry number, name,
theme, year and part count; **prices still come from `brickonomy.refresh`**,
so a set nobody has scanned shows "not scanned" and opens a lightweight page
with links out to BrickLink / BrickEconomy / eBay.

In the static build only priced items get their own page (23k pages would be
gigabytes); everything else is searchable through `api/index.json` and opens
`set.html?id=…`, which renders client-side. The **catalog-refresh** workflow
(`.github/workflows/catalog-refresh.yml`, weekly or on demand) runs the import
and rebuilds `docs/` on GitHub's runners, so the published site keeps the full
catalog without you doing anything.

## Importing the BrickLink catalog (themes & all sets)

The full BrickLink set taxonomy — themes, subthemes and every set in them —
can be imported so the Sets page browses like BrickLink's own catalog:

```bash
python -m brickonomy.catalog --tree              # category tree only (1 request)
python -m brickonomy.catalog --category 65       # one category's sets
python -m brickonomy.catalog --category 65 --deep  # + all its subcategories
python -m brickonomy.catalog --all               # the ENTIRE set catalog
```

`--all` walks every category page politely rate-limited — expect it to take a
long time; run it once and then keep it fresh with occasional `--category`
runs. Imported sets get name / year / theme / subtheme / category; prices are
fetched separately by `brickonomy.refresh` for the sets you care about.

## Minifigures

Every set page shows its exact minifig inventory (with real quantities,
scraped from the set's BrickLink inventory on refresh), each fig's value and
its share of the set's value. Each minifig has its own page — like BrickLink —
at `/sets/<fig id>` (e.g. `/sets/sw0879`): image, new/used value, price
history chart, best live prices, and an "appears in sets" cross-reference.

## Publish to GitHub Pages (the website link)

GitHub can't run the server, but it can host a **static snapshot** of the
whole site: every set page, minifig page and chart. The portfolio is not in
it; see [Portfolio online](#portfolio-online) below.

```bash
python -m brickonomy.export        # renders the site into docs/
git add docs && git commit -m "Update site" && git push
```

Then enable Pages once: repo **Settings → Pages → Deploy from a branch** →
branch **`main`**, folder **`/docs`**. The site appears at

> **https://rshiri.github.io/BRICKONOMY/**

All links in the export are *relative*, so it also works if Pages is set to
the repo root (the root `index.html` redirects into `docs/`) or served from a
custom domain — no rebuild needed when the mount point changes.

Two files at the repo root matter for branch-source Pages and must not be
deleted: **`.nojekyll`** (without it GitHub runs Jekyll over the whole
repository — binaries, caches and all — and the build fails or mangles the
site) and **`index.html`** (redirects `/` into `docs/`). `.github/workflows/
pages-check.yml` probes the live URLs after each publish and fails loudly if
any of them stops returning 200.

Update loop: `python -m brickonomy.refresh` → `python -m brickonomy.export` →
commit + push. The published site is read-only (no refresh/import buttons);
prices are as of the last scan. Options: `--ccy USD` bakes a different display
currency, `--out <dir>` a different output folder.

### Portfolio online

The published portfolio page asks for a password. What it opens is
`docs/portfolio-data.json`, which is encrypted (AES-256-GCM), because the site
and this repository are public. To set it up, run the app, open **Portfolio →
Online portfolio**, save the suggested password somewhere safe and press **Save
and publish**. After that:

- **Update online page** publishes the collection as it is now. Nothing is
  published on its own.
- **Create a link** shows a guest version: items and values, without what was
  paid, dates, notes or the wishlist. **Stop showing** closes the link.
- Publishing uses this folder's git connection to GitHub and changes only that
  one file on `main`. Without git, download the locked file from the same card
  and upload it to `docs/` on GitHub.
- Git keeps old versions. Whoever kept an old password or link can still open
  the version it was made for.

The keys are in `portfolio_share.json`, which is git-ignored. Losing it only
means choosing a new password.

## Pages

| Route | What it shows |
|---|---|
| `/` | Portfolio KPIs, top movers, best deals, most valuable / fastest growing / retiring soon, value by theme |
| `/sets` | Catalog with search, theme chips, sparklines, lifecycle status |
| `/sets/{id}` | Set page: values, buy signal, history + forecast chart (1Y/3Y/All, retirement marker), value vs retail, price per piece vs theme, best live prices, minifigs, parts inventory, related sets |
| `/sets/{fig}` | Minifig page: values, history, best prices, appears-in-sets |
| `/themes` | Theme analysis — totals, average growth, best performer |
| `/deals` | Bargain finder ranked by margin, filterable by rating |
| `/portfolio` | Personal catalog: owned sets and loose minifigures, add by name or number, gain/loss, notes, wishlist, CSV backup and import |
| `/refresh` | Source health, scan trigger with live progress, configuration |

## Configuration

Copy `brickonomy/config.example.json` to `brickonomy/config.json` and edit, or
use `BRICKONOMY_*` environment variables (e.g. `BRICKONOMY_DISPLAY_CURRENCY=USD`,
`BRICKONOMY_SCRAPE_TTL_DAYS=1`). Keys: `display_currency`, `scrape_ttl_days`,
`request_delay_range`, `sources_enabled`, `rates_ttl_hours`, `fixture_mode`.

## Scrapers

Each scraper runs standalone and prints the normalized result + a
PriceAnalyzer summary:

```bash
python -m brickonomy.scrapers.ebay 75192
python -m brickonomy.scrapers.brickowl 75192
python -m brickonomy.scrapers.bricklink 75192
```

Flags: `--fixture` parses saved HTML from `brickonomy/tests/fixtures/`
(no network), `--save-fixture` stores freshly fetched HTML there — useful for
locking parser behavior into tests after eBay/BrickOwl markup changes.

Notes per source:

- **BrickLink** — wraps the root `scraper.py` (headless Chrome; prices in the
  session currency, ILS by default). Also fetches the set's full parts list
  and part-out value over plain HTTP.
- **eBay** — headless Chrome with stealth flags; the Buy-It-Now search only.
  Listings are title-classified into new/used and junk lots
  (instructions-only, minifig-only, bulk, clones) are filtered; titles run
  through PriceAnalyzer's completeness blacklist like any other description.
  **Sold/completed listings are no longer reachable**: eBay answers every
  anonymous `LH_Sold=1&LH_Complete=1` request with an error, sign-in or
  security page (five URL shapes checked — reproduce with
  `python -m brickonomy.doctor <set> --source ebay-sold`), so eBay counts as
  asks-only and PriceAnalyzer rates it LOW confidence.

## When a source stops returning anything

```bash
python -m brickonomy.doctor 75192              # all sources
python -m brickonomy.doctor 75192 --source ebay --dump
```

Prints, per source: HTTP status and page size, block/captcha detection, how
many rows each selector still matches, the page's most common CSS classes,
the text around each price, and what the parser then produced — enough to
tell "blocked" apart from "the markup changed" and from "this item really has
no offers". `--dump` writes the fetched HTML next to it for a new fixture.
`.github/workflows/scraper-doctor.yml` runs the same thing on a GitHub runner
when you want a clean IP for comparison.
- **BrickOwl** — plain HTTP; catalog search resolves the item page, whose
  "Buy" offers become current asks. BrickOwl has no public sold history, so
  its confidence is LOW by design.

Scrapers never raise: failures return an empty result with an `error` field,
the refresh records it, and the UI keeps serving the last snapshots.

## Tests

```bash
python -m pytest brickonomy/tests   # 60 tests, fully offline
```

## Layout

```
brickonomy/
  compat.py       bridge to the repo root's PriceAnalyzer / scraper / Database
  config.py       config.json + BRICKONOMY_* env
  db.py           brickonomy.db schema (append-only price_snapshots) + queries
  currency.py     frankfurter.app rates, cached + hardcoded fallbacks
  importer.py     seeds items/portfolio/snapshots from the repo's existing data
  refresh.py      multi-source refresh orchestrator (CLI + web job)
  share.py        the locked online portfolio: guest link, publishing
  lockbox.py      its encryption
  snapshots.py    PriceAnalyzer results → snapshot rows
  analytics/      valuation (blend), growth, forecast, lifecycle
  scrapers/       base + bricklink / ebay / brickowl
  web/            FastAPI app, Jinja2 templates, Chart.js UI
  tests/          fixture-based parser tests + analytics/currency tests
```

The existing root scripts (`runner.py`, `dashboard.py`, …) are untouched and
keep working; Brickonomy only reads `bricklink_data.db`, never writes it.

## Scanning on GitHub's runners

Marketplace scraping is slow and polite on purpose — roughly a minute per
item. A whole theme is hours. GitHub's runners have real network access and
Chrome, so they can do the bulk work without leaving a laptop on.

**1 · Pick a theme.** Ranked by what is worth the runner's time — themes you
collect first, then by how much is left to scan, with older (retired) themes
nudged up since those are the ones that move:

```
python -m brickonomy.merge --rank-themes
```

**2 · Run the scan.** Actions → *theme scan* → *Run workflow*, with that theme
name and a limit. It restores the previously scanned database, scans, commits
`data/brickonomy.db` back, and attaches it as a run artifact.

**3 · Bring it home.** Download the artifact, then:

```
python -m brickonomy.merge downloaded/brickonomy.db --dry-run   # see what would land
python -m brickonomy.merge downloaded/brickonomy.db             # backs up, then merges
```

Snapshots are append-only, so the merge is a union: it is deduped on
`(item_id, source, condition, kind, scraped_at)` and safe to re-run. Catalog
metadata only fills holes, and inventories are taken only for sets that have
none locally, so a name or a repaired fig list here is never overwritten by a
runner's copy.

Your **portfolio and exchange rates are never merged**. The runner seeds its
portfolio from the repo's CSV, which is not what you actually own or paid.

## Popular sets (Brick Owl API)

`python -m brickonomy.popular` prices the 39 sets in `popular_sets.json`, a list
taken from public rankings and never from a collection. The *popular scan*
workflow runs it once a month on the committed database and republishes the
site. It needs a free Brick Owl API key (https://www.brickowl.com/user/api_keys)
in a repository secret named `BRICKOWL_API_KEY`. `--list` prints the sets.

## Live BrickLink sales (official API, local app only)

A registered BrickLink seller can see BrickLink's six-month sold averages on set
and minifigure pages. Double-click `bricklink_key.bat` and paste the four codes
(ConsumerKey, ConsumerSecret, TokenValue, TokenSecret). They are saved in
`.brickonomy/bricklink_api.json` in your user folder, outside this repository.

The [API terms](https://www.bricklink.com/v3/terms_of_use_api.page) limit how old
shown data may be and how long it may be stored, so an answer is kept in memory
for an hour and never reaches the database, the graphs or the exported site.
