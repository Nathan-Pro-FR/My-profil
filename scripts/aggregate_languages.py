#!/usr/bin/env python3
"""
Aggregate language bytes across all repos of an owner (user),
compute percentages, write JSON, generate a simple SVG badge for top language,
and update README between markers.

Environment variables:
- TARGET_OWNER: owner to scan (default GITHUB_ACTOR)
- TARGET_TYPE: "user" (we assume user)
- INCLUDE_FORKS: "true"/"false"
- INCLUDE_PRIVATE: "true"/"false"
- GITHUB_TOKEN: token for API calls (GITHUB_TOKEN or PAT)
- TARGET_REPO: repository to update (owner/repo) — must be the checkout repo
- README_PATH: path to README in TARGET_REPO
- OUTPUT_JSON: path to write aggregated JSON
- BADGE_PATH: path to write badge SVG
- TOP_N: how many top languages to show (int)
"""
import os
import sys
import requests
import json
import subprocess
from urllib.parse import urljoin

GITHUB_API = "https://api.github.com/"

def get_env(name, default=None):
    v = os.getenv(name)
    return v if v is not None and v != "" else default

TOKEN = get_env("GITHUB_TOKEN", None)
HEADERS = {"Authorization": f"token {TOKEN}"} if TOKEN else {}

TARGET_OWNER = get_env("TARGET_OWNER", get_env("GITHUB_ACTOR"))
TARGET_TYPE = get_env("TARGET_TYPE", "user")
INCLUDE_FORKS = get_env("INCLUDE_FORKS", "false").lower() == "true"
INCLUDE_PRIVATE = get_env("INCLUDE_PRIVATE", "false").lower() == "true"
TARGET_REPO = get_env("TARGET_REPO", None)
README_PATH = get_env("README_PATH", "README.md")
OUTPUT_JSON = get_env("OUTPUT_JSON", "data/language_stats.json")
BADGE_PATH = get_env("BADGE_PATH", "assets/language_badge.svg")
TOP_N = int(get_env("TOP_N", "10"))

if not TARGET_OWNER:
    print("ERROR: TARGET_OWNER not specified.")
    sys.exit(1)
if not TARGET_REPO:
    print("ERROR: TARGET_REPO not specified.")
    sys.exit(1)

def paginate(url, params=None):
    params = params or {}
    params.setdefault("per_page", 100)
    page = 1
    while True:
        params["page"] = page
        resp = requests.get(url, headers=HEADERS, params=params)
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            return items
        if not items:
            break
        for it in items:
            yield it
        link = resp.headers.get("Link", "")
        if 'rel="next"' not in link:
            break
        page += 1

def list_repos_for_user(user):
    url = urljoin(GITHUB_API, f"users/{user}/repos")
    return paginate(url, {"type": "all", "sort": "full_name"})

def get_repo_languages(owner, repo):
    url = urljoin(GITHUB_API, f"repos/{owner}/{repo}/languages")
    resp = requests.get(url, headers=HEADERS)
    resp.raise_for_status()
    return resp.json()

def aggregate(owner, repo_items):
    totals = {}
    repo_count = 0
    for r in repo_items:
        if not INCLUDE_FORKS and r.get("fork", False):
            continue
        if not INCLUDE_PRIVATE and r.get("private", False):
            continue
        name = r["name"]
        try:
            langs = get_repo_languages(owner, name)
        except Exception as e:
            print(f"Warning: failed to get languages for {owner}/{name}: {e}")
            continue
        for lang, bytes_ in langs.items():
            totals[lang] = totals.get(lang, 0) + bytes_
        repo_count += 1
    return totals, repo_count

def compute_percentages(totals):
    total_bytes = sum(totals.values())
    if total_bytes == 0:
        return []
    sorted_langs = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    result = []
    for lang, b in sorted_langs:
        perc = (b / total_bytes) * 100.0
        result.append({"language": lang, "bytes": b, "percent": perc})
    return result

def render_markdown_table(sorted_list, top_n=10):
    lines = []
    lines.append("| Rank | Language | Bytes | Percent |")
    lines.append("| --- | --- | ---: | ---: |")
    for i, item in enumerate(sorted_list[:top_n], start=1):
        lang = item["language"]
        b = item["bytes"]
        p = item["percent"]
        lines.append(f"| {i} | **{lang}** | {b:,} | {p:.2f}% |")
    return "\n".join(lines)

