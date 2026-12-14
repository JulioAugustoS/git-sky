from __future__ import annotations

import unittest
from datetime import datetime, timezone

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_aggregate`
    from tests import _path  # noqa: F401

from aggregate import (
    calendar_stats,
    clock,
    distinct_reviewed,
    first_commit,
    languages,
    pr_stats,
    window,
)


def days(counts, start_day=1, month=3):
    return [{"date": "2026-%02d-%02d" % (month, start_day + i), "count": c} for i, c in enumerate(counts)]


class CalendarStatsTests(unittest.TestCase):
    def test_streak_and_active_days(self):
        r = calendar_stats(days([1, 1, 0, 1, 1, 1, 0]), "2026-12-31")
        self.assertEqual(r["longest_streak"], 3)
        self.assertEqual(r["active_days"], 5)

    def test_streak_crosses_month(self):
        d = [{"date": "2026-01-31", "count": 1}, {"date": "2026-02-01", "count": 2}]
        self.assertEqual(calendar_stats(d, "2026-12-31")["longest_streak"], 2)

    def test_biggest_day_tie_picks_oldest(self):
        d = [{"date": "2026-03-05", "count": 5}, {"date": "2026-03-02", "count": 5}, {"date": "2026-03-03", "count": 1}]
        self.assertEqual(calendar_stats(d, "2026-12-31")["biggest_day"], {"date": "2026-03-02", "count": 5})

    def test_biggest_day_none_when_all_zero(self):
        r = calendar_stats(days([0, 0]), "2026-12-31")
        self.assertIsNone(r["biggest_day"])
        self.assertEqual(r["active_days"], 0)
        self.assertEqual(r["longest_streak"], 0)

    def test_days_after_window_to_ignored(self):
        d = days([1, 1, 9, 9])  # 03-01..03-04
        r = calendar_stats(d, "2026-03-02")
        self.assertEqual(len(r["days"]), 2)
        self.assertEqual(r["active_days"], 2)
        self.assertEqual(r["biggest_day"]["count"], 1)
        self.assertEqual(r["days"][0], {"date": "2026-03-01", "count": 1})

    def test_empty(self):
        r = calendar_stats([], "2026-12-31")
        self.assertEqual((r["days"], r["active_days"], r["longest_streak"], r["biggest_day"]), ([], 0, 0, None))


class PrStatsTests(unittest.TestCase):
    def test_three_prs(self):
        prs = [
            {"merged": True, "additions": 10, "deletions": 2},
            {"merged": True, "additions": 5, "deletions": 0},
            {"merged": False, "additions": 100, "deletions": 50},
        ]
        r = pr_stats(prs)
        self.assertEqual(r["prs_opened"], 3)
        self.assertEqual(r["prs_merged"], 2)
        self.assertEqual(r["merge_rate"], 66.7)
        self.assertEqual(r["lines_added"], 115)
        self.assertEqual(r["lines_deleted"], 52)

    def test_empty(self):
        self.assertEqual(
            pr_stats([]),
            {"prs_opened": 0, "prs_merged": 0, "merge_rate": 0.0, "lines_added": 0, "lines_deleted": 0},
        )


class ReviewedTests(unittest.TestCase):
    def test_distinct(self):
        self.assertEqual(distinct_reviewed(["a", "a", "b"]), 2)


class LanguagesTests(unittest.TestCase):
    def test_top5_no_none_desc(self):
        rc = [
            {"language": None, "commits": 500},
            {"language": "Go", "commits": 40},
            {"language": "Python", "commits": 30},
            {"language": "TypeScript", "commits": 20},
            {"language": "Rust", "commits": 10},
            {"language": "Shell", "commits": 5},
            {"language": "Ruby", "commits": 3},
            {"language": "C", "commits": 1},
        ]
        r = languages(rc)
        self.assertEqual(len(r), 5)
        self.assertEqual([x["name"] for x in r], ["Go", "Python", "TypeScript", "Rust", "Shell"])
        self.assertTrue(all(x["name"] is not None for x in r))
        pcts = [x["pct"] for x in r]
        self.assertEqual(pcts, sorted(pcts, reverse=True))
        self.assertEqual(pcts, [36.7, 27.5, 18.3, 9.2, 4.6])
        self.assertLess(sum(pcts), 100.0)

    def test_all_fit_in_top_sums_to_100(self):
        r = languages([{"language": "Go", "commits": 2}, {"language": "Python", "commits": 1}])
        self.assertEqual(r, [{"name": "Go", "pct": 66.7}, {"name": "Python", "pct": 33.3}])
        self.assertAlmostEqual(sum(x["pct"] for x in r), 100.0, delta=0.2)

    def test_merges_same_language_and_empty(self):
        r = languages([{"language": "Go", "commits": 1}, {"language": "Go", "commits": 1}])
        self.assertEqual(r, [{"name": "Go", "pct": 100.0}])
        self.assertEqual(languages([{"language": None, "commits": 3}]), [])


class ClockTests(unittest.TestCase):
    def test_sao_paulo_shift(self):
        r = clock(["2026-03-01T02:30:00Z"], "America/Sao_Paulo")
        self.assertEqual(r["peak_hour"], 23)
        self.assertEqual(r["shift"], "noite")
        self.assertEqual(len(r["by_hour"]), 24)
        self.assertEqual(r["by_hour"][23], 1)

    def test_empty_is_none(self):
        self.assertIsNone(clock([], "America/Sao_Paulo"))

    def test_tie_picks_lower_hour(self):
        r = clock(["2026-03-01T15:00:00Z", "2026-03-01T10:00:00Z"], "UTC")
        self.assertEqual(r["peak_hour"], 10)
        self.assertEqual(r["shift"], "manha")

    def test_shift_boundaries(self):
        for ts, shift in [("00:00", "madrugada"), ("05:59", "madrugada"), ("06:00", "manha"),
                          ("12:00", "tarde"), ("17:59", "tarde"), ("18:00", "noite")]:
            self.assertEqual(clock(["2026-03-01T%s:00Z" % ts], "UTC")["shift"], shift, ts)

    def test_invalid_tz(self):
        with self.assertRaises(ValueError) as cm:
            clock(["2026-03-01T02:30:00Z"], "Nao/Existe")
        self.assertEqual(str(cm.exception), "fuso inválido: Nao/Existe")


class FirstCommitTests(unittest.TestCase):
    def test_empty(self):
        self.assertIsNone(first_commit([]))

    def test_mixed_date_and_datetime(self):
        self.assertEqual(first_commit(["2026-03-01T12:00:00Z", "2026-01-05", "2026-02-01T00:00:00Z"]), "2026-01-05")
        self.assertEqual(first_commit(["2026-03-01T12:00:00Z", "2026-01-05T12:00:00Z"]), "2026-01-05")


class WindowTests(unittest.TestCase):
    UTC = timezone.utc

    def test_current_year_partial(self):
        r = window(2026, datetime(2026, 12, 14, 10, tzinfo=self.UTC))
        self.assertEqual(r, {"from": "2026-01-01", "to": "2026-12-14", "partial": True, "days_elapsed": 348})

    def test_past_year(self):
        r = window(2025, datetime(2026, 12, 14, 10, tzinfo=self.UTC))
        self.assertEqual(r, {"from": "2025-01-01", "to": "2025-12-31", "partial": False, "days_elapsed": 365})

    def test_past_leap_year(self):
        self.assertEqual(window(2024, datetime(2026, 1, 1, tzinfo=self.UTC))["days_elapsed"], 366)

    def test_future_year_raises(self):
        with self.assertRaises(ValueError):
            window(2027, datetime(2026, 12, 14, tzinfo=self.UTC))


if __name__ == "__main__":
    unittest.main()
