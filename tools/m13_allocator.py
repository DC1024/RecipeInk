"""Instrumented glibc diagnostic, separate from all unmodified-entrypoint acceptance runs.

This file is never copied to the product image. Only anonymous test volumes are
used. The server collects allocator counters in its own process and trims once
after traffic and a quiet tail, never during any timed measurement.
"""
import argparse
import hashlib
import json
import platform
import re
import sys

from tools.acceptance_m5 import ROOT, docker
from tools.m13_verify import workload


SERVER = r"""
import ctypes as c
import json
import os
from pathlib import Path
import runpy
import sys
import threading
import time
import xml.etree.ElementTree as xml

assert os.environ["RI_TEST_CONTAINER"] == "isolated" and os.getpid() == 1
base = Path("/data")
lib = c.CDLL(None)
lib.fopen.argtypes = [c.c_char_p, c.c_char_p]
lib.fopen.restype = c.c_void_p
lib.fclose.argtypes = [c.c_void_p]
lib.malloc_info.argtypes = [c.c_int, c.c_void_p]
lib.malloc_trim.argtypes = [c.c_size_t]
lib.gnu_get_libc_version.restype = c.c_char_p


class Counters(c.Structure):
    _fields_ = [(name, c.c_size_t) for name in (
        "arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost")]


lib.mallinfo2.restype = Counters


def observe():
    info = lib.mallinfo2()
    out = base/"allocator.xml"
    fp = lib.fopen(bytes(out), b"w")
    assert fp
    try:
        assert lib.malloc_info(0, fp) == 0
    finally:
        lib.fclose(fp)
    heaps = len(xml.parse(out).findall("heap"))
    status = dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines())
    row = {k:int(status[k].split()[0]) for k in ("VmRSS","RssAnon","RssFile","Threads")}
    return dict(row, glibc=lib.gnu_get_libc_version().decode(), heaps=heaps, arena_bytes=info.arena,
                in_use_bytes=info.uordblks, free_bytes=info.fordblks, mmap_bytes=info.hblkhd)


def sample():
    req = base/"diagnostic-request"
    while True:
        if req.exists():
            command = req.read_text()
            body = {"stats":observe()}
            if command == "after-idle":
                body["trim_result"] = lib.malloc_trim(0)
                body["after_trim"] = observe()
            req.unlink()
            (base/"writing").write_text(json.dumps(body))
            (base/"writing").rename(base/"diagnostic-response")
            if command == "after-idle":
                return
        time.sleep(.1)


threading.Thread(target=sample, daemon=True).start()
sys.argv[0] = "uvicorn"
runpy.run_module("uvicorn", run_name="__main__")
"""

CLIENT = r"""
import json, os, sys, time
from m5_probe import API, CLOCK, DATA, environment, log
assert os.environ["RI_TEST_CONTAINER"] == "isolated"
probe.ready()
assert not API().api("me")["initialized"]
environment()


def observe(phase, n):
    path = DATA/"diagnostic-response"
    (DATA/"requesting").write_text(phase)
    (DATA/"requesting").rename(DATA/"diagnostic-request")
    for _ in range(300):
        if path.exists():
            log("allocator", phase=phase, n=n, **json.loads(path.read_text()))
            path.unlink()
            return
        time.sleep(.02)
    raise TimeoutError("No allocator counters")


def record(event, **fields):
    log(event, **fields)
    if event == "mixed_cycle" and (fields["n"] == 1 or fields["n"] % 20 == 0):
        observe("work",fields["n"])


probe.log = record
duration = int(sys.argv[1])
probe.mixed(json.load(sys.stdin), duration)
observe("after-checks", 0)
time.sleep(180 if duration == 1800 else 2)
observe("after-idle", 0)
"""


def run(image, arena, quick):
    assert __debug__ and re.fullmatch(r"sha256:[a-f0-9]{64}", image)
    info, = json.loads(docker("image", "inspect", image))
    cmd = info["Config"]["Cmd"]
    assert info["Id"] == image and cmd[:3] == ["python", "-m", "uvicorn"]
    assert info["Config"]["User"] == "10001:10001"
    assert platform.machine() == {"amd64": "x86_64", "arm64": "aarch64"}[info["Architecture"]]
    assert not any(v.startswith("MALLOC_ARENA_MAX=") for v in info["Config"]["Env"])
    source = workload("mixed2h")
    client = ("import types\nprobe=types.ModuleType('probe')\nexec(" + repr(source) + ",probe.__dict__)\n"
              + CLIENT)
    fixtures = json.dumps({f.stem: json.loads(f.read_text()) for f in sorted((ROOT/"tests/fixtures").glob("*.json"))})
    duration = 60 if quick else 1800
    print(json.dumps(dict(event="diagnostic", id=image, arch=info["Architecture"], arena_override=arena,
                          seconds=duration, probe_sha256=hashlib.sha256(source.encode()).hexdigest())), flush=True)
    overrides = ["-e", "MALLOC_ARENA_MAX=2"] if arena else []
    cid = docker("run", "-d", "--entrypoint", "python", "--pull", "never", "--network", "none",
                 "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--cpus", "1",
                 "--memory", "256m", "--label", "recipeink.m13=allocator", "-v", "/data", "-v", "/keys",
                 "-e", "RI_TEST_CONTAINER=isolated", *overrides, image, "-c", SERVER, *cmd[3:]).strip()
    assert re.fullmatch("[0-9a-f]{64}", cid)
    try:
        docker("exec", "-i", "-e", "RI_TEST_CONTAINER=isolated", cid, "python", "-u", "-c", client, str(duration),
               input=fixtures, stdout=sys.stdout, timeout=duration+300)
        row, = json.loads(docker("inspect", cid))
        assert row["State"]["Running"] and not row["State"]["OOMKilled"] and not row["RestartCount"]
        print(json.dumps(dict(event="complete", oom=False, automatic_restarts=0)))
    finally:
        docker("container", "rm", "-fv", cid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--arena", action="store_true")
    parser.add_argument("--quick", action="store_true")
    options = parser.parse_args()
    run(options.image, options.arena, options.quick)
