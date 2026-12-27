"""Native Linux only. Extra accounting around the unmodified M13 workload inside a disposable container."""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
from pathlib import Path

CASES = ("check", "single", "steady", "reconnect", "render", "idle", "mixed2h")
# Use 15 s gaps even in isolation. At shorter intervals idle HTTP workers may not retire.
DURATIONS = {key: 1200 for key in CASES}
DURATIONS.update(check=60, mixed2h=7200)


def account():
    proc = Path("/proc/1")
    cg = Path("/sys/fs/cgroup")
    status = dict(line.split(":", 1) for line in (proc/"status").read_text().splitlines())
    values = {key: int(status[key].split()[0]) for key in
              ("VmRSS", "VmHWM", "RssAnon", "RssFile", "RssShmem", "VmSize", "Threads")}
    tasks = set(os.listdir(proc/"task"))
    account.seen.update(tasks)
    values.update(thread_ids_seen=len(account.seen), fds=len(os.listdir(proc/"fd")),
                  cgroup_current=int((cg/"memory.current").read_text()))
    for line in (cg/"memory.stat").read_text().splitlines():
        name, val = line.split()
        if name in ("anon", "file", "kernel_stack", "slab", "sock"):
            values["cg_"+name] = int(val)
    # Record sizes only. Do not log memory addresses, file paths or file descriptors.
    totals = dict(font_kib=0, heap_kib=0, anon_regions=0, anon_large_kib=0, anon_large_count=0)
    try:
        for line in (proc/"smaps").read_text().splitlines():
            if re.match("^[a-f0-9]+-", line):
                fields = line.split()
                region = ("font" if line.endswith(".ttc") else "heap" if line.endswith("[heap]")
                          else "anon" if len(fields) == 5 and fields[1] == "rw-p" else None)
            if line.startswith("Rss:") and region:
                rss = int(line.split()[1])
                if region != "anon":
                    totals[region + "_kib"] += rss
                else:
                    totals["anon_regions"] += 1
                    if rss >= 4096:
                        totals["anon_large_kib"] += rss
                        totals["anon_large_count"] += 1
        values.update(totals)
    except PermissionError:
        values["smaps_unavailable"] = True
    return values


account.seen = set()


def inside(probe, case, fixtures):
    import time
    from m5_probe import API, CLOCK, Reader, Work, environment, log, usage
    from capacity_probe import offline
    assert __debug__ and os.environ["RI_TEST_CONTAINER"] == "isolated"
    log("ready", seconds=probe.ready())
    assert not API().api("me")["initialized"]
    environment()
    seconds = DURATIONS[case]
    log("accounting", case=case, seconds=seconds, **account())
    if case in ("check", "mixed2h"):
        def record(event, **fields):
            if event in ("mixed_cycle", "mixed_end"):
                fields["memory"] = account()
            log(event, **fields)
        probe.log = record
        probe.mixed(fixtures, seconds)
    else:
        w = Work(fixtures)
        offline(w)
        c = w.c
        readers = []
        if case not in ("idle", "render"):
            readers = [Reader(w.screen) for _ in range(1 if case == "single" else 3)]
        n, begin = 0, CLOCK()
        while CLOCK()-begin < seconds:
            tick = CLOCK()
            drop = n % len(readers) if case in ("single", "reconnect") else -1
            if drop >= 0:
                readers[drop].close()
            if case != "idle":
                # Same number of 5-page renders across variants, only last one is published.
                for _ in range(4):
                    ref = w.preview()
                w.batch = w.publish(ref)
            for i, reader in enumerate(readers):
                if i == drop:
                    reader.open()
                else:
                    reader.signal()
                reader.check(w.batch, n)
            n += 1
            log("isolated_cycle", n=n, elapsed_s=round(CLOCK()-begin, 3),
                cache=c.api("usage")["cache_bytes"], memory=account(), **usage())
            time.sleep(max(0, min(tick+15, begin+seconds)-CLOCK()))
        for reader in readers:
            reader.close()
        assert n >= seconds/15*.99
        log("isolated_end", n=n, elapsed_s=round(CLOCK()-begin, 3), **usage())
    idle = CLOCK()
    for after in ((0, 1) if case == "check" else (0, 15, 60, 120, 180)):
        time.sleep(max(0, idle + after - CLOCK()))
        log("idle_tail", after=after, memory=account(), **usage())


def run(image, case, arena):
    from tools.acceptance_m5 import ROOT, docker
    from tools.m13_verify import workload
    if not __debug__ or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("Expected an immutable local configuration ID with assertions enabled")
    meta, = json.loads(docker("image", "inspect", image))
    assert meta["Id"] == image and meta["Os"] == "linux" and meta["Config"]["User"] == "10001:10001"
    assert platform.machine() == {"amd64": "x86_64", "arm64": "aarch64"}[meta["Architecture"]]
    fixtures = json.dumps({f.stem: json.loads(f.read_text()) for f in sorted((ROOT/"tests/fixtures").glob("*.json"))})
    source = workload("mixed2h")
    code = ("import types\nprobe=types.ModuleType('probe')\nexec(" + repr(source) + ",probe.__dict__)\n"
            + "__name__='m13_memory'\n" + Path(__file__).read_text()
            + "\ninside(probe,sys.argv[1],json.load(sys.stdin))")
    args = ["-e", "MALLOC_ARENA_MAX=2"] if arena else []
    print(json.dumps(dict(event="image", id=image, arch=meta["Architecture"], mode=case,
                          arena_override=arena, probe_sha256=hashlib.sha256(source.encode()).hexdigest(),
                          configured=[v for v in meta["Config"]["Env"] if v.startswith("MALLOC_ARENA_MAX=")])),
          flush=True)
    cid = docker("run", "-d", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                 "--security-opt", "no-new-privileges", "--cpus", "1", "--memory", "256m",
                 "--label", "recipeink.m13=accounting", "-v", "/data", "-v", "/keys", *args, image).strip()
    assert re.fullmatch("[0-9a-f]{64}", cid)
    try:
        docker("exec", "-i", "-e", "RI_TEST_CONTAINER=isolated", cid, "python", "-u", "-c",
               code, case, input=fixtures, stdout=sys.stdout, timeout=DURATIONS[case]+360)
        row, = json.loads(docker("inspect", cid))
        assert row["State"]["Running"] and not row["State"]["OOMKilled"] and not row["RestartCount"]
        print(json.dumps(dict(event="complete", forced_stops=0, oom=False, automatic_restarts=0)))
    finally:
        docker("container", "rm", "-fv", cid)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", choices=CASES)
    p.add_argument("--image", required=True)
    p.add_argument("--arena", action="store_true", help="Diagnostic override, never a default result")
    options = p.parse_args()
    run(options.image, options.case, options.arena)
