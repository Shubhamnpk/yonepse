import argparse
import json
import os
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util import Retry


BASE_URL = "https://www.sharesansar.com/proposed-dividend"
HISTORY_FILE = "history.json"
COLUMNS = ["symbol", "bonus", "cash", "total", "announce", "bookclose", "fiscalYear"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}

SYMBOL_FIXES = {
    "NMBSBF": "NMBSBFE",
    "GSYA": "GSYM",
}


def get_data_dir() -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data_dir = os.path.join(base_dir, "data", "dividend")
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def create_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def clean_html_anchor(value: str) -> Tuple[str, str]:
    if value is None:
        return "", ""
    soup = BeautifulSoup(value, "html.parser")
    anchor = soup.find("a")
    if anchor:
        return anchor.get_text(strip=True), anchor.get("href", "")
    return soup.get_text(strip=True), ""


def clean_bookclose_date(value) -> Optional[str]:
    val = str(value or "").replace("[Closed]", "").strip()
    return val if val else None


def text_value(value) -> Optional[str]:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def normalize_symbol(value) -> str:
    symbol = (text_value(value) or "").upper()
    return SYMBOL_FIXES.get(symbol, symbol)


def normalize_fiscal_year(value) -> Optional[str]:
    value = text_value(value)
    if value and re.fullmatch(r"\d{4}[-/]\d{4}", value):
        return value.replace("-", "/")
    return value


def date_key(value) -> Optional[str]:
    value = text_value(value)
    if value is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def amount_key(value):
    """Compare percentages numerically, without equating unknown with zero."""
    value = text_value(value)
    if value is None:
        return None
    # Thousands separators (e.g. UNL) are valid source formatting.
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
        return value
    try:
        return Decimal(value.replace(",", ""))
    except InvalidOperation:
        return value


def normalize_record(row: Dict) -> Dict:
    symbol_text, _ = clean_html_anchor(row.get("symbol"))
    return {
        "symbol": normalize_symbol(symbol_text),
        "bonus": text_value(row.get("bonus_share")),
        "cash": text_value(row.get("cash_dividend")),
        "total": text_value(row.get("total_dividend")),
        "announce": text_value(row.get("announcement_date")),
        "bookclose": clean_bookclose_date(row.get("bookclose_date")),
        "fiscalYear": normalize_fiscal_year(row.get("year")),
        # ShareSansar's raw id is an issuer ID reused across fiscal years,
        # not a verified declaration/event ID. Do not use it as a merge key.
    }


def parse_date(value: str) -> datetime:
    if not value:
        return datetime.min
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except Exception:
        return datetime.min


def sort_newest_first(records: List[Dict]) -> List[Dict]:
    return sorted(
        records,
        key=lambda x: (parse_date(x.get("announce")), x.get("symbol", "")),
        reverse=True,
    )


def period_key(item: Dict) -> tuple:
    return (normalize_symbol(item.get("symbol")), normalize_fiscal_year(item.get("fiscalYear")))


def dated_event_key(item: Dict) -> Optional[tuple]:
    date = date_key(item.get("announce"))
    return (*period_key(item), date) if date else None


def record_key(item: Dict) -> tuple:
    """Observation identity, not the identity of the underlying dividend event."""
    return (
        *period_key(item),
        date_key(item.get("announce")) or text_value(item.get("announce")),
        date_key(item.get("bookclose")) or text_value(item.get("bookclose")),
        *(amount_key(item.get(field)) for field in ("bonus", "cash", "total")),
    )


