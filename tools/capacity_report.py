"""Aggregate M10 samples without publishing host details or treating CI as a long soak."""
from argparse import ArgumentParser
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean


def summarize(records, require_limits=False):
    rows = {r["event"]: r for r in records}
    env = rows["environment"]
    cpu = (env["cpu_max"] or "").split()
    limited = (len(cpu) == 2 and cpu[0] == cpu[1] and env["memory_max"] == str(256 * 1024**2)
               and env["cgroup_processes"] in range(2, 5))
    if require_limits and not limited:
        raise RuntimeError("Independent cgroup v2 limits of 1 CPU / 256 MiB not verified")
    samples = defaultdict(list)
    for r in records:
        if r["event"] == "series":
            samples[r["name"]].extend(r["ms"])
    idle = [r["rss_kib"] for r in records if r["event"] == "idle_sample"]
    start, end = rows["idle_begin"], rows["idle_end"]
    duration = end["t"] - start["t"]
    assert len(idle) == 20 and len(samples["library"]) == 75
    assert rows["loaded"]["offline"] == rows["loaded"]["terms"] == 500
    assert rows["readers"]["count"] == 3 and len(samples["keyword_10k"]) == 5
    assert rows["container"]["running"] and not rows["container"]["oom_killed"] and not rows["container"]["restarts"]
    return dict(arch=env["arch"], limits_verified=limited,
                image_bytes=rows["test"]["image_bytes"], image_id=rows["test"]["image_id"],
                startup_ms=rows["ready"]["from_start_ms"], idle_seconds=round(duration, 2),
                idle_cpu_percent=round((end["cpu_ticks"]-start["cpu_ticks"])*100/env["clock_ticks"]/duration, 3),
                idle_rss_mib=round(mean(idle)/1024, 2), peak_rss_mib=round(rows["complete"]["hwm_kib"]/1024, 2),
                max_sampled_cgroup_mib=round(max(r.get("cgroup_bytes",0) for r in records)/1024**2, 2) if limited else None,
                p95_ms={key: round(sorted(series)[math.ceil(.95*len(series))-1], 2) for key, series in samples.items()})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--require-limits", action="store_true")
    args = parser.parse_args()
    report = summarize([json.loads(line) for line in args.path.read_text().splitlines()], args.require_limits)
    print(json.dumps(report, indent=2))
    if args.require_limits and (report["peak_rss_mib"] > 200 or report["idle_rss_mib"] > 128):
        raise SystemExit("Exceeded the service process memory budget")
