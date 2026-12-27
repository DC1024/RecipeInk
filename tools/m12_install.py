"""Rehearse published installers on a disposable native Linux Docker host."""
import argparse
import hashlib
import json
import os
import platform
import secrets
import subprocess
import tempfile
import zipfile
from pathlib import Path

BASELINE = "2.1.0"
SUMS = "dbb4b002346516040b9dd3a7c580bf4fabb6b0d888a2201d3a3ef5257fbb484b"
NGINX = "nginx@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8"
CLIENT = Path(__file__).with_name("m12_probe.py").read_text() + "\nprint(json.dumps(probe(**params)))\n"


def docker(*args, data=None, check=True):
    return subprocess.run(["docker", "--host=unix:///var/run/docker.sock", *args], check=check,
                          input=data, stdout=subprocess.PIPE, text=True, timeout=240).stdout.strip()


def client(*cmd, **params):
    payload = "params = " + repr(params) + "\n" + CLIENT
    return json.loads(docker(*cmd, "python", "-", data=payload))


def install(root, name, expected, tag, archive=None):
    offline = archive is not None
    spec = root / ("compose.yaml" if offline else "compose.ghcr.yaml")
    flags = ["compose", "-p", name, "-f", str(spec)]
    if offline:
        if docker("image", "ls", "-q", tag):
            raise RuntimeError("Use a clean runner. Refusing to replace an existing local image.")
        docker("load", "-i", str(archive))
        override = root / "isolated.yaml"
        override.write_text("services:\n  recipeink:\n    ports: !reset []\n    network_mode: none\n")
        flags.extend(["-f", str(override)])
    else:
        os.environ["RECIPEINK_IMAGE"] = tag
        docker(*flags, "pull")
    assert docker("image", "inspect", tag, "-f", "{{.Id}}") == expected
    try:
        docker(*flags, "up", "-d", "--no-build", "--pull", "never")
        container = docker(*flags, "ps", "-q", "recipeink")
        config = json.loads(docker("inspect", container))[0]["HostConfig"]
        if offline:
            assert config["NetworkMode"] == "none" and not config["PortBindings"]
        else:
            assert config["PortBindings"] == {"8100/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8100"}]}
        password = secrets.token_urlsafe(24)
        previous = client("exec", "-i", container, action="setup", password=password)
        docker(*flags, "restart")
        assert client("exec", "-i", container, action="restart", password=password,
                      previous=previous) == "persisted"
        print(spec.name, "passed setup, capture, preview, save and restart", expected, flush=True)
    finally:
        docker(*flags, "down", "--volumes")


PROXY = """
events {}
http {
    access_log off;
    error_log /dev/null;
    server {
        listen 8443 ssl;
        ssl_certificate /cert.pem;
        ssl_certificate_key /key.pem;
        if ($http_host != recipeink.test:8443) { return 421; }
        location / {
            proxy_pass http://127.0.0.1:8100;
            proxy_set_header Host recipeink.test:8443;
            proxy_set_header X-Forwarded-Proto https;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_http_version 1.1;
            proxy_buffering off;
            proxy_read_timeout 1h;
        }
    }
}
"""


def proxy(root, network, image):
    """Share only the app's private network namespace with a fixed-host TLS gateway."""
    cert, key, conf = (root / file for file in ("cert.pem", "key.pem", "nginx.conf"))
    conf.write_text(PROXY)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-keyout", key, "-out", cert, "-subj", "/CN=recipeink.test",
                    "-addext", "subjectAltName=DNS:recipeink.test"], check=True, stderr=subprocess.PIPE)
    cert.chmod(0o644)
    docker("pull", NGINX)
    docker("network", "create", "--internal", network)
    containers = []
    try:
        server = docker("run", "-d", "--network", network, "--network-alias", "recipeink.test",
                        "--read-only", "--tmpfs", "/data:uid=10001", "--tmpfs", "/keys:uid=10001",
                        image, "python", "-m", "uvicorn", "app.main:create_app", "--factory",
                        "--host", "127.0.0.1", "--port", "8100", "--no-access-log", "--proxy-headers",
                        "--forwarded-allow-ips=127.0.0.1")
        containers.append(server)
        gateway = docker("run", "-d", "--network", "container:" + server, "-v", f"{cert}:/cert.pem:ro",
                         "-v", f"{key}:/key.pem:ro", "-v", f"{conf}:/etc/nginx/nginx.conf:ro",
                         "--entrypoint", "nginx", NGINX, "-g", "daemon off;")
        containers.append(gateway)
        token = docker("exec", server, "sh", "-ec",
                       "for i in $(seq 1 20); do if test -s /data/setup-token; then cat /data/setup-token; "
                       "exit; fi; sleep 1; done; exit 1")
        assert client("run", "--rm", "-i", "--network", network, "-v", f"{cert}:/cert.pem:ro", image,
                      action="proxy", password=secrets.token_urlsafe(24), token=token) == "proxy ok"
        for container in (gateway, server):
            logs = subprocess.run(["docker", "--host=unix:///var/run/docker.sock", "logs", container],
                                  check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            assert b"/screen/" not in logs.stdout and token.encode() not in logs.stdout
        print("Internal TLS proxy passed Origin, cookie, grant, save, SSE update, reconnect, revoke and log check")
    finally:
        for container in reversed(containers):
            docker("rm", "-fv", container, check=False)
        docker("network", "rm", network)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("--skip-load", action="store_true", help="Only exercise online and proxy paths")
    parser.add_argument("--published-sha256", help="Checksum manifest digest from this tag's release job")
    args = parser.parse_args()
    version = BASELINE
    expected_sums = SUMS
    if args.published_sha256 is not None:
        from app import __version__
        version = __version__
        expected_sums = args.published_sha256
    image = f"ghcr.io/dc1024/recipeink:{version}"
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    assert docker("info", "-f", "{{.Architecture}}") == platform.machine()
    sums = (args.release / "SHA256SUMS").read_bytes()
    assert hashlib.sha256(sums).hexdigest() == expected_sums
    hashes = dict(line.split()[::-1] for line in sums.decode().splitlines())

    def checked(name):
        path = args.release / name
        with path.open("rb") as f:
            assert hashlib.file_digest(f, "sha256").hexdigest() == hashes[name]
        return path

    expected = json.loads(checked(f"capacity-{arch}.json").read_text())["image_id"]
    with zipfile.ZipFile(checked(f"RecipeInk-{version}-cards.zip")) as cards:
        assert cards.testzip() is None and "800x480/test.png" in cards.namelist()
        print(arch, "sample files", len(cards.namelist()))
    name = "m12-" + secrets.token_hex(6)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(checked(f"RecipeInk-{version}.zip")) as source:
            for spec in ("compose.yaml", "compose.ghcr.yaml"):
                source.extract("recipeink/" + spec, tmp)
        root = Path(tmp) / "recipeink"
        if not args.skip_load:
            archive = checked(f"RecipeInk-{version}-linux-{arch}.tar.gz")
            install(root, name + "-offline", expected, f"recipeink:{version}", archive)
        install(root, name + "-online", expected, image)
        proxy(root, name, image)


if __name__ == "__main__":
    main()
