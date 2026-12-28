# Open-ended NAV recovery through 28 December 2026

Baseline `8baca65a043fac252986fac07b617688ca2b1232`. The original 1,993 monthly entries became 4,803 after removing 14 carried quotes and writing 2,824 dated entries including three genuine Dec 28 publications. Issuers support 3,573 unambiguous symbol-date pairs. The balance includes unverified legacy prices. Neither flat runs nor trading calendars establish NAV publication dates.

The original series began on 2026-04-05 for GSYM, 2026-05-04 for ELIS and NIBLSF, and 2026-05-18 for the remaining 11. All ended with a snapshot dated 2026-12-28. The last column counts issuer changes to prior values, excluding the 14 carried quotes. Another seven changes came from dated ShareSansar records. Gaps count absent calendar days inside the respective range, including weekends and unresolved conflicts. A zero in a one-day range says nothing about earlier history.

| Symbol | Before | Issuer dates | First | Last | Gaps | Merged dates | First | Last | Gaps | Issuer revisions |
|---|---:|---:|---|---|---:|---:|---|---|---:|---:|
| CSBY | 137 | 0 | — | — | — | 136 | 2026-05-18 | 2026-12-23 | 84 | 0 |
| ELIS | 152 | 453 | 2025-10-01 | 2026-12-27 | 0 | 453 | 2025-10-01 | 2026-12-27 | 0 | 34 |
| GSYM | 171 | 266 | 2026-04-05 | 2026-12-28 | 2 | 266 | 2026-04-05 | 2026-12-28 | 2 | 30 |
| KSLY | 137 | 0 | — | — | — | 136 | 2026-05-18 | 2026-12-23 | 84 | 0 |
| MSIP | 137 | 0 | — | — | — | 136 | 2026-05-18 | 2026-12-23 | 84 | 0 |
| NADDF | 140 | 96 | 2026-09-23 | 2026-12-27 | 0 | 180 | 2026-05-18 | 2026-12-27 | 44 | 31 |
| NFCF | 141 | 78 | 2026-10-11 | 2026-12-27 | 0 | 175 | 2026-05-18 | 2026-12-27 | 49 | 34 |
| NI31 | 141 | 78 | 2026-10-11 | 2026-12-27 | 0 | 175 | 2026-05-18 | 2026-12-27 | 49 | 36 |
| NIBLSF | 152 | 693 | 2023-11-16 | 2026-12-27 | 445 | 693 | 2023-11-16 | 2026-12-27 | 445 | 40 |
| NMBSBFE | 137 | 1 | 2026-12-28 | 2026-12-28 | 0 | 137 | 2026-05-18 | 2026-12-28 | 88 | 0 |
| PSIS | 137 | 0 | — | — | — | 136 | 2026-05-18 | 2026-12-23 | 84 | 0 |
| SFF | 137 | 0 | — | — | — | 136 | 2026-05-18 | 2026-12-23 | 84 | 0 |
| SLK | 137 | 1 | 2026-12-28 | 2026-12-28 | 0 | 137 | 2026-05-18 | 2026-12-28 | 88 | 0 |
| SSIS | 137 | 1907 | 2021-08-16 | 2026-12-27 | 53 | 1907 | 2021-08-16 | 2026-12-27 | 53 | 125 |

## Reading the files

