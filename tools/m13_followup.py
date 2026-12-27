"""Recalculate native M13 diagnostics and candidate checks from independent JSONL artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

from tools.m13_evidence import MACHINES, benchmark, mixed, recovery
from tools.m13_soak_report import summarize as soak
from tools.report_m5 import only, require


def memory(rows, candidate):
    header = only(rows, "image")
    require(header["configured"] == (["MALLOC_ARENA_MAX=2"] if candidate else []), "Image defaults")
    require(not candidate or not header["arena_override"], "Unexpected runtime override")
    full = header["mode"] == "mixed2h"
    if full:
        out = mixed(rows)
        end = only(rows, "mixed_end")
    else:
        end = only(rows, "isolated_end")
        require(end["n"] == 80 and end["elapsed_s"] >= 1200, "Incomplete isolated run")
        out = {"elapsed_s": end["elapsed_s"], "n": end["n"]}
    cycles = [r for r in rows if r["event"] in ("isolated_cycle", "mixed_cycle")]
    tail = [r for r in rows if r["event"] == "idle_tail"]
    require(len(cycles) == end["n"] and [r["after"] for r in tail] == [0, 15, 60, 120, 180]
            and tail[-1]["t"] - end["t"] >= 179.99, "Incomplete workload or idle samples")
    require(len({r["start"] for r in rows if "start" in r}) == 1, "PID changed")
    fields = ("VmRSS", "RssAnon", "RssFile", "Threads", "thread_ids_seen", "fds", "heap_kib",
              "anon_large_kib", "anon_large_count", "font_kib", "cgroup_current", "cg_anon")
    windows = []
    for i in range(8 if full else 2):
        seconds = 900 if full else 600
        sample = [r["memory"] for r in cycles if i*seconds <= r["elapsed_s"] < (i+1)*seconds]
        require(sample, "Missing telemetry window")
        windows.append({k: median(m[k] for m in sample) for k in fields})
    require(max(r["memory"]["VmHWM"] for r in cycles+tail) <= 200*1024, "Process memory budget")
    out.update(probe_sha256=header["probe_sha256"], arena_override=header["arena_override"],
               configured=header["configured"], window_seconds=seconds, window_medians=windows,
               idle_rss_kib=[r["memory"]["VmRSS"] for r in tail], at_180s=tail[-1]["memory"])
    return out


def restored(rows):
    safety = only(rows, "safety")
    result = recovery(rows[:rows.index(safety)+1], True)
    before, after, rollback = (only(rows, key) for key in ("waiting_for_expiry", "reclaimed", "rolled_back"))
    require(before["bytes"] == after["bytes_before"] == 795672576 and after["bytes_after"] == 0,
            "Unexpected staging size")
    require(after["removed"] == 3 and after["replay"] == 410 and after["t"]-before["t"] >= before["wait_s"],
            "Expiry or confirmation was not checked")
    require(len(set(before["backups_sha256"])) == 4 and before["backups_sha256"] == after["backups_sha256"],
            "Safety copies changed")
    require(rollback["retained"] == 4 and rollback["safety_count"] == 5 and rollback["recipes"] == 2928,
            "Missing rollback checks")
    hashes = [r["sha256"] for r in rows if r["event"] == "content"]
    require(hashes[-3:] == [hashes[0], hashes[0], hashes[1]] and hashes[1] == rollback["restored_sha256"],
            "Cleanup or rollback changed durable content")
    result.update(wait=before, cleanup=after, rollback=rollback)
    return result


def report(folder, image, arch, candidate=True):
    host = (folder/"host.txt").read_text().splitlines()
    machine = MACHINES[arch]
    require(host[1] == image and host[2].endswith(" "+machine), "Native host / image mismatch")
    require(int(host[5].split()[0]) <= 3_000_000, "Frontend size")
    reports = {}
    for path in sorted(folder.glob("*.jsonl")):
        raw = path.read_bytes()
        data = [json.loads(line) for line in raw.splitlines()]
        mode = path.stem
        envs = [x for x in data if x["event"] == "environment"]
        require(envs, "Missing environment")
        for env in envs:
            cpu, period = env["cpu_max"].split()
            require(env["arch"] == machine and int(cpu) == int(period) > 0 and
                    env["memory_max"] == "268435456", "Native quotas")
        if mode in ("round", "soak"):
            require(data[0]["image_id"] == image and data[0]["mode"] == mode
                    and data[0]["image_bytes"] <= 250000000, "Wrong image or workload")
            result = benchmark(data) if mode == "round" else soak(data, image, machine)
            require(result["environment_verified"] and result["peak_rss_mib"] <= 200, "RSS or cgroup")
        else:
            require(data[0]["id"] == image and data[0]["arch"] == arch, "Wrong image")
            require(data[-1] == dict(event="complete", forced_stops=3 if mode == "large" else 0,
                                     oom=False, automatic_restarts=0), "Container state")
            if mode in ("mixed2h", "profile"):
                require(mode == "profile" or data[0]["mode"] == "mixed2h", "Wrong load")
                result = memory(data, candidate)
            elif mode == "large":
                result = restored(data)
            else:
                require(mode == "space", "Unexpected mode")
                result = recovery(data, False)
        reports[mode] = dict(sha256=hashlib.sha256(raw).hexdigest(), result=result)
    require(set(reports) in ({"round"}, {"soak"}, {"mixed2h"}, {"profile"}, {"large", "space"}),
            "Missing logs or combined evidence")
    return dict(host=host, reports=reports)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("image")
    p.add_argument("arch", choices=tuple(MACHINES))
    p.add_argument("--control", action="store_true")
    args = p.parse_args()
    print(json.dumps(report(args.folder, args.image, args.arch, not args.control), indent=2))
