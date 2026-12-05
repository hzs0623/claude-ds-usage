"""核心逻辑测试：python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from ds_usage.logparse import Usage, iter_records, parse_ts  # noqa: E402
from ds_usage.pricing import BEIJING, Pricing  # noqa: E402

FRIDAY = datetime(2026, 12, 4, 10, 0, tzinfo=BEIJING)
SATURDAY = datetime(2026, 12, 5, 10, 0, tzinfo=BEIJING)


class PricingTest(unittest.TestCase):
    def setUp(self):
        self.pricing = Pricing()

    def test_resolve_variants(self):
        self.assertEqual(self.pricing.resolve("deepseek-flash"), "deepseek-flash")
        self.assertEqual(self.pricing.resolve("deepseek-flash[1m]"), "deepseek-flash")
        self.assertEqual(self.pricing.resolve("DeepSeek-V4-Flash"), "deepseek-flash")
        self.assertEqual(self.pricing.resolve("deepseek-v4-pro"), "deepseek-v4-pro")
        self.assertIsNone(self.pricing.resolve("claude-sonnet-4"))
        self.assertIsNone(self.pricing.resolve(None))

    def test_peak_window(self):
        self.assertTrue(self.pricing.is_peak(FRIDAY))
        self.assertFalse(self.pricing.is_peak(SATURDAY))
        self.assertFalse(self.pricing.is_peak(FRIDAY.replace(hour=12)))
        self.assertTrue(self.pricing.is_peak(FRIDAY.replace(hour=15)))
        self.assertFalse(self.pricing.is_peak(FRIDAY.replace(hour=19)))

    def test_holiday_is_offpeak(self):
        pricing = Pricing(holidays=["2026-12-04"])
        self.assertFalse(pricing.is_peak(FRIDAY))

    def test_cost_cache_miss_offpeak(self):
        usage = Usage(input=1_000_000)
        self.assertAlmostEqual(self.pricing.cost(SATURDAY, "deepseek-flash", usage), 1.0, places=6)

    def test_cost_peak_is_double(self):
        usage = Usage(input=1_000_000)
        self.assertAlmostEqual(self.pricing.cost(FRIDAY, "deepseek-flash", usage), 2.0, places=6)

    def test_cost_output_and_cache(self):
        usage = Usage(input=0, cache_read=1_000_000, output=1_000_000)
        # 0.02（缓存命中）+ 4（输出）
        self.assertAlmostEqual(self.pricing.cost(SATURDAY, "deepseek-flash", usage), 4.02, places=6)

    def test_unknown_model_costs_nothing(self):
        self.assertEqual(self.pricing.cost(SATURDAY, "gpt-4", Usage(input=1_000_000)), 0.0)


class ParseTest(unittest.TestCase):
    def _write(self, lines):
        handle = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        for item in lines:
            handle.write(json.dumps(item) + "\n")
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_timestamp_parsing(self):
        ts = parse_ts("2026-12-05T02:00:00.000Z")
        self.assertEqual(ts.hour, 10)
        self.assertIsNone(parse_ts("not-a-date"))
        self.assertIsNone(parse_ts(None))

    def test_duplicate_message_counted_once(self):
        item = {
            "timestamp": "2026-12-05T02:00:00.000Z",
            "message": {"id": "m1", "model": "deepseek-flash",
                        "usage": {"input_tokens": 10, "output_tokens": 5}},
        }
        path = self._write([item, item])
        records = list(iter_records(os.path.dirname(path), Pricing()))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].usage.input, 10)

    def test_other_models_are_skipped(self):
        item = {
            "timestamp": "2026-12-05T02:00:00.000Z",
            "message": {"id": "m2", "model": "claude-sonnet-4",
                        "usage": {"input_tokens": 10}},
        }
        path = self._write([item])
        stats = {}
        records = list(iter_records(os.path.dirname(path), Pricing(), stats=stats))
        self.assertEqual(records, [])
        self.assertEqual(stats.get("skipped"), 1)


if __name__ == "__main__":
    unittest.main()