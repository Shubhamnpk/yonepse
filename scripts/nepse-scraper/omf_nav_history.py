#!/usr/bin/env python3
"""Update OMF NAV history in LTP shards straight from AMC sources.

Single file, one worker per fund (ThreadPoolExecutor). Each fund fetches
that AMC's official daily NAVs; results are shared per source so NIC Asia
and Nabil are each hit once per run. Per-source failures never stop the
other funds.

Covered: NFCF + NI31 (Nabil), GSYM (Garima), NIBLSF (NIMB Ace),
ELIS + NADDF (NIC Asia), SSIS (Siddhartha). NMBSBFE and SLK
have dated issuer snapshots only. CSBY, KSLY, MSIP, PSIS and SFF have
no issuer adapter here.

Behavior: append-only by default (fills dates missing from the shards,
never touches existing points). Pass --correct to also overwrite points
that differ from the AMC value. New dates and months are indexed without changing market close status.

Usage:
  python scripts/nepse-scraper/omf_nav_history.py --dry-run
  python scripts/nepse-scraper/omf_nav_history.py --funds NFCF,GSYM
  python scripts/nepse-scraper/omf_nav_history.py --correct
"""

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ltp_history.build_ltp_shards import (
    ensure_month_shape,
    load_json,
    npt_now,
    upsert_month,
    write_json,
)

NPT = timezone(timedelta(hours=5, minutes=45))
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

MONTHS = {
    "January": "01", "February": "02", "March": "03", "April": "04", "May": "05",
    "June": "06", "July": "07", "August": "08", "September": "09", "October": "10",
    "November": "11", "December": "12",
    "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04", "Jun": "06",
    "Jul": "07", "Aug": "08", "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
}


def make_session(referer=None):
    from urllib3.util.retry import Retry
    session = requests.Session()
    retry = Retry(total=2, backoff_factor=1, status_forcelist=(502, 503, 504),
                  respect_retry_after_header=False)
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))
    session.headers.update({
        "User-Agent": BROWSER_UA,
        "Accept-Language": "en-US,en;q=0.9",
    })
    if referer:
        session.headers["Referer"] = referer
    return session


# ---------------------------------------------------------------- Nabil ---
NABIL_PAGES = {
    "NFCF": "https://nabilinvest.com.np/investment-banking/mutual-funds/nabil-flexi-cap-fund/",
    "NI31": "https://nabilinvest.com.np/investment-banking/mutual-funds/ni-31/",
}
NABIL_SCHEMES = {"NFCF": "Nabil Flexi Cap Fund", "NI31": "NI 31"}
NABIL_NAV_RE = re.compile(r"NAV as on (\d{4}-\d{2}-\d{2}).*?NAV\s+([\d.]+)")
NABIL_LOOKBACK_DAYS = 14
NABIL_SLEEP_SECONDS = 0.6


