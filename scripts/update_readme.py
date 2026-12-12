"""Rewrite the generated sections of README.md from the GitHub API.

- ACTIVITY: contribution totals for the last 12 months. Private work only shows
  as one number, the way GitHub's own graph shows it.
- REPOS: my own public repositories (no forks, only ones with a description).
- OSS: pull requests in other people's repositories, merged ones grouped by
  project (biggest first) and the ones still in review.

Needs GITHUB_TOKEN (the Actions token is enough).
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

USER = os.environ.get("PROFILE_USER", "YuranStephan")
README = sys.argv[1] if len(sys.argv) > 1 else "README.md"
BIG_REPO_STARS = 10_000
MAX_REPOS = 6
# Own repos that should never be listed, even with a description.
HIDE_REPOS = {USER.lower()}
# Shorter name / English description for repos whose own ones don't fit the table.
REPO_OVERRIDES = {
    "Web-Application-for-Restaurant-Management-with-Intelligent-Recommendation": (
        "restaurant-management",
        "Web app for restaurant orders and stock, with machine learning dish recommendations",
    ),
}

SEARCH_QUERY = """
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

PROFILE_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar { totalContributions }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes {
        name url description stargazerCount pushedAt isArchived
        primaryLanguage { name }
      }
    }
  }
}
"""


def graphql(query, variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"bearer {os.environ['GITHUB_TOKEN']}",
            "User-Agent": "profile-readme",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    if "errors" in data:
        sys.exit(f"GitHub API error: {data['errors']}")
    return data["data"]


def search(q):
    out, after = [], None
    while True:
        page = graphql(SEARCH_QUERY, {"q": q, "after": after})["search"]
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


def short(n):
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def md(text):
    for a, b in (("\\", "\\\\"), ("[", "\\["), ("]", "\\]"), ("|", "\\|"), ("<", "&lt;"), (">", "&gt;")):
        text = text.replace(a, b)
    return text


def badge(label, value, color):
    url_label = urllib.parse.quote(label.replace("-", "--"), safe="")
    return f"![{label}: {value}](https://img.shields.io/badge/{url_label}-{value}-{color}?style=flat-square)"


def render_activity(c):
    items = [
        ("contributions", c["contributionCalendar"]["totalContributions"], "216e39"),
        ("commits", c["totalCommitContributions"], "2ea44f"),
        ("pull requests", c["totalPullRequestContributions"], "0969da"),
        ("reviews", c["totalPullRequestReviewContributions"], "8250df"),
        ("issues", c["totalIssueContributions"], "bf8700"),
        ("private contributions", c["restrictedContributionsCount"], "57606a"),
    ]
    return "Last 12 months: " + " ".join(badge(k, v, col) for k, v, col in items if v)


def render_repos(nodes):
    repos = [
        r for r in nodes
        if r["description"] and not r["isArchived"] and r["name"].lower() not in HIDE_REPOS
    ]
    # Starred ones first, then the most recently worked on.
    repos.sort(key=lambda r: r["pushedAt"], reverse=True)
    repos.sort(key=lambda r: r["stargazerCount"], reverse=True)
    lines = ["| Project | What it is | Language |", "|---|---|---|"]
    for r in repos[:MAX_REPOS]:
        shown, desc = REPO_OVERRIDES.get(r["name"], (r["name"], r["description"]))
        name = f"[{md(shown)}]({r['url']})"
        if r["stargazerCount"]:
            name += f" ⭐ {short(r['stargazerCount'])}"
        desc = md(desc.strip())
        if len(desc) > 95:
            desc = desc[:92].rsplit(" ", 1)[0] + "…"
        lang = (r["primaryLanguage"] or {}).get("name", "")
        lines.append(f"| {name} | {desc} | {lang} |")
    return "\n".join(lines)


def render_oss(merged, in_review):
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
        lines.append(f"| [{r['nameWithOwner']}]({r['url']}) | ⭐ {short(r['stargazerCount'])} | {len(ps)} |")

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
    lines += ["", f"<sub>Last updated {today}</sub>"]
    return "\n".join(lines)


def replace_block(text, name, body):
    start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
    pattern = re.compile(re.escape(start) + ".*?" + re.escape(end), re.S)
    if not pattern.search(text):
        sys.exit(f"{README} has no {start} ... {end} block")
    return pattern.sub(lambda _: f"{start}\n{body}\n{end}", text)


def main():
    profile = graphql(PROFILE_QUERY, {"login": USER})["user"]
    merged = external(search(f"is:pr is:merged author:{USER} -user:{USER} sort:updated-desc"))
    in_review = external(search(f"is:pr is:open author:{USER} -user:{USER} sort:created-desc"))

    with open(README, encoding="utf-8") as f:
        text = f.read()
    new = replace_block(text, "ACTIVITY", render_activity(profile["contributionsCollection"]))
    new = replace_block(new, "REPOS", render_repos(profile["repositories"]["nodes"]))
    new = replace_block(new, "OSS", render_oss(merged, in_review))

    # Only the date changed: leave the file alone so there is no daily commit.
    strip = lambda s: re.sub(r"Last updated \d{4}-\d{2}-\d{2}", "", s)
    if strip(new) == strip(text):
        print("no change")
        return
    with open(README, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    print(f"updated: {len(merged)} merged, {len(in_review)} in review")


if __name__ == "__main__":
    main()
