"""Bind a validated static build to the candidate and its Netlify rules."""
import json
import os
from pathlib import Path
import re
import tomllib


dist = Path("dist")
source = os.environ["RELEASE_SOURCE_SHA"]
binding = json.loads(Path("config/combined-web-release-binding.json").read_text())
if not re.fullmatch(r"[a-f0-9]{40}", source) or source != os.environ["COMMIT_REF"]:
    raise SystemExit("Production artifact requires the selected source SHA.")
if not all((dist / file).is_file() for file in ("index.html", "app/index.html", "auth/turnstile/index.html")):
    raise SystemExit("Production static build is missing a required page.")

config = tomllib.loads(Path("netlify.toml").read_text())
redirects = config["redirects"]
if not any((entry["from"], entry["to"], entry["status"]) == ("/app/*", "/app/index.html", 200)
           for entry in redirects):
    raise SystemExit("Production static build requires the app deep link rewrite.")
(dist / "_redirects").write_text("".join(
    f"{entry['from']} {entry['to']} {entry['status']}{'!' if entry.get('force') else ''}\n"
    for entry in redirects
))
(dist / "_headers").write_text("".join(
    f"{entry['for']}\n" + "".join(f"  {name}: {value}\n" for name, value in entry["values"].items())
    for entry in config["headers"]
))
(dist / "peso-release.json").write_text(json.dumps({
    "source_commit": source,
    "release_env": "public-beta",
    "site_id": binding["site_id"],
}) + "\n")
