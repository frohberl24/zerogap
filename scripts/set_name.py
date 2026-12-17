"""Set the benchmark name, contact e-mail and/or repository URL (each optional; give at least one).

    python scripts/set_name.py --name "MyBench" --email "team@example.org" --url "https://github.com/org/repo"

Writes the values to src/ogb/__init__.py (the single source), replaces the placeholders [BENCH_NAME],
[CONTACT EMAIL] and [REPO_URL] in all text files of the repository, and rebuilds the results page.
Run it once, review `git diff`, then commit.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = {".md", ".cff", ".py", ".toml", ".yaml", ".yml", ".html", ".txt", ""}
SKIP = {".git", ".venv", "__pycache__", "results"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--email")
    ap.add_argument("--url", help="repository URL without a trailing slash")
    a = ap.parse_args()
    vals = {k: v for k, v in {"[BENCH_NAME]": a.name, "[CONTACT EMAIL]": a.email,
                              "[REPO_URL]": a.url.rstrip("/") if a.url else None}.items() if v}
    if not vals:
        sys.exit("give at least one of --name, --email, --url")
    if any('"' in v for v in vals.values()):
        sys.exit("values must not contain double quotes")
    init = ROOT / "src" / "ogb" / "__init__.py"
    t = init.read_text(encoding="utf-8")
    for key, ph in [("BENCH_NAME", "[BENCH_NAME]"), ("CONTACT_EMAIL", "[CONTACT EMAIL]"), ("REPO_URL", "[REPO_URL]")]:
        if ph in vals:
            t = re.sub(rf'^{key} = "[^"]*"', f'{key} = "{vals[ph]}"', t, flags=re.M)
    init.write_text(t, encoding="utf-8")
    changed = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in SUFFIXES or any(s in p.parts for s in SKIP) or p.name in ("set_name.py", "build_site.py"):
            continue
        try:
            s = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = s
        for ph, v in vals.items():
            new = new.replace(ph, v)
        if new != s:
            p.write_text(new, encoding="utf-8")
            changed.append(str(p.relative_to(ROOT)))
    subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "build_site.py"), "--root", str(ROOT)], check=True)
    print("updated:", *changed, sep="\n  ")
    if "[REPO_URL]" not in vals:
        print("note: [REPO_URL] is still a placeholder; run again with --url once the repository exists")


if __name__ == "__main__":
    main()
