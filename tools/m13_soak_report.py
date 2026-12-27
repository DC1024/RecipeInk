"""Check a single uninterrupted M5/M13 run. Never combine time across files."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

from tools.report_m5 import only, require, stats, validate

SECONDS = {"soak": 1800, "soak24": 86400, "soak72": 259200}


def summarize(data, image, arch):
    meta, env = only(data, "test"), only(data, "environment")
    require(data[0] == meta and data[-1] == only(data, "container"), "Truncated or concatenated evidence")
    require(data[-2] == only(data, "complete"), "Incomplete probe")
    require(meta["image_id"] == image and env["arch"] == arch, "Wrong image or architecture")
    mode = meta["mode"]
    seconds = SECONDS[mode]
    result = validate(data, mode)
    require(all(row.get("event") in {"test", "ready", "environment", "first", "sample", "soak_start",
                                      "cycle", "soak_end", "complete", "container"} for row in data),
            "Unexpected event in soak evidence")
    start, end = only(data, "soak_start"), only(data, "soak_end")
    require(data.index(start) < data.index(end) < len(data)-2, "Unordered soak events")
    require(start["seconds"] == seconds and end["elapsed"] >= seconds and end["t"] - start["t"] >= seconds,
            "Insufficient elapsed time")
    require(abs(end["t"] - start["t"] - end["elapsed"]) < .1, "Inconsistent clocks")
    cycles = [r for r in data if r["event"] == "cycle"]
    require(cycles == [r for r in data[data.index(start)+1:data.index(end)] if r["event"] == "cycle"],
            "Cycle outside run")
    require(all(row.get("start") == env["start"] for row in (start, *cycles, end)), "Incomplete PID evidence")
    require(len(cycles) == end["n"] >= math.ceil(.99 * seconds / 15), "Incomplete cycle count")
    previous = 0
    for n, row in enumerate(cycles, 1):
        require(row["elapsed"] >= (n - 1) * 15 - .1, "Implausible cadence")
        require(row["n"] == n and row["reconnects"] == math.ceil(n/4)
                and row["retries"] == math.ceil(n/5), "Missing cycle, reconnect or conflict retry")
        require(0 < row["elapsed"] - previous <= 30 and row["elapsed"] <= end["elapsed"]
                and abs(row["t"] - start["t"] - row["elapsed"]) < .1, "Gap or clock discontinuity")
        previous = row["elapsed"]
    require(0 <= end["elapsed"] - previous <= 30, "Missing final interval")
    for field in ("retries", "reconnects"):
        require(end[field] == cycles[-1][field], "Mismatched final counters")

    hourly = []
    prior = start
    hours = math.ceil(seconds / 3600)
    for hour in range(hours):
        group = [r for r in cycles if min(int(r["elapsed"] // 3600), hours - 1) == hour]
        require(group, "Missing hour")
        last = group[-1]
        cpu = (last["cpu_ticks"] - prior["cpu_ticks"]) * 100 / env["clock_ticks"] / (last["t"] - prior["t"])
        require(cpu >= 0, "CPU counter moved backwards")
        summary = dict(hour=hour+1, cycles=len(group), cycle_ms=stats([r["work_ms"] for r in group]),
                       reconnects=last["reconnects"]-prior.get("reconnects", 0),
                       retries=last["retries"]-prior.get("retries", 0),
                       median_rss_mib=statistics.median(r["rss_kib"] for r in group)/1024,
                       hwm_mib=max(r["hwm_kib"] for r in group)/1024, cpu_pct=round(cpu, 4))
        if result["environment_verified"]:
            summary["max_cgroup_bytes"] = max(r["cgroup_bytes"] for r in group)
        if seconds >= 86400:
            for key in ("db_bytes", "wal_bytes", "free_bytes"):
                require(all(isinstance(r.get(key), int) and r[key] >= 0 for r in group), "Missing disk counters")
                summary[key] = (min if key == "free_bytes" else max)(r[key] for r in group)
        hourly.append(summary)
        prior = last

    result.update(mode=mode, image=image, arch=arch, seconds=end["elapsed"], cycles=end["n"],
                  reconnects=end["reconnects"], retries=end["retries"], hourly=hourly,
                  over_15s=[r["n"] for r in cycles if r["work_ms"] > 15000])
    if seconds >= 86400:
        def median(a, b):
            return statistics.median(r["rss_kib"] for r in cycles if a <= r["elapsed"] < b) / 1024
        growth = median(seconds-21600, seconds) - median(3600, 25200)
        result.update(rss_delta_mib=growth, investigate=growth > 10)
    return result


def read(path, image, arch):
    raw = path.read_bytes()
    data = [json.loads(line) for line in raw.splitlines()]
    result = summarize(data, image, arch)
    result["log_sha256"] = hashlib.sha256(raw).hexdigest()
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--image", required=True)
    p.add_argument("--arch", choices=("x86_64", "aarch64"), required=True)
    p.add_argument("--observation", action="store_true", help="Allow unverified quota for diagnostics only")
    args = p.parse_args()
    report = read(args.path, args.image, args.arch)
    print(json.dumps(report, indent=2))
    require(report["environment_verified"] or args.observation, "Independent limits not verified")
    require(report["peak_rss_mib"] <= 200, "Process memory ceiling exceeded")
    require(not report.get("investigate"), "Review RSS growth before continuing")
