"""Validate raw M5 evidence and summarize without pooling independent measurement rounds."""

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ("list", "keyword", "detail")
SIZES = ("800x480", "480x800", "400x300", "300x400", "296x128", "128x296")
DRAWS = tuple("render_" + size for size in SIZES)
COUNTS = {
    **dict.fromkeys(QUERIES, 200),
    **dict.fromkeys(DRAWS, 100),
    "cached": 200,
    "five_pages": 20,
    "zip_headers": 20,
    "zip_body": 20,
}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def only(data, event, phase=None):
    found = [x for x in data if x["event"] == event and (not phase or x.get("phase") == phase)]
    require(len(found) == 1, f"Missing or duplicate record {event} {phase}")
    return found[0]


def stats(samples):
    require(
        samples and all(isinstance(x, (int, float)) and math.isfinite(x) and x >= 0 for x in samples),
        "Empty or invalid timing series",
    )
    return dict(
        n=len(samples),
        p50_ms=round(statistics.median(samples), 4),
        p95_ms=sorted(samples)[math.ceil(0.95 * len(samples)) - 1],
        max_ms=max(samples),
    )


def quota(meta, env):
    if not env.get("cpu_max") or not env.get("memory_max"):
        return False
    limit, interval = env["cpu_max"].split()
    return (
        meta["driver"] not in ("none", "")
        and limit != "max"
        and int(limit) == int(interval) > 0
        and env["memory_max"] == str(256 * 1024**2)
        and env.get("cgroup_processes") == 2
        and env.get("cgroup_bytes") is not None
    )


def validate(data, mode):
    meta = only(data, "test")
    env = only(data, "environment")
    container = only(data, "container")
    require(meta["mode"] == mode, "Wrong probe mode")
    require(
        container["running"] and not container["oom_killed"] and not container["restarts"],
        "Server exited or restarted",
    )
    require(len({r["start"] for r in data if "start" in r}) == 1, "Server PID changed")
    peak = only(data, "complete")["hwm_kib"]
    require(peak >= max(r["rss_kib"] for r in data if "rss_kib" in r), "Inconsistent high water mark")
    limited = quota(meta, env)
    return dict(
        environment_verified=limited,
        peak_rss_mib=round(peak / 1024, 3),
        cgroup_peak_sample_mib=round(
            max(r["cgroup_bytes"] for r in data if "cgroup_bytes" in r) / 2**20, 3
        )
        if limited
        else None,
        unexpected_errors=0,
        restarts=container["restarts"],
    )


def window(data, phase):
    start = only(data, "idle_begin", phase)
    end = only(data, "idle_end", phase)
    elapsed = end["t"] - start["t"]
    require(
        start["t"] - only(data, "settle", phase)["t"] >= 59.99 and elapsed >= 299.99,
        "Incomplete idle window",
    )
    samples = [
        r["rss_kib"] for r in data if r["event"] == "sample" and start["t"] <= r["t"] <= end["t"]
    ]
    require(len(samples) >= 285, "Insufficient one-second samples")
    hz = only(data, "environment")["clock_ticks"]
    cpu = 100 * (end["cpu_ticks"] - start["cpu_ticks"]) / hz / elapsed
    require(cpu >= 0, "Timer regression")
    return dict(
        samples=len(samples),
        seconds=round(elapsed, 3),
        mean_rss_mib=round(statistics.mean(samples) / 1024, 4),
        max_rss_mib=round(max(samples) / 1024, 4),
        cpu_one_core_pct=round(cpu, 5),
    )


def round_result(data):
    result = validate(data, "round")
    result.update(
        ready_ms=only(data, "ready")["from_start_ms"],
        first_png_ms=only(data, "first")["ms"],
        first_keyword_ms=only(data, "cold_keyword")["ms"],
        idle=window(data, "idle"),
        sse=window(data, "sse"),
    )
    result["sse_cpu_delta_pp"] = round(
        result["sse"]["cpu_one_core_pct"] - result["idle"]["cpu_one_core_pct"], 5
    )
    measurements = {}
    for row in data:
        if row["event"] != "series":
            continue
        key = row["name"]
        require(
            key not in measurements and len(row["ms"]) == len(row["sizes"]) == COUNTS[key],
            f"Incomplete or duplicate series {key}",
        )
        measurements[key] = dict(
            stats(row["ms"]), mean_bytes=round(statistics.mean(row["sizes"])), errors=0
        )
    require(set(measurements) == set(COUNTS), "Missing operations")
    result["series"] = measurements
    cleared = only(data, "cleared")
    require(0 < cleared["before_bytes"] <= 20000000 and cleared["after_bytes"] == 0, "Cache failed")
    result["cache_before_clear_bytes"] = cleared["before_bytes"]
    extras = [x for x in data if x["event"] == "extra"]
    require(
        {x["kind"] for x in extras} == {"long", "missing", "iced", "overflow"}
        and all(x.get("ok") or x.get("blocked") for x in extras),
        "Example failed",
    )
    return result


