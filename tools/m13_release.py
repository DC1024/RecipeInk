"""Read-only v2.1.0 candidate rehearsal. No publishing, credentials or network operations."""
import argparse
import hashlib
import io
import json
import tarfile
import tempfile
import zipfile
from pathlib import Path

HEAD = "af3c9c2c28dce6c682335b0b1130e7d2cbf53fb7"
MERGE = "3c9a4779a6e6fadb576635383de82574f6abec73"
RUN = 51907053919
OUTER = {
    "recipeink-source": "6a023b198938a560fe19a327f19f26adb30595fb65145b4e3862fd4018264cc7",
    "recipeink-linux-amd64": "2ef1696a29f601a855437a49b5328d7bf46110f0ab12aa2cedc201965438db59",
    "recipeink-linux-arm64": "57c593f5981b45e12d290584f125f725f5393eea661111b02335c61a6c69cf14",
}
IMAGES = {
    "amd64": "sha256:44a5f39471a4478b8c6f2efe042d0bfb97d4210cc9e1961582ed223591bfaf91",
    "arm64": "sha256:64f109cef358ad9053aa5d220659a9123586d71fd0bbbbbc7cc75707637838be",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def gate(version, run, artifacts):
    require(version == "2.1.0", "version")
    require(run["id"] == RUN and run["head_sha"] == HEAD and run["conclusion"] == "success"
            and run["event"] == "pull_request" and run["status"] == "completed", "build")
    require(len(artifacts) == len(OUTER) and {a["name"] for a in artifacts} == OUTER.keys(), "missing")
    for a in artifacts:
        require(not a["expired"], "expired")
        require(a["workflow_run"]["id"] == RUN and a["workflow_run"]["head_sha"] == HEAD, "revision")
        require(a["digest"] == "sha256:" + OUTER[a["name"]], "digest")


def validate_image(archive, arch, version, expected):
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        item, = json.load(tar.extractfile("manifest.json"))
        require(f"recipeink:{version}" in item["RepoTags"], "tag")
        raw = tar.extractfile(item["Config"]).read()
        require("sha256:" + digest(raw) == expected == IMAGES[arch], "config")
        cfg = json.loads(raw)
        require((cfg["os"], cfg["architecture"]) == ("linux", arch), "platform")
        labels = cfg["config"]["Labels"]
        require(labels["org.opencontainers.image.revision"] == MERGE, "merge")
        require(labels["org.opencontainers.image.version"] == version, "OCI version")


def rehearsal(folder, version):
    run = json.loads((folder / "run.json").read_text())
    artifacts = json.loads((folder / "artifacts.json").read_text())["artifacts"]
    gate(version, run, artifacts)
    for reason, inputs in [
        ("version", ("0.0.0", run, artifacts)),
        ("build", (version, dict(run, conclusion="failure"), artifacts)),
        ("build", (version, dict(run, head_sha="0"*40), artifacts)),
        ("missing", (version, run, [a for a in artifacts if a["name"] != "recipeink-linux-arm64"])),
        ("expired", (version, run, [dict(a, expired=True) for a in artifacts])),
        ("digest", (version, run, [dict(a, digest="sha256:"+"0"*64) for a in artifacts])),
    ]:
        try:
            gate(*inputs)
        except ValueError as e:
            require(str(e) == reason, "unexpected refusal")
        else:
            raise ValueError("accepted invalid build: " + reason)

    def bundle(name):
        path = folder / (name + ".zip")
        with path.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == OUTER[name], "download checksum")
        return zipfile.ZipFile(path)

    files = {}
    prefix = "RecipeInk-" + version
    with bundle("recipeink-source") as source:
        for suffix in (".zip", "-cards.zip"):
            name = prefix + suffix
            data = source.read(name)
            files[name] = digest(data)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                require(z.testzip() is None, "CRC")
                if suffix == ".zip":
                    def read(path):
                        return z.read("recipeink/" + path).decode()
                    require(json.loads(read("contracts/openapi.m11.json"))["info"]["version"] == version, "API")
                    for path in ("README.md", "website/index.html", "compose.yaml", "docs/release-notes.md"):
                        require(version in read(path), path)
                else:
                    require("800x480/test.png" in z.namelist(), "sample")

    for arch, expected in IMAGES.items():
        with bundle("recipeink-linux-" + arch) as z:
            tarname, report = f"{prefix}-linux-{arch}.tar.gz", f"capacity-{arch}.json"
            archive = z.read(tarname)
            files[tarname] = digest(archive)
            require(z.read("SHA256SUMS").decode().split() == [files[tarname], tarname], "archive hash")
            validate_image(archive, arch, version, z.read("image-id").decode().strip())
            meta = json.loads(z.read(report))
            require(meta["limits_verified"] and meta["image_id"] == expected, "capacity ID")
            require(meta["arch"] == {"amd64": "x86_64", "arm64": "aarch64"}[arch], "report arch")
            files[report] = digest(z.read(report))
    require(len(files) == 6, "incomplete files")
    with tempfile.TemporaryDirectory() as tmp:
        check = Path(tmp) / "SHA256SUMS"
        check.write_text("".join(f"{files[name]}  {name}\n" for name in sorted(files)))
        require({line.split()[1]: line.split()[0] for line in check.read_text().splitlines()} == files,
                "checksum list")
        files[check.name] = digest(check.read_bytes())
    print(json.dumps(dict(rehearsal_only=True, published=False, checks=files, configs=IMAGES,
                          head=HEAD, merge=MERGE, rejected=6)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    rehearsal(args.folder, args.version)
