from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_collect`
    from tests import _path  # noqa: F401

import collect
import gitsky
from ghcli import Gh, GhError, GhNotAuthenticated, MissingScope, RateLimited, SsoRequired

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
TZ = "America/Sao_Paulo"
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=ZoneInfo(TZ))
LOGIN = "julia-teste"

REPOS = {
    "alpha": {"id": "R_alpha", "nameWithOwner": "acme/segredo-alpha", "primaryLanguage": {"name": "Go"}},
    "beta": {"id": "R_beta", "nameWithOwner": "acme/segredo-beta", "primaryLanguage": {"name": "Python"}},
    "gamma": {"id": "R_gamma", "nameWithOwner": "acme/segredo-gamma", "primaryLanguage": None},
}

# nomes que nunca podem sair do coletor (dados.json, stdout, stderr)
SECRETS = ("segredo", "acme/", "Fulano", "fulano", "PR_", "RV", "R_alpha", "R_beta", "R_gamma",
           "titulo-secreto")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def pr(i, created, merged, repo):
    return {"id": "PR_%d" % i, "createdAt": created, "merged": merged, "additions": 10,
            "deletions": 4, "title": "titulo-secreto", "repository": dict(REPOS[repo])}


def reviewed(rid, created, n):
    return {"id": rid, "createdAt": created, "title": "titulo-secreto", "reviews": {"totalCount": n}}


def issue(created):
    return {"createdAt": created, "title": "titulo-secreto"}


def commit(sha, when, repo):
    r = REPOS[repo]
    return {"sha": sha,
            "commit": {"author": {"name": "Fulano", "date": when}, "message": "segredo msg"},
            "author": {"login": LOGIN},
            "repository": {"node_id": r["id"], "full_name": r["nameWithOwner"],
                           "name": r["nameWithOwner"].split("/")[1]}}


def acme_data():
    prs = [pr(i, "2026-03-02T12:00:00Z", i < 70, "alpha") for i in range(120)]
    prs += [pr(200 + i, "2026-06-01T12:00:00Z", i < 10, "gamma") for i in range(30)]
    counts = [3, 2, 2, 2, 1, 1, 1]
    rv = [reviewed("RV%d" % i, "2026-0%d-15T12:00:00Z" % (2 + i % 3), n) for i, n in enumerate(counts)]
    rv += [dict(rv[0]), dict(rv[1])]  # a busca pode repetir um PR: conta uma vez só
    own = reviewed("RVOWN", "2026-03-15T12:00:00Z", 5)
    own["own"] = True  # PR da própria pessoa: `reviewed-by:@me` sozinho também o devolve
    rv.append(own)
    issues = [issue("2026-03-03T15:00:00Z"), issue("2026-03-04T15:00:00Z"),
              issue("2026-07-01T02:00:00Z")]  # 02:00 UTC = 30/06 23:00 em São Paulo
    commits = [commit("a00", "2026-01-05T09:00:00.000-03:00", "alpha"),
               commit("a01", "2026-03-10T23:30:00.000-03:00", "alpha")]  # 11/03 em UTC
    commits += [commit("a%02d" % i, "2026-03-12T14:00:00.000-03:00", "alpha") for i in range(2, 30)]
    commits += [commit("b%02d" % i, "2026-03-13T10:00:00.000-03:00", "beta") for i in range(10)]
    commits.append(commit("a02", "2026-03-12T14:00:00.000-03:00", "alpha"))  # duplicado
    return {"prs": prs, "reviewed": rv, "issues": issues, "commits": commits}


def globex_data():
    prs = [pr(900 + i, "2026-05-02T12:00:00Z", True, "alpha") for i in range(5)]
    commits = [commit("g%03d" % i, "2026-05-03T10:00:00.000-03:00", "alpha") for i in range(115)]
    return {"prs": prs, "reviewed": [], "issues": [], "commits": commits}


def empty_data():
    return {"prs": [], "reviewed": [], "issues": [], "commits": []}


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


_RANGE = re.compile(r"(?:created|author-date):(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})")


def _utc_day(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc).date().isoformat()


def _utc(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _in(item_date, a, b):
    """Como a busca: qualificadores de data sem fuso, comparados no dia UTC."""
    return a <= _utc_day(item_date) <= b


class FakeGh(Gh):
    """Simula a busca do GitHub sobre dados sintéticos em memória. Nunca chama o gh real."""

    CAP = 1000

    def __init__(self, data=None, zero=False, scopes_error=None, rest_error=None, clock=None,
                 rate_failures=0, incomplete=0, saml_orgs=(), rest_saml_orgs=(),
                 gql_502=0, rest_502=0, gql_rate=0):
        self.data = data or {"acme": empty_data() if zero else acme_data(), "globex": globex_data()}
        self.scopes_error = scopes_error
        self.rest_error = rest_error
        self.clock = clock or FakeClock()
        self.rate_failures = rate_failures
        self.incomplete = incomplete
        self.saml_orgs = set(saml_orgs)
        self.gql_502 = gql_502
        self.gql_rate = gql_rate
        self.rest_502 = rest_502
        self.firsts = []
        self.rest_saml_orgs = set(rest_saml_orgs)
        self.searches = []   # (kind, org, a, b, after)
        self.rest_calls = []  # (org, a, b, page, per_page, t)
        self.node_ids = []
        self.refs_calls = []     # (repo, cursor)
        self.history_calls = []  # (repo, branch, cursor, since, until, uid, first)
        self.branch_saml = False
        self.branch_rate = 0
        self.branch_502 = 0

    def check_auth(self):
        if self.scopes_error:
            raise self.scopes_error
        return ["read:org"]

    # --- GraphQL ---
    def _match(self, q):
        org = re.search(r"org:(\S+)", q).group(1)
        a, b = _RANGE.search(q).groups()
        if "reviewed-by:@me" in q:
            kind, key = "reviewed", "reviewed"
        elif "type:issue" in q:
            kind, key = "issue", "issues"
        else:
            kind, key = "pr", "prs"
        assert "author:@me" in q or kind == "reviewed", q
        items = [x for x in self.data.get(org, empty_data())[key] if _in(x["createdAt"], a, b)]
        if kind == "reviewed" and "-author:@me" in q:
            items = [x for x in items if not x.get("own")]
        return kind, org, a, b, items

    def graphql(self, query, variables):
        if "search(" in query:
            q = variables["q"]
            kind, org, a, b, items = self._match(q)
            if org in self.saml_orgs:
                raise SsoRequired()
            after = variables.get("after")
            first = int(variables.get("first", 100))
            self.firsts.append(first)
            if self.gql_rate:
                self.gql_rate -= 1
                raise RateLimited()
            if self.gql_502:
                self.gql_502 -= 1
                raise GhError("falha em gh api graphql (código 1): gh: HTTP 502")
            self.searches.append((kind, org, a, b, after))
            visible = items[:self.CAP]
            start = int(after) if after else 0
            page = visible[start:start + first]
            end = start + len(page)
            return {"search": {"issueCount": len(items),
                               "pageInfo": {"hasNextPage": end < len(visible), "endCursor": str(end)},
                               "nodes": page}}
        raise AssertionError("query sem rota: %s" % query[:80])

    def graphql_partial(self, query, variables):
        if "organizations(first" in query:
            return load("viewer.json"), []
        if "nodes(ids" in query:
            ids = re.findall(r'"(R_[a-z]+)"', query)
            self.node_ids.extend(ids)
            by_id = {r["id"]: r for r in REPOS.values()}
            return {"nodes": [dict(by_id[i]) if i in by_id else None for i in ids]}, []
        if "refs(refPrefix" in query:
            return self._refs(query, variables)
        if "history(" in query:
            return self._history(query, variables)
        if "o0: search(" in query:
            data, errors = {}, []
            for alias, q in re.findall(r'(o\d+): search\(query: "([^"]*)"', query):
                kind, org, a, b, items = self._match(q)
                if org in self.saml_orgs:
                    data[alias] = None
                    errors.append({"type": "FORBIDDEN", "path": [alias],
                                   "message": "Resource protected by organization SAML enforcement."})
                else:
                    data[alias] = {"issueCount": len(items)}
            return data, errors
        return self.graphql(query, variables), []

    # --- branches (GraphQL com aliases j0, j1…; variáveis o{i}, n{i}, r{i}, c{i}) ---
    def _aliases(self, variables):
        return sorted(int(k[1:]) for k in variables if re.fullmatch(r"o\d+", k))

    def _branch_repo(self, owner, name):
        full = "%s/%s" % (owner, name)
        repos = self.data.get(owner, {}).get("branches", {})
        return full, repos.get(full, {"default": "main", "refs": ["main"], "history": {}})

    def _branch_gate(self):
        if self.branch_saml:
            raise SsoRequired()
        if self.branch_rate:
            self.branch_rate -= 1
            raise RateLimited()
        if self.branch_502:
            self.branch_502 -= 1
            raise GhError("falha em gh api graphql (código 1): gh: HTTP 502")

    def _refs(self, query, variables):
        self._branch_gate()
        data, errors = {}, []
        for i in self._aliases(variables):
            full, repo = self._branch_repo(variables["o%d" % i], variables["n%d" % i])
            cursor = variables.get("c%d" % i)
            self.refs_calls.append((full, cursor))
            if repo.get("missing"):
                data["j%d" % i] = None
                errors.append({"type": "NOT_FOUND", "path": ["j%d" % i],
                               "message": "Could not resolve to a Repository with the name '%s'." % full})
                continue
            start = int(cursor) if cursor else 0
            names = repo["refs"][start:start + 100]
            end = start + len(names)
            data["j%d" % i] = {
                "defaultBranchRef": {"name": repo["default"]} if repo["default"] else None,
                "refs": {"nodes": [{"name": n} for n in names],
                         "pageInfo": {"hasNextPage": end < len(repo["refs"]), "endCursor": str(end)}}}
        return data, errors

    def _history(self, query, variables):
        self._branch_gate()
        assert "until" not in variables and "until:" not in query  # until filtraria por data de commit
        uid, since, until = variables["uid"], variables["since"], None
        first = int(variables["first"])
        data, errors = {}, []
        for i in self._aliases(variables):
            full, repo = self._branch_repo(variables["o%d" % i], variables["n%d" % i])
            qualified = variables["r%d" % i]
            assert qualified.startswith("refs/heads/"), qualified
            branch = qualified[len("refs/heads/"):]
            cursor = variables.get("c%d" % i)
            self.history_calls.append((full, branch, cursor, since, until, uid, first))
            if branch in repo.get("broken", ()):  # erro persistente só neste alias
                data["j%d" % i] = None
                errors.append({"type": "INTERNAL", "path": ["j%d" % i], "message": "Something broke"})
                continue
            if repo.get("abuse_not_found"):
                data["j%d" % i] = None
                errors.append({"type": "NOT_FOUND", "path": ["j%d" % i],
                               "message": "Could not resolve to a Repository with the name 'acme/abuse-tool'."})
                continue
            if repo.get("missing_history"):
                data["j%d" % i] = None
                errors.append({"type": "FORBIDDEN", "path": ["j%d" % i], "message": "nope %s" % full})
                continue
            if branch not in repo["history"]:
                data["j%d" % i] = {"ref": None}
                continue
            nodes = [n for n in repo["history"][branch]
                     if n.get("author", "U_julia") == uid
                     and _utc(since) <= _utc(n.get("committedDate") or n["authoredDate"])]
            start = int(cursor) if cursor else 0
            page = nodes[start:start + first]
            end = start + len(page)
            data["j%d" % i] = {"ref": {"target": {"history": {
                "nodes": [{k: v for k, v in n.items() if k not in ("author", "committedDate")} for n in page],
                "pageInfo": {"hasNextPage": end < len(nodes), "endCursor": str(end)}}}}}
        return data, errors

    # --- REST ---
    def rest_get(self, path, params):
        assert path == "search/commits", path
        q = params["q"]
        m = re.search(r"author:(\S+) org:(\S+) author-date:\S+", q)
        assert m and m.group(1) == LOGIN, q
        org = m.group(2)
        a, b = _RANGE.search(q).groups()
        page, per_page = int(params.get("page", 1)), int(params.get("per_page", 30))
        self.rest_calls.append((org, a, b, page, per_page, self.clock.now))
        if self.rest_error:
            raise self.rest_error
        if self.rate_failures:
            self.rate_failures -= 1
            raise RateLimited()
        if org in self.rest_saml_orgs:
            raise SsoRequired()
        if self.rest_502:
            self.rest_502 -= 1
            raise GhError("falha em gh api search/commits (código 1): gh: HTTP 502")
        if page * per_page > self.CAP:
            raise GhError("HTTP 422 Only the first 1000 search results are available")
        items = [c for c in self.data.get(org, empty_data())["commits"]
                 if _in(c["commit"]["author"]["date"], a, b)]
        incomplete = False
        if self.incomplete:
            self.incomplete -= 1
            incomplete = True
        start = (page - 1) * per_page
        return {"total_count": len(items), "incomplete_results": incomplete,
                "items": items[start:start + per_page]}


def run_collect(gh, org="acme", year=2026, tz=TZ, now=NOW, **kw):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        d = collect.collect(gh, org, year, tz, now, sleep=gh.clock.sleep,
                            monotonic=gh.clock.monotonic, **kw)
    return d, err.getvalue()


class CollectTests(unittest.TestCase):
    def test_collect_totals(self):
        d, _ = run_collect(FakeGh())
        t = d["totals"]
        self.assertEqual(t["commits"], 40)  # 41 itens, 1 sha repetido
        self.assertEqual(t["prs_opened"], 150)
        self.assertEqual(t["prs_merged"], 80)
        self.assertEqual(t["merge_rate"], 53.3)
        self.assertEqual(t["lines_added"], 1500)
        self.assertEqual(t["lines_deleted"], 600)
        self.assertEqual(t["prs_reviewed"], 7)  # 9 nós, 7 PRs distintos
        self.assertEqual(t["reviews"], 12)
        self.assertEqual(t["issues"], 3)
        self.assertEqual(t["repos"], 3)  # alpha e beta (commits) ∪ alpha e gamma (PRs)
        self.assertEqual(t["contributions"], 40 + 150 + 7 + 3)
        self.assertEqual(set(t), {"commits", "prs_opened", "prs_merged", "merge_rate", "prs_reviewed",
                                  "reviews", "issues", "repos", "lines_added", "lines_deleted",
                                  "contributions"})
        self.assertEqual(d["version"], "0.3.1")
        self.assertEqual(d["year"], 2026)
        self.assertEqual(d["tz"], TZ)
        self.assertEqual(d["window"],
                         {"from": "2026-01-01", "to": "2026-12-14", "partial": True, "days_elapsed": 348})
        self.assertEqual(d["person"]["login"], LOGIN)
        self.assertEqual(d["org"]["login"], "acme")
        self.assertEqual(d["first_commit"], "2026-01-05")
        self.assertEqual(d["languages"], [{"name": "Go", "pct": 75.0}, {"name": "Python", "pct": 25.0}])
        self.assertEqual(d["clock"]["peak_hour"], 14)
        self.assertEqual(d["clock"]["shift"], "tarde")
        self.assertEqual(d["clock"]["by_hour"][14], 28)
        self.assertEqual(d["clock"]["by_hour"][23], 1)
        self.assertEqual(sum(d["clock"]["by_hour"]), 40)
        self.assertIn("id", d["persona"])
        self.assertEqual(set(d), {"version", "year", "tz", "window", "person", "org", "totals",
                                  "calendar", "first_commit", "languages", "clock", "persona", "limits"})

    def test_plugin_version_matches_collector(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["version"], collect.VERSION)
        self.assertEqual(collect.VERSION, "0.3.1")

    def test_limits_always_present(self):
        d, _ = run_collect(FakeGh())
        self.assertIn(collect.LIMIT_BRANCHES_DEFAULT, d["limits"])
        self.assertEqual(collect.LIMIT_BRANCHES_DEFAULT,
                         "commits vêm da branch padrão (busca do GitHub) e de branches de integração "
                         "(develop, staging, release…); merge commits dessas branches não contam e "
                         "squash de release pode contar 1 a mais")
        self.assertFalse(any("indexa só a branch padrão" in x for x in d["limits"]))
        self.assertIn("o calendário soma commits, PRs e issues; reviews não têm data", d["limits"])
        self.assertIn("linguagens vêm dos repos onde você commitou, não do código que você escreveu",
                      d["limits"])
        self.assertFalse(any("1.000" in x for x in d["limits"]))

    def test_calendar_by_local_day(self):
        d, _ = run_collect(FakeGh())
        cal = d["calendar"]
        days = {x["date"]: x["count"] for x in cal["days"]}
        self.assertEqual(cal["days"][0]["date"], "2026-01-01")
        self.assertEqual(cal["days"][-1]["date"], "2026-12-14")
        self.assertEqual(len(cal["days"]), 348)
        self.assertEqual(days["2026-03-10"], 1)  # commit 23:30 -03:00 fica no dia local
        self.assertEqual(days["2026-03-11"], 0)
        self.assertEqual(days["2026-06-30"], 1)  # issue 02:00 UTC de 01/07
        self.assertEqual(days["2026-07-01"], 0)
        self.assertEqual(days["2026-03-02"], 120)  # PRs abertos
        self.assertEqual(days["2026-03-12"], 28)
        self.assertEqual(days["2026-03-13"], 10)
        self.assertEqual(sum(days.values()), 40 + 150 + 3)  # reviews fora do calendário
        self.assertEqual(cal["active_days"], 9)
        self.assertEqual(cal["longest_streak"], 3)
        self.assertEqual(cal["biggest_day"], {"date": "2026-03-02", "count": 120})

    def test_monthly_slices(self):
        gh = FakeGh()
        run_collect(gh)
        for kind in ("pr", "reviewed", "issue"):
            firsts = [(a, b) for k, o, a, b, after in gh.searches if k == kind and after is None]
            self.assertEqual(len(firsts), 12, kind)
            self.assertEqual(firsts[0], ("2025-12-31", "2026-01-31"))  # 1 dia a mais antes
            self.assertEqual(firsts[1], ("2026-02-01", "2026-02-28"))
            self.assertEqual(firsts[-1], ("2026-12-01", "2026-12-15"))  # e 1 depois (hoje + 1)
            for (a1, b1), (a2, b2) in zip(firsts, firsts[1:]):  # fatias sem sobreposição
                self.assertEqual(date.fromisoformat(b1) + timedelta(days=1), date.fromisoformat(a2))
        rest_months = sorted({(a, b) for o, a, b, page, pp, t in gh.rest_calls})
        self.assertEqual(len(rest_months), 12)
        self.assertEqual(rest_months[0], ("2025-12-31", "2026-01-31"))
        self.assertEqual(rest_months[-1], ("2026-12-01", "2026-12-15"))

    def test_full_past_year_slices(self):
        gh = FakeGh()
        d, _ = run_collect(gh, year=2025)
        firsts = [(a, b) for k, o, a, b, after in gh.searches if k == "pr" and after is None]
        self.assertEqual(firsts[0], ("2024-12-31", "2025-01-31"))
        self.assertEqual(firsts[-1], ("2025-12-01", "2026-01-01"))
        self.assertEqual(d["totals"]["commits"], 0)

    def test_graphql_pagination_with_cursor(self):
        gh = FakeGh()
        run_collect(gh)
        march = [after for k, o, a, b, after in gh.searches if k == "pr" and a == "2026-03-01"]
        self.assertEqual(march, [None, "100"])
        self.assertTrue(all(o == "acme" for k, o, a, b, after in gh.searches))

    def test_rest_pagination(self):
        data = {"acme": empty_data()}
        data["acme"]["commits"] = [commit("c%03d" % i, "2026-04-%02dT10:00:00.000-03:00" % (1 + i % 28), "beta")
                                   for i in range(250)]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        april = [(page, pp) for o, a, b, page, pp, t in gh.rest_calls if a == "2026-04-01"]
        self.assertEqual(april, [(1, 100), (2, 100), (3, 100)])
        self.assertEqual(d["totals"]["commits"], 250)
        # mês vazio: uma chamada só
        self.assertEqual(len([1 for o, a, b, page, pp, t in gh.rest_calls if a == "2026-05-01"]), 1)

    def test_splits_slice_over_1000(self):
        data = {"acme": empty_data()}
        data["acme"]["prs"] = [pr(i, "2026-11-%02dT12:00:00Z" % (1 + i % 30), True, "alpha")
                               for i in range(1500)]
        data["acme"]["commits"] = [commit("n%04d" % i, "2026-11-%02dT10:00:00.000-03:00" % (1 + i % 30), "alpha")
                                   for i in range(1200)]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        nov = sorted({(a, b) for k, o, a, b, after in gh.searches if k == "pr" and a.startswith("2026-11")})
        self.assertEqual(nov, [("2026-11-01", "2026-11-15"), ("2026-11-01", "2026-11-30"),
                               ("2026-11-16", "2026-11-30")])
        self.assertEqual(d["totals"]["prs_opened"], 1500)
        self.assertEqual(d["totals"]["commits"], 1200)
        rest_nov = sorted({(a, b) for o, a, b, page, pp, t in gh.rest_calls if a.startswith("2026-11")})
        self.assertEqual(rest_nov, [("2026-11-01", "2026-11-15"), ("2026-11-01", "2026-11-30"),
                                    ("2026-11-16", "2026-11-30")])
        self.assertTrue(all(page <= 10 for o, a, b, page, pp, t in gh.rest_calls))
        self.assertFalse(any("1.000" in x for x in d["limits"]))

    def test_single_day_over_1000_is_capped_and_flagged(self):
        data = {"acme": empty_data()}
        data["acme"]["prs"] = [pr(i, "2026-05-05T12:00:00Z", False, "alpha") for i in range(1100)]
        data["acme"]["commits"] = [commit("d%04d" % i, "2026-05-05T10:00:00.000-03:00", "alpha")
                                   for i in range(1100)]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["prs_opened"], 1000)
        self.assertEqual(d["totals"]["commits"], 1000)
        self.assertIn("busca limitada a 1.000 itens em algum dia", d["limits"])
        self.assertEqual(d["limits"].count("busca limitada a 1.000 itens em algum dia"), 1)
        self.assertTrue(any(a == b == "2026-05-05" for k, o, a, b, after in gh.searches))

    def test_languages_lookup_only_for_repos_without_pr_data(self):
        gh = FakeGh()
        run_collect(gh)
        self.assertEqual(gh.node_ids, ["R_beta"])

    def test_rest_calls_are_spaced(self):
        gh = FakeGh()
        run_collect(gh)
        times = [t for o, a, b, page, pp, t in gh.rest_calls]
        self.assertGreater(len(times), 1)
        gaps = [y - x for x, y in zip(times, times[1:])]
        self.assertTrue(all(g >= collect.REST_GAP for g in gaps), gaps)
        self.assertGreaterEqual(collect.REST_GAP, 2.1)

    def test_rate_limit_retries_then_succeeds(self):
        gh = FakeGh(rate_failures=2)
        d, err = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)
        self.assertGreaterEqual(len([s for s in gh.clock.sleeps if s >= 60]), 2)

    def test_rate_limit_exhausted(self):
        gh = FakeGh(rate_failures=99)
        with self.assertRaises(RateLimited) as ctx:
            run_collect(gh)
        self.assertEqual(str(ctx.exception), "limite de busca do GitHub atingido; tente de novo em alguns minutos")
        self.assertEqual(len(gh.rest_calls), 1 + collect.RATE_RETRIES)
        self.assertEqual(collect.RATE_RETRIES, 3)

    def test_incomplete_results_page_is_retried(self):
        gh = FakeGh(incomplete=1)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)
        first = [(a, page) for o, a, b, page, pp, t in gh.rest_calls[:2]]
        self.assertEqual(first[0], first[1])
        self.assertFalse(any("deixado" in x for x in d["limits"]))

    def test_incomplete_results_persisting_adds_limit(self):
        gh = FakeGh(incomplete=10 ** 6)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)
        self.assertIn("a busca do GitHub pode ter deixado alguns commits de fora", d["limits"])

    def test_progress_on_stderr_without_names(self):
        _, err = run_collect(FakeGh())
        self.assertIn("coletando commits: mês 7/12", err)
        self.assertIn("coletando PRs: mês 12/12", err)
        for bad in SECRETS:
            self.assertNotIn(bad, err)

    def test_collect_never_leaks_names(self):
        d, err = run_collect(FakeGh())
        raw = json.dumps(d, ensure_ascii=False)
        for bad in SECRETS:
            self.assertNotIn(bad, raw)
            self.assertNotIn(bad, err)

    def test_collect_hide_org(self):
        d, _ = run_collect(FakeGh(), hide_org=True)
        self.assertIsNone(d["org"])
        self.assertNotIn("acme", json.dumps(d))

    def test_collect_all_zero(self):
        d, _ = run_collect(FakeGh(zero=True))
        for k, v in d["totals"].items():
            self.assertEqual(v, 0, k)
        self.assertIsNone(d["first_commit"])
        self.assertIsNone(d["clock"])
        self.assertIsNone(d["calendar"]["biggest_day"])
        self.assertEqual(d["calendar"]["active_days"], 0)
        self.assertEqual(d["languages"], [])
        self.assertEqual(d["persona"]["id"], "cometa")

    def test_collect_unknown_org(self):
        with self.assertRaises(collect.OrgNotFound):
            run_collect(FakeGh(), org="nao-existe")

    def test_collect_saml_in_search_propagates(self):
        with self.assertRaises(SsoRequired):
            run_collect(FakeGh(saml_orgs={"acme"}))

    def test_collect_saml_in_rest_propagates(self):
        with self.assertRaises(SsoRequired):
            run_collect(FakeGh(rest_error=SsoRequired()))

    def test_collect_other_rest_error_propagates(self):
        with self.assertRaises(GhError):
            run_collect(FakeGh(rest_error=GhError("HTTP 500")))

    def test_collect_invalid_tz(self):
        with self.assertRaises(ValueError):
            run_collect(FakeGh(), tz="Marte/Olimpo")

    def test_collect_future_year(self):
        with self.assertRaises(ValueError):
            run_collect(FakeGh(), year=2027)

    def test_graphql_502_retries_with_smaller_pages(self):
        gh = FakeGh(gql_502=2)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["prs_opened"], 150)
        self.assertEqual(gh.firsts[:3], [100, 50, 25])
        self.assertEqual(d["totals"]["reviews"], 12)

    def test_graphql_502_persisting_raises(self):
        gh = FakeGh(gql_502=10 ** 6)
        with self.assertRaises(GhError):
            run_collect(gh)
        self.assertLessEqual(len(gh.firsts), 1 + collect.TRANSIENT_RETRIES)

    def test_rest_502_is_retried(self):
        gh = FakeGh(rest_502=2)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)

    def test_graphql_rate_limit_backs_off_like_rest(self):
        gh = FakeGh(gql_rate=2)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["prs_opened"], 150)
        self.assertIn(60.0, gh.clock.sleeps)
        self.assertIn(120.0, gh.clock.sleeps)
        self.assertEqual(gh.firsts[:3], [100, 100, 100])  # limite não reduz a página

    def test_graphql_rate_limit_exhausted(self):
        gh = FakeGh(gql_rate=10 ** 6)
        with self.assertRaises(RateLimited):
            run_collect(gh)
        self.assertEqual(len(gh.firsts), 1 + collect.RATE_RETRIES)

    def test_reviews_query_excludes_own_prs(self):
        gh = FakeGh()
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["prs_reviewed"], 7)
        self.assertEqual(d["totals"]["reviews"], 12)
        self.assertIn("reviewed-by:@me -author:@me", collect.REVIEWS_SEARCH)

    def test_items_outside_local_window_are_dropped(self):
        data = {"acme": empty_data()}
        data["acme"]["commits"] = [
            commit("x1", "2025-12-31T22:30:00.000-03:00", "alpha"),  # 01/01 01:30 UTC: a busca devolve
            commit("x2", "2026-02-01T10:00:00.000-03:00", "alpha"),
        ]
        data["acme"]["prs"] = [pr(1, "2026-01-01T01:00:00Z", True, "alpha"),  # 31/12 22:00 local
                               pr(2, "2026-02-02T15:00:00Z", True, "alpha")]
        data["acme"]["issues"] = [issue("2026-01-01T02:59:00Z"), issue("2026-02-03T15:00:00Z")]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        self.assertEqual(len([1 for o, a, b, p, pp, t in gh.rest_calls if a == "2025-12-31"]), 1)
        self.assertEqual(d["first_commit"], "2026-02-01")
        self.assertEqual(d["totals"]["commits"], 1)
        self.assertEqual(d["totals"]["prs_opened"], 1)
        self.assertEqual(d["totals"]["lines_added"], 10)
        self.assertEqual(d["totals"]["issues"], 1)
        self.assertEqual(sum(d["clock"]["by_hour"]), 1)
        self.assertEqual(d["totals"]["contributions"], 3)
        self.assertEqual(sum(x["count"] for x in d["calendar"]["days"]), 3)

    def test_last_local_day_items_counted_even_if_next_utc_day(self):
        data = {"acme": empty_data()}
        data["acme"]["commits"] = [
            commit("z1", "2026-12-14T22:00:00.000-03:00", "alpha"),  # 15/12 01:00 UTC: conta
            commit("z2", "2026-12-15T09:00:00.000-03:00", "alpha"),  # 15/12 local: fora
        ]
        data["acme"]["prs"] = [pr(1, "2026-12-15T01:00:00Z", True, "alpha"),   # 14/12 22:00 local
                               pr(2, "2026-12-15T13:00:00Z", True, "alpha")]   # 15/12 local
        data["acme"]["issues"] = [issue("2026-12-15T02:30:00Z"), issue("2026-12-15T12:00:00Z")]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 1)
        self.assertEqual(d["totals"]["prs_opened"], 1)
        self.assertEqual(d["totals"]["issues"], 1)
        days = {x["date"]: x["count"] for x in d["calendar"]["days"]}
        self.assertEqual(days["2026-12-14"], 3)
        self.assertEqual(d["calendar"]["days"][-1]["date"], "2026-12-14")
        self.assertEqual(d["clock"]["by_hour"][22], 1)

    def test_query_end_never_past_tomorrow(self):
        gh = FakeGh()
        run_collect(gh, now=datetime(2026, 12, 31, 23, 0, tzinfo=ZoneInfo(TZ)))
        ends = {b for k, o, a, b, after in gh.searches} | {b for o, a, b, p, pp, t in gh.rest_calls}
        self.assertEqual(max(ends), "2027-01-01")

    def test_reviewed_prs_filtered_to_local_window(self):
        data = {"acme": empty_data()}
        data["acme"]["reviewed"] = [
            reviewed("RA", "2026-12-15T01:00:00Z", 2),  # 14/12 22:00 local: conta
            reviewed("RB", "2026-12-15T13:00:00Z", 3),  # 15/12 local: fora
            reviewed("RC", "2025-12-31T12:00:00Z", 4),  # from-1 (31/12 local): fora
            reviewed("RD", "2026-01-01T02:00:00Z", 5),  # 31/12 23:00 local: fora
        ]
        gh = FakeGh(data=data)
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["prs_reviewed"], 1)
        self.assertEqual(d["totals"]["reviews"], 2)
        self.assertEqual(d["totals"]["contributions"], 1)
        self.assertIn("createdAt", collect.REVIEWS_QUERY_TMPL)

    def test_no_contributions_collection_left(self):
        with open(collect.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("contributionsCollection(", src)
        self.assertNotIn("repos/%s/commits", src)


def hnode(oid, when, title="titulo-secreto", parents=1, author="U_julia", committed=None):
    return {"oid": oid, "authoredDate": when, "messageHeadline": title,
            "parents": {"totalCount": parents}, "author": author, "committedDate": committed or when}


def with_branches(branches, base=None):
    data = {"acme": base if base is not None else acme_data(), "globex": globex_data()}
    data["acme"]["branches"] = branches
    return data


def alpha_branches():
    """alpha com develop, release/2026-01 e feature/release; ver contas em test_extra_branches_counted."""
    return {"acme/segredo-alpha": {
        "default": "main",
        "refs": ["main", "develop", "feature/release", "release/2026-01", "segredo-topico"],
        "history": {
            "develop": [
                hnode("a05", "2026-03-12T17:00:00Z", "segredo msg"),    # mesmo sha da busca
                hnode("dv1", "2026-03-12T17:00:00Z", "segredo msg"),    # rebase: sha novo, data+título iguais
                hnode("dv2", "2026-04-01T12:00:00Z"),
                hnode("dv3", "2026-04-02T12:00:00Z"),                   # mesmo título, outra data: conta
                hnode("mg1", "2026-04-03T12:00:00Z", "Merge branch segredo", parents=2),
            ],
            "release/2026-01": [
                hnode("dv2", "2026-04-01T12:00:00Z"),                   # mesmo commit em duas branches
                hnode("rl1", "2026-01-02T12:00:00Z", "titulo-secreto rc"),
            ],
            "feature/release": [hnode("ft1", "2026-05-01T12:00:00Z")],  # não casa: nunca lida
            "segredo-topico": [hnode("tp1", "2026-05-01T12:00:00Z")],
        }}}


class BranchTests(unittest.TestCase):
    def test_match_branches_patterns(self):
        names = ["main", "develop", "DEVELOP-old", "Develop", "release/2026-01", "feature/release",
                 "releases/v2", "release", "stg", "hml", "qa", "qa-tests", "dev", "development",
                 "staging", "stage", "homolog"]
        got = collect.match_branches(names, collect.DEFAULT_BRANCHES, "main")
        self.assertIn("release/2026-01", got)
        self.assertNotIn("feature/release", got)
        self.assertIn("Develop", got)  # sem diferenciar maiúsculas
        self.assertNotIn("DEVELOP-old", got)
        self.assertNotIn("qa-tests", got)
        self.assertNotIn("main", got)
        for n in ("develop", "releases/v2", "release", "stg", "hml", "qa", "dev", "development",
                  "staging", "stage", "homolog"):
            self.assertIn(n, got)
        # a branch padrão é sempre pulada, mesmo casando
        self.assertEqual(collect.match_branches(["develop", "staging"], collect.DEFAULT_BRANCHES, "develop"),
                         ["staging"])
        self.assertEqual(collect.match_branches(["main"], collect.DEFAULT_BRANCHES, None), [])

    def test_default_patterns(self):
        self.assertEqual(tuple(collect.DEFAULT_BRANCHES),
                         ("develop", "dev", "development", "staging", "stg", "stage", "homolog", "hml",
                          "qa", "release", "release/*", "releases/*"))

    def test_extra_branches_counted_with_dedupe_and_merges(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        stats = {}
        d, err = run_collect(gh, stats=stats)
        self.assertEqual(d["totals"]["commits"], 43)  # 40 da busca + dv2, dv3, rl1
        self.assertEqual(d["totals"]["contributions"], 43 + 150 + 7 + 3)
        self.assertEqual(stats["extra"], 3)
        self.assertEqual(stats["dup_oid"], 2)   # a05 (busca) e dv2 (develop ∩ release)
        self.assertEqual(stats["dup_key"], 1)   # dv1 (rebase)
        self.assertEqual(stats["merges"], 1)
        self.assertEqual(d["first_commit"], "2026-01-02")
        self.assertEqual(sum(d["clock"]["by_hour"]), 43)
        days = {x["date"]: x["count"] for x in d["calendar"]["days"]}
        self.assertEqual(days["2026-04-01"], 1)
        self.assertEqual(days["2026-04-03"], 0)  # merge não conta
        self.assertEqual(d["languages"], [{"name": "Go", "pct": 76.7}, {"name": "Python", "pct": 23.3}])
        self.assertEqual(d["totals"]["repos"], 3)
        read = {(r, b) for r, b, c, s, u, uid, f in gh.history_calls}
        self.assertEqual(read, {("acme/segredo-alpha", "develop"), ("acme/segredo-alpha", "release/2026-01")})
        self.assertTrue(all(uid == "U_julia" for r, b, c, s, u, uid, f in gh.history_calls))

    def test_same_title_different_dates_count_twice(self):
        base = empty_data()
        base["commits"] = [commit("s1", "2026-02-01T10:00:00.000-03:00", "alpha")]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("e1", "2026-02-01T13:00:00Z", "segredo msg"),   # = s1 por data+título
                        hnode("e2", "2026-02-01T13:00:01Z", "segredo msg"),   # 1 s depois: outro commit
                        hnode("e3", "2026-02-02T13:00:00Z", "segredo msg")]}}}
        stats = {}
        d, _ = run_collect(FakeGh(data=with_branches(branches, base)), stats=stats)
        self.assertEqual(d["totals"]["commits"], 3)
        self.assertEqual(stats["dup_key"], 1)

    def test_rebase_dedupe_ignores_timezone_format(self):
        base = empty_data()
        base["commits"] = [commit("s1", "2026-02-01T22:30:00.000-03:00", "alpha")]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "staging"], "history": {
            "staging": [hnode("e1", "2026-02-02T01:30:00Z", "segredo msg")]}}}
        d, _ = run_collect(FakeGh(data=with_branches(branches, base)))
        self.assertEqual(d["totals"]["commits"], 1)

    def test_rebase_dedupe_with_truncated_headline(self):
        longo = "segredo " + "x" * 100
        base = empty_data()
        c = commit("s1", "2026-02-01T10:00:00.000-03:00", "alpha")
        c["commit"]["message"] = longo + "\n\ncorpo"
        base["commits"] = [c]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("e1", "2026-02-01T13:00:00Z", longo[:69] + "…")]}}}  # GitHub corta o título
        stats = {}
        d, _ = run_collect(FakeGh(data=with_branches(branches, base)), stats=stats)
        self.assertEqual(d["totals"]["commits"], 1)
        self.assertEqual(stats["dup_key"], 1)

    def test_history_cap_adds_limit(self):
        nodes = [hnode("h%03d" % i, "2026-08-01T12:%02d:%02dZ" % (i // 60, i % 60), "t%d" % i) for i in range(250)]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"],
                                           "history": {"develop": nodes}}}
        orig = collect.HISTORY_MAX_PAGES
        collect.HISTORY_MAX_PAGES = 2
        try:
            d, _ = run_collect(FakeGh(data=with_branches(branches)))
        finally:
            collect.HISTORY_MAX_PAGES = orig
        self.assertEqual(d["totals"]["commits"], 240)
        self.assertIn(collect.LIMIT_HISTORY_CAP, d["limits"])

    def test_authored_in_window_committed_later_is_counted(self):
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("rb1", "2026-12-10T12:00:00Z", committed="2027-01-05T12:00:00Z")]}}}
        d, _ = run_collect(FakeGh(data=with_branches(branches)))
        self.assertEqual(d["totals"]["commits"], 41)

    def test_persistent_error_in_one_alias_skips_only_that_branch(self):
        branches = alpha_branches()
        branches["acme/segredo-alpha"]["broken"] = ("release/2026-01",)
        gh = FakeGh(data=with_branches(branches))
        stats = {}
        d, err = run_collect(gh, stats=stats)
        self.assertEqual(d["totals"]["commits"], 42)  # 40 + dv2, dv3 (develop); release pulada
        self.assertEqual(stats["skipped"], 1)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])
        singles = [(b, c) for r, b, c, s, u, uid, f in gh.history_calls]
        self.assertIn(("develop", None), singles)
        self.assertNotIn("Something", err)

    def test_persistent_error_in_refs_batch_skips_only_that_repo(self):
        class BrokenRefs(FakeGh):
            def _refs(self, query, variables):
                data, errors = super()._refs(query, variables)
                for i in self._aliases(variables):
                    if variables["n%d" % i] == "segredo-beta":
                        data["j%d" % i] = None
                        errors.append({"type": "INTERNAL", "path": ["j%d" % i], "message": "x"})
                return data, errors
        gh = BrokenRefs(data=with_branches(alpha_branches()))
        stats = {}
        d, _ = run_collect(gh, stats=stats)
        self.assertEqual(d["totals"]["commits"], 43)
        self.assertEqual(stats["skipped"], 1)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])

    def test_persistent_timeout_in_branch_step_does_not_abort(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        gh.branch_502 = 10 ** 6
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])
        self.assertEqual(d["totals"]["prs_opened"], 150)

    def test_rate_limit_exhausted_in_branch_step_still_raises(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        gh.branch_rate = 10 ** 6
        with self.assertRaises(RateLimited):
            run_collect(gh)

    def test_not_found_message_with_abuse_word_is_skipped(self):
        branches = alpha_branches()
        branches["acme/segredo-beta"] = {"default": "main", "refs": ["main", "develop"], "history": {},
                                         "abuse_not_found": True}
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 43)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])

    def test_history_page_size_resets_per_batch(self):
        nodes = [hnode("h%03d" % i, "2026-08-01T12:%02d:%02dZ" % (i // 60, i % 60), "t%d" % i) for i in range(30)]
        hist = {"b%02d" % k: [dict(n, oid="%s-%d" % (n["oid"], k), messageHeadline="%s-%d" % (n["messageHeadline"], k))
                              for n in nodes[:1]] for k in range(11)}
        refs = ["main"] + ["release/b%02d" % k for k in range(11)]
        hist = {"release/" + k: v for k, v in hist.items()}
        branches = {"acme/segredo-alpha": {"default": "main", "refs": refs, "history": hist}}
        gh = FakeGh(data=with_branches(branches))
        gh.branch_502 = 0
        calls = []
        orig = gh._history

        def flaky(query, variables):
            calls.append(int(variables["first"]))
            if len(calls) == 1:
                raise GhError("falha em gh api graphql (código 1): gh: HTTP 502")
            return orig(query, variables)
        gh._history = flaky
        d, _ = run_collect(gh)
        self.assertEqual(calls[:3], [100, 50, 100])  # 2º lote volta a 100
        self.assertEqual(d["totals"]["commits"], 51)

    def test_missing_viewer_id_uses_branches_off_sentence(self):
        class NoId(FakeGh):
            def graphql_partial(self, query, variables):
                if "organizations(first" in query:
                    v = load("viewer.json")
                    del v["viewer"]["id"]
                    return v, []
                return super().graphql_partial(query, variables)
        gh = NoId(data=with_branches(alpha_branches()))
        d, _ = run_collect(gh)
        self.assertEqual(gh.refs_calls, [])
        self.assertIn(collect.LIMIT_BRANCHES_OFF, d["limits"])
        self.assertNotIn(collect.LIMIT_BRANCHES_DEFAULT, d["limits"])

    def test_same_title_same_second_in_other_repo_counts(self):
        base = empty_data()
        base["commits"] = [commit("s1", "2026-02-01T10:00:00.000-03:00", "alpha")]
        branches = {"acme/segredo-beta": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("e1", "2026-02-01T13:00:00Z", "segredo msg")]}}}
        base["prs"] = [pr(1, "2026-02-01T12:00:00Z", True, "beta")]
        stats = {}
        d, _ = run_collect(FakeGh(data=with_branches(branches, base)), stats=stats)
        self.assertEqual(d["totals"]["commits"], 2)
        self.assertEqual(stats["dup_key"], 0)

    def test_merge_commits_from_search_still_count(self):
        base = empty_data()
        m = commit("m1", "2026-02-01T10:00:00.000-03:00", "alpha")
        m["parents"] = [{"sha": "p1"}, {"sha": "p2"}]
        m["commit"]["message"] = "Merge pull request #1 from segredo/x"
        base["commits"] = [m, commit("s2", "2026-02-02T10:00:00.000-03:00", "alpha")]
        d, _ = run_collect(FakeGh(data=with_branches({}, base)))
        self.assertEqual(d["totals"]["commits"], 2)

    def test_long_accented_title_dedupes_by_characters(self):
        longo = "ação " + "çãõé" * 30
        base = empty_data()
        c = commit("s1", "2026-02-01T10:00:00.000-03:00", "alpha")
        c["commit"]["message"] = longo
        base["commits"] = [c]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("e1", "2026-02-01T13:00:00Z", longo[:69] + "…")]}}}
        stats = {}
        d, _ = run_collect(FakeGh(data=with_branches(branches, base)), stats=stats)
        self.assertEqual(d["totals"]["commits"], 1)
        self.assertEqual(stats["dup_key"], 1)

    def test_default_branch_skipped_even_if_it_matches(self):
        branches = {"acme/segredo-beta": {"default": "develop", "refs": ["develop", "staging"], "history": {
            "develop": [hnode("x1", "2026-05-01T12:00:00Z")],
            "staging": [hnode("x2", "2026-05-02T12:00:00Z")]}}}
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual({b for r, b, c, s, u, uid, f in gh.history_calls}, {"staging"})
        self.assertEqual(d["totals"]["commits"], 41)

    def test_only_repos_with_activity_are_listed(self):
        gh = FakeGh()
        run_collect(gh)
        listed = {r for r, c in gh.refs_calls}
        self.assertEqual(listed, {"acme/segredo-alpha", "acme/segredo-beta", "acme/segredo-gamma"})
        self.assertEqual(len(gh.refs_calls), 3)  # um lote só, uma página cada
        self.assertEqual(gh.history_calls, [])  # nenhuma branch casou

    def test_custom_branches_replace_defaults(self):
        branches = alpha_branches()
        branches["acme/segredo-alpha"]["refs"].append("stg")
        branches["acme/segredo-alpha"]["history"]["stg"] = [hnode("st1", "2026-06-01T12:00:00Z")]
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh, branches=["stg"])
        self.assertEqual({b for r, b, c, s, u, uid, f in gh.history_calls}, {"stg"})
        self.assertEqual(d["totals"]["commits"], 41)
        self.assertIn(collect.LIMIT_BRANCHES_CUSTOM, d["limits"])
        self.assertNotIn(collect.LIMIT_BRANCHES_DEFAULT, d["limits"])
        self.assertNotIn("stg", json.dumps(d))

    def test_only_default_branch_makes_no_branch_calls(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        d, err = run_collect(gh, branches=())
        self.assertEqual(gh.refs_calls, [])
        self.assertEqual(gh.history_calls, [])
        self.assertEqual(d["totals"]["commits"], 40)
        self.assertIn("commits vêm da busca do GitHub, que indexa só a branch padrão de cada repo", d["limits"])
        self.assertNotIn("branches de integração", err)

    def test_refs_pagination(self):
        refs = ["main"] + ["topico-%03d" % i for i in range(240)] + ["develop"]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": refs, "history": {
            "develop": [hnode("p1", "2026-06-01T12:00:00Z")]}}}
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual([c for r, c in gh.refs_calls if r == "acme/segredo-alpha"], [None, "100", "200"])
        self.assertEqual(d["totals"]["commits"], 41)
        self.assertNotIn(collect.LIMIT_REFS_CAP, d["limits"])

    def test_refs_capped_at_10_pages(self):
        refs = ["main"] + ["topico-%04d" % i for i in range(1050)] + ["develop"]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": refs, "history": {
            "develop": [hnode("p1", "2026-06-01T12:00:00Z")]}}}
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual(len([1 for r, c in gh.refs_calls if r == "acme/segredo-alpha"]), 10)
        self.assertEqual(d["totals"]["commits"], 40)  # develop estava depois da página 10
        self.assertIn(collect.LIMIT_REFS_CAP, d["limits"])
        self.assertEqual(collect.LIMIT_REFS_CAP, "algum repo tinha branches demais; nem todas foram lidas")

    def test_history_pagination(self):
        nodes = [hnode("h%03d" % i, "2026-08-%02dT12:%02d:00Z" % (1 + i % 28, i % 60), "titulo-secreto %d" % i)
                 for i in range(250)]
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"],
                                           "history": {"develop": nodes}}}
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual([c for r, b, c, s, u, uid, f in gh.history_calls], [None, "100", "200"])
        self.assertEqual(d["totals"]["commits"], 290)

    def test_inaccessible_repo_is_skipped(self):
        branches = alpha_branches()
        branches["acme/segredo-beta"] = {"missing": True}
        gh = FakeGh(data=with_branches(branches))
        d, err = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 43)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])
        self.assertNotIn("segredo", err)

    def test_inaccessible_history_is_skipped(self):
        branches = alpha_branches()
        branches["acme/segredo-alpha"]["missing_history"] = True
        gh = FakeGh(data=with_branches(branches))
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 40)
        self.assertIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])

    def test_no_skip_phrase_when_all_readable(self):
        d, _ = run_collect(FakeGh(data=with_branches(alpha_branches())))
        self.assertNotIn(collect.LIMIT_BRANCH_SKIPPED, d["limits"])
        self.assertNotIn(collect.LIMIT_REFS_CAP, d["limits"])

    def test_local_window_applies_to_branch_commits(self):
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("w1", "2026-12-15T01:00:00Z"),   # 14/12 22:00 local: conta
                        hnode("w2", "2026-12-15T13:00:00Z"),   # 15/12 local: fora
                        hnode("w3", "2025-12-31T12:00:00Z"),   # 31/12 local: fora
                        hnode("w4", "2026-01-01T02:00:00Z")]}}}  # 31/12 23:00 local: fora
        gh = FakeGh(data=with_branches(branches, empty_data()))
        gh.data["acme"]["prs"] = [pr(1, "2026-03-01T12:00:00Z", True, "alpha")]
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 1)
        days = {x["date"]: x["count"] for x in d["calendar"]["days"]}
        self.assertEqual(days["2026-12-14"], 1)
        self.assertEqual(d["clock"]["by_hour"][22], 1)
        since = {s for r, b, c, s, u, uid, f in gh.history_calls}
        until = {u for r, b, c, s, u, uid, f in gh.history_calls}
        self.assertEqual(since, {"2025-12-31T00:00:00Z"})
        self.assertEqual(until, {None})  # sem until: ele filtra pela data de commit

    def test_other_authors_ignored(self):
        branches = {"acme/segredo-alpha": {"default": "main", "refs": ["main", "develop"], "history": {
            "develop": [hnode("o1", "2026-06-01T12:00:00Z", author="U_fulano")]}}}
        d, _ = run_collect(FakeGh(data=with_branches(branches)))
        self.assertEqual(d["totals"]["commits"], 40)

    def test_progress_without_names(self):
        d, err = run_collect(FakeGh(data=with_branches(alpha_branches())))
        self.assertIn("lendo branches de integração: repo 3/3…", err)
        self.assertIn("histórico: 2 branches…", err)
        for bad in SECRETS + ("develop", "release/"):
            self.assertNotIn(bad, err)

    def test_rate_limit_in_branch_step_backs_off(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        gh.branch_rate = 2
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 43)
        self.assertIn(60.0, gh.clock.sleeps)
        self.assertIn(120.0, gh.clock.sleeps)

    def test_transient_error_in_branch_step_is_retried(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        gh.branch_502 = 2
        d, _ = run_collect(gh)
        self.assertEqual(d["totals"]["commits"], 43)

    def test_saml_in_branch_step_propagates(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        gh.branch_saml = True
        with self.assertRaises(SsoRequired):
            run_collect(gh)

    def test_branch_step_never_leaks(self):
        d, err = run_collect(FakeGh(data=with_branches(alpha_branches())))
        raw = json.dumps(d, ensure_ascii=False)
        # "develop"/"release" aparecem na frase genérica de limits; nomes reais de branch não
        for bad in SECRETS + ("release/2026", "feature", "topico", "Merge", "dv1", "rl1", "U_julia"):
            self.assertNotIn(bad, raw)
            self.assertNotIn(bad, err)
        self.assertNotIn("develop", err)


def run_list(gh):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        res = collect.list_orgs_ex(gh, 2026, NOW, sleep=gh.clock.sleep, monotonic=gh.clock.monotonic)
    return res, err.getvalue()


class ListOrgsTests(unittest.TestCase):
    def test_list_orgs_by_search_sorted_desc(self):
        gh = FakeGh()
        (orgs, hidden), err = run_list(gh)
        self.assertFalse(hidden)
        self.assertEqual([o["login"] for o in orgs], ["acme", "globex"])
        self.assertEqual(orgs[0]["contributions"], 150 + 40 + 1)  # 41 itens de commit na busca
        self.assertEqual(orgs[1]["contributions"], 5 + 115)
        self.assertEqual(set(orgs[0]), {"login", "name", "id", "contributions", "sso_required"})
        self.assertEqual(sorted({o for o, a, b, page, pp, t in gh.rest_calls}), ["acme", "globex"])
        self.assertEqual({(a, b) for o, a, b, page, pp, t in gh.rest_calls}, {("2026-01-01", "2026-12-14")})
        self.assertEqual(len(gh.rest_calls), 2)
        for bad in SECRETS:
            self.assertNotIn(bad, err)

    def test_list_orgs_public_wrapper(self):
        gh = FakeGh()
        with contextlib.redirect_stderr(io.StringIO()):
            orgs = collect.list_orgs(gh, 2026, NOW, sleep=gh.clock.sleep, monotonic=gh.clock.monotonic)
        self.assertEqual(orgs[0]["login"], "acme")

    def test_list_orgs_flags_saml_alias_and_skips_rest(self):
        gh = FakeGh(saml_orgs={"acme"})
        (orgs, hidden), _ = run_list(gh)
        by = {o["login"]: o for o in orgs}
        self.assertTrue(by["acme"]["sso_required"])
        self.assertEqual(by["acme"]["contributions"], 0)
        self.assertFalse(by["globex"]["sso_required"])
        self.assertEqual(by["globex"]["contributions"], 120)
        self.assertEqual([o for o, a, b, page, pp, t in gh.rest_calls], ["globex"])

    def test_list_orgs_flags_saml_in_rest(self):
        gh = FakeGh(rest_saml_orgs={"acme"})
        (orgs, hidden), _ = run_list(gh)
        by = {o["login"]: o for o in orgs}
        self.assertTrue(by["acme"]["sso_required"])
        self.assertEqual(by["acme"]["contributions"], 0)
        self.assertEqual(by["globex"]["contributions"], 120)

    def test_list_orgs_graphql_error_without_saml_raises(self):
        class Broken(FakeGh):
            def graphql_partial(self, query, variables):
                if "o0: search(" in query:
                    return {}, [{"message": "Something went wrong"}]
                return super().graphql_partial(query, variables)

        with self.assertRaises(GhError):
            run_list(Broken())


class NullNodeGh(FakeGh):
    """Viewer cujo nó da org acme veio nulo por SAML."""

    def graphql_partial(self, query, variables):
        if "organizations(first" in query:
            v = load("viewer.json")
            v["viewer"]["organizations"]["nodes"][0] = None
            return v, [{"message": "SAML enforcement", "path": ["viewer", "organizations", "nodes", 0]}]
        return super().graphql_partial(query, variables)


class PartialTests(unittest.TestCase):
    def test_viewer_with_saml_error_on_organizations_still_returns_person(self):
        d, _ = run_collect(NullNodeGh(), org="globex")
        self.assertEqual(d["person"]["login"], LOGIN)
        self.assertEqual(d["totals"]["commits"], 115)

    def test_list_hides_null_org_and_flags_hidden(self):
        (orgs, hidden), _ = run_list(NullNodeGh())
        self.assertTrue(hidden)
        self.assertEqual([o["login"] for o in orgs], ["globex"])

    def test_cli_lists_sso_org(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh(saml_orgs={"acme"}))
        self.assertEqual(code, 2)
        self.assertIn("acme  (exige SSO — autorize o token)", out)
        self.assertIn("globex  120 contribuições", out)


def run_cli(argv, gh, fetch=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = gitsky.main(argv, gh=gh, now=NOW, fetch=fetch or (lambda url: b"PNG"),
                           sleep=gh.clock.sleep, monotonic=gh.clock.monotonic)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_cli_without_org_lists_and_exits_2(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh())
        self.assertEqual(code, 2)
        self.assertIn("globex  120 contribuições", out)
        self.assertIn("acme  191 contribuições", out)
        self.assertIn("escolha uma org com --org", out + err)

    def test_cli_missing_scope_message(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh(scopes_error=MissingScope("read:org")))
        self.assertEqual(code, 1)
        self.assertIn("gh auth refresh -s read:org", out + err)

    def test_cli_sso_message(self):
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme"], FakeGh(rest_error=SsoRequired()))
        self.assertEqual(code, 1)
        self.assertIn("a org (acme) exige SSO", out + err)
        self.assertIn("https://github.com/settings/connections/applications", out + err)

    def test_cli_rate_limit_message(self):
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme"], FakeGh(rate_failures=99))
        self.assertEqual(code, 1)
        self.assertIn("limite de busca do GitHub atingido; tente de novo em alguns minutos", err)

    def test_cli_not_authenticated_message(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh(scopes_error=GhNotAuthenticated("x")))
        self.assertEqual(code, 1)
        self.assertIn("gh auth login", out + err)

    def test_cli_generic_error_has_no_repo_names(self):
        gh = FakeGh(rest_error=GhError("falha em gh api repos/acme/segredo-alpha/commits (código 1): HTTP 500"))
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme"], gh)
        self.assertEqual(code, 1)
        self.assertNotIn("segredo", out + err)
        self.assertNotIn("acme/", out + err)
        self.assertIn("GhError", out + err)

    def test_cli_invalid_tz(self):
        code, out, err = run_cli(["coletar", "--tz", "Marte/Olimpo"], FakeGh())
        self.assertEqual(code, 1)
        self.assertIn("fuso inválido: Marte/Olimpo", out + err)

    def test_cli_future_year(self):
        code, out, err = run_cli(["coletar", "--tz", TZ, "--ano", "2030", "--org", "acme"], FakeGh())
        self.assertEqual(code, 1)

    def test_cli_unknown_org(self):
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "nao-existe"], FakeGh())
        self.assertEqual(code, 1)

    def test_cli_writes_dados_and_avatars_without_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            urls = []

            def fetch(url):
                urls.append(url)
                return b"PNGDATA"

            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], FakeGh(), fetch)
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(tmp, "dados.json"), encoding="utf-8") as fh:
                raw = fh.read()
            d = json.loads(raw)
            self.assertEqual(d["totals"]["prs_opened"], 150)
            self.assertTrue(os.path.exists(os.path.join(tmp, "avatar-org.png")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "avatar-pessoa.png")))
            self.assertEqual(len(urls), 2)
            self.assertTrue(all(u.endswith("&s=256") for u in urls))
            self.assertIn(os.path.join(tmp, "dados.json"), out)
            for bad in SECRETS:
                self.assertNotIn(bad, raw)
                self.assertNotIn(bad, out)
                self.assertNotIn(bad, err)
            for name in os.listdir(tmp):
                with open(os.path.join(tmp, name), "rb") as fh:
                    blob = fh.read()
                self.assertNotIn(b"segredo", blob, name)

    def test_cli_sem_org_skips_org_avatar(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_cli(
                ["coletar", "--tz", TZ, "--org", "acme", "--sem-org", "--saida", tmp], FakeGh()
            )
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(tmp, "dados.json"), encoding="utf-8") as fh:
                self.assertIsNone(json.load(fh)["org"])
            self.assertFalse(os.path.exists(os.path.join(tmp, "avatar-org.png")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "avatar-pessoa.png")))

    def test_cli_sem_org_removes_stale_org_avatar(self):
        with tempfile.TemporaryDirectory() as tmp:
            stale = os.path.join(tmp, "avatar-org.png")
            with open(stale, "wb") as fh:
                fh.write(b"velho")
            code, out, err = run_cli(
                ["coletar", "--tz", TZ, "--org", "acme", "--sem-org", "--saida", tmp], FakeGh()
            )
            self.assertEqual(code, 0, out + err)
            self.assertFalse(os.path.exists(stale))

    def test_cli_avatar_failure_removes_stale_avatars(self):
        def boom(url):
            raise OSError("sem rede")

        with tempfile.TemporaryDirectory() as tmp:
            for n in ("avatar-org.png", "avatar-pessoa.png"):
                with open(os.path.join(tmp, n), "wb") as fh:
                    fh.write(b"velho")
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], FakeGh(), boom)
            self.assertEqual(code, 0, out + err)
            self.assertFalse(os.path.exists(os.path.join(tmp, "avatar-org.png")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "avatar-pessoa.png")))

    def test_cli_avatar_failure_warns_and_continues(self):
        def boom(url):
            raise OSError("sem rede")

        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], FakeGh(), boom)
            self.assertEqual(code, 0, out + err)
            self.assertTrue(os.path.exists(os.path.join(tmp, "dados.json")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "avatar-org.png")))
            self.assertIn("aviso", out + err)

    def test_cli_coletar_removes_stale_texts(self):
        names = ("nota.txt", "legenda-stories.txt", "legenda-linkedin.txt")
        with tempfile.TemporaryDirectory() as tmp:
            for n in names:
                with open(os.path.join(tmp, n), "w", encoding="utf-8") as fh:
                    fh.write("texto de outra org")
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], FakeGh())
            self.assertEqual(code, 0, out + err)
            for n in names:
                self.assertFalse(os.path.exists(os.path.join(tmp, n)), n)

    def test_cli_failed_coletar_keeps_texts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nota.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("x")
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "nao-existe", "--saida", tmp], FakeGh())
            self.assertEqual(code, 1)
            self.assertTrue(os.path.exists(path))

    def test_cli_listing_header_and_no_orgs(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh())
        self.assertIn("Suas orgs em 2026:", out)

        class Empty(FakeGh):
            def graphql_partial(self, query, variables):
                if "organizations(first" in query:
                    return {"viewer": {"login": "x", "organizations": {"nodes": []}}}, []
                return super().graphql_partial(query, variables)

        code, out, err = run_cli(["coletar", "--tz", TZ], Empty())
        self.assertEqual(code, 1)
        self.assertIn("Você não faz parte de nenhuma org visível para este token.", out + err)

    def test_cli_listing_sso_hidden_hint(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], NullNodeGh())
        self.assertEqual(code, 2)
        self.assertIn("exigem SSO e não puderam ser listadas", out)
        self.assertIn("https://github.com/settings/connections/applications", out)
        self.assertIn("globex", out)

    def test_cli_org_not_found_adds_sso_hint_only_when_saml_seen(self):
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme"], NullNodeGh())
        self.assertEqual(code, 1)
        self.assertIn("org não encontrada", err)
        self.assertIn("SSO", err)
        self.assertIn("https://github.com/settings/connections/applications", err)
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "nao-existe"], FakeGh())
        self.assertNotIn("SSO", err)

    def test_cli_branches_flag_replaces_defaults(self):
        branches = alpha_branches()
        branches["acme/segredo-alpha"]["refs"] += ["stg", "hml"]
        branches["acme/segredo-alpha"]["history"]["hml"] = [hnode("hm1", "2026-06-01T12:00:00Z")]
        gh = FakeGh(data=with_branches(branches))
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp,
                                      "--branches", " stg , hml ,"], gh)
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(tmp, "dados.json"), encoding="utf-8") as fh:
                d = json.load(fh)
        self.assertEqual({b for r, b, c, s, u, uid, f in gh.history_calls}, {"stg", "hml"})
        self.assertEqual(d["totals"]["commits"], 41)
        self.assertIn(collect.LIMIT_BRANCHES_CUSTOM, d["limits"])

    def test_cli_so_padrao_disables_branch_step(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp, "--so-padrao"], gh)
            self.assertEqual(code, 0, out + err)
        self.assertEqual(gh.refs_calls, [])
        self.assertEqual(gh.history_calls, [])

    def test_cli_default_reads_integration_branches(self):
        gh = FakeGh(data=with_branches(alpha_branches()))
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], gh)
            self.assertEqual(code, 0, out + err)
            self.assertIn("commits 43 ", out)
            for name in os.listdir(tmp):
                with open(os.path.join(tmp, name), "rb") as fh:
                    blob = fh.read()
                for bad in (b"segredo", b"release/2026", b"titulo-secreto", b"feature", b"U_julia"):
                    self.assertNotIn(bad, blob, name)
            for bad in SECRETS + ("develop", "release/", "feature", "U_julia"):
                self.assertNotIn(bad, out)
                self.assertNotIn(bad, err)

    def test_cli_branches_and_so_padrao_together_is_usage_error(self):
        gh = FakeGh()
        with self.assertRaises(SystemExit) as ctx:
            run_cli(["coletar", "--tz", TZ, "--org", "acme", "--branches", "develop", "--so-padrao"], gh)
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(gh.rest_calls, [])

    def test_cli_branches_and_so_padrao_message(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                gitsky.main(["coletar", "--org", "acme", "--branches", "develop", "--so-padrao"], gh=FakeGh(), now=NOW)
        self.assertIn("--branches", err.getvalue())
        self.assertIn("--so-padrao", err.getvalue())
        self.assertIn("não os dois", err.getvalue())

    def test_cli_empty_branches_is_usage_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                gitsky.main(["coletar", "--org", "acme", "--branches", " , "], gh=FakeGh(), now=NOW)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--so-padrao", err.getvalue())

    def test_default_tz_utc_without_tzdata(self):
        import aggregate
        orig = aggregate.ZoneInfo

        def no_tzdata(name):
            raise ZoneInfoNotFoundError(name)

        aggregate.ZoneInfo = no_tzdata
        try:
            self.assertIs(aggregate.get_zone("UTC"), timezone.utc)
            with self.assertRaises(ValueError):
                aggregate.get_zone("America/Sao_Paulo")
            self.assertEqual(aggregate.clock(["2026-03-01T15:00:00Z"], "UTC")["peak_hour"], 15)
            d, _ = run_collect(FakeGh(), tz="UTC", now=datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc))
            self.assertEqual(d["tz"], "UTC")
            days = {x["date"]: x["count"] for x in d["calendar"]["days"]}
            self.assertEqual(days["2026-03-11"], 1)  # 23:30 -03:00 = 02:30 UTC do dia seguinte
            with tempfile.TemporaryDirectory() as tmp:
                code, out, err = run_cli(["coletar", "--tz", "UTC", "--org", "acme", "--saida", tmp], FakeGh())
            self.assertEqual(code, 0, out + err)
        finally:
            aggregate.ZoneInfo = orig


if __name__ == "__main__":
    unittest.main()
