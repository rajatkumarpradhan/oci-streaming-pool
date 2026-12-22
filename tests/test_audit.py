"""Inventory loading, every rule and the CLI."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from streamaudit.audit import InventoryError, Pool, Stream, audit, load_inventory
from streamaudit.cli import main


def stream(**overrides):
    base = {
        "name": "orders-created",
        "partitions": 3,
        "retention_in_hours": 48,
        "expected_mb_per_second": 1.5,
        "consumer_lag_hours": 2,
        "state": "ACTIVE",
    }
    base.update(overrides)
    return Stream(
        name=base["name"],
        partitions=base["partitions"],
        retention_in_hours=base["retention_in_hours"],
        expected_mb_per_second=base["expected_mb_per_second"],
        consumer_lag_hours=base["consumer_lag_hours"],
        state=base["state"],
    )


def pool(**overrides):
    base = {"name": "orders-events-pool", "is_private": True, "streams": [stream()]}
    base.update(overrides)
    return Pool(name=base["name"], is_private=base["is_private"], streams=base["streams"])


def codes(findings):
    return [finding.code for finding in findings]


class CleanPoolTest(unittest.TestCase):
    def test_a_healthy_pool_has_no_findings(self):
        self.assertEqual(audit(pool()), [])

    def test_mb_per_partition_is_rounded(self):
        self.assertEqual(stream(partitions=3, expected_mb_per_second=1.0).mb_per_partition, 0.333)


class PartitionRuleTest(unittest.TestCase):
    def test_zero_partitions_is_high(self):
        findings = audit(pool(streams=[stream(partitions=0)]))
        self.assertIn("STREAM001", codes(findings))
        self.assertEqual(findings[0].severity, "high")

    def test_six_partitions_is_high(self):
        self.assertIn("STREAM001", codes(audit(pool(streams=[stream(partitions=6)]))))

    def test_five_partitions_passes(self):
        self.assertNotIn("STREAM001", codes(audit(pool(streams=[stream(partitions=5)]))))


class RetentionRuleTest(unittest.TestCase):
    def test_retention_under_a_day_is_high(self):
        self.assertIn("STREAM002", codes(audit(pool(streams=[stream(retention_in_hours=12)]))))

    def test_retention_over_a_week_is_high(self):
        self.assertIn("STREAM002", codes(audit(pool(streams=[stream(retention_in_hours=200)]))))

    def test_a_day_and_a_week_are_inside_the_range(self):
        for hours in (24, 168):
            self.assertNotIn("STREAM002", codes(audit(pool(streams=[stream(retention_in_hours=hours)]))))


class LagRuleTest(unittest.TestCase):
    def test_lag_equal_to_retention_is_high(self):
        findings = audit(pool(streams=[stream(retention_in_hours=24, consumer_lag_hours=24)]))
        self.assertIn("STREAM003", codes(findings))

    def test_lag_under_retention_passes(self):
        findings = audit(pool(streams=[stream(retention_in_hours=48, consumer_lag_hours=10)]))
        self.assertNotIn("STREAM003", codes(findings))


class EndpointRuleTest(unittest.TestCase):
    def test_a_public_pool_is_high(self):
        findings = audit(pool(is_private=False))
        self.assertIn("STREAM004", codes(findings))
        self.assertEqual(findings[0].code, "STREAM004")

    def test_a_private_pool_passes(self):
        self.assertNotIn("STREAM004", codes(audit(pool(is_private=True))))


class StateRuleTest(unittest.TestCase):
    def test_a_failed_stream_is_high(self):
        self.assertIn("STREAM005", codes(audit(pool(streams=[stream(state="FAILED")]))))

    def test_an_active_stream_passes(self):
        self.assertNotIn("STREAM005", codes(audit(pool())))


class ThroughputRuleTest(unittest.TestCase):
    def test_more_than_a_megabyte_per_partition_is_medium(self):
        findings = audit(pool(streams=[stream(partitions=2, expected_mb_per_second=3.0)]))
        throughput = [f for f in findings if f.code == "STREAM006"]
        self.assertEqual(throughput[0].severity, "medium")

    def test_throughput_within_a_partition_passes(self):
        findings = audit(pool(streams=[stream(partitions=3, expected_mb_per_second=2.4)]))
        self.assertNotIn("STREAM006", codes(findings))


class ShapeRuleTest(unittest.TestCase):
    def test_an_empty_pool_is_medium(self):
        self.assertIn("STREAM008", codes(audit(pool(streams=[]))))


class CostRuleTest(unittest.TestCase):
    def test_a_week_of_retention_on_a_quiet_stream_is_low(self):
        findings = audit(pool(streams=[stream(retention_in_hours=168, expected_mb_per_second=0.2, partitions=1)]))
        cost = [f for f in findings if f.code == "STREAM009"]
        self.assertEqual(cost[0].severity, "low")

    def test_a_busy_stream_may_keep_a_week(self):
        findings = audit(pool(streams=[stream(retention_in_hours=168, expected_mb_per_second=4.0, partitions=4)]))
        self.assertNotIn("STREAM009", codes(findings))


class LagWithoutRateRuleTest(unittest.TestCase):
    def test_lag_without_a_measured_rate_is_medium(self):
        findings = audit(pool(streams=[stream(expected_mb_per_second=0.0, consumer_lag_hours=5)]))
        self.assertIn("STREAM010", codes(findings))


class OrderingTest(unittest.TestCase):
    def test_findings_are_worst_first(self):
        findings = audit(
            pool(
                is_private=False,
                streams=[stream(partitions=9, retention_in_hours=168, expected_mb_per_second=0.1)],
            )
        )
        severities = [f.severity for f in findings]
        self.assertEqual(severities, sorted(severities, key=["high", "medium", "low"].index))


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "pool.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _load(self, payload):
        self.path.write_text(json.dumps(payload))
        return load_inventory(self.path)

    def test_reads_a_pool(self):
        loaded = self._load({
            "name": "p", "is_private": True,
            "streams": [{"name": "s", "partitions": 2, "retention_in_hours": 24}],
        })
        self.assertEqual(loaded.name, "p")
        self.assertEqual(loaded.streams[0].partitions, 2)
        self.assertEqual(loaded.streams[0].expected_mb_per_second, 0.0)

    def test_missing_name_is_rejected(self):
        with self.assertRaises(InventoryError):
            self._load({"is_private": True, "streams": []})

    def test_stream_without_partitions_is_rejected(self):
        with self.assertRaises(InventoryError):
            self._load({"name": "p", "streams": [{"name": "s", "retention_in_hours": 24}]})

    def test_fractional_partitions_are_rejected(self):
        with self.assertRaises(InventoryError):
            self._load({"name": "p", "streams": [{"name": "s", "partitions": 1.5, "retention_in_hours": 24}]})

    def test_duplicate_stream_names_are_rejected(self):
        entry = {"name": "s", "partitions": 2, "retention_in_hours": 24}
        with self.assertRaises(InventoryError):
            self._load({"name": "p", "streams": [entry, entry]})

    def test_broken_json_is_rejected(self):
        self.path.write_text("{oops")
        with self.assertRaises(InventoryError):
            load_inventory(self.path)

    def test_missing_file_is_rejected(self):
        with self.assertRaises(InventoryError):
            load_inventory(Path(self.tmp.name) / "absent.json")


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.clean = self.root / "clean.json"
        self.clean.write_text(json.dumps({
            "name": "p", "is_private": True,
            "streams": [{"name": "s", "partitions": 2, "retention_in_hours": 48, "expected_mb_per_second": 1.0}],
        }))
        self.broken = self.root / "broken.json"
        self.broken.write_text(json.dumps({
            "name": "p", "is_private": False,
            "streams": [{"name": "s", "partitions": 2, "retention_in_hours": 48, "expected_mb_per_second": 1.0}],
        }))

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_clean_pool_exits_zero(self):
        code, out, _ = self._run(str(self.clean))
        self.assertEqual(code, 0)
        self.assertIn("no findings", out)

    def test_public_pool_reports_a_finding(self):
        code, out, _ = self._run(str(self.broken))
        self.assertEqual(code, 0)
        self.assertIn("STREAM004", out)

    def test_fail_on_high_exits_two(self):
        code, _, _ = self._run(str(self.broken), "--fail-on", "high")
        self.assertEqual(code, 2)

    def test_json_output_parses(self):
        code, out, _ = self._run(str(self.broken), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["counts"]["high"], 1)

    def test_missing_file_is_a_usage_error(self):
        code, _, err = self._run(str(self.root / "absent.json"))
        self.assertEqual(code, 1)
        self.assertIn("cannot read", err)
