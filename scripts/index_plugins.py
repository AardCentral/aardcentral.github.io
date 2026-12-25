#!/usr/bin/env python3
"""
AardCentral MUSHclient Plugin Indexer
Pure Python 3 standard library (no pip dependencies required).

Reads sources.json, queries the GitHub REST API (using GITHUB_TOKEN when set),
walks recursive git trees on each repo's real default_branch, inspects candidate
.xml files from raw.githubusercontent.com, verifies genuine MUSHclient plugins
(<muclient> + <plugin>), extracts plugin metadata, and writes plugins.json.
"""

from __future__ import annotations

import argparse
import html as html_lib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

USER_AGENT = "AardCentral-Plugin-Indexer/1.0 (+https://github.com/AardCentral/aardcentral.github.io)"
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
PLUGIN_TAG_RE = re.compile(r"<plugin\b([^>]*?)>", re.IGNORECASE | re.DOTALL)
ATTR_RE = re.compile(r"""([a-zA-Z0-9_:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.DOTALL)
MUCLIENT_RE = re.compile(r"<muclient\b", re.IGNORECASE)
ENCODING_RE = re.compile(r"""encoding\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


class RateLimitError(Exception):
    def __init__(self, reset_at: int | None = None, message: str = "GitHub API rate limit exceeded"):
        super().__init__(message)
        self.reset_at = reset_at


def _headers(for_api: bool = True) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if for_api:
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    return headers


def github_get_json(url: str, retries: int = 2) -> tuple[Any, dict[str, str]]:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=_headers(for_api=True))
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                return json.loads(raw.decode("utf-8")), hdrs
        except urllib.error.HTTPError as e:
            hdrs = {k.lower(): v for k, v in (e.headers.items() if e.headers else [])}
            remaining = hdrs.get("x-ratelimit-remaining")
            if e.code in (403, 429) and remaining == "0":
                reset_raw = hdrs.get("x-ratelimit-reset")
                reset_at = int(reset_raw) if reset_raw and reset_raw.isdigit() else None
                raise RateLimitError(reset_at, f"HTTP {e.code}: GitHub API rate limit reached on {url}") from e
            if e.code >= 500 and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                last_err = e
                continue
            raise
        except (urllib.error.URLError, TimeoutError, http.client.IncompleteRead) as e:
            last_err = e
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
                continue
            raise
    raise last_err or RuntimeError(f"Failed to fetch {url}")


