"""Refresh selected public repository activity without third-party services."""

import json
import re
import sys
import time
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
OWNER = "Mantillnow"
PROJECTS = {
    "smart-notes": "Smart Notes",
    "sudoku": "Sudoku",
    "tic-tac-toe": "Tic-tac-toe",
}
FEATURED = {"smart-notes"}
START = "<!-- activity:start -->"
END = "<!-- activity:end -->"


def api_get(path):
    request = Request(
        f"https://api.github.com{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10",
            "User-Agent": "Mantillnow-profile-activity",
        },
    )
    for attempt in range(2):
        try:
            with urlopen(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as error:
            if attempt or error.code not in {500, 502, 503, 504}:
                raise
        except (URLError, TimeoutError):
            if attempt:
                raise
        time.sleep(2)


def public_projects():
    for page in range(1, 11):
        batch = api_get(f"/users/{OWNER}/repos?type=owner&per_page=100&page={page}")
        for repo in batch:
            key = repo["name"].lower()
            if key in PROJECTS and not (repo["private"] or repo["fork"] or repo["archived"]):
                yield key, repo
        if len(batch) < 100:
            return
    raise ValueError("Public repository scan exceeded ten pages")


def collect_activity():
    updates, releases, milestones = [], [], []
    for key, repo in public_projects():
        label = PROJECTS[key]
        name = quote(repo["name"], safe="")
        path = f"/repos/{OWNER}/{name}"
        url = f"https://github.com/{OWNER}/{name}"
        if repo["pushed_at"]:
            moment = datetime.fromisoformat(repo["pushed_at"])
            updates.append((moment, label, url))

        if key not in FEATURED:
            continue
        published = api_get(f"{path}/releases?per_page=30")
        for release in published:
            if not release["draft"] and release["published_at"]:
                moment = datetime.fromisoformat(release["published_at"])
                tag = quote(release["tag_name"], safe="")
                releases.append((moment, label, release["tag_name"], f"{url}/releases/tag/{tag}"))
        if repo["has_issues"]:
            opened = api_get(f"{path}/milestones?state=open&sort=due_on&direction=asc&per_page=5")
            for item in opened:
                due = datetime.fromisoformat(item["due_on"]) if item["due_on"] else None
                target = f"{url}/milestone/{int(item['number'])}"
                milestones.append((label, item["title"], due, target))

    return (
        sorted(updates, reverse=True),
        sorted(releases, reverse=True)[:3],
        milestones,
    )


def date_label(moment):
    return f"{moment:%b} {moment.day}, {moment.year}"


def markdown_label(label):
    label = " ".join(label.split())
    label = escape(label, quote=False)
    return re.sub(r"([\\`*_\[\]~])", r"\\\1", label)


def render_markdown(updates, releases, milestones):
    if updates:
        lines = [
            "![Latest pushes to selected public repositories](assets/engineering-activity.svg)",
            "",
            "<details>",
            "<summary>Repository links and update dates</summary>",
            "",
        ]
        lines.extend(f"- [{label}]({url}) · {date_label(moment)}" for moment, label, url in updates)
        lines.extend(["", "</details>"])
    else:
        lines = ["No pushes are available for the selected public repositories."]
    if releases:
        lines.extend(["", "### Latest published releases", ""])
        for moment, label, tag, url in releases:
            lines.append(f"- [{label} {markdown_label(tag)}]({url}) · {date_label(moment)}")
    if milestones:
        lines.extend(["", "### Open project milestones", ""])
        for label, title, due, url in milestones:
            deadline = f" · due {date_label(due)}" if due else ""
            lines.append(f"- {label} · [{markdown_label(title)}]({url}){deadline}")
    return "\n".join(lines)


def render_svg(updates):
    height = 112 + 55 * max(len(updates), 1)
    rows = []
    for i, (moment, label, _) in enumerate(updates):
        y = 112 + i * 55
        rows.append(
            f'    <circle cx="42" cy="{y - 7}" r="5" fill="#82baff"/>\n'
            f'    <text x="66" y="{y}" fill="#f2f6fc">{escape(label)}</text>\n'
            f'    <text x="646" y="{y}" text-anchor="end" fill="#bed2ec">{date_label(moment)}</text>'
        )
    if not rows:
        rows.append('    <text x="34" y="112" fill="#bed2ec">No selected public repository updates.</text>')
    body = "\n".join(rows)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="680" height="{height}" viewBox="0 0 680 {height}" role="img" aria-labelledby="title description">
  <title id="title">Repository activity</title>
  <desc id="description">Most recent push dates for selected public repositories. Text and repository links are available below the image.</desc>
  <rect x="1" y="1" width="678" height="{height - 2}" rx="13" fill="#111821" stroke="#40516a"/>
  <g font-family="system-ui, 'Segoe UI', Arial, sans-serif" font-size="26">
    <text x="34" y="47" font-weight="650" fill="#a7cdff">Latest repository pushes</text>
    <path d="M34 66H646" stroke="#40516a"/>
{body}
  </g>
</svg>
"""


def replace_activity(readme, activity):
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise ValueError("README must contain one pair of activity markers")
    before, middle = readme.split(START)
    if END not in middle:
        raise ValueError("README activity markers are out of order")
    _, after = middle.split(END)
    return f"{before}{START}\n{activity}\n{END}{after}"


def write_if_changed(path, content):
    encoded = content.encode("utf-8")
    if not path.exists() or path.read_bytes() != encoded:
        path.write_bytes(encoded)


def main():
    readme = ROOT / "README.md"
    try:
        current = readme.read_text(encoding="utf-8")
        updates, releases, milestones = collect_activity()
        updated = replace_activity(current, render_markdown(updates, releases, milestones))
        svg = render_svg(updates)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Activity refresh stopped before writing generated content: {error}", file=sys.stderr)
        return 1

    write_if_changed(ROOT / "assets" / "engineering-activity.svg", svg)
    write_if_changed(readme, updated)
    return 0


if __name__ == "__main__":
    sys.exit(main())
