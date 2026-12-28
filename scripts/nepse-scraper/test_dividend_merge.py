"""Regression fixtures for dividend event reconciliation (no network calls)."""
import unittest
from unittest.mock import mock_open, patch

import proposed_dividend_scraper as scraper


def event(symbol="XYZ", year="2082/2083", announce="2026-09-14",
          bonus="10.00", cash=None, total="10.00", bookclose=None):
    return dict(symbol=symbol, fiscalYear=year, announce=announce, bonus=bonus,
                cash=cash, total=total, bookclose=bookclose)


def history(*records):
    symbols, rows = scraper.records_to_compact(list(records))
    return {"symbols": symbols, "columns": scraper.COLUMNS, "records": rows}


def merge(existing, *records):
    return scraper.merge_compact_history(existing, list(records))


class DividendMergeTests(unittest.TestCase):
    def test_bookclose_only_enrichment(self):
        start = history(event())
        result, added, updated, review = merge(start, event(bookclose="2026-09-29"))
        self.assertEqual((added, updated, review), (0, 1, []))
        self.assertEqual(result["records"][0][5], "2026-09-29")
        self.assertIsNone(start["records"][0][5])

    def test_corrected_amounts_upsert(self):
        result, added, updated, review = merge(
            history(event()), event(cash="0.5263", total="10.5263", bookclose="2026-09-29"))
        self.assertEqual((added, updated, review), (0, 1, []))
        self.assertEqual(result["records"][0][1:4], ["10.00", "0.5263", "10.5263"])

    def test_bonus_cash_split_correction_even_if_total_unchanged(self):
        start = history(event(bonus="8", cash="2", total="10"))
        updated_history, added, updated, review = merge(
            start, event(bonus="9", cash="1", total="10"))
        self.assertEqual((added, updated, review), (0, 1, []))
        self.assertEqual(updated_history["records"][0][1:4], ["9", "1", "10"])

    def test_equivalent_number_format_is_idempotent(self):
        start = history(event(bonus="0", cash="1,020.00", total="1,020.00"))
        result, added, updated, review = merge(
            start, event(bonus="0.00", cash="1020.0", total="1020"))
        self.assertEqual((result, added, updated, review), (start, 0, 0, []))
        start = history(event(total="10.00"))
        result, added, updated, review = merge(start, event(total="10.0"))
        self.assertEqual((result, added, updated, review), (start, 0, 0, []))

    def test_different_dates_same_fiscal_year_are_distinct(self):
        start = history(event())
        result, added, updated, review = merge(
            start, event(announce="2026-12-01", bonus="0", cash="8", total="8"))
        self.assertEqual((added, updated, review), (1, 0, []))
        self.assertEqual(result["records"][0], start["records"][0])
        self.assertEqual(len(result["records"]), 2)

    def test_multiple_existing_same_day_candidates_remain(self):
        start = history(event(total="10"), event(cash="0.5263", total="10.5263"))
        result, added, updated, review = merge(
            start, event(cash="0.53", total="10.53", bookclose="2026-09-29"))
        self.assertEqual((result, added, updated), (start, 0, 0))
        self.assertIn("multiple stored events", review[0])

    def test_distinct_incoming_observations_same_day_are_flagged(self):
        start = history(event())
        result, added, updated, review = merge(
            start, event(cash="0.5", total="10.5"), event(cash="0.6", total="10.6"))
        self.assertEqual((result, added, updated), (start, 0, 0))
        self.assertTrue(review)

    def test_missing_date_legacy_cannot_be_matched_by_year(self):
        start = history(event(announce=None))
        result, added, updated, review = merge(start, event())
        self.assertEqual((result, added, updated), (start, 0, 0))
        self.assertIn("ambiguous missing announcement", review[0])
        result, added, updated, review = merge(history(event()), event(announce=None))
        self.assertEqual((added, updated), (0, 0))
        self.assertTrue(review)

    def test_new_undated_period_is_retained_but_flagged(self):
        result, added, updated, review = merge(None, event(announce=None))
        self.assertEqual((added, updated), (1, 0))
        self.assertIsNone(result["records"][0][4])
        self.assertTrue(review)
        repeated, added, updated, review = merge(result, event(announce=None))
        self.assertEqual((repeated, added, updated), (result, 0, 0))
        result, added, updated, review = merge(
            None, event(announce=None), event(announce=None, cash="1", total="11"))
        self.assertEqual((added, updated, result["records"]), (0, 0, []))
        self.assertTrue(review)

    def test_raw_issuer_id_is_not_event_id(self):
        raw = {"id": 1061, "symbol": "SSIS", "bonus_share": "0", "cash_dividend": "6",
               "total_dividend": "6", "year": "2081/2082", "announcement_date": "2025-07-28"}
        first = scraper.normalize_record(raw)
        second = scraper.normalize_record({
            **raw, "year": "2082/2083", "announcement_date": "2026-07-26"})
        third = scraper.normalize_record({
            **raw, "year": "2082/2083", "announcement_date": "2026-12-01"})
        result, added, updated, review = merge(None, first, second, third)
        self.assertEqual((added, updated, review), (3, 0, []))
        self.assertEqual(result["columns"], scraper.COLUMNS)
        self.assertEqual(set(result), {"symbols", "columns", "records"})
        self.assertTrue(all(len(r) == 7 for r in result["records"]))

    def test_exact_match_does_not_erase_legacy_conflict(self):
        start = history(event(), event(cash="0.5263", total="10.5263", bookclose="2026-09-29"))
        result, added, updated, review = merge(
            start, event(cash="0.5263", total="10.5263", bookclose="2026-09-29"))
        self.assertEqual((result, added, updated, review), (start, 0, 0, []))

    def test_missing_is_not_zero_and_never_erases_known_amount(self):
        start = history(event(bonus=None, cash="4", total="4"))
        output, added, updated, review = merge(start, event(bonus=0, cash=None, total=None))
        self.assertEqual((added, updated, review), (0, 1, []))
        self.assertEqual(output["records"][0][1:4], ["0", "4", "4"])
        source = scraper.normalize_record({"symbol": "XYZ", "year": "2082/2083", "bonus_share": 0,
                                           "cash_dividend": None, "total_dividend": 0, "id": 12})
        self.assertEqual(source["bonus"], "0")
        self.assertEqual(source["total"], "0")
        self.assertIsNone(source["cash"])
        self.assertNotEqual(scraper.amount_key(None), scraper.amount_key(0))

    def test_inconsistent_correction_preserves_known_values(self):
        start = history(event(bonus="3", cash="4", total="7"))
        output, added, updated, review = merge(start, event(bonus="3", cash="9", total="7"))
        self.assertEqual((output, added, updated), (start, 0, 0))
        self.assertIn("conflicting dividend amounts", review[0])

    def test_append_writes_correction_and_then_avoids_rewrite(self):
        start = history(event())
        corrected = event(cash="0.5263", total="10.5263")
        with patch.object(scraper, "load_compact_history", return_value=start), \
             patch.object(scraper, "write_compact_history") as write:
            self.assertEqual(scraper.append_compact_history("mock", [corrected]), (0, 1))
            written = write.call_args.args[1]
            self.assertEqual(written["records"][0][3], "10.5263")
        with patch.object(scraper, "load_compact_history", return_value=written), \
             patch.object(scraper, "write_compact_history") as write:
            self.assertEqual(scraper.append_compact_history("mock", [corrected]), (0, 1))
            write.assert_not_called()

    def test_corrupt_existing_history_fails_closed(self):
        with patch.object(scraper.os.path, "exists", return_value=True), \
             patch("builtins.open", mock_open(read_data='{"records": []}')):
            with self.assertRaises(ValueError):
                scraper.load_compact_history("bad.json")


if __name__ == "__main__":
    unittest.main()