def fetch_raw_prefix(url: str, max_bytes: int = 32768, retries: int = 2) -> bytes:
    """Fetch up to max_bytes of a raw file safely, tolerating IncompleteRead."""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=_headers(for_api=False))
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                chunks: list[bytes] = []
                total = 0
                while total < max_bytes:
                    chunk = resp.read(min(8192, max_bytes - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                return b"".join(chunks)
        except http.client.IncompleteRead as e:
            if e.partial:
                return e.partial[:max_bytes]
            last_err = e
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < retries:
                time.sleep(1.0 * (attempt + 1))
                last_err = e
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise
    raise last_err or RuntimeError(f"Failed to fetch raw file {url}")


def decode_xml_bytes(data: bytes) -> str:
    """Decode XML bytes respecting optional encoding header (e.g. iso-8859-1)."""
    head = data[:256].decode("ascii", errors="ignore")
    m = ENCODING_RE.search(head)
    enc = m.group(1).strip().lower() if m else "utf-8"
    for candidate in (enc, "utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(candidate)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("latin-1", errors="replace")


def parse_plugin_header(xml_text: str) -> dict[str, str] | None:
    """Return normalized <plugin> attributes if text is a genuine MUSHclient plugin."""
    cleaned = COMMENT_RE.sub("", xml_text)
    if not MUCLIENT_RE.search(cleaned):
        return None
    m = PLUGIN_TAG_RE.search(cleaned)
    if not m:
        return None
    attrs: dict[str, str] = {}
    for am in ATTR_RE.finditer(m.group(1)):
        key = am.group(1).lower()
        val = am.group(2) if am.group(2) is not None else am.group(3)
        attrs[key] = html_lib.unescape(val).strip()
    if not attrs.get("name") and not attrs.get("id"):
        return None
    return attrs


def fetch_paginated_repos(base_url: str) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    while True:
        sep = "&" if "?" in base_url else "?"
        url = f"{base_url}{sep}per_page=100&page={page}"
        batch, _ = github_get_json(url)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def resolve_source_repos(source: dict[str, Any], defaults: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    notes: list[str] = []
    stype = source.get("type", "").lower()
    include_forks = source.get("include_forks", defaults.get("include_forks", False))
    include_archived = source.get("include_archived", defaults.get("include_archived", True))

    if stype == "repo":
        owner = source["owner"]
        repo_name = source["repo"]
        data, _ = github_get_json(f"https://api.github.com/repos/{owner}/{repo_name}")
        full_name = data.get("full_name", f"{owner}/{repo_name}")
        if full_name.lower() != f"{owner}/{repo_name}".lower():
            notes.append(f"Renamed/redirected to {full_name}")
        return [data], notes

    if stype == "org":
        raw_repos = fetch_paginated_repos(f"https://api.github.com/orgs/{source['owner']}/repos?type=public")
    elif stype == "user":
        raw_repos = fetch_paginated_repos(f"https://api.github.com/users/{source['owner']}/repos?type=owner")
    else:
        raise ValueError(f"Unsupported source type: {stype!r}")

    filtered: list[dict[str, Any]] = []
    skipped_forks = 0
    skipped_archived = 0
    for r in raw_repos:
        if r.get("fork") and not include_forks:
            skipped_forks += 1
            continue
        if r.get("archived") and not include_archived:
            skipped_archived += 1
            continue
        if r.get("size", 0) == 0:
            continue
        filtered.append(r)

    if skipped_forks:
        notes.append(f"Skipped {skipped_forks} fork(s)")
    if skipped_archived:
        notes.append(f"Skipped {skipped_archived} archived repo(s)")
    return filtered, notes


def load_existing_first_seen(output_path: str) -> tuple[bool, dict[tuple[str, str], str | None]]:
    """Load previous plugins.json to preserve first_seen dates without stamping baseline entries."""
    if not os.path.exists(output_path):
        return False, {}
    try:
        with open(output_path, "r", encoding="utf-8") as f:
            prev = json.load(f)
    except Exception as e:
        print(f"[WARN] Could not read existing {output_path}: {e}", file=sys.stderr)
        return False, {}

    prev_plugins = prev.get("plugins")
    if not isinstance(prev_plugins, list):
        return False, {}

    seen_map: dict[tuple[str, str], str | None] = {}
    for item in prev_plugins:
        if not isinstance(item, dict):
            continue
        repo = (item.get("repo") or "").strip().lower()
        p = (item.get("path") or "").strip().lower()
        if not repo or not p:
            continue
        fs = item.get("first_seen")
        seen_map[(repo, p)] = fs.strip() if isinstance(fs, str) and fs.strip() else None
    return True, seen_map


def index_plugins(sources_path: str, output_path: str, limit_sources: int | None = None, dry_run: bool = False, mark_new: bool = False) -> int:
    with open(sources_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    defaults = cfg.get("defaults", {})
    max_bytes = int(defaults.get("xml_header_bytes", 32768))
    sources = cfg.get("sources", [])
    if limit_sources is not None:
        sources = sources[:limit_sources]

    has_prev_index, prev_first_seen = load_existing_first_seen(output_path)
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_plugins_count = 0

    plugins: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    sources_summary: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    rate_limited = False

    total_repos_scanned = 0
    total_xml_checked = 0
    total_non_plugin_xml = 0

    for source in sources:
        if rate_limited:
            break
        name = source.get("name", source.get("owner", "unknown"))
        src_entry: dict[str, Any] = {
            "name": name,
            "type": source.get("type"),
            "url": source.get("url"),
            "added": source.get("added") or None,
            "status": "ok",
            "repos_scanned": 0,
            "xml_checked": 0,
            "plugins_found": 0,
            "notes": [],
        }
        try:
            repos, notes = resolve_source_repos(source, defaults)
            src_entry["notes"].extend(notes)
        except RateLimitError as e:
            rate_limited = True
            src_entry["status"] = "rate_limited"
            errors.append({"source": name, "error": str(e)})
            sources_summary.append(src_entry)
            print(f"[RATE LIMIT] Stopping at {name}: {e}", file=sys.stderr)
            break
        except urllib.error.HTTPError as e:
            src_entry["status"] = f"http_{e.code}"
            errors.append({"source": name, "error": f"HTTP {e.code}: {e.reason}"})
            sources_summary.append(src_entry)
            print(f"[WARN] {name}: HTTP {e.code}", file=sys.stderr)
            continue
        except Exception as e:
            src_entry["status"] = "error"
            errors.append({"source": name, "error": str(e)})
            sources_summary.append(src_entry)
            print(f"[WARN] {name}: {e}", file=sys.stderr)
            continue

        for repo in repos:
            full_name = repo.get("full_name", "")
            default_branch = repo.get("default_branch") or "main"
            pushed_at = repo.get("pushed_at") or ""
            archived = bool(repo.get("archived"))

            try:
                tree_data, _ = github_get_json(
                    f"https://api.github.com/repos/{full_name}/git/trees/{urllib.parse.quote(default_branch, safe='')}?recursive=1"
                )
            except RateLimitError as e:
                rate_limited = True
                errors.append({"source": name, "repo": full_name, "error": str(e)})
                print(f"[RATE LIMIT] Stopping on {full_name}: {e}", file=sys.stderr)
                break
            except Exception as e:
                errors.append({"source": name, "repo": full_name, "error": str(e)})
                print(f"[WARN] Tree failed for {full_name}@{default_branch}: {e}", file=sys.stderr)
                continue

            if tree_data.get("truncated"):
                src_entry["notes"].append(f"Tree truncated for {full_name}")

            src_entry["repos_scanned"] += 1
            total_repos_scanned += 1

            xml_paths = [
                item["path"]
                for item in tree_data.get("tree", [])
                if item.get("type") == "blob" and item.get("path", "").lower().endswith(".xml")
            ]

            for path in xml_paths:
                key = (full_name.lower(), path)
                if key in seen_keys:
                    continue
                quoted_path = urllib.parse.quote(path, safe="/")
                raw_url = f"https://raw.githubusercontent.com/{full_name}/{urllib.parse.quote(default_branch, safe='')}/{quoted_path}"
                html_url = f"https://github.com/{full_name}/blob/{urllib.parse.quote(default_branch, safe='')}/{quoted_path}"

                src_entry["xml_checked"] += 1
                total_xml_checked += 1

                try:
                    prefix_bytes = fetch_raw_prefix(raw_url, max_bytes=max_bytes)
                    xml_text = decode_xml_bytes(prefix_bytes)
                    attrs = parse_plugin_header(xml_text)
                except Exception as e:
                    errors.append({"source": name, "repo": full_name, "path": path, "error": str(e)})
                    continue

                if attrs is None:
                    total_non_plugin_xml += 1
                    continue

                seen_keys.add(key)
                stable_key = (full_name.lower(), path.lower())
                if stable_key in prev_first_seen:
                    first_seen = prev_first_seen[stable_key]
                elif has_prev_index or mark_new:
                    first_seen = today_utc
                    new_plugins_count += 1
                else:
                    first_seen = None

                plugin_record = {
                    "name": attrs.get("name") or os.path.splitext(os.path.basename(path))[0],
                    "author": attrs.get("author") or name,
                    "contributor": name,
                    "id": attrs.get("id") or "",
                    "version": attrs.get("version") or "",
                    "purpose": attrs.get("purpose") or "",
                    "date_written": attrs.get("date_written") or "",
                    "language": attrs.get("language") or "",
                    "requires": attrs.get("requires") or "",
                    "repo": full_name,
                    "path": path,
                    "html_url": html_url,
                    "raw_url": raw_url,
                    "default_branch": default_branch,
                    "pushed_at": pushed_at,
                    "first_seen": first_seen,
                    "archived": archived,
                }
                plugins.append(plugin_record)
                src_entry["plugins_found"] += 1

        sources_summary.append(src_entry)
        print(
            f"[OK] {name:14s} | repos={src_entry['repos_scanned']:2d} | "
            f"xml={src_entry['xml_checked']:3d} | plugins={src_entry['plugins_found']:3d}"
        )

    plugins.sort(key=lambda p: (p["name"].lower(), p["contributor"].lower(), p["repo"].lower(), p["path"].lower()))

    output = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": {
            "contributors_total": len(cfg.get("sources", [])),
            "contributors_scanned": len(sources_summary),
            "repos_scanned": total_repos_scanned,
            "xml_files_checked": total_xml_checked,
            "non_plugin_xml_skipped": total_non_plugin_xml,
            "plugins_indexed": len(plugins),
            "new_plugins_detected": new_plugins_count,
            "error_count": len(errors),
            "rate_limited": rate_limited,
        },
        "sources_summary": sources_summary,
        "errors": errors,
        "plugins": plugins,
    }

    if dry_run:
        print("\nDry run complete. Summary:")
        print(json.dumps(output["stats"], indent=2))
        return 0

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"\nWrote {len(plugins)} plugins to {output_path} (errors: {len(errors)}).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Index Aardwolf MUSHclient plugins from sources.json.")
    parser.add_argument("--sources", default="sources.json", help="Path to sources.json")
    parser.add_argument("--output", default="plugins.json", help="Path to output plugins.json")
    parser.add_argument("--limit-sources", type=int, default=None, help="Scan only the first N sources")
    parser.add_argument("--dry-run", action="store_true", help="Do not write plugins.json")
    parser.add_argument("--mark-new", action="store_true", help="Stamp unseen plugins with today's UTC date even when no prior plugins.json exists")
    args = parser.parse_args()
    return index_plugins(args.sources, args.output, args.limit_sources, args.dry_run, args.mark_new)


if __name__ == "__main__":
    raise SystemExit(main())
