"""Rewrite the open source section of README.md from the GitHub API.

Lists the pull requests USER opened in other people's repositories: merged ones
grouped by project (biggest first) and the ones still in review.
Needs GITHUB_TOKEN (the Actions token is enough, only public data is read).
"""

import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

USER = os.environ.get("PROFILE_USER", "YuranStephan")
README = sys.argv[1] if len(sys.argv) > 1 else "README.md"
START, END = "<!-- OSS:START -->", "<!-- OSS:END -->"
BIG_REPO_STARS = 10_000

QUERY = """
query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        title number url createdAt mergedAt
        repository { nameWithOwner url stargazerCount isPrivate owner { login } }
      }
    }
  }
}
"""


def search(q):
    token = os.environ["GITHUB_TOKEN"]
    out, after = [], None
    while True:
        body = json.dumps({"query": QUERY, "variables": {"q": q, "after": after}}).encode()
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=body,
            headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        if "errors" in data:
            sys.exit(f"GitHub API error: {data['errors']}")
        page = data["data"]["search"]
        out += [n for n in page["nodes"] if n]
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


def external(prs):
    return [
        p for p in prs
        if p["repository"]["owner"]["login"].lower() != USER.lower()
        and not p["repository"]["isPrivate"]
    ]


def stars(n):
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def md(text):
    for a, b in (("\\", "\\\\"), ("[", "\\["), ("]", "\\]"), ("|", "\\|"), ("<", "&lt;"), (">", "&gt;")):
        text = text.replace(a, b)
    return text


def badge(label, value, color):
    url_label = label.replace(" ", "%20")
    return f"![{label}: {value}](https://img.shields.io/badge/{url_label}-{value}-{color}?style=flat-square)"


def render(merged, in_review):
    by_repo = defaultdict(list)
    for p in merged:
        by_repo[p["repository"]["nameWithOwner"]].append(p)
    repos = sorted(
        by_repo.values(),
        key=lambda ps: (-ps[0]["repository"]["stargazerCount"], -len(ps)),
    )
    big = sum(len(ps) for ps in repos if ps[0]["repository"]["stargazerCount"] >= BIG_REPO_STARS)

    lines = [
        " ".join([
            badge("merged PRs", len(merged), "2ea44f"),
            badge("projects", len(repos), "0969da"),
            badge("in 10k+ star repos", big, "8250df"),
            badge("in review", len(in_review), "bf8700"),
        ]),
        "",
        "| Project | Stars | Merged |",
        "|---|---:|---:|",
    ]
    for ps in repos:
        r = ps[0]["repository"]
        lines.append(f"| [{r['nameWithOwner']}]({r['url']}) | ⭐ {stars(r['stargazerCount'])} | {len(ps)} |")

    for ps in repos:
        r = ps[0]["repository"]
        ps = sorted(ps, key=lambda p: p["mergedAt"], reverse=True)
        lines += ["", "<details>", f"<summary><b>{r['nameWithOwner']}</b> · {len(ps)} merged</summary>", ""]
        for p in ps:
            lines.append(f"- [{md(p['title'])}]({p['url']}) · {p['mergedAt'][:10]}")
        lines += ["", "</details>"]

    if in_review:
        lines += ["", "**In review now**", ""]
        for p in sorted(in_review, key=lambda p: p["createdAt"], reverse=True):
            r = p["repository"]
            lines.append(f"- [{md(p['title'])}]({p['url']}) in [{r['nameWithOwner']}]({r['url']})")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines += ["", f"<sub>Updated automatically every day · last run {today}</sub>"]
    return "\n".join(lines)


def main():
    merged = external(search(f"is:pr is:merged author:{USER} -user:{USER} sort:updated-desc"))
    in_review = external(search(f"is:pr is:open author:{USER} -user:{USER} sort:created-desc"))

    with open(README, encoding="utf-8") as f:
        text = f.read()
    pattern = re.compile(re.escape(START) + ".*?" + re.escape(END), re.S)
    if not pattern.search(text):
        sys.exit(f"{README} has no {START} ... {END} block")
    block = f"{START}\n{render(merged, in_review)}\n{END}"
    new = pattern.sub(lambda _: block, text)

    # Only the date changed: leave the file alone so there is no daily commit.
    strip = lambda s: re.sub(r"last run \d{4}-\d{2}-\d{2}", "", s)
    if strip(new) == strip(text):
        print("no change")
        return
    with open(README, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    print(f"updated: {len(merged)} merged, {len(in_review)} in review")


if __name__ == "__main__":
    main()
