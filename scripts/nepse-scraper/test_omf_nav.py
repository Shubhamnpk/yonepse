import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import threading

import omf_nav_history as nav
import official_scraper as official
import open_ended_mutual_fund_scraper as sharesansar
from ltp_history.build_ltp_shards import build_shards, validate_month_data


class History(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def read(self, month):
        data = json.loads((self.root / "monthly" / (month + ".json")).read_text())
        validate_month_data(data)
        return data

    def test_concurrent_same_month(self):
        barrier = threading.Barrier(2)

        def fetch(symbol):
            barrier.wait(timeout=3)
            return [("2025-12-27", {"GSYM": 9.69, "NFCF": 10.13}[symbol])]

        with patch.object(nav, "points_for", fetch):
            result = nav.run(["GSYM", "NFCF"], self.root)
            self.assertEqual([r["inserted"] for r in result], [1, 1])
            self.assertEqual(self.read("2025-12")["series"],
                             {"NFCF": [[0, 10.13]], "GSYM": [[0, 9.69]]})
            self.assertEqual(sum(r["inserted"] for r in nav.run(["NFCF", "GSYM"], self.root)), 0)

    def test_snapshot(self):
        source = self.root / "source.json"
        rows = [{"symbol": "BANK", "ltp": 150, "last_updated": "2025-12-01"}]
        for symbol, day in [("GSYM", "2025-11-29"), ("NI31", "2025-11-30"), ("BAD", None)]:
            rows.append(dict(symbol=symbol, last_updated=day, ltp=10,
                             asset_type="open_ended_mutual_fund"))
        source.write_text(json.dumps(rows))
        build_shards(source, self.root, date="2025-12-01", min_symbols=1)
        self.assertEqual(self.read("2025-12")["series"], {"BANK": [[0, 150]]})
        self.assertEqual(self.read("2025-11")["dates"], ["2025-11-29", "2025-11-30"])
        self.assertEqual(self.read("2025-11")["series"], {"GSYM": [[0, 10]], "NI31": [[1, 10]]})

    def test_conflicts(self):
        nav.merge_nav_points({"SSIS": [("2022-12-08", 7.81, "a"),
                                       ("2022-12-08", 7.94, "a")]}, self.root, correct=True)
        self.assertFalse((self.root / "monthly/2022-12.json").exists())
        evidence = json.loads((self.root / "nav/2022-12.json").read_text())
        self.assertEqual(evidence["SSIS"]["2022-12-08"]["a"], [7.81, 7.94])

    def test_freshest(self):
        for s, old, new in [("NFCF", 10.10, 10.13), ("NI31", 10.40, 10.43),
                            ("NIBLSF", 10.11, 10.11), ("GSYM", 9.68, 9.69)]:
            item = dict(symbol=s, fund_name=s, daily_nav=old, daily_nav_date="2025-12-21")
            with patch.object(official, "_official_nav_map", return_value={"2025-12-27": new}):
                row = official.build_omf_rows_for_nepse_data(self.root, [item])[0]
                self.assertEqual((row["last_updated"], row["ltp"]), ("2025-12-27", new))
                item["daily_nav_date"] = "2025-12-28"
                self.assertEqual(official.build_omf_rows_for_nepse_data(self.root, [item])[0]["ltp"], old)

    def test_nimb_empty_table_has_pagination(self):
        session = Mock()
        session.get.return_value.text = "nonce: 'abc123'"
        session.post.return_value.json.return_value = {
            "success": True, "data": {"html": "<tr><td>No data available.</td></tr>"
                                               "<tr><td>Previous</td></tr>"}}
        with patch.object(nav, "make_session", return_value=session):
            self.assertEqual(nav.fetch_nimb(), {"NIBLSF": []})
        session.post.assert_called_once()

    def test_header(self):
        text = 'globalThis.header_navs = [{"name":"SLK","value":9.8,"status":1,' \
               '"published_date":"2025-12-28T00:00:00Z","is_dates":"2025-12-28"}];'
        self.assertEqual(nav.parse_header("SLK", text), {"SLK": [("2025-12-28", 9.8)]})

    def test_short_page(self):
        with patch.object(sharesansar, "fetch_page", side_effect=[
                {"data": [{}], "recordsFiltered": 2}, {"data": []}]):
            with self.assertRaises(RuntimeError):
                sharesansar.fetch_open_ended_navs(Mock())


if __name__ == "__main__":
    unittest.main()
