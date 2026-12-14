"""Coleta das contribuições de uma org via busca do GitHub (`gh`) e montagem do `dados.json`.

Fonte: API de busca (GraphQL `search` para PRs, reviews e issues; REST `search/commits`
para commits). O `contributionsCollection` não serve: contribuições em repos privados da
org viram `restrictedContributionsCount`, sem org, e somem do filtro por organização.

Nomes de repo, títulos e colegas existem só em memória aqui dentro; o retorno de
`collect` nunca os inclui, e o progresso em stderr só mostra contadores.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import aggregate
import persona
from ghcli import Gh, GhError, RateLimited, SsoRequired

VERSION = "0.2.0"

SEARCH_CAP = 1000       # a busca devolve no máximo 1.000 resultados por consulta
PAGE = 100
REST_GAP = 2.1          # busca REST: 30 req/min -> espaçar as chamadas
RATE_RETRIES = 3        # novas tentativas após limite de busca
RATE_WAIT = 60.0        # espera base; cresce a cada tentativa (60, 120, 180 s)
INCOMPLETE_RETRIES = 2  # página com `incomplete_results` é pedida de novo
TRANSIENT_RETRIES = 3   # HTTP 5xx/timeout da busca (consultas pesadas estouram o tempo)
TRANSIENT_WAIT = 3.0    # espera base entre tentativas transitórias (3, 6, 9 s)
MIN_PAGE = 25           # na busca GraphQL, cada 502 reduz a página à metade até este piso

LIMIT_CAP = "busca limitada a 1.000 itens em algum dia"
LIMIT_INCOMPLETE = "a busca do GitHub pode ter deixado alguns commits de fora"
LIMITS = [
    "commits vêm da busca do GitHub, que indexa só a branch padrão de cada repo",
    "o calendário soma commits, PRs e issues; reviews não têm data",
    "linguagens vêm dos repos onde você commitou, não do código que você escreveu",
]

VIEWER_QUERY = """query {
  viewer { login name avatarUrl
    organizations(first:100) { nodes { id login name avatarUrl } } }
}"""

_SEARCH = """query($q: String!, $first: Int!, $after: String) {
  search(query: $q, type: ISSUE, first: $first, after: $after) {
    issueCount pageInfo { hasNextPage endCursor }
    nodes { %s }
  }
}"""

PRS_QUERY = _SEARCH % ("... on PullRequest { createdAt merged additions deletions "
                       "repository { id nameWithOwner primaryLanguage { name } } }")
ISSUES_QUERY = _SEARCH % "... on Issue { createdAt }"
# `reviewed-by:@me` sozinho também devolve PRs da própria pessoa
REVIEWS_SEARCH = "reviewed-by:@me -author:@me org:%s type:pr"
REVIEWS_QUERY_TMPL = _SEARCH.replace("%s", "... on PullRequest { id createdAt reviews(author: %s) { totalCount } }")

Sleep = Callable[[float], None]
Clock = Callable[[], float]
Progress = Callable[[str], None]


class OrgNotFound(Exception):
    def __init__(self, login: str = "", sso_hidden: bool = False):
        super().__init__(login)
        self.sso_hidden = sso_hidden  # alguma org SAML veio nula e pode ser a procurada


_TRANSIENT_RE = re.compile(r"HTTP 50[0234]|timed? ?out|timeout|Something went wrong", re.IGNORECASE)


def _is_transient(err: GhError) -> bool:
    return (not isinstance(err, (SsoRequired, RateLimited))
            and _TRANSIENT_RE.search(str(err)) is not None)


def _stderr(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _viewer(gh: Gh) -> Dict[str, Any]:
    # parcial: uma org com SAML não pode derrubar a pessoa nem as outras orgs
    data, errors = gh.graphql_partial(VIEWER_QUERY, {})
    viewer = data.get("viewer")
    if not viewer:
        _raise_for(errors)
        return {}
    viewer = dict(viewer)
    viewer["_sso_hidden"] = any(_is_saml(e) for e in errors)
    return viewer


def _is_saml(err: Dict[str, Any]) -> bool:
    return "SAML" in str(err.get("message", ""))


def _raise_for(errors: List[Dict[str, Any]]) -> None:
    if any(_is_saml(e) for e in errors):
        raise SsoRequired()
    if errors:
        raise GhError("erro GraphQL: %s" % "; ".join(str(e.get("message", e)) for e in errors)[:300])


def _org_nodes(viewer: Dict[str, Any]) -> List[Dict[str, Any]]:
    nodes = (viewer.get("organizations") or {}).get("nodes") or []
    return [n for n in nodes if n and n.get("login")]


# ---------------------------------------------------------------- fatias de datas

def month_slices(start: date, end: date) -> List[Tuple[date, date]]:
    """Meses civis dentro de [start, end], recortados nas pontas."""
    out = []
    cur = start
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        out.append((cur, min(end, nxt - timedelta(days=1))))
        cur = nxt
    return out


def query_slices(win: Dict[str, Any], today: date) -> List[Tuple[date, date]]:
    """Fatias mensais da janela, alargadas em 1 dia em cada ponta (sem sobreposição).

    Os qualificadores de data da busca não têm fuso: o dia a mais de cada lado traz o que
    é do primeiro/último dia local mas cai em outro dia UTC; o filtro da janela local
    descarta o excedente. O fim nunca passa de amanhã.
    """
    start, end = date.fromisoformat(win["from"]), date.fromisoformat(win["to"])
    months = month_slices(start, end)
    one = timedelta(days=1)
    months[0] = (months[0][0] - one, months[0][1])
    months[-1] = (months[-1][0], min(end + one, today + one))
    return months


def _span(a: date, b: date) -> str:
    return "%s..%s" % (a.isoformat(), b.isoformat())


# ---------------------------------------------------------------- busca REST espaçada

class _RestSearch:
    """Chamadas a `search/commits` com espaçamento, retry de limite e de resultado incompleto."""

    def __init__(self, gh: Gh, sleep: Sleep, monotonic: Clock):
        self.gh = gh
        self.sleep = sleep
        self.monotonic = monotonic
        self.last: Optional[float] = None
        self.incomplete = False

    def _space(self) -> None:
        if self.last is not None:
            wait = REST_GAP - (self.monotonic() - self.last)
            if wait > 0:
                self.sleep(wait)
        self.last = self.monotonic()

    def _call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        limited = transient = 0
        while True:
            self._space()
            try:
                return self.gh.rest_get("search/commits", params)
            except RateLimited:
                if limited == RATE_RETRIES:
                    raise
                limited += 1
                _stderr("limite de busca do GitHub: aguardando %d s…" % int(RATE_WAIT * limited))
                self.sleep(RATE_WAIT * limited)
            except GhError as err:
                if not _is_transient(err) or transient == TRANSIENT_RETRIES:
                    raise
                transient += 1
                self.sleep(TRANSIENT_WAIT * transient)

    def page(self, q: str, page: int, per_page: int = PAGE) -> Dict[str, Any]:
        params = {"q": q, "per_page": per_page, "page": page}
        for attempt in range(INCOMPLETE_RETRIES + 1):
            data = self._call(params)
            if not data.get("incomplete_results"):
                return data
        self.incomplete = True
        return data


# ---------------------------------------------------------------- coleta fatiada

Fetch = Callable[..., Tuple[int, List[Dict[str, Any]], bool]]


def _sliced(fetch_all: Fetch, a: date, b: date, flags: Set[str]) -> List[Dict[str, Any]]:
    """Coleta [a, b]; se passar de 1.000 resultados, divide ao meio até caber.

    `fetch_all(a, b, force=False)` devolve (total, itens, completo). Com `completo` False
    o total passou do limite e nada foi coletado; `force=True` coleta os 1.000 que a busca dá.
    """
    total, items, complete = fetch_all(a, b)
    if complete:
        return items
    if a < b:
        mid = a + timedelta(days=(b - a).days // 2)
        return _sliced(fetch_all, a, mid, flags) + _sliced(fetch_all, mid + timedelta(days=1), b, flags)
    flags.add(LIMIT_CAP)  # um dia só com mais de 1.000: fica com os 1.000 que a busca dá
    _, items, _ = fetch_all(a, b, True)
    return items


def _graphql_fetcher(gh: Gh, query: str, base_q: str, sleep: Sleep):
    def page(variables: Dict[str, Any], size: List[int]) -> Dict[str, Any]:
        limited = transient = 0
        while True:
            variables["first"] = size[0]
            try:
                return (gh.graphql(query, variables).get("search")) or {}
            except RateLimited:
                if limited == RATE_RETRIES:
                    raise
                limited += 1
                _stderr("limite de busca do GitHub: aguardando %d s…" % int(RATE_WAIT * limited))
                sleep(RATE_WAIT * limited)
            except GhError as err:
                if not _is_transient(err) or transient == TRANSIENT_RETRIES:
                    raise
                transient += 1
                size[0] = max(MIN_PAGE, size[0] // 2)  # página menor estoura menos o tempo
                sleep(TRANSIENT_WAIT * transient)

    def fetch(a: date, b: date, force: bool = False):
        q = "%s created:%s" % (base_q, _span(a, b))
        nodes: List[Dict[str, Any]] = []
        after: Optional[str] = None
        size = [PAGE]
        total = 0
        for i in range(SEARCH_CAP // MIN_PAGE + 1):
            variables: Dict[str, Any] = {"q": q}
            if after is not None:
                variables["after"] = after
            res = page(variables, size)
            total = res.get("issueCount", 0) or 0
            if i == 0 and total > SEARCH_CAP and not force:
                return total, [], False
            nodes.extend(n for n in res.get("nodes") or [] if n)
            info = res.get("pageInfo") or {}
            after = info.get("endCursor")
            if not info.get("hasNextPage") or not after:
                break
        return total, nodes, True
    return fetch


def _rest_fetcher(rest: _RestSearch, base_q: str):
    def fetch(a: date, b: date, force: bool = False):
        q = "%s author-date:%s" % (base_q, _span(a, b))
        first = rest.page(q, 1)
        total = first.get("total_count", 0) or 0
        if total > SEARCH_CAP and not force:
            return total, [], False
        items = list(first.get("items") or [])
        pages = min(SEARCH_CAP, total) // PAGE + (1 if min(SEARCH_CAP, total) % PAGE else 0)
        for page in range(2, pages + 1):
            got = rest.page(q, page).get("items") or []
            if not got:
                break
            items.extend(got)
        return total, items, True
    return fetch


def _by_month(label: str, months: List[Tuple[date, date]], fetch: Fetch, flags: Set[str],
              progress: Progress) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, (a, b) in enumerate(months, 1):
        progress("coletando %s: mês %d/%d…" % (label, i, len(months)))
        out.extend(_sliced(fetch, a, b, flags))
    return out


def _local_day(ts: str, zone) -> str:
    return aggregate._parse_utc(ts).astimezone(zone).date().isoformat()


def _repo_languages(gh: Gh, ids: List[str]) -> Dict[str, Optional[str]]:
    """primaryLanguage por node id de repo, em lotes de 100. Repos inacessíveis ficam sem linguagem."""
    langs: Dict[str, Optional[str]] = {}
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        query = ("query { nodes(ids: %s) { ... on Repository { id primaryLanguage { name } } } }"
                 % json.dumps(batch))
        data, errors = gh.graphql_partial(query, {})
        nodes = data.get("nodes")
        if nodes is None:
            _raise_for(errors)
            nodes = []
        for rid, node in zip(batch, nodes):
            langs[rid] = ((node or {}).get("primaryLanguage") or {}).get("name")
    return langs


# ---------------------------------------------------------------- listagem de orgs

def list_orgs(gh: Gh, year: int, now: datetime, sleep: Sleep = time.sleep,
              monotonic: Clock = time.monotonic) -> List[Dict[str, Any]]:
    """Orgs do viewer com contribuições na janela, ordenadas por contribuições desc."""
    return list_orgs_ex(gh, year, now, sleep, monotonic)[0]


def list_orgs_ex(gh: Gh, year: int, now: datetime, sleep: Sleep = time.sleep,
                 monotonic: Clock = time.monotonic):
    """Como `list_orgs`, mas devolve também `sso_hidden`: True se alguma org SAML
    veio nula na consulta do viewer e por isso nem aparece na lista.

    Contribuições na listagem = PRs autorados (busca GraphQL) + commits (busca REST).
    """
    win = aggregate.window(year, now)
    span = "%s..%s" % (win["from"], win["to"])
    viewer = _viewer(gh)
    sso_hidden = bool(viewer.get("_sso_hidden"))
    nodes = _org_nodes(viewer)
    if not nodes:
        return [], sso_hidden
    fields = " ".join(
        "o%d: search(query: %s, type: ISSUE, first: 1) { issueCount }"
        % (i, json.dumps("author:@me org:%s type:pr created:%s" % (n["login"], span)))
        for i, n in enumerate(nodes)
    )
    data, errors = gh.graphql_partial("query { %s }" % fields, {})
    sso: Set[str] = set()
    for e in errors:
        path = [str(x) for x in (e.get("path") or [])]
        alias = next((x for x in path if re.fullmatch(r"o\d+", x)), None)
        if _is_saml(e) and alias is not None:
            sso.add(alias)
        elif _is_saml(e) and data:
            sso.update("o%d" % i for i in range(len(nodes)) if data.get("o%d" % i) is None)
        else:
            _raise_for([e])
    rest = _RestSearch(gh, sleep, monotonic)
    orgs = []
    _stderr("contando contribuições em %d org(s)…" % len(nodes))
    for i, n in enumerate(nodes):
        alias = "o%d" % i
        flagged = alias in sso
        prs = commits = 0
        if not flagged:
            prs = ((data.get(alias) or {}).get("issueCount", 0)) or 0
            try:
                res = rest.page("author:%s org:%s author-date:%s" % (viewer["login"], n["login"], span), 1, 1)
                commits = res.get("total_count", 0) or 0
            except SsoRequired:
                flagged = True
                prs = 0
        orgs.append({
            "login": n["login"],
            "name": n.get("name"),
            "id": n["id"],
            "contributions": 0 if flagged else prs + commits,
            "sso_required": flagged,
        })
    return sorted(orgs, key=lambda o: (-o["contributions"], o["login"])), sso_hidden


# ---------------------------------------------------------------- coleta

def collect(gh: Gh, org_login: str, year: int, tz: str, now: datetime,
            hide_org: bool = False, sleep: Sleep = time.sleep,
            monotonic: Clock = time.monotonic,
            progress: Optional[Progress] = None) -> Dict[str, Any]:
    zone = aggregate.get_zone(tz)
    win = aggregate.window(year, now)
    progress = progress or _stderr

    viewer = _viewer(gh)
    org = next((n for n in _org_nodes(viewer)
                if n.get("login", "").lower() == org_login.lower()), None)
    if org is None:
        raise OrgNotFound(org_login, bool(viewer.get("_sso_hidden")))
    login, org_q = viewer["login"], org["login"]

    months = query_slices(win, now.date())
    flags: Set[str] = set()

    # PRs autorados
    start, end = date.fromisoformat(win["from"]), date.fromisoformat(win["to"])

    def in_window(ts: Optional[str]) -> bool:
        # os qualificadores da busca não têm fuso: descarta o que cai fora da janela local
        return bool(ts) and win["from"] <= _local_day(str(ts), zone) <= win["to"]

    prs = _by_month("PRs", months, _graphql_fetcher(
        gh, PRS_QUERY, "author:@me org:%s type:pr" % org_q, sleep), flags, progress)
    prs = [p for p in prs if in_window(p.get("createdAt"))]
    pr = aggregate.pr_stats([{"merged": bool(p.get("merged")), "additions": p.get("additions") or 0,
                              "deletions": p.get("deletions") or 0} for p in prs])

    # PRs revisados (reviews sem data confiável: fora do calendário)
    reviews_query = REVIEWS_QUERY_TMPL % json.dumps(login)
    reviewed = _by_month("reviews", months, _graphql_fetcher(
        gh, reviews_query, REVIEWS_SEARCH % org_q, sleep), flags, progress)
    review_counts: Dict[str, int] = {}
    for n in reviewed:
        if n.get("id") and in_window(n.get("createdAt")):
            review_counts[n["id"]] = ((n.get("reviews") or {}).get("totalCount", 0)) or 0

    # issues
    issues = _by_month("issues", months, _graphql_fetcher(
        gh, ISSUES_QUERY, "author:@me org:%s type:issue" % org_q, sleep), flags, progress)

    issues = [i for i in issues if in_window(i.get("createdAt"))]

    # commits (REST, espaçado), dedupe por sha
    rest = _RestSearch(gh, sleep, monotonic)
    raw_commits = _by_month("commits", months, _rest_fetcher(
        rest, "author:%s org:%s" % (login, org_q)), flags, progress)
    if rest.incomplete:
        flags.add(LIMIT_INCOMPLETE)
    commits: Dict[str, Dict[str, Any]] = {}
    for c in raw_commits:
        sha = c.get("sha")
        when = (((c.get("commit") or {}).get("author")) or {}).get("date")
        if sha and in_window(when) and sha not in commits:
            commits[sha] = {"date": when, "repo": c.get("repository") or {}}

    # repos (commits ∪ PRs) e linguagens ponderadas por commits
    repo_ids: Dict[str, str] = {}            # nome (minúsculo) -> node id
    lang_by_name: Dict[str, Optional[str]] = {}
    for p in prs:
        r = p.get("repository") or {}
        name = str(r.get("nameWithOwner") or "").lower()
        if name:
            repo_ids.setdefault(name, r.get("id") or "")
            lang_by_name[name] = (r.get("primaryLanguage") or {}).get("name")
    commits_by_repo: Dict[str, int] = {}
    for c in commits.values():
        name = str(c["repo"].get("full_name") or "").lower()
        if not name:
            continue
        commits_by_repo[name] = commits_by_repo.get(name, 0) + 1
        repo_ids.setdefault(name, c["repo"].get("node_id") or "")
    missing = [n for n in commits_by_repo if n not in lang_by_name and repo_ids.get(n)]
    if missing:
        langs = _repo_languages(gh, [repo_ids[n] for n in missing])
        for n in missing:
            lang_by_name[n] = langs.get(repo_ids[n])
    repo_commits = [{"language": lang_by_name.get(n), "commits": k} for n, k in commits_by_repo.items()]

    # calendário por dia local: commits + PRs abertos + issues abertas
    counts: Dict[str, int] = {}
    stamps = [c["date"] for c in commits.values()]
    for ts in stamps + [p["createdAt"] for p in prs if p.get("createdAt")] + \
            [i["createdAt"] for i in issues if i.get("createdAt")]:
        day = _local_day(ts, zone)
        counts[day] = counts.get(day, 0) + 1
    days = [{"date": (start + timedelta(days=k)).isoformat(),
             "count": counts.get((start + timedelta(days=k)).isoformat(), 0)}
            for k in range((end - start).days + 1)]
    calendar = aggregate.calendar_stats(days, win["to"])
    clock = aggregate.clock(stamps, tz)

    n_issues = len(issues)
    totals = {
        "commits": len(commits),
        "prs_opened": pr["prs_opened"],
        "prs_merged": pr["prs_merged"],
        "merge_rate": pr["merge_rate"],
        "prs_reviewed": len(review_counts),
        "reviews": sum(review_counts.values()),
        "issues": n_issues,
        "repos": len(repo_ids),
        "lines_added": pr["lines_added"],
        "lines_deleted": pr["lines_deleted"],
        "contributions": len(commits) + pr["prs_opened"] + len(review_counts) + n_issues,
    }

    limits = list(LIMITS)
    for extra in (LIMIT_CAP, LIMIT_INCOMPLETE):
        if extra in flags:
            limits.append(extra)

    return {
        "version": VERSION,
        "year": year,
        "tz": tz,
        "window": win,
        "person": {"login": login, "name": viewer.get("name"),
                   "avatar_url": viewer.get("avatarUrl")},
        "org": None if hide_org else {"login": org["login"], "name": org.get("name"),
                                      "avatar_url": org.get("avatarUrl")},
        "totals": totals,
        "calendar": calendar,
        "first_commit": aggregate.first_commit([_local_day(ts, zone) for ts in stamps]),
        "languages": aggregate.languages(repo_commits),
        "clock": clock,
        "persona": persona.pick(totals, calendar, clock),
        "limits": limits,
    }
