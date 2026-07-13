#!/usr/bin/env python3
"""
Aggregate language bytes across all repos of an owner (user),
compute percentages, write JSON, generate SVG badges for top languages,
generate a pie-chart SVG, and update README between markers with
a table + collapsible details per language.

Env vars (same as before):
- TARGET_OWNER, TARGET_REPO, README_PATH, OUTPUT_JSON, BADGE_DIR, TOP_N, etc.
"""
import os
import sys
import requests
import json
import subprocess
from urllib.parse import urljoin, quote
from math import pi, sin, cos

GITHUB_API = "https://api.github.com/"

def get_env(name, default=None):
    v = os.getenv(name)
    return v if v is not None and v != "" else default

TOKEN = get_env("GITHUB_TOKEN", None)
HEADERS = {"Authorization": f"token {TOKEN}"} if TOKEN else {}

TARGET_OWNER = get_env("TARGET_OWNER", get_env("GITHUB_ACTOR"))
TARGET_REPO = get_env("TARGET_REPO", None)
README_PATH = get_env("README_PATH", "README.md")
OUTPUT_JSON = get_env("OUTPUT_JSON", "data/language_stats.json")
BADGE_DIR = get_env("BADGE_DIR", "assets/badges")
PIE_PATH = get_env("PIE_PATH", "assets/language_pie.svg")
TOP_N = int(get_env("TOP_N", "10"))
INCLUDE_FORKS = get_env("INCLUDE_FORKS", "false").lower() == "true"
INCLUDE_PRIVATE = get_env("INCLUDE_PRIVATE", "false").lower() == "true"

if not TARGET_OWNER or not TARGET_REPO:
    print("ERROR: TARGET_OWNER and TARGET_REPO must be set.")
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
    return paginate(urljoin(GITHUB_API, f"users/{user}/repos"), {"type": "all", "sort": "full_name"})

def get_repo_languages(owner, repo):
    resp = requests.get(urljoin(GITHUB_API, f"repos/{owner}/{repo}/languages"), headers=HEADERS)
    resp.raise_for_status()
    return resp.json()

def slug(name):
    # simple slug for filenames
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in name).lower()

# color map for common languages (fallbacks provided)
LANG_COLORS = {
    "Python": "#3572A5", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Go": "#00ADD8",
    "Java": "#b07219", "C++": "#f34b7d", "C": "#555555", "Shell": "#89e051", "HTML": "#e34c26",
    "CSS": "#563d7c", "Rust": "#dea584", "Kotlin": "#F18E33", "Ruby": "#701516", "PHP": "#4F5D95"
}
def color_for(lang):
    return LANG_COLORS.get(lang, "#4c1")  # green default

def aggregate_and_examples(owner, repo_items):
    totals = {}
    per_lang_repos = {}  # lang -> set of repos that use it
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
            print(f"Warning: cannot get languages for {owner}/{name}: {e}")
            continue
        if not langs:
            continue
        repo_count += 1
        for lang, b in langs.items():
            totals[lang] = totals.get(lang, 0) + b
            per_lang_repos.setdefault(lang, set()).add((owner, name))
    return totals, per_lang_repos, repo_count

def compute_percentages(totals):
    total_bytes = sum(totals.values())
    if total_bytes == 0:
        return []
    items = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    return [{"language": lang, "bytes": b, "percent": (b / total_bytes) * 100.0} for lang, b in items]

def write_file(path, content):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

def render_markdown_table(sorted_list, top_n=10):
    lines = []
    lines.append("| Rank | Language | Bytes | Percent |")
    lines.append("| --- | --- | ---: | ---: |")
    for i, item in enumerate(sorted_list[:top_n], start=1):
        lang = item["language"]
        b = item["bytes"]
        p = item["percent"]
        badge_rel = f"{BADGE_DIR}/{slug(lang)}.svg"
        lines.append(f"| {i} | ![{lang}]({badge_rel}) **{lang}** | {b:,} | {p:.2f}% |")
    return "\n".join(lines)

def generate_language_badge(lang, percent, path):
    # simple two-part badge like before
    left = lang
    right = f"{percent:.1f}%"
    left_w = max(60, 8 * len(left) + 20)
    right_w = max(60, 8 * len(right) + 20)
    total_w = left_w + right_w
    fill = color_for(lang)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20">
  <rect rx="3" width="{total_w}" height="20" fill="#555"/>
  <rect rx="3" x="{left_w}" width="{right_w}" height="20" fill="{fill}"/>
  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">
    <text x="{left_w/2}" y="14">{left}</text>
    <text x="{left_w + right_w/2}" y="14" fill="#000">{right}</text>
  </g>
