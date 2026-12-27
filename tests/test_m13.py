"""M13 uses only synthetic temporary directories and in-process HTTP mocks."""
import tempfile
import unittest
from pathlib import Path

import httpx

from tests import test_m3 as m3
from tools.m13_storage import inventory


class Storage(unittest.TestCase):
    def test_inventory_separates_safety_archives_and_ignores_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "recipeink.db").write_bytes(b"db")
            (root / "before-restore-example.zip").write_bytes(b"safety")
            stage = root / ".restore-staged"
            stage.mkdir()
            (stage / "recipeink.db").write_bytes(b"staged")
            (stage / "ignored").symlink_to(root / "recipeink.db")
            (root / ".restore-link").symlink_to(stage, target_is_directory=True)
            result = inventory(root)
            self.assertEqual(result["restore"], dict(count=1, bytes=6))
            self.assertEqual(result["safety"], dict(count=1, bytes=6))
            self.assertEqual(result["database"], dict(count=1, bytes=2))
            self.assertEqual((stage / "recipeink.db").read_bytes(), b"staged")
            other = root / "other"
            other.mkdir()
            (other / "recipeink.db").symlink_to(root / "recipeink.db")
            with self.assertRaises(ValueError):
                inventory(other)


class LookupFailure(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    configure = m3.M3.configure

    def test_public_timeouts_never_create_or_contact_configured_model(self):
        self.configure()

        def timeout(request):
            self.assertEqual(request.url.host, "www.thecocktaildb.com")
            raise httpx.ReadTimeout("fixture")

        self.mock.override = timeout
        for trial in range(1, 4):
            r = self.c.post(m3.LOOKUP, json=dict(query="教父", provider="cocktaildb"))
            self.assertEqual((r.status_code, r.json()["code"]), (504, "public_timeout"))
            self.assertEqual(len(self.mock.requests), trial)
            self.assertEqual(self.c.get(m3.LIB).json()["total"], 0)


class SoakEvidence(unittest.TestCase):
    """Virtual clock records for the parser only. No runtime measurements here."""

    def logs(self, mode="soak"):
        from tools.m13_soak_report import SECONDS
        duration = SECONDS[mode]
        usage = dict(start=91, rss_kib=1000, hwm_kib=20000, cgroup_bytes=30000000,
                     db_bytes=8000, wal_bytes=1000, free_bytes=200000)
        rows = [
            dict(event="test", mode=mode, driver="systemd", image_id="candidate"),
            dict(event="environment", arch="aarch64", cpu_max="100000 100000",
                 memory_max="268435456", cgroup_processes=2, clock_ticks=100, **usage),
            dict(event="soak_start", t=10, seconds=duration, cpu_ticks=1, **usage),
        ]
        for n in range(1, duration//15 + 1):
            elapsed = (n-1)*15 + .2
            counts = dict(n=n, reconnects=(n+3)//4, retries=(n+4)//5)
            rows.append(dict(event="cycle", t=10+elapsed, elapsed=elapsed, work_ms=200, cpu_ticks=n+1,
                             **counts, **usage))
        rows.extend([
            dict(event="soak_end", t=duration+10, elapsed=duration, **counts, **usage),
            dict(event="complete", **usage),
            dict(event="container", running=True, oom_killed=False, restarts=0),
        ])
        return rows

    def check(self, records):
        from tools.m13_soak_report import summarize
        return summarize(records, "candidate", "aarch64")

    def test_single_uninterrupted_clock_required(self):
        data = self.logs()
        self.assertEqual(self.check(data)["cycles"], 120)
        for bad in (data + data, data[:-1], data[:10] + data[11:]):
            with self.assertRaises(ValueError):
                self.check(bad)
        for index, changes in [(0, dict(image_id="other")), (1, dict(arch="x86_64")),
                               (3, dict(retries=0)), (4, dict(reconnects=0)), (5, dict(start=92)),
                               (6, dict(t=78, elapsed=68)), (-3, dict(elapsed=1799)),
                               (-1, dict(oom_killed=True)), (-1, dict(restarts=1))]:
            bad = self.logs()
            bad[index].update(changes)
            with self.subTest(index=index, changes=changes), self.assertRaises(ValueError):
                self.check(bad)
        data[0]["driver"] = "none"
        self.assertFalse(self.check(data)["environment_verified"])

    def test_long_clock_and_disk_coverage(self):
        for hours in (24, 72):
            data = self.logs(f"soak{hours}")
            result = self.check(data)
            self.assertEqual(len(result["hourly"]), hours)
            self.assertEqual(result["hourly"][-1]["free_bytes"], 200000)
            self.assertFalse(result["investigate"])
            for row in data[-1500:-3]:
                row["rss_kib"] += 11 * 1024
            self.assertTrue(self.check(data)["investigate"])
            del data[8]["db_bytes"]
            with self.assertRaises(ValueError):
                self.check(data)


class LongCycleLogging(unittest.TestCase):
    def test_counters_and_interrupts_keep_the_m5_callback(self):
        from unittest.mock import patch
        from tools import m5_probe
        import runpy
        import sys

        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, m5_probe=m5_probe):
            folder = Path(tmp)
            (folder / "recipeink.db").write_bytes(b"abc")
            records = []

            def record(event, **fields):
                records.append((event, fields))

            def workload(work, duration):
                m5_probe.log("soak_start")
                (folder / "recipeink.db-wal").write_bytes(b"wal")
                m5_probe.log("cycle")
                raise TimeoutError("private test message")

            with patch.object(m5_probe, "DATA", folder), patch.object(m5_probe, "log", record), \
                    patch.object(m5_probe, "soak", workload):
                script = runpy.run_module("tools.capacity_probe")
                with self.assertRaises(TimeoutError):
                    script["measured_soak"](None, 2)
                self.assertIs(m5_probe.log, record)
            self.assertEqual(records[0][1]["wal_bytes"], 0)
            self.assertEqual(records[1][1]["db_bytes"], 3)
            self.assertEqual(records[1][1]["wal_bytes"], 3)
            self.assertGreaterEqual(records[1][1]["free_bytes"], 0)
            self.assertEqual(records[2], ("interrupted", dict(error_type="TimeoutError")))


class MixedEvidence(unittest.TestCase):
    def test_mixed_virtual_clock_requires_final_checks_and_all_readers(self):
        from tools.m13_evidence import mixed
        data = [dict(event="loaded", terms=500, packs=20, offline=500),
                dict(event="mixed_start", duration=7200, t=11)]
        for i in range(480):
            data.append(dict(event="mixed_cycle", n=i+1, cache=12, reconnect=i % 3, start=1, work_ms=300,
                             rss_kib=90000 + i//60*1024,
                             elapsed_s=i*15+.3, t=i*15+11.3))
        data.extend([dict(event="load_complete", elapsed_s=7200, t=7211, n=480),
                     dict(event="content", recipes=1006),
                     dict(event="mixed_end", elapsed_s=7200.5, n=480, start=1, hwm_kib=100000)])
        self.assertEqual(mixed(data)["reconnects"], [160, 160, 160])
        self.assertEqual(mixed(data)["last_minus_first_mib"], 7)
        self.assertEqual(mixed(data)["max_gap_s"], 15)
        with self.assertRaises(ValueError):
            mixed(data[:-1])
        data[3]["reconnect"] = 2
        with self.assertRaises(ValueError):
            mixed(data)
