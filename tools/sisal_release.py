#!/usr/bin/env python3
"""SISAL releases: a signed container image, and a server that starts nothing else.

Needs Python 3.9 and OpenSSL 3, and Docker for build and start. No Python packages, so it can be copied to the server as it is.
web/docs/RELEASES.md explains the whole routine. A release is a folder with three files:

  image.tar          the image
  release.json       version, checksum of image.tar, and checksums of every page and code file
  release.json.sig   the signature on release.json (Ed25519)

  sisal_release.py keygen  release                          once, on an OFFLINE computer: release.key and release.pub
  sisal_release.py build   2026.12.1 out/ [--target demo]   on the build computer, in the root of the repository
  sisal_release.py sign    out/ release.key                 offline again; only release.json is needed there
  sisal_release.py verify  out/ release.pub
  sisal_release.py start   out/ release.pub [--port 8000] [--env-file /etc/sisal/web.env]     on the server

The passphrase of the key is asked for, or read from SISAL_RELEASE_PASS. Exit code 2 means that a release was refused.
"""
import argparse, datetime as dt, hashlib, json, os, re, subprocess, sys

KIND = "sisal-release"                 # the same as in web/sisal_web/integrity.py
IMAGE, LIST, SIG = "image.tar", "release.json", "release.json.sig"


class Refused(Exception):
    """The release cannot be trusted. Never start it."""


def run(*cmd, **kw):
    """Run a program and return what it wrote. Its errors go to the screen."""
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, **kw).stdout


def pass_args(option):
    """Where openssl gets the passphrase. It asks for it itself when SISAL_RELEASE_PASS is not set."""
    return [option, "env:SISAL_RELEASE_PASS"] if "SISAL_RELEASE_PASS" in os.environ else []


def sha256(f):
    """The checksum of an open file, from the start."""
    h = hashlib.sha256()
    f.seek(0)
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
    return h.hexdigest()


def keygen(base):
    """Write <base>.key (encrypted, mode 0600) and <base>.pub. Never overwrites a key."""
    os.close(os.open(base + ".key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        run("openssl", "genpkey", "-algorithm", "ed25519", "-aes256", "-out", base + ".key", *pass_args("-pass"))
        run("openssl", "pkey", "-in", base + ".key", "-pubout", "-out", base + ".pub", *pass_args("-passin"))
    except subprocess.CalledProcessError:
        os.remove(base + ".key")
        raise
    os.chmod(base + ".key", 0o600)


def build(version, out, target):
    """Build the image from the Dockerfile, save it, and write the list. Nothing is published."""
    if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]{0,39}", version):
        raise ValueError("A version has letters, digits, dots and dashes, for example 2026.12.1")
    os.makedirs(out, exist_ok=True)
    if os.listdir(out):
        raise ValueError(f"{out} is not empty")
    tag = "sisal:" + version
    run("docker", "build", "-f", "web/Dockerfile", "--target", target, "-t", tag, ".")
    files = json.loads(run("docker", "run", "--rm", "--network", "none", "--read-only", tag, "python", "-m", "sisal_web.integrity"))
    run("docker", "save", "-o", os.path.join(out, IMAGE), tag)
    os.chmod(os.path.join(out, IMAGE), 0o644)
    with open(os.path.join(out, IMAGE), "rb") as f:
        image = sha256(f)
    with open(os.path.join(out, LIST), "x", encoding="utf-8") as f:
        json.dump({"kind": KIND, "version": version, "created": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "target": target, "image": tag, "image_sha256": image, "files": files}, f, indent=1, sort_keys=True)
    print(f"{out}: version {version}, {len(files)} files, image {image}")


def sign(folder, key):
    """Sign release.json. Compare what is printed with what the build computer printed."""
    path = os.path.join(folder, LIST)
    r = read(path)
    print(f"Signing version {r['version']}, {len(r['files'])} files, image {r['image_sha256']}")
    run("openssl", "pkeyutl", "-sign", "-rawin", "-in", path, "-inkey", key, "-out", os.path.join(folder, SIG), *pass_args("-passin"))


def read(path):
    """The list as a dict."""
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    if r.get("kind") != KIND:
        raise Refused("This is not a SISAL release")
    return r


def verify(folder, pub):
    """Check the signature, then the image against the list. Returns the list and the open image, so that what is started is
    the file that was checked."""
    path = os.path.join(folder, LIST)
    for f in (path, os.path.join(folder, SIG), pub):
        if not os.path.isfile(f):
            raise Refused(f"{f} is missing")
    ok = subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-in", path, "-pubin", "-inkey", pub, "-sigfile", os.path.join(folder, SIG)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not ok:
        raise Refused("The signature is wrong")
    r = read(path)
    image = open(os.path.join(folder, IMAGE), "rb")
    if sha256(image) != r["image_sha256"]:
        raise Refused("The image is not the one that was signed")
    return r, image


def start(folder, pub, port, env_file):
    """Verify, load and run, with a read-only file system and no privileges. Replaces this process, so systemd sees the container.
    The image is loaded anew every time, and run by its ID: another image with the same name is never used."""
    folder, pub = os.path.realpath(folder), os.path.realpath(pub)
    r, image = verify(folder, pub)
    image.seek(0)
    run("docker", "load", stdin=image)
    image_id = run("docker", "image", "inspect", "--format", "{{.Id}}", r["image"]).decode().strip()
    print(f"Signature OK. Starting version {r['version']}, {image_id}", flush=True)
    inside = "/run/sisal-release"
    mount = lambda src, name: ["--mount", f"type=bind,src={src},dst={inside}/{name},readonly"]
    cmd = ["docker", "run", "--rm", "--name", "sisal", "--pull", "never", "--read-only", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges:true", "--user", "10001:10001", "--pids-limit", "200", "--memory", "1g",
           "-p", f"127.0.0.1:{port}:8000", *mount(pub, "release.pub"), *mount(os.path.join(folder, LIST), "list/" + LIST),
           *mount(os.path.join(folder, SIG), "list/" + SIG), *(["--env-file", env_file] if env_file else []),
           "-e", f"SISAL_RELEASE_KEY_FILE={inside}/release.pub", "-e", f"SISAL_RELEASE_DIR={inside}/list", image_id]
    os.execvp("docker", cmd)


def main():
    """Read the command line and run one command."""
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen").add_argument("base")
    b = sub.add_parser("build")
    b.add_argument("version"), b.add_argument("folder"), b.add_argument("--target", choices=("release", "demo"), default="release")
    s = sub.add_parser("sign")
    s.add_argument("folder"), s.add_argument("key")
    v = sub.add_parser("verify")
    v.add_argument("folder"), v.add_argument("pub")
    g = sub.add_parser("start")
    g.add_argument("folder"), g.add_argument("pub"), g.add_argument("--port", type=int, default=8000), g.add_argument("--env-file")
    a = p.parse_args()
    if a.cmd == "keygen":
        keygen(a.base)
    elif a.cmd == "build":
        build(a.version, a.folder, a.target)
    elif a.cmd == "sign":
        sign(a.folder, a.key)
    elif a.cmd == "verify":
        r, _ = verify(a.folder, a.pub)
        print(f"OK: version {r['version']}, made {r['created']}")
    else:
        start(a.folder, a.pub, a.port, a.env_file)


if __name__ == "__main__":
    try:
        main()
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        sys.exit(2)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        sys.exit(f"STOPPED: {e}")