- `data/market/omf.json` retains the [ShareSansar](https://www.sharesansar.com/mutual-fund-navs) snapshot, daily dates Dec 21 except SLK on Dec 22. Weekly and monthly values remain separate. The old snapshot lacked monthly dates. Future scrapes retain them when supplied.
- `data/nepse_data.json` and `data/market/live.json` mirror the combined quotes. Compare last_updated to the market date. On Dec 28 the dated publications were GSYM 9.67, NMBSBFE 10.11 and SLK 9.80. For NMBSBFE and SLK no previous daily issuer value was verified, so changes are null.
- `data/ltp/nav-carried/2026-12-28.json` preserves the 14 original carried values and their source dates. `data/ltp/nav/YYYY-MM.json` maps symbol and day to source and distinct values. The previous 337 conflicting values remain under legacy_ltp_unverified. The regular monthly shards retain all unrelated prices. Resolve each sparse index against its own month's dates, which now include non-trading days.
- No automatic choice was made between SSIS 7.94 (issuer ID 980) and 7.81 (ID 1001) on 2022-12-08. Both remain in evidence. That day is omitted from the price series.

## Source checks

- [Siddhartha](https://www.siddharthacapital.com/scheme-reports/nav-details/) scheme 3, daily, BS 2083 through 2078 with 2077 empty. Used eng_date. Of 1,911 rows, two repeated the same date and value and two disagreed on one day.
- [Garima](https://www.garimacapital.com/nav/category-data/10) category 10 through the last daily page. [NIC Asia](https://www.nicasiacapital.com/nav-details) categories 11 and 5 through the first empty earlier year. NADDF repeated one identical row.
- [NIMB](https://nimbacecapital.com/nav-nibl-sahabhagita) daily table nibl-sahabhagita-fund-nav. Pages 1–14 populated, page 15 empty. Early data are sparse.
- [NFCF](https://nabilinvest.com.np/investment-banking/mutual-funds/nabil-flexi-cap-fund/) and [NI31](https://nabilinvest.com.np/investment-banking/mutual-funds/ni-31/) each returned 78 dates in an 80-day by-date scan ending Dec 29 Nepal time. Earlier dates were outside this bounded run. No inception claim.
- [NMB](https://nmbcl.com.np/services/mutual-fund/scheme/nmb-saral-bachat-fund-e) and [LS](https://lscapital.com.np/services/mutual-fund/scheme/shubha-laxmi-kosh) published dated header values only in this check.
- No daily archive verified from [Citizens](https://citizenscapital.com.np/investor/16?type=1), [Machhapuchchhre](https://mcl.com.np/mutual-funds/open/machhapuchchhre-sip-yojana), [Prabhu](https://www.prabhucapital.com/mutual-fund) or [Sanima](https://sip.sanimacapital.com/). [Kumari](https://www.kumaricapital.com/) returned HTTP 503. These five retain legacy history and dated snapshot evidence.

## Verification and reruns

Run `python scripts/nepse-scraper/test_omf_nav.py` and `python scripts/validate_project.py`. For an individual archive check use `python scripts/nepse-scraper/omf_nav_history.py --funds SSIS --history-days 80 --dry-run`. Deep scans read available SSIS and NIC years and NIMB pages. The day count applies to Nabil. Omit --dry-run to append. Only use --correct after inspecting conflicts. This is a rolling query, so results can change.

## Listed mutual funds

Selected by instrumentType in data/other/securities.json because sectorName varies. A means active and D means delisted. These are market prices and symbol-matched disclosure notices from data/notify/disclosures.json. Neither was treated as an open-ended NAV. Calendar gaps include market closures. No disclosure extraction or price changes were made.

| Symbol | Status | Prices | First | Last | Gaps | Disclosures | First | Last |
|---|---|---:|---|---|---:|---:|---|---|
| C30MF | A | 733 | 2023-08-09 | 2026-12-28 | 505 | 1 | 2026-09-14 | 2026-09-14 |
| CMF1 | D | 0 | — | — | — | 0 | — | — |
| CMF2 | D | 752 | 2023-01-29 | 2026-07-02 | 499 | 0 | — | — |
| CSY | A | 196 | 2026-02-17 | 2026-12-28 | 119 | 0 | — | — |
| GBIMESY2 | A | 290 | 2025-08-28 | 2026-12-28 | 198 | 1 | 2026-09-07 | 2026-09-07 |
| GIBF1 | A | 888 | 2023-01-29 | 2026-12-28 | 542 | 0 | — | — |
| GIMES1 | D | 89 | 2016-06-19 | 2017-01-23 | 130 | 0 | — | — |
| GSY | A | 417 | 2025-02-20 | 2026-12-28 | 260 | 0 | — | — |
| H8020 | A | 686 | 2023-12-14 | 2026-12-28 | 425 | 3 | 2026-09-03 | 2026-09-09 |
| HLICF | A | 263 | 2025-11-05 | 2026-12-28 | 156 | 1 | 2026-11-30 | 2026-11-30 |
| KDBY | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 0 | — | — |
| KEF | A | 888 | 2023-01-29 | 2026-12-28 | 542 | 0 | — | — |
| KSY | A | 587 | 2024-05-05 | 2026-12-28 | 381 | 0 | — | — |
| LEMF | D | 0 | — | — | — | 0 | — | — |
| LSH12 | A | 86 | 2026-08-06 | 2026-12-28 | 59 | 0 | — | — |
| LUK | A | 871 | 2023-01-29 | 2026-12-28 | 559 | 0 | — | — |
| LVF1 | D | 85 | 2016-06-14 | 2017-01-18 | 134 | 0 | — | — |
| LVF2 | A | 727 | 2023-09-17 | 2026-12-28 | 472 | 0 | — | — |
| MBLEF | A | 360 | 2025-05-22 | 2026-12-28 | 226 | 0 | — | — |
| MMF1 | A | 891 | 2023-01-29 | 2026-12-28 | 539 | 0 | — | — |
| MNMF1 | A | 440 | 2025-01-16 | 2026-12-28 | 272 | 2 | 2026-08-31 | 2026-08-31 |
| MNMF2 | A | 25 | 2026-11-20 | 2026-12-28 | 14 | 0 | — | — |
| NBF1 | D | 0 | — | — | — | 0 | — | — |
| NBF2 | A | 882 | 2023-01-29 | 2026-12-28 | 548 | 1 | 2026-09-03 | 2026-09-03 |
| NBF3 | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 1 | 2026-09-03 | 2026-09-03 |
| NCMMF | D | 0 | — | — | — | 0 | — | — |
| NEF | D | 0 | — | — | — | 0 | — | — |
| NIBLGF | A | 872 | 2023-02-08 | 2026-12-28 | 548 | 0 | — | — |
| NIBLPF | D | 0 | — | — | — | 0 | — | — |
| NIBLSTF | A | 582 | 2024-06-03 | 2026-12-28 | 357 | 0 | — | — |
| NIBSF1 | D | 105 | 2016-06-14 | 2017-01-24 | 120 | 0 | — | — |
| NIBSF2 | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 0 | — | — |
| NICBF | A | 815 | 2023-01-29 | 2026-12-23 | 610 | 0 | — | — |
| NICEF | A | 19 | 2026-11-30 | 2026-12-28 | 10 | 0 | — | — |
| NICFC | A | 888 | 2023-01-29 | 2026-12-28 | 542 | 0 | — | — |
| NICGF | D | 0 | — | — | — | 0 | — | — |
| NICGF2 | A | 648 | 2024-02-11 | 2026-12-28 | 404 | 0 | — | — |
| NICSF | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 0 | — | — |
| NMB50 | D | 787 | 2023-01-29 | 2026-08-26 | 519 | 0 | — | — |
| NMBHF1 | D | 1 | 2017-01-24 | 2017-01-24 | 0 | 0 | — | — |
| NMBHF2 | A | 379 | 2025-04-21 | 2026-12-28 | 238 | 0 | — | — |
| NMBSF1 | D | 0 | — | — | — | 0 | — | — |
| NSIF2 | A | 887 | 2023-01-29 | 2026-12-28 | 543 | 0 | — | — |
| NSY | A | 181 | 2026-03-17 | 2026-12-28 | 106 | 0 | — | — |
| PRSF | A | 803 | 2023-06-07 | 2026-12-28 | 498 | 1 | 2026-09-01 | 2026-09-01 |
| PSF | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 1 | 2026-08-31 | 2026-08-31 |
| RBBF40 | A | 215 | 2026-01-18 | 2026-12-28 | 130 | 0 | — | — |
| RMF1 | A | 890 | 2023-01-29 | 2026-12-28 | 540 | 2 | 2026-09-18 | 2026-09-18 |
| RMF2 | A | 742 | 2023-06-27 | 2026-12-28 | 539 | 2 | 2026-09-18 | 2026-09-18 |
| RSY | A | 336 | 2025-06-26 | 2026-12-28 | 215 | 0 | — | — |
| RSY2 | A | 84 | 2026-08-10 | 2026-12-28 | 57 | 0 | — | — |
| SAEF | D | 1445 | 2018-02-28 | 2024-12-22 | 1045 | 0 | — | — |
| SAEF2 | A | 86 | 2026-08-06 | 2026-12-28 | 59 | 0 | — | — |
| SAGF | A | 870 | 2023-02-08 | 2026-12-28 | 550 | 0 | — | — |
| SBCF | A | 889 | 2023-01-29 | 2026-12-28 | 541 | 0 | — | — |
| SBLD78 | D | 0 | — | — | — | 0 | — | — |
| SEF | A | 1947 | 2018-01-16 | 2026-12-28 | 1322 | 0 | — | — |
| SEF2 | A | 87 | 2026-08-05 | 2026-12-28 | 59 | 0 | — | — |
| SEOS | D | 110 | 2016-06-14 | 2017-01-18 | 109 | 0 | — | — |
| SFEF | A | 831 | 2023-04-06 | 2026-12-28 | 532 | 0 | — | — |
| SFMF | A | 804 | 2023-01-29 | 2026-12-23 | 621 | 0 | — | — |
| SIGS1 | D | 0 | — | — | — | 0 | — | — |
| SIGS2 | A | 815 | 2023-01-29 | 2026-12-22 | 609 | 0 | — | — |
| SIGS3 | A | 753 | 2023-07-17 | 2026-12-28 | 508 | 0 | — | — |
| SLCF | A | 887 | 2023-01-29 | 2026-12-28 | 543 | 0 | — | — |
