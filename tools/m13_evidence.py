"""Recompute M13 results offline from the unpacked, per-job GitHub evidence directories."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path

from tools.capacity_report import summarize as capacity
from tools.m13_release import IMAGES
from tools.m13_soak_report import summarize as soak
from tools.report_m5 import DRAWS, QUERIES, only, require, round_result, stats

MACHINES = {"amd64": "x86_64", "arm64": "aarch64"}


def benchmark(data):
    result = round_result(data)
    require(result["environment_verified"] and result["ready_ms"] <= 5000, "Environment / startup")
    require(result["idle"]["mean_rss_mib"] <= 128 and result["peak_rss_mib"] <= 200, "Memory")
    require(result["idle"]["cpu_one_core_pct"] < 1, "Idle CPU")
    for key in QUERIES + DRAWS:
        require(result["series"][key]["p95_ms"] < (50 if key in QUERIES else 200), key)
    return result


def recovery(rows, large):
    records = [r for r in rows if r["event"] == "content"]
    original = records[0]
    hashes = [r["sha256"] for r in records]
    result = dict(initial=original, export=only(rows, "download"))
    require(original["photos"] > 0 and original["versions"] > original["recipes"], "Empty fixture")
    if not large:
        trials = [r for r in rows if r["event"] == "space_refusal"]
        require(hashes == hashes[:1] * 4 and [r["trial"] for r in trials] == [1, 2, 3], "Refusal")
        return dict(result, remaining_bytes=[r["free_bytes"] for r in trials])
    size = only(rows, "seeded")["db_bytes"]
    require(253*2**20 <= size < 256*2**20 and not original["free"], "Size or empty space")
    require(len(hashes) == 7 and hashes[1] != hashes[0] and hashes[1:-1] == [hashes[1]] * 5
            and hashes[0] == hashes[-1], "Rollback / restore hash")
    trials = [r for r in rows if r["event"] == "restarted"]
    require([r["trial"] for r in trials] == [1, 2, 3] and
            all(r["wal_observed"] > 2**20 for r in trials), "Interrupted transaction")
    previews = [r["elapsed_s"] for r in rows if r["event"] == "preview"]
    require(len(previews) == 4 and only(rows, "safety")["count"] == 4, "Safety copies")
    return dict(result, db_bytes=size, content_hashes=hashes, restarts=trials, previews_s=previews,
                timing=only(rows, "readable"), storage=only(rows, "safety"))


def mixed(rows):
    start, finish, end = (only(rows, name) for name in ("mixed_start", "load_complete", "mixed_end"))
    samples = [r for r in rows if r["event"] == "mixed_cycle"]
    require(start["duration"] == 7200 and end["elapsed_s"] >= finish["elapsed_s"] >= 7200
            and finish["t"] - start["t"] >= 7199.999, "Incomplete mixed run")
    require(len(samples) == end["n"] == finish["n"] >= 480*.99, "Incomplete mixed cycles")
    require(len({r["start"] for r in rows if "start" in r}) == 1, "Server PID changed")
    loaded = only(rows, "loaded")
    require(loaded["packs"] == 20 and loaded["terms"] == loaded["offline"] == 500, "Fixture")
    prev = 0
    for i, r in enumerate(samples):
        require(r["n"] == i + 1 and r["reconnect"] == i % 3 and 0 < r["cache"] <= 20_000_000,
                "Sequence / stream / cache")
        require(0 < r["elapsed_s"] - prev <= 30 and abs(r["t"] - start["t"] - r["elapsed_s"]) < .1,
                "Incomplete mixed interval")
        prev = r["elapsed_s"]
    require(0 <= finish["elapsed_s"] - prev <= 30, "Missing final interval")
    require(only(rows, "content")["recipes"] == 1006, "Capture count")
    medians = []
    for i in range(8):
        group = [r["rss_kib"] for r in samples if i*900 <= r["elapsed_s"] < (i+1)*900]
        require(group, "Missing RSS window")
        medians.append(statistics.median(group)/1024)
    return dict(elapsed_s=finish["elapsed_s"], including_checks_s=end["elapsed_s"],
                median_rss_per_15min_mib=medians, last_minus_first_mib=medians[-1]-medians[0],
                max_gap_s=round(max(b["elapsed_s"] - a["elapsed_s"]
                                    for a, b in zip(samples, samples[1:])), 3),
                cache_range_after_1min_bytes=[op(r["cache"] for r in samples if r["elapsed_s"] >= 60)
                                             for op in (min, max)],
                cycles=stats([r["work_ms"] for r in samples]),
                reconnects=[sum(r["reconnect"] == i for r in samples) for i in range(3)],
                peak_rss_mib=end["hwm_kib"]/1024, max_cache_bytes=max(r["cache"] for r in samples),
                final=only(rows, "content"))


def inspect(folder, arch, mode):
    host = (folder / "host.txt").read_text().splitlines()
    raw = (folder / (mode + ".jsonl")).read_bytes()
    rows = [json.loads(line) for line in raw.splitlines()]
    image, machine = IMAGES[arch], MACHINES[arch]
    require(host[1] == image and host[2].endswith(" " + machine), "Native architecture")
    require(int(host[5].split()[0]) <= 3_000_000, "Frontend")
    envs = [r for r in rows if r["event"] == "environment"]
    require(envs and all(r["arch"] == machine for r in envs), "Architecture")
    if mode in ("large", "space", "mixed2h"):
        require(rows[0] == dict(event="image", id=image, mode=mode, arch=arch), "Image")
        require(rows[-1] == dict(event="complete", forced_stops=3 if mode == "large" else 0,
                                 oom=False, automatic_restarts=0), "Missing final container check")
        for env in envs:
            cpu, period = env["cpu_max"].split()
            require(int(cpu) == int(period) > 0 and env["memory_max"] == str(256*2**20), "Quota")
        result = mixed(rows) if mode == "mixed2h" else recovery(rows, mode == "large")
    else:
        require(rows[0]["image_id"] == image and rows[0]["image_bytes"] <= 250_000_000, "Image")
        if mode == "capacity":
            result = capacity(rows, require_limits=True)
        elif mode == "soak":
            require(rows[0]["mode"] == "soak", "Wrong duration")
            result = soak(rows, image, machine)
            require(result["environment_verified"] and result["peak_rss_mib"] <= 200, "Smoke")
        else:
            result = benchmark(rows)
    return dict(sha256=hashlib.sha256(raw).hexdigest(), host=host, result=result)


def report(root, suite):
    if not __debug__:
        raise RuntimeError("Assertions required")
    modes = {"baseline": ("round1", "round2", "round3", "capacity", "soak"),
             "recovery": ("large", "space"), "mixed": ("mixed2h",)}[suite]
    output = {}
    for arch in MACHINES:
        output[arch] = {}
        for mode in modes:
            job = {"large": "recovery", "space": "recovery", "capacity": "round3"}.get(mode, mode)
            output[arch][mode] = inspect(root / f"measurements-{arch}-{job}", arch, mode)
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("suite", choices=("baseline", "recovery", "mixed"))
    p.add_argument("root", type=Path)
    args = p.parse_args()
    print(json.dumps(report(args.root, args.suite), indent=2))