def dedupe_records(records: List[Dict]) -> List[Dict]:
    out = []
    seen = set()
    for item in records:
        key = record_key(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def get_year_options(session: requests.Session) -> List[Dict]:
    html_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    res = session.get(BASE_URL, headers={**html_headers, "X-Requested-With": ""}, timeout=20)
    res.raise_for_status()
    soup = BeautifulSoup(res.text, "html.parser")
    year_select = soup.find("select", {"id": "year"})
    if not year_select:
        raise RuntimeError("Year selector not found on proposed-dividend page.")

    years = []
    for opt in year_select.find_all("option"):
        year_id = opt.get("value", "").strip()
        label = opt.get_text(strip=True)
        if year_id:
            years.append({"id": year_id, "label": label})
    return years


def fetch_paged(session: requests.Session, params: Dict, page_size: int = 50) -> List[Dict]:
    all_rows = []
    start = 0
    draw = 1
    total = None

    while True:
        q = dict(params)
        q.update({"draw": draw, "start": start, "length": page_size})
        res = session.get(BASE_URL, params=q, timeout=25)
        res.raise_for_status()
        payload = res.json()
        rows = payload.get("data", [])
        if total is None:
            total = int(payload.get("recordsFiltered", 0))
        all_rows.extend(rows)
        if not rows or len(all_rows) >= total:
            break
        start += page_size
        draw += 1

    return all_rows


def fetch_all_years(session: requests.Session) -> List[Dict]:
    years = get_year_options(session)
    merged = []
    for y in years:
        rows = fetch_paged(
            session,
            params={"type": "YEARWISE", "year": y["id"], "sector": "0"},
        )
        normalized = [normalize_record(r) for r in rows]
        merged.extend(normalized)
        print(f"Fetched year {y['label']} ({y['id']}): {len(rows)} rows")
    return sort_newest_first(dedupe_records(merged))


def records_to_compact(records: List[Dict]) -> Tuple[List[str], List[List[Any]]]:
    """Convert dict records to compact format: (symbols_list, rows_with_symbol_index)."""
    symbols = sorted(set(r["symbol"] for r in records))
    symbol_idx = {s: i for i, s in enumerate(symbols)}

    rows = []
    for r in records:
        rows.append([
            symbol_idx[r["symbol"]],
            r.get("bonus"),
            r.get("cash"),
            r.get("total"),
            r.get("announce"),
            r.get("bookclose"),
            r.get("fiscalYear"),
        ])
    return symbols, rows


def load_compact_history(path: str) -> Optional[Dict]:
    """A corrupt existing history must not be silently replaced by a partial scrape."""
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("columns") != COLUMNS:
        raise ValueError("Existing dividend history has unexpected columns")
    symbols, rows = data.get("symbols"), data.get("records")
    if not isinstance(symbols, list) or not isinstance(rows, list):
        raise ValueError("Existing dividend history is missing symbols or rows")
    if any(not isinstance(symbol, str) or not symbol for symbol in symbols):
        raise ValueError("Existing dividend history has invalid symbols")
    for row in rows:
        if (
            not isinstance(row, list) or len(row) != len(COLUMNS)
            or type(row[0]) is not int or not 0 <= row[0] < len(symbols)
        ):
            raise ValueError("Existing dividend history contains an invalid compact row")
    return data


def write_compact_history(path: str, output: Dict) -> None:
    """Publish a complete JSON file atomically."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=os.path.dirname(os.path.abspath(path)),
            prefix=".dividends-", suffix=".tmp", delete=False,
        ) as f:
            temporary = f.name
            json.dump(output, f, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def merge_fields(stored: Dict, incoming: Dict, note) -> Dict:
    """Enrich a single identified event without erasing known values."""
    merged = dict(stored)
    for field in ("announce", "bookclose"):
        date = date_key(incoming.get(field))
        if date:
            merged[field] = date
        elif text_value(incoming.get(field)) is not None:
            note(f"invalid {field} {incoming[field]!r}; retained stored field")

    proposed = dict(merged)
    changed_amounts = False
    for field in ("bonus", "cash", "total"):
        value = amount_key(incoming.get(field))
        if value is None:
            continue
        if not isinstance(value, Decimal):
            note(f"invalid {field} {incoming[field]!r}; retained stored field")
            continue
        if amount_key(stored.get(field)) != value:
            proposed[field] = text_value(incoming[field])
            changed_amounts = True

    if changed_amounts:
        bonus, cash, total = (amount_key(proposed.get(f)) for f in ("bonus", "cash", "total"))
        if all(isinstance(v, Decimal) for v in (bonus, cash, total)) and abs(bonus + cash - total) > Decimal("0.01"):
            note("conflicting dividend amounts (bonus + cash != total); retained stored amounts")
        else:
            merged = proposed
    return merged


def merge_compact_history(existing: Optional[Dict], incoming: List[Dict]) -> tuple:
    """Reconcile one unambiguous dated event; never dedupe by fiscal year alone.

    ShareSansar does not expose a verified event ID in this endpoint. Existing
    row order, symbol indices and ambiguous historical rows are preserved.
    """
    existing = existing or {}
    symbols = list(existing.get("symbols", []))
    rows = [list(r) for r in existing.get("records", [])]
    symbol_idx = {normalize_symbol(s): i for i, s in enumerate(symbols)}
    decoded = [dict(zip(COLUMNS, [symbols[r[0]], *r[1:]])) for r in rows]
    by_period = {}
    for i, item in enumerate(decoded):
        by_period.setdefault(period_key(item), []).append(i)

    observations = dedupe_records(incoming)
    # Distinct observations on one date in the same fetch (including backfill
    # + latest) must not become arbitrary last-row-wins corrections.
    incoming_by_date = {}
    incoming_by_period = {}
    for item in observations:
        dated = dated_event_key(item)
        incoming_by_period.setdefault(period_key(item), []).append(item)
        if dated:
            incoming_by_date.setdefault(dated, []).append(item)

    added = updated = 0
    conflicts = []

    for item in observations:
        period = period_key(item)
        dated = dated_event_key(item)

        def note(reason):
            message = f"{period[0]} {period[1] or '?'} {item.get('announce') or '?'}: {reason}"
            if message not in conflicts:
                conflicts.append(message)

        if not all(period):
            note("missing symbol or fiscal year; skipped")
            continue
        if dated and len(incoming_by_date[dated]) > 1:
            note("multiple distinct observations for one announcement date; skipped")
            continue

        candidates = by_period.get(period, [])
        exact = [i for i in candidates if record_key(decoded[i]) == record_key(item)]
        if exact:
            if len(exact) > 1:
                note("multiple identical stored observations; left untouched")
            continue

        same_date = [i for i in candidates if dated and dated_event_key(decoded[i]) == dated]
        if len(same_date) > 1:
            note("multiple stored events share announcement date; left untouched")
            continue
        if len(same_date) == 1:
            target = same_date[0]
            merged = merge_fields(decoded[target], item, note)
            if record_key(merged) != record_key(decoded[target]):
                if any(i != target and record_key(decoded[i]) == record_key(merged) for i in candidates):
                    note("correction would duplicate another stored observation; left untouched")
                    continue
                decoded[target] = merged
                rows[target] = [rows[target][0], *(merged.get(field) for field in COLUMNS[1:])]
                updated += 1
            continue

        # A missing announcement on any stored row can refer to the very same
        # event. Do not infer an identity or append a second ambiguous row.
        if any(not dated_event_key(decoded[i]) for i in candidates):
            note("ambiguous missing announcement date; left untouched")
            continue
        if not dated:
            if candidates or len(incoming_by_period[period]) > 1:
                note("ambiguous missing announcement date; left untouched")
                continue
            # A lone observation in an entirely new period remains useful
            # history. Keep the source's missing date and flag it for review.
            note("new period has no valid announcement date; retained as unknown")

        sym, year = period
        if sym not in symbol_idx:
            symbol_idx[sym] = len(symbols)
            symbols.append(sym)
        observation = {field: item.get(field) for field in COLUMNS}
        observation["symbol"] = sym
        observation["fiscalYear"] = year
        for field in ("announce", "bookclose"):
            observation[field] = date_key(observation.get(field))
        for field in ("bonus", "cash", "total"):
            if observation.get(field) is not None and not isinstance(amount_key(observation[field]), Decimal):
                note(f"invalid new {field} {observation[field]!r}; stored as unknown")
                observation[field] = None
        index = len(rows)
        rows.append([symbol_idx[sym], *(observation.get(field) for field in COLUMNS[1:])])
        decoded.append(observation)
        by_period.setdefault(period, []).append(index)
        added += 1

    output = {**existing, "symbols": symbols, "columns": COLUMNS, "records": rows}
    return output, added, updated, conflicts


def append_compact_history(path: str, incoming: List[Dict]) -> tuple:
    """Reconcile observations and preserve existing rows, writing only on changes."""
    existing = load_compact_history(path)
    output, added, updated, conflicts = merge_compact_history(existing, incoming)
    for conflict in conflicts:
        print(f"Dividend review required: {conflict}")
    if not added and not updated:
        return 0, len(output["records"])
    output["scraped_at"] = datetime.now().isoformat(timespec="seconds")
    write_compact_history(path, output)
    print(f"Reconciled {updated} existing dividend records.")
    return added, len(output["records"])


def cleanup_legacy_files(out_dir: str) -> None:
    """Remove old files that are no longer needed."""
    legacy_paths = [
        os.path.join(out_dir, "years_manifest.json"),
        os.path.join(out_dir, "latest_summary.json"),
        os.path.join(out_dir, "latest_1y.json"),
        os.path.join(out_dir, "all_years_backfill.json"),
    ]
    for p in legacy_paths:
        if os.path.exists(p):
            try:
                os.remove(p)
                print(f"Removed legacy file: {os.path.basename(p)}")
            except Exception:
                pass

    legacy_chunk_dir = os.path.join(out_dir, "latest_chunks")
    if os.path.isdir(legacy_chunk_dir):
        for name in os.listdir(legacy_chunk_dir):
            fp = os.path.join(legacy_chunk_dir, name)
            try:
                if os.path.isfile(fp):
                    os.remove(fp)
            except Exception:
                pass
        try:
            os.rmdir(legacy_chunk_dir)
        except Exception:
            pass


def write_meta(out_dir: str, mode: str, record_count: int) -> None:
    meta_path = os.path.join(out_dir, "meta.json")
    meta = {
        "last_run_at": datetime.now().isoformat(),
        "mode": mode,
        "record_count": record_count,
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sharesansar Proposed Dividend scraper (compact history format)."
    )
    parser.add_argument(
        "--mode",
        choices=["backfill", "latest", "both"],
        default="both",
        help="backfill: fetch all years, latest: fetch recent and merge, both: do both",
    )
    parser.add_argument(
        "--skip-smoke",
        action="store_true",
        help="Skip smoke gate check.",
    )
    args = parser.parse_args()

    out_dir = get_data_dir()
    session = create_session()
    history_path = os.path.join(out_dir, HISTORY_FILE)

    incoming: List[Dict] = []

    if args.mode in ("backfill", "both"):
        all_year_rows = fetch_all_years(session)
        incoming.extend(all_year_rows)
        print(f"Fetched {len(all_year_rows)} backfill rows.")

    if args.mode in ("latest", "both"):
        # Fetch latest 1 year and merge
        latest_rows = fetch_paged(session, params={"type": "LATEST", "duration": "1_YEAR"})
        normalized = [normalize_record(r) for r in latest_rows]
        latest_deduped = sort_newest_first(dedupe_records(normalized))
        incoming.extend(latest_deduped)
        print(f"Fetched {len(latest_deduped)} latest rows.")

    cleanup_legacy_files(out_dir)
    added, total = append_compact_history(history_path, incoming)
    write_meta(out_dir, args.mode, total)
    if added:
        print(f"Appended {added} new records. Done. {history_path} ({total} records)")
    else:
        print(f"No new records. Dividend merge complete: {history_path} ({total} records)")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Run aborted: {exc}")
        sys.exit(1)
