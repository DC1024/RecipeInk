"""Run production-image checks against isolated loopback and disposable Docker volumes only."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = os.environ.get("RI_ACCEPTANCE_IMAGE", "recipeink:2.1.0")


def docker(*args, **kwargs):
    # Never inherit a TCP/SSH Docker endpoint, even if a remote context is configured.
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKER_")}
    sock = Path(os.environ.get("RI_DOCKER_SOCKET", "/var/run/docker.sock"))
    if not sock.is_absolute() or not sock.is_socket():
        raise RuntimeError("Local Docker socket required")
    return subprocess.run(
        ["docker", "--host=unix://" + str(sock), *args],
        check=True,
        text=True,
        env=env,
        stdout=kwargs.pop("stdout", subprocess.PIPE),
        **kwargs,
    ).stdout


def run(path, mode):
    fixtures = json.dumps(
        {f.stem: json.loads(f.read_text()) for f in sorted((ROOT / "tests/fixtures").glob("*.json"))}
    )
    extended = mode in ("capacity", "soak24", "soak72")
    script = (ROOT / "tools" / ("capacity_probe.py" if extended else "m5_probe.py")).read_text()
    if extended:
        # Load only the checked-in probe. Do not mount the host workspace or run as root.
        original = (ROOT / "tools/m5_probe.py").read_text()
        script = ("import sys, types\np = sys.modules['m5_probe'] = types.ModuleType('m5_probe')\n"
                  + "exec(" + repr(original) + ", p.__dict__)\n" + script)
    info = json.loads(docker("image", "inspect", IMAGE))[0]
    engine = json.loads(docker("info", "--format", "{{json .}}"))
    meta = dict(
        event="test",
        mode=mode,
        image_id=info["Id"],
        image_bytes=info["Size"],
        driver=engine["CgroupDriver"],
        docker=engine["ServerVersion"],
        probe_sha256=hashlib.sha256(script.encode()).hexdigest(),
        fixtures_sha256=hashlib.sha256(fixtures.encode()).hexdigest(),
        healthcheck=mode not in ("round", "capacity"),
        requested_cpus=1,
        requested_mib=256,
    )
    with path.open("x") as output:
        print(json.dumps(meta), file=output, flush=True)
        cid = docker(
            "create",
            "--network",
            "none",
            "--read-only",
            *(["--no-healthcheck"] if not meta["healthcheck"] else []),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--cpus",
            "1",
            "--memory",
            "256m",
            "-v",
            "/data",
            "-v",
            "/keys",
            info["Id"],
        ).strip()
        try:
            started = time.monotonic()
            docker("start", cid)
            docker(
                "exec",
                "-i",
                "-e",
                "RI_TEST_CONTAINER=isolated",
                cid,
                "python",
                "-u",
                "-c",
                script,
                mode,
                str(started),
                input=fixtures,
                stdout=output,
            )
            state = json.loads(docker("inspect", cid))[0]
            fields = dict(
                event="container",
                restarts=state["RestartCount"],
                oom_killed=state["State"]["OOMKilled"],
                running=state["State"]["Running"],
            )
            print(json.dumps(fields), file=output, flush=True)
            assert fields["running"] and not fields["oom_killed"] and not fields["restarts"]
        finally:
            docker("stop", "--time", "5", cid)
            docker("container", "rm", "-v", cid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["smoke", "soak", "round", "stress", "quick", "capacity", "soak24", "soak72"])
    parser.add_argument("out", type=Path)
    options = parser.parse_args()
    run(options.out, options.mode)
