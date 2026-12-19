"""Set or change the benchmark name, subtitle, contact e-mail, repository URL and/or package slug (each optional;
give at least one).

    python scripts/set_name.py --name "MyBench" --subtitle "a short tagline" --email "team@example.org" \
        --url "https://github.com/org/repo" --slug mybench

Writes the values to src/ogb/__init__.py (the single source) and pyproject.toml, replaces the placeholders
[BENCH_NAME], [BENCH_SUBTITLE], [CONTACT EMAIL] and [REPO_URL] in all text files of the repository, and rebuilds the
results page. If a value was already set (not a placeholder), the old value is replaced by the new one as well, so the
script can also rename. A changed slug renames the distribution and the command-line tool; the old command is kept
as a deprecated alias in pyproject.toml. The Python import package stays `ogb`.
Run it, review `git diff`, then commit.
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
INIT = ROOT / "src" / "ogb" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
# (variable in __init__.py, placeholder, argparse attribute)
FIELDS = [("REPO_URL", "[REPO_URL]", "url"), ("BENCH_NAME", "[BENCH_NAME]", "name"),
          ("BENCH_SUBTITLE", "[BENCH_SUBTITLE]", "subtitle"), ("CONTACT_EMAIL", "[CONTACT EMAIL]", "email")]


def _current(text: str, key: str) -> str | None:
    m = re.search(rf'^{key} = "([^"]*)"', text, re.M)
    return m.group(1) if m else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--subtitle", help="one-line subtitle shown under the name")
    ap.add_argument("--email")
    ap.add_argument("--url", help="repository URL without a trailing slash")
    ap.add_argument("--slug", help="distribution and command-line name, lowercase (e.g. mybench)")
    a = ap.parse_args()
    if a.url:
        a.url = a.url.rstrip("/")
    given = {attr: getattr(a, attr) for _, _, attr in FIELDS if getattr(a, attr)}
    if not given and not a.slug:
        sys.exit("give at least one of --name, --subtitle, --email, --url, --slug")
    if any('"' in v for v in [*given.values(), a.slug or ""]):
        sys.exit("values must not contain double quotes")
    if a.slug and not re.fullmatch(r"[a-z][a-z0-9_-]*", a.slug):
        sys.exit("--slug must be lowercase letters, digits, - or _")

    init = INIT.read_text(encoding="utf-8")
    py = PYPROJECT.read_text(encoding="utf-8")
    old_slug = re.search(r'^name = "([^"]*)"', py, re.M).group(1)

    # text replacements: placeholder -> new, and old value -> new (renaming). URL first: it contains the slug.
    vals: dict[str, str] = {}
    for key, ph, attr in FIELDS:
        if attr not in given:
            continue
        vals[ph] = given[attr]
        old = _current(init, key)
        if old and old != ph and old != given[attr]:
            vals[old] = given[attr]
    slug_swap = (old_slug, a.slug) if a.slug and a.slug != old_slug else None

    # 1. __init__.py: the single source
    for key, ph, attr in FIELDS:
        if attr not in given:
            continue
        if _current(init, key) is None:   # e.g. BENCH_SUBTITLE in an older tree: add it after BENCH_NAME
            init = re.sub(r'^(BENCH_NAME = "[^"]*"\n)', rf'\g<1>{key} = "{ph}"\n', init, flags=re.M)
        init = re.sub(rf'^{key} = "[^"]*"', f'{key} = "{given[attr]}"', init, flags=re.M)
    INIT.write_text(init, encoding="utf-8")

    # 2. pyproject.toml: distribution name and CLI entry points; the old command stays as a deprecated alias
    if slug_swap:
        old, new = slug_swap
        py = re.sub(rf'^name = "{re.escape(old)}"', f'name = "{new}"', py, flags=re.M)
        py = re.sub(rf'^{re.escape(old)} = "([^"]*)"\n',
                    rf'{new} = "\1"\n{old} = "\1"   # deprecated alias, will be removed\n', py, flags=re.M)
        PYPROJECT.write_text(py, encoding="utf-8")
        lock = ROOT / "uv.lock"
        if lock.exists():
            lt = lock.read_text(encoding="utf-8")
            lock.write_text(lt.replace(f'name = "{old}"\n', f'name = "{new}"\n', 1), encoding="utf-8")

    # 3. all text files
    changed = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in SUFFIXES or any(s in p.parts for s in SKIP) or p.name in ("set_name.py", "build_site.py"):
            continue
        try:
            s = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = s
        for old, v in vals.items():
            new = new.replace(old, v)
        if slug_swap and p != PYPROJECT:
            new = re.sub(rf"\b{re.escape(slug_swap[0])}\b", slug_swap[1], new)
        if new != s:
            p.write_text(new, encoding="utf-8")
            changed.append(p.relative_to(ROOT).as_posix())

    subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "build_site.py"), "--root", str(ROOT)], check=True)
    print("updated:", *sorted(set(changed) | {"src/ogb/__init__.py"} | ({"pyproject.toml"} if slug_swap else set())),
          sep="\n  ")
    for key, ph, _ in FIELDS:
        if _current(INIT.read_text(encoding="utf-8"), key) in (ph, None):
            print(f"note: {ph} is still a placeholder")


if __name__ == "__main__":
    main()
