"""Check the small staging image's source set without Docker, or inspect its runtime."""
from __future__ import annotations

import gzip
import io
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
APP_FILES = {
    "app/__init__.py", "app/staging_origin.py", "app/services/__init__.py",
    "app/services/config.py", "app/services/security_logging.py",
    "app/services/queue_readiness.py", "app/services/supabase_client.py",
}


def write_context(root: Path, output):
    """Send just the reviewed inputs to Docker, independent of ignore rules."""
    names = {"Dockerfile.rehearsal", "Dockerfile.rehearsal.dockerignore",
             "backend/requirements-rehearsal.txt"} | {"backend/" + name for name in APP_FILES}
    contents = {}
    for name in sorted(names):
        path = root / name
        if not path.is_file() or path.resolve() != root.resolve() / name:
            raise SystemExit(f"Expected a regular build input without symlinks: {name}")
        contents[name] = path.read_bytes()
    with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as archive:
            for name, data in contents.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))


def check_files(backend: Path):
    entries = list(backend.rglob("*"))
    if any(p.is_symlink() for p in entries):
        raise SystemExit("Unexpected symlink in the staging rehearsal runtime.")
    files = {p.relative_to(backend).as_posix() for p in entries if not p.is_dir()}
    if files != APP_FILES:
        raise SystemExit("Unexpected application file set in the staging rehearsal runtime.")


def command():
    sys.path.insert(0, str(ROOT / "scripts"))
    from check_staging_activation import REHEARSAL_COMMAND
    return shlex.split(REHEARSAL_COMMAND)


def check_image(config):
    if (config.get("User") != "10001:10001" or config.get("WorkingDir") != "/app"
            or config.get("Entrypoint") not in (None, []) or config.get("Cmd") != command()):
        raise SystemExit("Rehearsal image must launch the health-only factory as a non-root user.")


def check_recipe():
    lines = (ROOT / "Dockerfile.rehearsal").read_text().splitlines()
    mvp = (ROOT / "Dockerfile.mvp").read_text().splitlines()
    if [line for line in lines if line.startswith("FROM ")] != [
        next(line for line in mvp if line.startswith("FROM ")), "FROM base AS python-build", "FROM base AS rehearsal"
    ]:
        raise SystemExit("Rehearsal base image differs from the MVP build.")
    if [line for line in lines if line.startswith(("CMD ", "USER ", "ENTRYPOINT "))] != [
        "USER 10001:10001", "ENTRYPOINT []", "CMD " + json.dumps(command())
    ]:
        raise SystemExit("Unexpected rehearsal user or startup command.")
    copies = set()
    for line in lines:
        if not line.startswith("COPY "):
            continue
        if line in {"COPY --from=python-build /opt/venv /opt/venv",
                    "COPY backend/requirements-rehearsal.txt ./requirements.txt"}:
            continue
        _, *sources, dest = shlex.split(line)
        for source in sources:
            path = Path(source)
            if not source.startswith("backend/app/") or path.parent != Path("backend") / dest:
                raise SystemExit("Unexpected application copy in rehearsal image.")
            copies.add(path.relative_to("backend").as_posix())
    if copies != APP_FILES:
        raise SystemExit("Rehearsal image source list changed.")
    pins = (ROOT / "backend/requirements-rehearsal.txt").read_text().splitlines()
    mvp_pins = (ROOT / "backend/requirements-mvp.txt").read_text().splitlines()
    expected = {"fastapi", "starlette", "uvicorn[standard]", "supabase", "httpx", "pyjwt[crypto]",
                "cryptography", "certifi"}
    if pins != [pin for pin in mvp_pins if pin.split("==")[0] in expected] or len(pins) != len(expected):
        raise SystemExit("Rehearsal packages must match the reviewed MVP dependency subset.")


def main():
    if sys.argv[1:] == ["--context"]:
        check_recipe()
        write_context(ROOT, sys.stdout.buffer)
        return
    if sys.argv[1:] == ["--inspect"]:
        check_image(json.load(sys.stdin))
        return
    if sys.argv[1:]:
        raise SystemExit("Unexpected arguments")
    check_recipe()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in APP_FILES:
            target = root / "backend" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "backend" / name, target)
        check_files(root / "backend")
        (root / "scripts").mkdir()
        for name in ("scripts/staging_rehearsal_boot.py", "scripts/check_staging_activation.py",
                     "scripts/public_beta_budget_policy.py", "render-public-beta-staging.yaml"):
            shutil.copyfile(ROOT / name, root / name)
        subprocess.run([sys.executable, "-IB", "scripts/staging_rehearsal_boot.py"],
                       cwd=root, check=True, timeout=45)
    print("Staging rehearsal started from the seven allowed source files.")


if __name__ == "__main__":
    main()
