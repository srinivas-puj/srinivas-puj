"""Refresh the open-source contribution cards in README.md from public PRs."""

import base64
import json
import os
import pathlib
import re
import urllib.parse
import urllib.request
from html import escape

USER = "srinivas-puj"
ROOT = pathlib.Path(__file__).resolve().parent.parent
CARDS = ROOT / "assets" / "contributions"
LOGOS = ROOT / ".github" / "contribution-logos"
README = ROOT / "README.md"
START = "<!-- contributions:start -->"
END = "<!-- contributions:end -->"

# Display names, also used to order projects with equal counts.
# Projects not listed here use their repository name.
NAMES = {
    "rizinorg/cutter": "Rizin Cutter",
    "rizinorg/rizin": "Rizin",
    "vivisect/vivisect": "Vivisect",
    "honeynet/EventHorizon": "Honeynet",
}
# Owners without a real logo: show the GitHub mark.
NO_LOGO = {"vivisect"}

GITHUB_MARK = (
    '<path class="empty" transform="translate(10 8) scale(1.875)" d="M8 0C3.58 0 0 3.58 0 8c0 '
    "3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94"
    "-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33"
    ".66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08"
    "-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12"
    ".51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2"
    ' 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z"/>'
)
STYLE = (
    ".surface{fill:#f6f8fa;stroke:#d8dee4}.title{fill:#1f2328}.merged{fill:#1a6349}"
    ".open{fill:#544180}.empty{fill:#59636e}@media (prefers-color-scheme:dark){"
    ".surface{fill:#161b22;stroke:#30363d}.title{fill:#e6edf3}.merged{fill:#7ee2ba}"
    ".open{fill:#c5b1ff}.empty{fill:#a0aab5}}"
)


def fetch(url, token=None):
    headers = {"User-Agent": "profile-contributions"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read()


def count_prs():
    """Return {repo: [merged, under review]}, leaving out the user's own repos."""
    query = f"is:pr is:public author:{USER} -user:{USER}"
    counts, seen, page = {}, 0, 1
    while True:
        params = urllib.parse.urlencode(
            {"q": query, "per_page": 100, "page": page, "sort": "created", "order": "asc"}
        )
        data = json.loads(
            fetch(f"https://api.github.com/search/issues?{params}", os.environ.get("GITHUB_TOKEN"))
        )
        if data["incomplete_results"]:
            raise SystemExit("GitHub returned incomplete results; keeping the current cards")
        for pr in data["items"]:
            repo = pr["repository_url"].split("/repos/", 1)[1]
            merged = pr["pull_request"].get("merged_at") is not None
            review = pr["state"] == "open" and not pr.get("draft")
            if merged or review:
                counts.setdefault(repo, [0, 0])[0 if merged else 1] += 1
        seen += len(data["items"])
        if not data["items"] or seen >= min(data["total_count"], 1000):
            break
        page += 1
    if not counts:
        raise SystemExit("No pull requests found; keeping the current cards")
    return counts


def logo(repo):
    owner = repo.split("/")[0]
    if owner in NO_LOGO:
        return GITHUB_MARK
    slug = repo.replace("/", "--")
    for name in (f"{slug}.svg", f"{slug}.png", f"{owner}.svg", f"{owner}.png"):
        if (LOGOS / name).exists():
            path = LOGOS / name
            break
    else:
        path = LOGOS / f"{owner}.png"
        try:
            image = fetch(f"https://github.com/{owner}.png?size=96")
        except OSError:
            return GITHUB_MARK
        path.write_bytes(image)
    data = path.read_bytes()
    if path.suffix == ".svg":
        mime = "image/svg+xml"
    else:
        mime = "image/jpeg" if data.startswith(b"\xff\xd8") else "image/png"
    encoded = base64.b64encode(data).decode()
    return f'<image x="10" y="8" width="30" height="30" href="data:{mime};base64,{encoded}"/>'


def card(repo, name, merged, review):
    short = name if len(name) <= 19 else name[:18] + "…"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="196" height="66" viewBox="0 0 196 66">
<title>{escape(name)}: {merged} merged, {review} under review</title>
<style>{STYLE}</style>
<rect class="surface" x=".5" y=".5" width="195" height="65" rx="10"/>
{logo(repo)}
<g font-family="Arial, Helvetica, sans-serif" font-weight="600">
<text class="title" x="49" y="28" font-size="13">{escape(short)}</text>
<text class="{'merged' if merged else 'empty'}" x="12" y="55" font-size="11">Merged {merged}</text>
<text class="{'open' if review else 'empty'}" x="98" y="55" font-size="11">Under review {review}</text>
</g>
</svg>
"""


def main():
    readme = README.read_text(encoding="utf-8")
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise SystemExit("README.md must contain the contribution markers exactly once")

    known = list(NAMES)
    projects = sorted(
        count_prs().items(),
        key=lambda p: (-p[1][0], -p[1][1], known.index(p[0]) if p[0] in NAMES else len(known), p[0]),
    )
    CARDS.mkdir(parents=True, exist_ok=True)
    LOGOS.mkdir(parents=True, exist_ok=True)
    links, files = [], set()
    for repo, (merged, review) in projects:
        name = NAMES.get(repo, repo.split("/")[1])
        file = repo.replace("/", "--") + ".svg"
        (CARDS / file).write_text(card(repo, name, merged, review), encoding="utf-8")
        files.add(file)
        links.append(
            f'<a href="https://github.com/{repo}/pulls?q=is%3Apr+author%3A{USER}">'
            f'<img src="assets/contributions/{file}" width="196" '
            f'alt="{escape(name)}: {merged} merged, {review} under review" /></a>'
        )
        print(f"{repo}: {merged} merged, {review} under review")
    for old in CARDS.glob("*.svg"):
        if old.name not in files:
            old.unlink()

    block = "\n".join([START, "<p>", *links, "</p>", END])
    pattern = re.escape(START) + ".*?" + re.escape(END)
    README.write_text(re.sub(pattern, lambda _: block, readme, flags=re.S), encoding="utf-8")


if __name__ == "__main__":
    main()
