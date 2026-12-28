import json
import os
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry


BASE_URL = "https://www.sharesansar.com/mutual-fund-navs"
OUTPUT_FILE = os.path.join("market", "omf.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0",
}


def get_output_path() -> str:
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data_dir = os.path.join(repo_root, "data")
    output_path = os.path.join(data_dir, OUTPUT_FILE)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    return output_path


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


def to_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def to_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def clean_date(value: Any) -> Optional[str]:
    if value in (None, "", "0000-00-00"):
        return None
    return str(value).strip()


def build_datatable_params(start: int, length: int) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "type": 2,
        "draw": 1,
        "start": start,
        "length": length,
        "search[value]": "",
        "search[regex]": "false",
        "order[0][column]": 1,
        "order[0][dir]": "asc",
    }
    column_names = [
        "DT_Row_Index",
        "symbol",
        "companyname",
        "fund_size",
        "maturity_date",
        "maturity_period",
        "daily_nav_price",
        "daily_date",
        "weekly_nav_price",
        "weekly_date",
        "monthly_nav_price",
        "monthly_date",
        "close",
        "published_date",
        "prem_dis",
        "refund_nav",
    ]
    for index, name in enumerate(column_names):
        params[f"columns[{index}][data]"] = name
        params[f"columns[{index}][name]"] = ""
        params[f"columns[{index}][searchable]"] = "true"
        params[f"columns[{index}][orderable]"] = "true"
        params[f"columns[{index}][search][value]"] = ""
        params[f"columns[{index}][search][regex]"] = "false"
    return params


def fetch_page(session: requests.Session, start: int, length: int) -> Dict[str, Any]:
    params = build_datatable_params(start=start, length=length)
    response = session.get(
        BASE_URL,
        params=params,
        headers={
            **HEADERS,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": BASE_URL,
        },
        timeout=25,
    )
    response.raise_for_status()
    return response.json()


def fetch_open_ended_navs(session: requests.Session) -> List[Dict[str, Any]]:
    # Sharesansar expects an initial HTML request so the AJAX call includes
    # a valid session cookie set by the site.
    session.get(
        BASE_URL,
        headers={
            **HEADERS,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
        timeout=20,
    ).raise_for_status()

    page_size = 20
    payload = fetch_page(session, start=0, length=page_size)
    rows = list(payload.get("data", []))
    total = int(payload.get("recordsFiltered", len(rows)) or 0)

    while len(rows) < total:
        payload = fetch_page(session, start=len(rows), length=page_size)
        next_rows = payload.get("data", [])
        if not next_rows:
            raise RuntimeError("Incomplete NAV pagination")
        rows.extend(next_rows)

    if len(rows) != total:
        raise RuntimeError("NAV count mismatch")
    return rows


def normalize_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []

    # Sharesansar truncates some AMC official codes (NMBSBFE -> NMBSBF)
    # or uses its own variants (GSYM -> GSYA). Normalize to the official
    # code so live data matches CDSC/AMC records and sector files.
    SYMBOL_FIXES = {
        "NMBSBF": "NMBSBFE",
        "GSYA": "GSYM",
    }

    for row in rows:
        symbol = SYMBOL_FIXES.get(row.get("symbol"), row.get("symbol"))
        item = {
            "symbol": symbol,
            "fund_name": row.get("companyname"),
            "fund_size": to_int(row.get("fund_size")),
            "daily_nav": to_float(row.get("daily_nav_price")),
            "daily_nav_date": clean_date(row.get("daily_date")),
            "weekly_nav": to_float(row.get("weekly_nav_price")),
            "weekly_nav_date": clean_date(row.get("weekly_date")),
            "monthly_nav_date": clean_date(row.get("monthly_date")),
            "monthly_nav": to_float(row.get("monthly_nav_price")),
            "ltp": to_float(row.get("close")),
            "price_as_of": clean_date(row.get("published_date")),
            "premium_discount_percent": to_float(row.get("prem_dis")),
            "refund_nav": to_float(row.get("refund_nav")),
        }
        normalized.append({key: value for key, value in item.items() if value is not None})

    symbols = [r.get("symbol") for r in normalized]
    if not all(symbols) or len(set(symbols)) != len(symbols):
        raise ValueError("Missing or duplicate NAV symbols")
    normalized.sort(key=lambda item: ((item.get("symbol") or ""), (item.get("fund_name") or "")))
    return normalized


def save_json(path: str, data: List[Dict[str, Any]]) -> None:
    output = {
        "scraped_at": datetime.now().isoformat(),
        "records": data,
    }
    with open(path, "w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)


def scrape_and_save_open_ended_navs(output_path: Optional[str] = None) -> List[Dict[str, Any]]:
    session = create_session()
    rows = fetch_open_ended_navs(session)
    data = normalize_rows(rows)

    if not data:
        raise RuntimeError("Open-ended mutual fund fetch returned no rows.")

    final_path = output_path or get_output_path()
    save_json(final_path, data)
    return data


def main() -> None:
    scrape_and_save_open_ended_navs()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Run aborted: {exc}")
        sys.exit(1)