def load_file(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""

def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True) if os.path.dirname(path) else None
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

def update_readme_inplace(readme_path, snippet, start_marker="<!-- LANG_STATS_START -->", end_marker="<!-- LANG_STATS_END -->"):
    content = load_file(readme_path)
    new_block = f"{start_marker}\n{snippet}\n{end_marker}"
    if start_marker in content and end_marker in content:
        before, rest = content.split(start_marker, 1)
        _, after = rest.split(end_marker, 1)
        new_content = before + new_block + after
    else:
        # append at end
        if not content.endswith("\n"):
            content += "\n"
        new_content = content + "\n" + new_block + "\n"
    write_file(readme_path, new_content)
    return True

def generate_badge_svg(top_item, badge_path):
    # very simple badge: language name and percent
    if not top_item:
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="20"><text x="10" y="14" font-family="Verdana" font-size="12">No languages</text></svg>"""
        write_file(badge_path, svg)
        return
    lang = top_item["language"]
    perc = top_item["percent"]
    left = f"{lang}"
    right = f"{perc:.1f}%"
    # compute widths roughly (chars * px)
    left_w = max(60, 8 * len(left) + 20)
    right_w = max(50, 8 * len(right) + 20)
    total_w = left_w + right_w
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20">
  <linearGradient id="s" x2="0" y2="100%">
    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>
    <stop offset="1" stop-opacity=".1"/>
  </linearGradient>
  <rect rx="3" width="{total_w}" height="20" fill="#555"/>
  <rect rx="3" x="{left_w}" width="{right_w}" height="20" fill="#4c1"/>
  <rect rx="3" width="{total_w}" height="20" fill="url(#s)"/>
  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">
    <text x="{left_w/2}" y="14" fill="#fff">{left}</text>
    <text x="{left_w + right_w/2}" y="14" fill="#000">{right}</text>
  </g>
</svg>'''
    write_file(badge_path, svg)

def git_commit_and_push(paths, message="Update language stats"):
    subprocess.run(["git", "config", "user.name", "github-actions"], check=True)
    subprocess.run(["git", "config", "user.email", "github-actions@github.com"], check=True)
    subprocess.run(["git", "add"] + paths, check=True)
    res = subprocess.run(["git", "diff", "--staged", "--quiet"])
    if res.returncode == 0:
        print("No changes to commit.")
        return False
    subprocess.run(["git", "commit", "-m", message], check=True)
    subprocess.run(["git", "push"], check=True)
    return True

def main():
    print(f"Scanning owner: {TARGET_OWNER}")
    try:
        repos = list(list_repos_for_user(TARGET_OWNER))
    except Exception as e:
        print(f"Error listing repos for user {TARGET_OWNER}: {e}")
        sys.exit(1)

    totals, repo_count = aggregate(TARGET_OWNER, repos)
    print(f"Aggregated {len(totals)} languages across {repo_count} repositories")

    sorted_list = compute_percentages(totals)

    # write JSON output
    out = {
        "owner": TARGET_OWNER,
        "repo_count": repo_count,
        "total_languages": len(totals),
        "languages": sorted_list
    }
    write_file(OUTPUT_JSON, json.dumps(out, indent=2))
    print(f"Wrote JSON to {OUTPUT_JSON}")

    # prepare markdown snippet
    header = f"### Language usage for `{TARGET_OWNER}`\n\n"
    summary = f"- Repositories scanned: **{repo_count}**\n- Total languages: **{len(totals)}**\n\n"
    md_table = render_markdown_table(sorted_list, top_n=TOP_N)
    snippet = header + summary + md_table + "\n\n_Last updated automatically every 12 hours._\n\n" \
              f"![Top language badge]({BADGE_PATH})"

    # update README
    print("Updating README...")
    update_readme_inplace(README_PATH, snippet)

    # generate badge (top language)
    top_item = sorted_list[0] if sorted_list else None
    generate_badge_svg(top_item, BADGE_PATH)
    print(f"Wrote badge to {BADGE_PATH}")

    # commit & push files
    try:
        changed = git_commit_and_push([README_PATH, OUTPUT_JSON, BADGE_PATH], f"chore: update language stats for {TARGET_OWNER}")
        if changed:
            print("Changes committed and pushed.")
        else:
            print("No changes to push.")
    except Exception as e:
        print(f"Failed to commit/push changes: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
