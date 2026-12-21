#!/usr/bin/env python3
"""Release checks for AMFlow package tags (AMFlowOctoPrint spec #1).

check-version  tag version == pyproject version == every in-code version literal
check-ranges   every internal dependency range admits the in-repo version of that
               package; RELEASED packages must bound internal deps on both sides
not-published  fail if <name>==<version> already exists in a PyPI simple index

Vendored into octoprint-amflow as ci/release_tools.py — change both copies.
"""
from __future__ import annotations

import argparse
import base64
import re
import sys
import tomllib
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from packaging.requirements import Requirement
from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    canonicalize_name,
    parse_sdist_filename,
    parse_wheel_filename,
)
from packaging.version import Version

# Packages published from this repo. Their internal deps must carry a lower AND an
# upper bound: a station's resolving pip pass must never be free to look for an
# amflow-* release outside what was tested together.
RELEASED = {"amflow-core", "amflow-adapters", "amflow-controlplane"}

_LOWER = {">=", ">", "~=", "=="}
_UPPER = {"<", "<=", "~=", "=="}


def tag_version(tag: str, prefix: str) -> str:
    if not tag.startswith(prefix):
        raise SystemExit(f"tag {tag!r} does not start with {prefix!r}")
    raw = tag[len(prefix):]
    if not re.fullmatch(r"\d+\.\d+\.\d+", raw):
        raise SystemExit(f"tag {tag!r}: {raw!r} is not X.Y.Z")
    return raw


def literal(path: str, var: str) -> str:
    text = Path(path).read_text()
    m = re.search(rf"^\s*{re.escape(var)}\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
    if not m:
        raise SystemExit(f"{path}: no {var} = '...' string literal")
    return m.group(1)


def cmd_check_version(a) -> int:
    want = tag_version(a.tag, a.prefix)
    found = {}
    if a.pyproject:
        found[a.pyproject] = tomllib.loads(Path(a.pyproject).read_text())["project"]["version"]
    for spec in a.version_file:
        path, _, var = spec.rpartition(":")
        found[spec] = literal(path, var)
    if not found:
        raise SystemExit("check-version: give --pyproject and/or --version-file")
    bad = {k: v for k, v in found.items() if v != want}
    for k, v in bad.items():
        print(f"VERSION: {k} says {v!r}, tag says {want!r}")
    if not bad:
        print(f"version {want} consistent across {len(found)} source(s)")
    return 1 if bad else 0


def load_packages(packages_dir: str) -> dict:
    out = {}
    for pp in sorted(Path(packages_dir).glob("*/pyproject.toml")):
        proj = tomllib.loads(pp.read_text())["project"]
        reqs = [Requirement(r) for r in proj.get("dependencies", [])]
        out[canonicalize_name(proj["name"])] = (Version(proj["version"]), reqs, pp)
    return out


def range_problems(pkgs: dict) -> list[str]:
    problems = []
    for name, (_, reqs, pp) in pkgs.items():
        for req in reqs:
            dep = canonicalize_name(req.name)
            if dep not in pkgs:
                continue
            if req.url:
                problems.append(f"{pp}: {req} is a URL dependency")
                continue
            ops = {s.operator for s in req.specifier}
            if name in RELEASED and not (ops & _LOWER and ops & _UPPER):
                problems.append(f"{pp}: {req} must bound {dep} on both sides")
            have = pkgs[dep][0]
            if req.specifier and not req.specifier.contains(have, prereleases=True):
                problems.append(f"{pp}: {req} excludes in-repo {dep} {have}")
    return problems


def cmd_check_ranges(a) -> int:
    problems = range_problems(load_packages(a.packages_dir))
    for p in problems:
        print("RANGES:", p)
    if not problems:
        print("internal dependency ranges OK")
    return 1 if problems else 0


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            self.files.append(href.split("#", 1)[0].rsplit("/", 1)[-1])


def published_versions(html: str, name: str) -> set[Version]:
    parser = _Links()
    parser.feed(html)
    want = canonicalize_name(name)
    out = set()
    for f in parser.files:
        try:
            if f.endswith(".whl"):
                n, v, _, _ = parse_wheel_filename(f)
            elif f.endswith((".tar.gz", ".zip")):
                n, v = parse_sdist_filename(f)
            else:
                continue
        except (InvalidWheelFilename, InvalidSdistFilename):
            continue
        if n == want:
            out.add(v)
    return out


def fetch(url: str) -> str:
    """GET a simple-index page. 404 = nothing published; any other error raises
    (an auth failure must never read as 'not published')."""
    parts = urlsplit(url)
    host = parts.hostname + (f":{parts.port}" if parts.port else "")
    req = urllib.request.Request(urlunsplit(parts._replace(netloc=host)))
    if parts.username:
        cred = f"{unquote(parts.username)}:{unquote(parts.password or '')}"
        req.add_header("Authorization", "Basic " + base64.b64encode(cred.encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise


def cmd_not_published(a) -> int:
    url = f"{a.index_url.rstrip('/')}/{canonicalize_name(a.name)}/"
    if Version(a.version) in published_versions(fetch(url), a.name):
        print(f"PUBLISHED: {a.name} {a.version} already exists — bump the version, never replace")
        return 1
    print(f"{a.name} {a.version} not yet published")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    cv = sub.add_parser("check-version")
    cv.add_argument("--tag", required=True)
    cv.add_argument("--prefix", required=True)
    cv.add_argument("--pyproject")
    cv.add_argument("--version-file", action="append", default=[], metavar="PATH:VAR")
    cv.set_defaults(fn=cmd_check_version)
    cr = sub.add_parser("check-ranges")
    cr.add_argument("--packages-dir", required=True)
    cr.set_defaults(fn=cmd_check_ranges)
    np_ = sub.add_parser("not-published")
    np_.add_argument("--index-url", required=True)
    np_.add_argument("--name", required=True)
    np_.add_argument("--version", required=True)
    np_.set_defaults(fn=cmd_not_published)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