def _nabil_nav_on(nonce, ajax_url, referer, scheme, date, retries=2):
    """Single by-date NAV lookup with one retry (WAF rate-limits bursts)."""
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                ajax_url,
                data=urllib.parse.urlencode(
                    {"action": "ni_mf_get_by_date", "nonce": nonce,
                     "scheme": scheme, "date": date}).encode(),
                headers={"User-Agent": BROWSER_UA, "Referer": referer,
                         "X-Requested-With": "XMLHttpRequest",
                         "Accept": "application/json, text/javascript, */*; q=0.01",
                         "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            )
            payload = json.loads(_nabil_urlopen(req).read().decode("utf-8"))
            if not payload.get("success"):
                return None
            text = re.sub(r"\s+", " ",
                          re.sub(r"<[^>]+>", " ", payload["data"].get("nav", "")))
            m = NABIL_NAV_RE.search(text)
            if m and m.group(1) == date:
                return float(m.group(2))
            return None
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == retries:
                raise
            time.sleep(NABIL_SLEEP_SECONDS * (attempt + 1))
        except Exception:
            time.sleep(NABIL_SLEEP_SECONDS * (attempt + 1))
    return None


def _nabil_urlopen(req, timeout=30):
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_nabil(days=NABIL_LOOKBACK_DAYS, schemes=None):
    """Per-date NAV viewer, one endpoint page per fund of the same company.

    Returns {symbol: [(date, nav)]} newest first. Each fund is fetched from
    its own page (own nonce + referer).
    """
    today = datetime.now(NPT).date()
    out = {symbol: [] for symbol in NABIL_SCHEMES}
    for symbol, scheme in (schemes or NABIL_SCHEMES).items():
        page_url = NABIL_PAGES[symbol]
        try:
            page_req = urllib.request.Request(
                page_url, headers={"User-Agent": BROWSER_UA, "Accept": "text/html"})
            cfg = json.loads(
                re.search(r"niMfDateFilter['\"]?\s*[:=]\s*(\{[^}]+\})",
                          _nabil_urlopen(page_req).read().decode("utf-8", "ignore")).group(1)
            )
            nonce, ajax_url = cfg["nonce"], cfg["ajaxUrl"]
        except Exception:
            continue
        for back in range(days):
            date = (today - timedelta(days=back)).isoformat()
            nav = _nabil_nav_on(nonce, ajax_url, page_url, scheme, date)
            time.sleep(NABIL_SLEEP_SECONDS)
            if nav is not None:
                out[symbol].append((date, nav))
    if not any(out.values()):
        raise RuntimeError("by-date endpoint returned no NAVs (WAF block?)")
    return out


# --------------------------------------------------------------- Garima ---
GARIMA_API = "https://www.garimacapital.com/nav/category-data"
GARIMA_CATEGORIES = {10: "GSYM"}


def fetch_garima():
    """Garima Capital NAV JSON API. Returns {symbol: [(date, nav)]}."""
    session = make_session(referer="https://www.garimacapital.com/")
    session.headers.update({"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
    out = {}
    for category_id, symbol in GARIMA_CATEGORIES.items():
        points, page = [], 1
        while True:
            resp = session.get(
                f"{GARIMA_API}/{category_id}?daily_page={page}&weekly_page=1&monthly_page=1",
                timeout=30,
            )
            resp.raise_for_status()
            daily = resp.json().get("tables", {}).get("daily", {})
            for item in daily.get("data", []):
                if item.get("publish_at") is not None and item.get("value") is not None:
                    points.append((item["publish_at"], float(item["value"])))
            if not daily.get("pagination", {}).get("next_page_url"):
                break
            if page >= 500:
                raise RuntimeError("Unexpected pagination limit")
            time.sleep(0.5)
            page += 1
        out[symbol] = points
    return out


# ------------------------------------------------------------- NIMB Ace ---
NIMB_PAGE = "https://nimbacecapital.com/nav-nibl-sahabhagita"
NIMB_AJAX = "https://nimbacecapital.com/wp-admin/admin-ajax.php"
NIMB_FUND = "nibl-sahabhagita-fund-nav"
NIMB_MAX_PAGES = 100


def fetch_nimb(max_pages=3):
    """NIMB Ace Capital WP-AJAX daily NAV table. Returns {symbol: [...]}."""
    session = make_session(referer=NIMB_PAGE)
    page = session.get(NIMB_PAGE, headers={"Accept": "text/html"}, timeout=30)
    page.raise_for_status()
    nonce = re.search(r"nonce:\s*'([0-9a-f]+)'", page.text).group(1)
    points = []
    for page_no in range(1, max_pages + 1):
        resp = session.post(
            NIMB_AJAX,
            data={"action": "load_mutual_fund_table", "nonce": nonce,
                  "mutual_fund": NIMB_FUND, "type": "daily",
                  "page": page_no, "search": "", "entries": 50},
            headers={"X-Requested-With": "XMLHttpRequest",
                     "Accept": "application/json, text/javascript, */*; q=0.01"},
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("success"):
            raise RuntimeError("NIMB query failed")
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>",
                          payload.get("data", {}).get("html", ""), re.S | re.I)
        if not rows:
            raise RuntimeError("Missing NIMB table")
        before = len(points)
        for row in rows:
            cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                     for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
            if len(cells) < 3:
                continue
            m = re.fullmatch(r"(\d{2})/([A-Za-z]+)/(\d{4})", cells[0])
            if not m:
                continue
            try:
                points.append((f"{m.group(3)}-{MONTHS[m.group(2)]}-{m.group(1)}",
                               float(cells[2].replace(",", ""))))
            except (KeyError, TypeError, ValueError):
                continue
        if len(points) == before:
            if "No data available" not in payload["data"]["html"]:
                raise RuntimeError("Unrecognized NIMB table")
            break
        if len(points) - before < 50 and f'data-page="{page_no + 1}"' not in payload["data"]["html"]:
            break
        time.sleep(0.6)
    return {"NIBLSF": points}


# ------------------------------------------------------------- NIC Asia ---
NIC_API = "https://www.nicasiacapital.com/nav-details/daily-data"
NIC_REFERER = "https://www.nicasiacapital.com/nav-details"
NIC_CATEGORIES = {"ELIS": 11, "NADDF": 5}
NIC_DATE_RE = re.compile(r"([A-Za-z]+) (\d{1,2}), (\d{4})")


def fetch_nic_asia(year=None, categories=None):
    """NIC Asia Capital NAV JSON API (defaults to current year). Returns {symbol: [...]}."""
    session = make_session(referer=NIC_REFERER)
    session.headers.update({"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
    year = year or datetime.now(NPT).year
    out = {}
    for symbol, category in (categories or NIC_CATEGORIES).items():
        points, page = [], 1
        while True:
            resp = session.get(NIC_API, params={"page": page, "year": year, "category": category},
                               timeout=30)
            resp.raise_for_status()
            payload = resp.json()
            rows = payload.get("data", [])
            if not rows:
                break
            for row in rows:
                m = NIC_DATE_RE.fullmatch((row.get("publish_at") or "").strip())
                if not m or row.get("value") is None:
                    continue
                try:
                    points.append((f"{m.group(3)}-{MONTHS[m.group(1)]}-{int(m.group(2)):02d}",
                                   float(row["value"])))
                except (KeyError, TypeError, ValueError):
                    continue
            if page >= payload.get("last_page", 1):
                break
            if page >= 500:
                raise RuntimeError("Unexpected pagination limit")
            time.sleep(0.5)
            page += 1
        out[symbol] = points
    return out


SSIS_PAGE = "https://www.siddharthacapital.com/scheme-reports/nav-details/"


def fetch_ssis(full=False):
    """Use the issuer's BS year selector and retain its Gregorian dates."""
    from bs4 import BeautifulSoup
    session = make_session(SSIS_PAGE)
    page = session.get(SSIS_PAGE, timeout=30)
    page.raise_for_status()
    html = BeautifulSoup(page.content, "html.parser")
    scheme = html.select_one('#scheme option[value="3"][data-type="open"]')
    years = [o["value"] for o in html.select("#nav-year option[value]") if o["value"].isdigit()]
    if not scheme or scheme.get_text(strip=True) != "SSIS" or not years:
        raise ValueError("SSIS filters changed")
    points = []
    for year in years if full else years[:1]:
        response = session.post("https://www.siddharthacapital.com/wp-admin/admin-ajax.php",
                                data=dict(action="scheme_data_filter", scheme_id=3, type="daily",
                                          year=year, month="", order="DESC"), timeout=30)
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success"):
            raise ValueError("SSIS query failed")
        for row in payload["data"]:
            if str(row["scheme_id"]) != "3" or not row["nep_date"].startswith(year + "-"):
                raise ValueError("Unexpected scheme or year")
            points.append((row["eng_date"], float(row["nav"])))
        if not payload["data"]:
            break
        time.sleep(0.8)
    return {"SSIS": points}


HEADER_PAGES = {
    "SLK": "https://lscapital.com.np/services/mutual-fund/scheme/shubha-laxmi-kosh",
    "NMBSBFE": "https://nmbcl.com.np/services/mutual-fund/scheme/nmb-saral-bachat-fund-e",
}


def parse_header(symbol, text):
    match = re.search(r"globalThis\.header_navs\s*=\s*", text)
    if not match:
        raise ValueError("Missing issuer NAV header")
    rows, _ = json.JSONDecoder().raw_decode(text[match.end():])
    row, = [r for r in rows if r["name"] == symbol and r["status"] == 1]
    if row["published_date"][:10] != row["is_dates"]:
        raise ValueError("Inconsistent issuer publication dates")
    return {symbol: [(row["is_dates"], float(row["value"]))]}


def fetch_header(symbol):
    response = make_session().get(HEADER_PAGES[symbol], timeout=30)
    response.raise_for_status()
    return parse_header(symbol, response.text)


SOURCE_FETCHERS = {
    "nmb": lambda: fetch_header("NMBSBFE"),
    "ls": lambda: fetch_header("SLK"),
    "siddhartha": fetch_ssis,
    "nabil": fetch_nabil,
    "garima": fetch_garima,
    "nimb": fetch_nimb,
    "nicasia": fetch_nic_asia,
}
SYMBOL_SOURCE = {
    "NMBSBFE": "nmb", "SLK": "ls",
    "SSIS": "siddhartha",
    "NFCF": "nabil", "NI31": "nabil",
    "GSYM": "garima",
    "NIBLSF": "nimb",
    "ELIS": "nicasia", "NADDF": "nicasia",
}

_cache = {}
_locks = {key: threading.Lock() for key in SOURCE_FETCHERS}


def historical_points(symbol, days):
    if symbol in NABIL_SCHEMES:
        return fetch_nabil(days, {symbol: NABIL_SCHEMES[symbol]})[symbol]
    if symbol in NIC_CATEGORIES:
        points = []
        for year in range(npt_now().year, 2016, -1):
            rows = fetch_nic_asia(year, {symbol: NIC_CATEGORIES[symbol]})[symbol]
            if not rows and year < npt_now().year:
                break
            if any(not day.startswith(f"{year}-") for day, _ in rows):
                raise ValueError("Unexpected NIC Asia year")
            points.extend(rows)
            time.sleep(0.8)
        return points
    if symbol == "NIBLSF":
        return fetch_nimb(NIMB_MAX_PAGES)[symbol]
    if symbol == "SSIS":
        return fetch_ssis(full=True)[symbol]
    return points_for(symbol)


def points_for(symbol):
    """Shared per-source fetch so one source is hit once per run."""
    source = SYMBOL_SOURCE[symbol]
    with _locks[source]:
        if source not in _cache:
            _cache[source] = SOURCE_FETCHERS[source]()
        return _cache[source].get(symbol, [])


def merge_nav_points(points, output_dir, dry_run=False, correct=False):
    """One writer for every fund. Retain each source value even on conflicts."""
    from collections import defaultdict
    from pathlib import Path
    from math import isfinite
    from datetime import date
    from ltp_history.build_ltp_shards import validate_month_data

    root = Path(output_dir)
    now = npt_now()
    grouped = defaultdict(lambda: defaultdict(set))
    results = {}
    for symbol, rows in sorted(points.items()):
        stats = results[symbol] = dict(symbol=symbol, inserted=0, corrected=0, error=None)
        for day, value, source in rows:
            if (date.fromisoformat(day).isoformat() != day or day > now.date().isoformat()
                    or type(value) not in (float, int) or not isfinite(value) or value <= 0):
                raise ValueError(f"Invalid NAV for {symbol} on {day}")
            grouped[day[:7]][day, symbol].add((source, value))
        if not rows:
            stats["error"] = "source returned no points"

    def read(path):
        return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}

    manifest_path = root / "manifest.json"
    manifest = read(manifest_path)
    months = set(manifest.get("availableMonths", []))
    for month, entries in sorted(grouped.items()):
        path = root / "monthly" / f"{month}.json"
        evidence = root / "nav" / f"{month}.json"
        history = read(evidence)
        original = read(path)
        if path.exists():
            validate_month_data(original)
        shard = ensure_month_shape(original, month)
        changed = False
        for (day, symbol), observations in sorted(entries.items()):
            stats = results[symbol]
            values = history.setdefault(symbol, {}).setdefault(day, {})
            row = next((r for r in shard["series"].get(symbol, [])
                        if shard["dates"][r[0]] == day), None)
            if row and not any(row[1] in vs for vs in values.values()):
                values.setdefault("legacy_ltp_unverified", []).append(row[1])
            for source, value in sorted(observations):
                revisions = values.setdefault(source, [])
                if value not in revisions:
                    revisions.append(value)
            candidates = {v for _, v in observations}
            if len(candidates) != 1:
                stats["error"] = f"conflicting observations on {day}, retained for review"
                continue
            value = candidates.pop()
            if row and (not correct or row[1] == value):
                continue
            stats["corrected" if row else "inserted"] += 1
            upsert_month(shard, day, {symbol: [value]}, now.isoformat(timespec="seconds"))
            changed = True
        if not dry_run:
            if history != read(evidence):
                write_json(evidence, history)
            if changed:
                write_json(path, shard)
            if path.exists():
                months.add(month)
    if not dry_run and manifest and sorted(months) != manifest.get("availableMonths"):
        manifest["availableMonths"] = sorted(months)
        write_json(manifest_path, manifest)
    return list(results.values())


def source_url(symbol):
    if symbol in HEADER_PAGES:
        return HEADER_PAGES[symbol]
    if symbol in NABIL_PAGES:
        return NABIL_PAGES[symbol]
    if symbol in NIC_CATEGORIES:
        return f"{NIC_API}?category={NIC_CATEGORIES[symbol]}"
    return {"SSIS": SSIS_PAGE, "GSYM": GARIMA_API + "/10", "NIBLSF": NIMB_PAGE}[symbol]


def run(symbols=None, output_dir=None, dry_run=False, correct=False, workers=6, history_days=None):
    symbols = sorted(set(SYMBOL_SOURCE if symbols is None else symbols))
    unknown = set(symbols) - SYMBOL_SOURCE.keys()
    if unknown:
        raise ValueError(f"No AMC worker for: {sorted(unknown)}")
    points, failures = {}, []
    with ThreadPoolExecutor(max_workers=1 if history_days else workers) as pool:
        fetch = points_for
        if history_days is not None:
            from functools import partial
            if not 1 <= history_days <= 3660:
                raise ValueError("Specify 1 to 3660 days")
            fetch = partial(historical_points, days=history_days)
        futures = {pool.submit(fetch, s): s for s in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                points[symbol] = [(d, v, source_url(symbol)) for d, v in future.result()]
            except Exception as exc:
                failures.append(dict(symbol=symbol, inserted=0, corrected=0, error=str(exc)[:200]))
    results = merge_nav_points(points, output_dir or "data/ltp", dry_run, correct)
    return sorted(results + failures, key=lambda r: r["symbol"])


def main():
    parser = argparse.ArgumentParser(description="Update OMF NAV history from AMC sources.")
    parser.add_argument("--funds", help="Comma-separated symbols (default: all).")
    parser.add_argument("--output", default=os.path.join("data", "ltp"),
                        help="LTP output directory. Defaults to data/ltp.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and report without writing.")
    parser.add_argument("--correct", action="store_true",
                        help="Also overwrite points that differ (default: append new only).")
    parser.add_argument("--workers", type=int, default=6, help="Parallel per-fund workers.")
    parser.add_argument("--history-days", type=int,
                        help="Deep scan NIMB pages, NIC and SSIS years and this many Nabil days. Deep scans are serial.")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.funds.split(",")] if args.funds else None
    try:
        results = run(symbols, args.output, args.dry_run, args.correct, args.workers, args.history_days)
    except ValueError as exc:
        raise SystemExit(str(exc))

    for r in results:
        suffix = " (dry-run)" if args.dry_run else ""
        if r["error"]:
            print(f"- {r['symbol']}: FAILED ({r['error']})")
        elif args.correct:
            print(f"- {r['symbol']}: +{r['inserted']} new, ~{r['corrected']} corrected{suffix}")
        else:
            print(f"- {r['symbol']}: +{r['inserted']} new{suffix}")


if __name__ == "__main__":
    main()
