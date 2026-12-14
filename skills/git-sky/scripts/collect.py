"""Coleta das contribuições de uma org via `gh` e montagem do `dados.json`.

Nomes de repo, títulos e colegas existem só em memória aqui dentro; o retorno
de `collect` nunca os inclui.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aggregate
import persona
from ghcli import Gh, GhError, SsoRequired

VERSION = "0.1.0"
MAX_PAGES = 50  # trava de segurança contra paginação infinita

VIEWER_QUERY = """query {
  viewer { login name avatarUrl
    organizations(first:100) { nodes { id login name avatarUrl } } }
}"""

COLLECTION_QUERY = """query($id: ID!, $from: DateTime!, $to: DateTime!) {
  viewer { contributionsCollection(organizationID: $id, from: $from, to: $to) {
    totalCommitContributions totalIssueContributions
    totalPullRequestReviewContributions totalRepositoriesWithContributedCommits
    contributionCalendar { weeks { contributionDays { date contributionCount } } }
    commitContributionsByRepository(maxRepositories:100) {
      repository { nameWithOwner primaryLanguage { name } }
      contributions(first:1, orderBy:{field:OCCURRED_AT, direction:ASC}) { totalCount nodes { occurredAt } }
    }
  } }
}"""

PRS_QUERY = """query($id: ID!, $from: DateTime!, $to: DateTime!, $after: String) {
  viewer { contributionsCollection(organizationID: $id, from: $from, to: $to) {
    pullRequestContributions(first:100, after:$after) {
      pageInfo { hasNextPage endCursor }
      nodes { pullRequest { merged additions deletions } }
    }
  } }
}"""

REVIEWS_QUERY = """query($id: ID!, $from: DateTime!, $to: DateTime!, $after: String) {
  viewer { contributionsCollection(organizationID: $id, from: $from, to: $to) {
    pullRequestReviewContributions(first:100, after:$after) {
      pageInfo { hasNextPage endCursor }
      nodes { pullRequest { id } }
    }
  } }
}"""


class OrgNotFound(Exception):
    pass


def _range(win: Dict[str, Any]) -> Dict[str, str]:
    return {"from": win["from"] + "T00:00:00Z", "to": win["to"] + "T23:59:59Z"}


def _viewer(gh: Gh) -> Dict[str, Any]:
    return gh.graphql(VIEWER_QUERY, {}).get("viewer") or {}


def list_orgs(gh: Gh, year: int, now: datetime) -> List[Dict[str, Any]]:
    """Orgs do viewer com contribuições na janela, ordenadas por contribuições desc."""
    win = aggregate.window(year, now)
    nodes = (_viewer(gh).get("organizations") or {}).get("nodes") or []
    if not nodes:
        return []
    fields = " ".join(
        "o%d: contributionsCollection(organizationID: %s, from: $from, to: $to)"
        " { contributionCalendar { totalContributions } }" % (i, json.dumps(n["id"]))
        for i, n in enumerate(nodes)
    )
    query = "query($from: DateTime!, $to: DateTime!) { viewer { %s } }" % fields
    data = (gh.graphql(query, _range(win)).get("viewer")) or {}
    orgs = []
    for i, n in enumerate(nodes):
        cal = ((data.get("o%d" % i) or {}).get("contributionCalendar")) or {}
        orgs.append({
            "login": n["login"],
            "name": n.get("name"),
            "id": n["id"],
            "contributions": cal.get("totalContributions", 0) or 0,
        })
    return sorted(orgs, key=lambda o: (-o["contributions"], o["login"]))


def _paginate(gh: Gh, query: str, base: Dict[str, Any], field: str) -> List[Dict[str, Any]]:
    nodes: List[Dict[str, Any]] = []
    after: Optional[str] = None
    for _ in range(MAX_PAGES):
        variables = dict(base)
        if after is not None:
            variables["after"] = after
        conn = ((gh.graphql(query, variables).get("viewer") or {})
                .get("contributionsCollection") or {}).get(field) or {}
        nodes.extend(conn.get("nodes") or [])
        info = conn.get("pageInfo") or {}
        after = info.get("endCursor")
        if not info.get("hasNextPage") or not after:
            break
    return nodes


def _is_skippable(err: GhError) -> bool:
    return re.search(r"HTTP (404|409)\b|repository is empty", str(err), re.IGNORECASE) is not None


def _commit_timestamps(gh: Gh, login: str, repos: List[str], win: Dict[str, Any]) -> List[str]:
    since, until = _range(win)["from"], _range(win)["to"]
    stamps: List[str] = []
    for name in repos:
        path = "repos/%s/commits?author=%s&since=%s&until=%s&per_page=100" % (name, login, since, until)
        try:
            items = gh.rest_paginated(path)
        except SsoRequired:
            raise
        except GhError as err:
            if _is_skippable(err):
                continue  # repo vazio/removido/sem acesso: segue sem ele
            raise
        for item in items:
            date = (((item.get("commit") or {}).get("author")) or {}).get("date")
            if date:
                stamps.append(date)
    return stamps


def collect(gh: Gh, org_login: str, year: int, tz: str, now: datetime,
            hide_org: bool = False) -> Dict[str, Any]:
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("fuso inválido: %s" % tz)
    win = aggregate.window(year, now)

    viewer = _viewer(gh)
    org = next((n for n in (viewer.get("organizations") or {}).get("nodes") or []
                if n.get("login", "").lower() == org_login.lower()), None)
    if org is None:
        raise OrgNotFound(org_login)

    base = dict(_range(win))
    base["id"] = org["id"]
    cc = ((gh.graphql(COLLECTION_QUERY, base).get("viewer") or {})
          .get("contributionsCollection")) or {}

    weeks = ((cc.get("contributionCalendar") or {}).get("weeks")) or []
    days = [{"date": d["date"], "count": d["contributionCount"]}
            for w in weeks for d in w.get("contributionDays") or []]
    calendar = aggregate.calendar_stats(days, win["to"])

    prs = [n["pullRequest"] for n in _paginate(gh, PRS_QUERY, base, "pullRequestContributions")
           if n.get("pullRequest")]
    pr = aggregate.pr_stats(prs)
    review_ids = [n["pullRequest"]["id"]
                  for n in _paginate(gh, REVIEWS_QUERY, base, "pullRequestReviewContributions")
                  if n.get("pullRequest")]

    by_repo = cc.get("commitContributionsByRepository") or []
    repo_names: List[str] = []
    repo_commits: List[Dict[str, Any]] = []
    first_dates: List[str] = []
    for item in by_repo:
        repo = item.get("repository") or {}
        contribs = item.get("contributions") or {}
        repo_names.append(repo["nameWithOwner"])
        repo_commits.append({
            "language": (repo.get("primaryLanguage") or {}).get("name"),
            "commits": contribs.get("totalCount", 0) or 0,
        })
        first_dates.extend(n["occurredAt"] for n in contribs.get("nodes") or [] if n.get("occurredAt"))

    timestamps = _commit_timestamps(gh, viewer["login"], repo_names, win)
    clock = aggregate.clock(timestamps, tz)

    totals = {
        "commits": cc.get("totalCommitContributions", 0) or 0,
        "prs_opened": pr["prs_opened"],
        "prs_merged": pr["prs_merged"],
        "merge_rate": pr["merge_rate"],
        "prs_reviewed": aggregate.distinct_reviewed(review_ids),
        "reviews": cc.get("totalPullRequestReviewContributions", 0) or 0,
        "issues": cc.get("totalIssueContributions", 0) or 0,
        "repos": cc.get("totalRepositoriesWithContributedCommits", 0) or 0,
        "lines_added": pr["lines_added"],
        "lines_deleted": pr["lines_deleted"],
        "contributions": sum(d["count"] for d in calendar["days"]),
    }

    limits = [
        "commits contam só a branch padrão; squash merge conta 1",
        "linguagens vêm dos repos onde você commitou, não do código que você escreveu",
    ]
    if len(by_repo) >= 100:
        limits.append("até 100 repos")

    return {
        "version": VERSION,
        "year": year,
        "tz": tz,
        "window": win,
        "person": {"login": viewer["login"], "name": viewer.get("name"),
                   "avatar_url": viewer.get("avatarUrl")},
        "org": None if hide_org else {"login": org["login"], "name": org.get("name"),
                                      "avatar_url": org.get("avatarUrl")},
        "totals": totals,
        "calendar": calendar,
        "first_commit": aggregate.first_commit(first_dates),
        "languages": aggregate.languages(repo_commits),
        "clock": clock,
        "persona": persona.pick(totals, calendar, clock),
        "limits": limits,
    }
