"""Find and collapse duplicate financial filings.

Two kinds of duplicates are reported and removed:

1. exact duplicates: same filing (period and figures) with the same document
   set, only returned in a different order;
2. extra documents: same filing and figures with more than one legitimate
   attachment (cover letter plus report, a corrected copy). All documents are
   merged under the single surviving row.

Only one report per filing (period plus figures) is kept. Genuinely different
figures for the same period are separate filings and stay.

Usage:
    python dedupe_financials.py                # report only, no writes
    python dedupe_financials.py --write        # rewrite financials.json
    python dedupe_financials.py --report out.json
"""

import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from official_scraper import (  # noqa: E402
    _documents_key,
    _newest_submitted_date,
    _normalize_documents,
    financial_report_key,
)


def _newest_first(report):
    """Sort key: newest document wins, then the report with more documents."""
    documents = report.get('documents') if isinstance(report.get('documents'), list) else []
    return (_newest_submitted_date(report), len(documents))


def split_duplicates(records):
    """Return (cleaned_records, exact_groups, changed_groups)."""
    cleaned = []
    exact_groups = []
    changed_groups = []

    for company in records:
        if not isinstance(company, dict):
            continue
        symbol = company.get('symbol')
        grouped = collections.OrderedDict()
        for report in company.get('reports') or []:
            grouped.setdefault(financial_report_key(report), []).append(report)

        kept_reports = []
        for key, reports in grouped.items():
            winner = max(reports, key=_newest_first)
            all_documents = []
            for report in reports:
                documents = report.get('documents') if isinstance(report.get('documents'), list) else []
                all_documents.extend(documents)
            kept = {**winner, 'documents': _normalize_documents(all_documents)}
            kept_reports.append(kept)

            if len(reports) == 1:
                continue

            document_sets = {_documents_key(report) for report in reports}
            entry = {
                'symbol': symbol,
                'filing': list(key[:4]),
                'figures': list(key[4]),
                'kept': kept,
                'removed': [report for report in reports if report is not winner],
            }
            if len(document_sets) == 1:
                exact_groups.append(entry)
            else:
                entry['document_sets'] = len(document_sets)
                changed_groups.append(entry)

        cleaned.append({**company, 'reports': kept_reports})

    return cleaned, exact_groups, changed_groups


def count_reports(records):
    return sum(len(company.get('reports') or []) for company in records)


def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    default_path = os.path.join(base_dir, 'data', 'company', 'financials.json')

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', nargs='?', default=default_path, help='financials.json path')
    parser.add_argument('--write', action='store_true', help='rewrite the file with duplicates removed')
    parser.add_argument('--report', help='write a JSON report of what was found')
    args = parser.parse_args()

    with open(args.path, 'r', encoding='utf-8') as handle:
        records = json.load(handle)

    cleaned, exact_groups, changed_groups = split_duplicates(records)
    exact_removed = sum(len(group['removed']) for group in exact_groups)
    changed_removed = sum(len(group['removed']) for group in changed_groups)
    removed = exact_removed + changed_removed
    before = count_reports(records)
    after = count_reports(cleaned)

    print(f'file: {args.path}')
    print(f'companies: {len(records)}')
    print(f'reports before: {before}')
    print(f'exact duplicate groups: {len(exact_groups)} (rows removed: {exact_removed})')
    print(f'document-changed groups: {len(changed_groups)} (rows removed: {changed_removed})')
    print(f'reports after cleanup: {after}')

    per_company = collections.Counter(
        group['symbol'] for group in exact_groups + changed_groups
    )
    if per_company:
        print('top companies with duplicates:')
        for symbol, count in per_company.most_common(10):
            print(f'  {symbol}: {count}')

    if args.report:
        payload = {
            'file': args.path,
            'reports_before': before,
            'reports_after': after,
            'exact_duplicate_groups': len(exact_groups),
            'exact_duplicate_rows': exact_removed,
            'document_changed_groups': len(changed_groups),
            'document_changed_rows': changed_removed,
            'exact_duplicates': exact_groups,
            'document_changes': changed_groups,
        }
        with open(args.report, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        print(f'report written: {args.report}')

    if args.write:
        if removed == 0:
            print('nothing to remove; file left untouched')
            return
        with open(args.path, 'w', encoding='utf-8') as handle:
            json.dump(cleaned, handle, indent=4)
        print(f'rewrote {args.path}')


if __name__ == '__main__':
    main()