def soak_result(data):
    result = validate(data, "soak")
    begin = only(data, "soak_start")
    end = only(data, "soak_end")
    times = [r["work_ms"] for r in data if r["event"] == "cycle"]
    require(
        end["elapsed"] >= 1800
        and end["t"] - begin["t"] >= 1800
        and len(times) == end["n"] >= 119
        and end["reconnects"] >= 29
        and end["retries"] >= 23,
        "Incomplete 30-minute run",
    )
    result.update(
        elapsed_s=end["elapsed"],
        cycles=stats(times),
        reconnects=end["reconnects"],
        retries=end["retries"],
        start_rss_mib=round(begin["rss_kib"] / 1024, 3),
        end_rss_mib=round(end["rss_kib"] / 1024, 3),
    )
    return result


def stress_result(data):
    result = validate(data, "stress")
    cases = [r for r in data if r["event"] == "restore"]
    require(len(cases) == 3 and only(data, "oversize")["rejected"] == 3, "Incomplete stress test")
    result.update(archive_bytes=[r["archive_bytes"] for r in cases], rejected=3)
    for key in ("export_ms", "verify_ms", "replace_ms"):
        result[key] = [r[key] for r in cases]
    return result


def summarize(folder):
    traces = {}
    for name in ("round1", "round2", "round3", "soak", "stress"):
        traces[name] = [
            json.loads(line) for line in (folder / (name + ".jsonl")).read_text().splitlines()
        ]
    meta = [only(t, "test") for t in traces.values()]
    for field in ("image_id", "image_bytes", "probe_sha256", "fixtures_sha256"):
        require(len({m[field] for m in meta}) == 1, "Different inputs for " + field)
    require(
        meta[0]["probe_sha256"]
        == hashlib.sha256((ROOT / "tools/m5_probe.py").read_bytes()).hexdigest(),
        "Probe changed",
    )
    fixtures = json.dumps(
        {f.stem: json.loads(f.read_text()) for f in sorted((ROOT / "tests/fixtures").glob("*.json"))}
    )
    require(
        meta[0]["fixtures_sha256"] == hashlib.sha256(fixtures.encode()).hexdigest(), "Fixtures changed"
    )
    require(
        len({only(traces[name], "environment")["start"] for name in ("round1", "round2", "round3")})
        == 3,
        "Repeated trace",
    )
    rounds = [round_result(traces[f"round{n}"]) for n in (1, 2, 3)]
    soak = soak_result(traces["soak"])
    stress = stress_result(traces["stress"])
    eligible = all(r["environment_verified"] for r in [*rounds, soak, stress])
    for name in ("m3", "m4"):
        drill = json.loads((folder / ("upgrade-" + name + ".json")).read_text())
        require(drill["images"]["recipeink:m5"] == meta[0]["image_id"], "Different upgrade image")
        stages = drill["stages"]
        require(
            [s["stage"] for s in stages] == ["source", "upgrade", "restart", "rollback"]
            and [s["recipes"] for s in stages] == [1, 1, 2, 1]
            and [s["revision"] for s in stages] == ([4, 5, 5, 4] if name == "m3" else [5] * 4)
            and len({s["frozen_page_sha256"] for s in stages}) == 1
            and all(s["consistent"] for s in stages),
            "Upgrade or rollback failed",
        )
    web = ROOT / "app/web"
    report = dict(
        stage="M5",
        version="2.0.0-m5",
        image_id=meta[0]["image_id"],
        image_bytes=meta[0]["image_bytes"],
        web_bytes=sum(p.stat().st_size for p in web.rglob("*") if p.is_file()),
        environment_verified=eligible,
        physical_screen_verified=False,
        target_host_verified=False,
        rounds=rounds,
        soak=soak,
        stress=stress,
        upgrades=["m3", "m4"],
    )

    def metric(values, limit, units, strict=False):
        worst = max(values)
        observed = worst < limit if strict else worst <= limit
        return dict(
            observed=worst,
            limit=limit,
            unit=units,
            strict=strict,
            remaining=round(limit - worst, 5),
            within_budget=observed,
            status=("pass" if observed else "fail") if eligible else "retest",
        )

    report["resource_checks"] = dict(
        P04=metric([r["idle"]["mean_rss_mib"] for r in rounds], 128, "MiB"),
        P05=metric([r["peak_rss_mib"] for r in [*rounds, soak]], 200, "MiB"),
        P06=metric([r["idle"]["cpu_one_core_pct"] for r in rounds], 1, "%", True),
        P07=metric([r["ready_ms"] for r in rounds], 5000, "ms"),
        P08=metric([r["series"][key]["p95_ms"] for r in rounds for key in QUERIES], 50, "ms", True),
        P09=metric([r["series"][key]["p95_ms"] for r in rounds for key in DRAWS], 200, "ms", True),
    )
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    print(json.dumps(summarize(p.parse_args().folder), indent=2))
