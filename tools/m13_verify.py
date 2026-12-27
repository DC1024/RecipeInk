"""Run M13 fault scenarios in brand-new local containers. Never accept a volume, URL or container ID."""
import argparse
import json
import platform
import re
import secrets
import subprocess
import sys
import time

from tools.acceptance_m5 import ROOT, docker

WATCH = """
import pathlib, sys, time
root = pathlib.Path('/data')
wal = root/'recipeink.db-wal'
deadline = time.monotonic()+210
while time.monotonic() < deadline:
    if len(list(root.glob('before-restore-*.zip'))) == int(sys.argv[1]) and wal.exists():
        if (n := wal.stat().st_size) > 1024**2:
            print(n)
            break
    time.sleep(.02)
else:
    raise TimeoutError("Did not observe transaction")
"""


def workload(mode):
    helpers = (ROOT / "tools/m5_probe.py").read_text()
    script = ("import sys, types\np = sys.modules['m5_probe'] = types.ModuleType('m5_probe')\n"
              + "exec(" + repr(helpers) + ", p.__dict__)\n")
    if mode in ("mixed", "mixed2h", "natural24"):
        capacity = (ROOT / "tools/capacity_probe.py").read_text()
        script += ("p = sys.modules['capacity_probe'] = types.ModuleType('capacity_probe')\n"
                   + "exec(" + repr(capacity) + ", p.__dict__)\n")
    return script + (ROOT / "tools/m13_probe.py").read_text()


def run(image, mode, *, cleanup=False):
    if cleanup and mode != 'large':
        raise ValueError('Cleanup verification needs the interrupted large scenario')
    if not __debug__ or not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Use an immutable local image ID with Python assertions enabled")
    info, = json.loads(docker("image", "inspect", image))
    assert info["Id"] == image and info["Config"]["User"] == "10001:10001"
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(info["Architecture"])
    if machine != platform.machine() or info["Os"] != "linux":
        raise ValueError("Native Linux amd64 or arm64 image required")
    print(json.dumps(dict(event="image", mode=mode, id=image, arch=info["Architecture"])), flush=True)
    fixture = json.dumps({p.stem: json.loads(p.read_text()) for p in (ROOT / "tests/fixtures").glob("*.json")})
    options = (["--tmpfs", "/data:uid=10001,gid=10001,size=64m"] if mode == "space" else ["-v", "/data"])
    nonce = secrets.token_hex(16)
    cid = docker("run", "-d", "--pull", "never", "--network", "none", "--read-only",
                 "--label", "recipeink.m13=" + nonce, "--cap-drop", "ALL", "--security-opt",
                 "no-new-privileges", "--cpus", "1", "--memory", "256m", *options, "-v", "/keys", image).strip()
    assert re.fullmatch("[a-f0-9]{64}", cid)

    def execute(step):
        docker("exec", "-i", "-e", "RI_TEST_CONTAINER=isolated", cid, "python", "-u", "-c",
               workload(mode), step, input=fixture, stdout=sys.stdout, timeout={"mixed2h": 7500, "natural24": 86700}.get(mode, 300))

    def interrupt(trial):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            work = pool.submit(execute, "interrupt")
            observed = int(docker("exec", cid, "python", "-c", WATCH, str(trial), timeout=225))
            assert not work.done()
            docker("kill", "--signal", "KILL", cid)
            try:
                work.result()
            except subprocess.CalledProcessError as exc:
                # A client may observe the server disconnect before Docker ends the exec process.
                assert exc.returncode in (1, 137), exc.returncode
            else:
                raise AssertionError("Restore completed before interruption")
        status, = json.loads(docker("inspect", cid))
        assert status["State"]["ExitCode"] == 137 and not status["State"]["OOMKilled"]
        t = time.monotonic()
        docker("start", cid)
        docker("exec", cid, "python", "-c", """
import json, time, urllib.request
for i in range(150):
    try:
        if json.load(urllib.request.urlopen("http://127.0.0.1:8100/healthz",timeout=3))["ready"]:
            break
    except OSError:
        pass
    time.sleep(.1)
else:
    raise TimeoutError("restart")
""")
        print(json.dumps(dict(event="restarted", trial=trial, wal_observed=observed,
                              ready_s=round(time.monotonic()-t, 3))), flush=True)

    try:
        status, = json.loads(docker("inspect", cid))
        assert status["Config"]["Labels"]["recipeink.m13"] == nonce
        assert status["HostConfig"]["NetworkMode"] == "none"
        if mode == "large":
            execute("seed")
            for trial in range(1, 4):
                interrupt(trial)
            execute("restore")
            if cleanup:
                extra = ("import types\nprobe=types.ModuleType('probe')\nexec("
                         + repr(workload(mode)) + ",probe.__dict__)\n"
                         + (ROOT / "tools/m13_reclaim.py").read_text() + "\nverify(probe)")
                docker("exec", "-i", "-e", "RI_TEST_CONTAINER=isolated", cid, "python", "-u", "-c",
                       extra, input="", stdout=sys.stdout, timeout=1200)
        else:
            execute(mode)
        final, = json.loads(docker("inspect", cid))
        assert final["State"]["Running"] and not final["State"]["OOMKilled"] and not final["RestartCount"]
        print(json.dumps(dict(event="complete", forced_stops=3 if mode == "large" else 0,
                              oom=False, automatic_restarts=0)), flush=True)
    finally:
        docker("container", "rm", "-fv", cid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("large", "space", "mixed", "mixed2h", "natural24"))
    parser.add_argument("--image", required=True)
    parser.add_argument("--cleanup", action="store_true", help="Wait for expiry and restore a safety copy")
    args = parser.parse_args()
    run(args.image, args.mode, cleanup=args.cleanup)