</svg>'''
    write_file(path, svg)

def generate_pie_svg(sorted_list, path, size=420):
    # draws a pie chart; sorted_list is list of dicts with percent and language
    if not sorted_list:
        write_file(path, '<svg xmlns="http://www.w3.org/2000/svg"><text x="10" y="20">No data</text></svg>')
        return
    total = sum(item["percent"] for item in sorted_list)
    cx = cy = size // 2
    r = int(size * 0.4)
    svg_parts = []
    svg_parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">')
    svg_parts.append('<g transform="translate(0,0)">')
    angle_acc = 0.0
    for item in sorted_list:
        frac = item["percent"] / 100.0
        angle = frac * 2 * pi
        x1 = cx + r * cos(angle_acc)
        y1 = cy + r * sin(angle_acc)
        angle_acc += angle
        x2 = cx + r * cos(angle_acc)
        y2 = cy + r * sin(angle_acc)
        large = 1 if angle > pi else 0
        color = color_for(item["language"])
        path_d = f"M {cx} {cy} L {x1:.3f} {y1:.3f} A {r} {r} 0 {large} 1 {x2:.3f} {y2:.3f} Z"
        svg_parts.append(f'<path d="{path_d}" fill="{color}" stroke="#fff" stroke-width="1"/>')
    svg_parts.append('</g>')
    # legend right side
    legend_x = size - 140
    legend_y = 20
    line_h = 18
    for idx, item in enumerate(sorted_list[:15]):
        y = legend_y + idx * line_h
        svg_parts.append(f'<rect x="{legend_x}" y="{y-12}" width="12" height="12" fill="{color_for(item["language"])}"/>')
        label = f'{item["language"]} ({item["percent"]:.1f}%)'
        svg_parts.append(f'<text x="{legend_x+18}" y="{y-2}" font-size="12" font-family="Verdana">{label}</text>')
    svg_parts.append('</svg>')
    write_file(path, "\n".join(svg_parts))

def update_readme_inplace(readme_path, snippet, start_marker="<!-- LANG_STATS_START -->", end_marker="<!-- LANG_STATS_END -->"):
    try:
        with open(readme_path, "r", encoding="utf-8") as f:
            content = f.read()
    except FileNotFoundError:
        content = ""
    block = f"{start_marker}\n{snippet}\n{end_marker}"
    if start_marker in content and end_marker in content:
        before, rest = content.split(start_marker, 1)
        _, after = rest.split(end_marker, 1)
        new = before + block + after
    else:
        if not content.endswith("\n"):
            content += "\n"
        new = content + "\n" + block + "\n"
    write_file(readme_path, new)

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
    print(f"Scanning {TARGET_OWNER}...")
    try:
        repos = list(list_repos_for_user(TARGET_OWNER))
    except Exception as e:
        print("Failed to list repos:", e)
        sys.exit(1)

    totals, per_lang_repos, repo_count = aggregate_and_examples(TARGET_OWNER, repos)
    sorted_list = compute_percentages(totals)

    # write JSON
    out = {
        "owner": TARGET_OWNER,
        "repo_count": repo_count,
        "total_languages": len(totals),
        "languages": sorted_list
    }
    write_file(OUTPUT_JSON, json.dumps(out, indent=2))
    print("Wrote JSON:", OUTPUT_JSON)

    # badges for top N languages
    os.makedirs(BADGE_DIR, exist_ok=True)
    for item in sorted_list[:TOP_N]:
        lang = item["language"]
        generate_language_badge(lang, item["percent"], os.path.join(BADGE_DIR, f"{slug(lang)}.svg"))

    # pie chart (use top 12 for clarity, rest aggregated)
    pie_list = sorted_list.copy()
    if len(pie_list) > 12:
        others = sum(i["percent"] for i in pie_list[12:])
        pie_list = pie_list[:12]
        pie_list.append({"language": "Other", "percent": others, "bytes": 0})
    generate_pie_svg(pie_list, PIE_PATH)
    print("Wrote pie chart:", PIE_PATH)

    # prepare markdown snippet with table + collapsible details + pie chart
    header = f"### Language usage for `{TARGET_OWNER}`\n\n"
    summary = f"- Repositories scanned: **{repo_count}**\n- Total languages: **{len(totals)}**\n\n"
    table_md = render_markdown_table(sorted_list, top_n=TOP_N)
    # details per language
    details_parts = []
    for item in sorted_list[:TOP_N]:
        lang = item["language"]
        b = item["bytes"]
        p = item["percent"]
        badge_rel = f"{BADGE_DIR}/{slug(lang)}.svg"
        # sample repos (up to 5)
        repos = sorted(per_lang_repos.get(lang, []))
        sample_lines = []
        for owner, rname in repos[:5]:
            url = f"https://github.com/{owner}/{rname}"
            sample_lines.append(f"- [{rname}]({url})")
        if not sample_lines:
            sample_lines = ["- (no repos found)"]
        details = (
            f"<details>\n"
            f"<summary>🔽 {lang} — {p:.2f}% — <img src=\"{badge_rel}\" width=\"90\" alt=\"{lang} badge\"/></summary>\n\n"
            f"- Bytes: **{b:,}**\n"
            f"- Pourcentage: **{p:.2f}%**\n\n"
            f"Repos exemples:\n\n" + "\n".join(sample_lines) + "\n\n</details>\n"
        )
        details_parts.append(details)

    snippet = header + summary + table_md + "\n\n" \
              f"![Répartition]({PIE_PATH})\n\n" + "\n".join(details_parts) + "\n\n" \
              "_Dernière mise à jour automatique toutes les 12 heures._"

    update_readme_inplace(README_PATH, snippet)
    print("Updated README.")

    # commit files
    try:
        changed = git_commit_and_push([README_PATH, OUTPUT_JSON, PIE_PATH] + [os.path.join(BADGE_DIR, f) for f in os.listdir(BADGE_DIR)], 
                                      f"chore: update language stats for {TARGET_OWNER}")
        if changed:
            print("Committed & pushed changes.")
        else:
            print("No changes to push.")
    except Exception as e:
        print("Commit/push failed:", e)
        sys.exit(1)

if __name__ == "__main__":
    main()INCLUDE_FORKS = get_env("INCLUDE_FORKS", "false").lower() == "true"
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
