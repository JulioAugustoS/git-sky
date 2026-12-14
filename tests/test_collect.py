from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_collect`
    from tests import _path  # noqa: F401

import collect
import gitsky
from ghcli import Gh, GhError, GhNotAuthenticated, GhTooOld, MissingScope, SsoRequired

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
TZ = "America/Sao_Paulo"
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=ZoneInfo(TZ))


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


class FakeGh(Gh):
    """Roteia por substring da query/path para as fixtures. Nunca chama o gh real."""

    def __init__(self, zero=False, scopes_error=None, rest_error=None):
        self.zero = zero
        self.scopes_error = scopes_error
        self.rest_error = rest_error
        self.queries = []
        self.paths = []

    def check_auth(self):
        if self.scopes_error:
            raise self.scopes_error
        return ["read:org"]

    def graphql_partial(self, query, variables):
        return self.graphql(query, variables), []

    def graphql(self, query, variables):
        self.queries.append((query, dict(variables)))
        z = "zero_" if self.zero else ""
        if "organizations(first" in query:
            return load("viewer.json")
        if "o0:" in query:
            return load("orgs_contrib.json")
        if "commitContributionsByRepository" in query:
            return load(z + "collection.json" if self.zero else "org_collection.json")
        if "pullRequestReviewContributions(" in query:
            if self.zero:
                return load("zero_reviews.json")
            return load("reviews_page2.json" if variables.get("after") else "reviews_page1.json")
        if "pullRequestContributions(" in query:
            if self.zero:
                return load("zero_prs.json")
            return load("prs_page2.json" if variables.get("after") else "prs_page1.json")
        raise AssertionError("query sem rota: %s" % query[:80])

    def rest_paginated(self, path):
        self.paths.append(path)
        if self.rest_error:
            raise self.rest_error
        if "segredo-alpha" in path:
            return [item for page in load("commits_alpha.json") for item in page]
        if "segredo-beta" in path:
            raise GhError("falha em gh api (código 1): HTTP 409 Git Repository is empty")
        raise AssertionError("path sem rota: %s" % path)


class CollectTests(unittest.TestCase):
    def test_collect_totals_match_fixtures(self):
        d = collect.collect(FakeGh(), "acme", 2026, TZ, NOW)
        t = d["totals"]
        self.assertEqual(t["commits"], 40)
        self.assertEqual(t["prs_opened"], 150)
        self.assertEqual(t["prs_merged"], 80)
        self.assertEqual(t["merge_rate"], 53.3)
        self.assertEqual(t["lines_added"], 1500)
        self.assertEqual(t["lines_deleted"], 600)
        self.assertEqual(t["prs_reviewed"], 7)  # 9 nós, 7 PRs distintos
        self.assertEqual(t["reviews"], 12)
        self.assertEqual(t["issues"], 3)
        self.assertEqual(t["repos"], 2)
        self.assertEqual(t["contributions"], 51)  # 2026-12-20 fica fora da janela
        self.assertEqual(d["version"], "0.1.0")
        self.assertEqual(d["year"], 2026)
        self.assertEqual(d["tz"], TZ)
        self.assertEqual(
            d["window"],
            {"from": "2026-01-01", "to": "2026-12-14", "partial": True, "days_elapsed": 348},
        )
        self.assertEqual(d["person"]["login"], "julia-teste")
        self.assertEqual(d["org"]["login"], "acme")
        cal = d["calendar"]
        self.assertEqual(cal["active_days"], 4)
        self.assertEqual(cal["longest_streak"], 3)
        self.assertEqual(cal["biggest_day"], {"date": "2026-03-10", "count": 41})
        self.assertEqual(d["first_commit"], "2026-01-05")
        self.assertEqual(d["languages"], [{"name": "Go", "pct": 75.0}, {"name": "Python", "pct": 25.0}])
        self.assertEqual(d["clock"]["peak_hour"], 12)
        self.assertEqual(d["clock"]["shift"], "tarde")
        self.assertEqual(d["clock"]["by_hour"][12], 2)
        self.assertEqual(d["clock"]["by_hour"][15], 1)
        self.assertEqual(d["persona"]["id"], "cometa")
        self.assertTrue(any("branch padrão" in x for x in d["limits"]))
        self.assertTrue(any("linguagens" in x for x in d["limits"]))
        self.assertFalse(any("100 repos" in x for x in d["limits"]))

    def test_collection_query_orders_by_occurred_at(self):
        # a API real exige `field` em CommitContributionOrder (verificado no smoke)
        self.assertIn("orderBy:{field:OCCURRED_AT, direction:ASC}", collect.COLLECTION_QUERY)

    def test_collect_paginates_with_cursor(self):
        gh = FakeGh()
        collect.collect(gh, "acme", 2026, TZ, NOW)
        pr_calls = [v for q, v in gh.queries if "pullRequestContributions(" in q]
        self.assertEqual([v.get("after") for v in pr_calls], [None, "CUR1"])
        rv_calls = [v for q, v in gh.queries if "pullRequestReviewContributions(" in q]
        self.assertEqual([v.get("after") for v in rv_calls], [None, "RCUR1"])
        self.assertTrue(all(v["id"] == "O_acme" for q, v in gh.queries if "commitContributions" in q))

    def test_collect_clock_request_shape(self):
        gh = FakeGh()
        collect.collect(gh, "acme", 2026, TZ, NOW)
        alpha = [p for p in gh.paths if "segredo-alpha" in p][0]
        self.assertIn("author=julia-teste", alpha)
        self.assertIn("since=2026-01-01T00:00:00Z", alpha)
        self.assertIn("until=2026-12-14T23:59:59Z", alpha)
        self.assertIn("per_page=100", alpha)
        self.assertEqual(len(gh.paths), 2)  # beta (409) é pulado, não aborta

    def test_collect_never_leaks_names(self):
        raw = json.dumps(collect.collect(FakeGh(), "acme", 2026, TZ, NOW))
        for bad in ("segredo-alpha", "segredo-beta", "acme/", "fulano", "Fulano", "segredo"):
            self.assertNotIn(bad, raw)

    def test_collect_hide_org(self):
        d = collect.collect(FakeGh(), "acme", 2026, TZ, NOW, hide_org=True)
        self.assertIsNone(d["org"])
        self.assertNotIn("acme", json.dumps(d))

    def test_collect_all_zero(self):
        d = collect.collect(FakeGh(zero=True), "acme", 2026, TZ, NOW)
        for k, v in d["totals"].items():
            self.assertEqual(v, 0, k)
        self.assertIsNone(d["first_commit"])
        self.assertIsNone(d["clock"])
        self.assertIsNone(d["calendar"]["biggest_day"])
        self.assertEqual(d["languages"], [])
        self.assertEqual(d["persona"]["id"], "cometa")

    def test_collect_limits_flag_100_repos(self):
        class Gh100(FakeGh):
            def graphql(self, query, variables):
                data = super().graphql(query, variables)
                if "commitContributionsByRepository" in query:
                    cc = data["viewer"]["contributionsCollection"]
                    base = cc["commitContributionsByRepository"][1]
                    cc["commitContributionsByRepository"] = [base] * 100
                return data

            def rest_paginated(self, path):
                raise GhError("HTTP 404")

        d = collect.collect(Gh100(), "acme", 2026, TZ, NOW)
        self.assertTrue(any("100 repos" in x for x in d["limits"]))

    def test_collect_unknown_org(self):
        with self.assertRaises(collect.OrgNotFound):
            collect.collect(FakeGh(), "nao-existe", 2026, TZ, NOW)

    def test_collect_sso_in_clock_propagates(self):
        with self.assertRaises(SsoRequired):
            collect.collect(FakeGh(rest_error=SsoRequired()), "acme", 2026, TZ, NOW)

    def test_collect_other_clock_error_propagates(self):
        with self.assertRaises(GhError):
            collect.collect(FakeGh(rest_error=GhError("HTTP 500")), "acme", 2026, TZ, NOW)

    def test_collect_invalid_tz(self):
        with self.assertRaises(ValueError):
            collect.collect(FakeGh(), "acme", 2026, "Marte/Olimpo", NOW)

    def test_collect_future_year(self):
        with self.assertRaises(ValueError):
            collect.collect(FakeGh(), "acme", 2027, TZ, NOW)

    def test_list_orgs_sorted_desc(self):
        orgs = collect.list_orgs(FakeGh(), 2026, NOW)
        self.assertEqual([o["login"] for o in orgs], ["globex", "acme"])
        self.assertEqual(orgs[0]["contributions"], 120)
        self.assertEqual(set(orgs[0]), {"login", "name", "id", "contributions", "sso_required"})


SAML_ERR = {
    "type": "FORBIDDEN",
    "path": ["viewer", "o0"],
    "message": "Resource protected by organization SAML enforcement.",
}


class PartialGh(FakeGh):
    """Resposta parcial: a org o0 (acme) tem SAML, a o1 (globex) vem normal."""

    def graphql_partial(self, query, variables):
        if "o0:" in query:
            return {"viewer": {"o0": None, "o1": {"contributionCalendar": {"totalContributions": 120}}}}, [SAML_ERR]
        if "organizations(first" in query:
            v = load("viewer.json")
            v["viewer"]["organizations"]["nodes"][0] = None  # nó da org SAML vem nulo
            return v, [{"message": "SAML enforcement", "path": ["viewer", "organizations", "nodes", 0]}]
        return super().graphql_partial(query, variables)


class NullNodeGh(FakeGh):
    """Viewer cujo nó da org acme veio nulo por SAML; a listagem de contribuições é normal."""

    def graphql_partial(self, query, variables):
        if "organizations(first" in query:
            v = load("viewer.json")
            v["viewer"]["organizations"]["nodes"][0] = None
            return v, [{"message": "SAML enforcement", "path": ["viewer", "organizations", "nodes", 0]}]
        return super().graphql_partial(query, variables)


class PartialTests(unittest.TestCase):
    def test_list_orgs_flags_saml_org_and_keeps_others(self):
        class P(FakeGh):
            def graphql_partial(self, query, variables):
                if "o0:" in query:
                    return PartialGh().graphql_partial(query, variables)
                return super().graphql_partial(query, variables)

        orgs = collect.list_orgs(P(), 2026, NOW)
        by = {o["login"]: o for o in orgs}
        self.assertEqual(by["globex"]["contributions"], 120)
        self.assertFalse(by["globex"]["sso_required"])
        self.assertTrue(by["acme"]["sso_required"])
        self.assertEqual(by["acme"]["contributions"], 0)

    def test_viewer_with_saml_error_on_organizations_still_returns_person(self):
        # viewer com nó nulo + erro SAML em organizations: pessoa e demais orgs seguem
        d = collect.collect(PartialGh(), "globex", 2026, TZ, NOW)
        self.assertEqual(d["person"]["login"], "julia-teste")

    def test_cli_lists_sso_org(self):
        class P(PartialGh):
            def graphql_partial(self, query, variables):
                if "organizations(first" in query:
                    return FakeGh.graphql_partial(self, query, variables)
                return super().graphql_partial(query, variables)

        code, out, err = run_cli(["coletar", "--tz", TZ], P())
        self.assertEqual(code, 2)
        self.assertIn("acme  (exige SSO — autorize o token)", out)
        self.assertIn("globex  120 contribuições", out)


def run_cli(argv, gh, fetch=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = gitsky.main(argv, gh=gh, now=NOW, fetch=fetch or (lambda url: b"PNG"))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_cli_without_org_lists_and_exits_2(self):
        code, out, err = run_cli(["coletar", "--tz", TZ], FakeGh())
        self.assertEqual(code, 2)
        self.assertIn("globex", out + err)
        self.assertIn("120", out + err)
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

    def test_cli_writes_dados_and_avatars(self):
        with tempfile.TemporaryDirectory() as tmp:
            urls = []

            def fetch(url):
                urls.append(url)
                return b"PNGDATA"

            code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme", "--saida", tmp], FakeGh(), fetch)
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(tmp, "dados.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            self.assertEqual(d["totals"]["prs_opened"], 150)
            self.assertNotIn("segredo", json.dumps(d))
            self.assertTrue(os.path.exists(os.path.join(tmp, "avatar-org.png")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "avatar-pessoa.png")))
            self.assertEqual(len(urls), 2)
            self.assertTrue(all(u.endswith("&s=256") for u in urls))
            self.assertIn(os.path.join(tmp, "dados.json"), out)
            self.assertNotIn("segredo", out + err)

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
        self.assertNotIn("Orgs com contribuições", out)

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

    def test_cli_gh_too_old_message(self):
        gh = FakeGh(rest_error=GhTooOld())
        code, out, err = run_cli(["coletar", "--tz", TZ, "--org", "acme"], gh)
        self.assertEqual(code, 1)
        self.assertIn("atualize o gh (≥ 2.48)", err)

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
            # clock e collect funcionam com UTC mesmo sem tzdata
            self.assertEqual(aggregate.clock(["2026-03-01T15:00:00Z"], "UTC")["peak_hour"], 15)
            d = collect.collect(FakeGh(), "acme", 2026, "UTC",
                                datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc))
            self.assertEqual(d["tz"], "UTC")
            code, out, err = run_cli(["coletar", "--tz", "UTC", "--org", "acme", "--saida",
                                      tempfile.mkdtemp()], FakeGh())
            self.assertEqual(code, 0, out + err)
        finally:
            aggregate.ZoneInfo = orig


if __name__ == "__main__":
    unittest.main()
