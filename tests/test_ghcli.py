from __future__ import annotations

import json
import unittest

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_ghcli`
    from tests import _path  # noqa: F401

import ghcli
from ghcli import (
    Gh,
    GhNotAuthenticated,
    GhNotInstalled,
    MissingScope,
    SsoRequired,
)


def fake(rc: int = 0, out: str = "", err: str = ""):
    calls = []

    def runner(args):
        calls.append(args)
        return rc, out, err

    runner.calls = calls
    return runner


def resp(scopes=None):
    head = "HTTP/2.0 200 OK\nContent-Type: application/json\n"
    if scopes is not None:
        head += "X-Oauth-Scopes: %s\n" % scopes
    return head + "\n" + '{"login":"x"}'


class CheckAuthTests(unittest.TestCase):
    def test_check_auth_ok_with_admin_org(self):
        r = fake(0, resp("admin:org, repo"))
        scopes = Gh(r).check_auth()
        self.assertIn("admin:org", scopes)
        self.assertIn("repo", scopes)
        self.assertEqual(r.calls[0], ["gh", "api", "-i", "user"])

    def test_check_auth_ok_with_read_org(self):
        self.assertIn("read:org", Gh(fake(0, resp("read:org, repo"))).check_auth())

    def test_check_auth_header_case_insensitive(self):
        out = "HTTP/2.0 200 OK\nx-oauth-scopes: read:org\n\n{}"
        self.assertEqual(Gh(fake(0, out)).check_auth(), ["read:org"])

    def test_check_auth_missing_read_org(self):
        with self.assertRaises(MissingScope) as cm:
            Gh(fake(0, resp("repo"))).check_auth()
        self.assertEqual(cm.exception.scope, "read:org")

    def test_check_auth_empty_header_is_missing_scope(self):
        with self.assertRaises(MissingScope):
            Gh(fake(0, resp(""))).check_auth()

    def test_check_auth_no_header_returns_empty(self):
        # fine-grained PATs / app tokens send no X-OAuth-Scopes header
        self.assertEqual(Gh(fake(0, resp(None))).check_auth(), [])

    def test_check_auth_not_logged(self):
        err = "You are not logged into any GitHub hosts. To log in, run: gh auth login\n"
        with self.assertRaises(GhNotAuthenticated):
            Gh(fake(1, "", err)).check_auth()

    def test_check_auth_login_hint(self):
        err = "gh: To use GitHub CLI in automation, set GH_TOKEN. Or run: gh auth login\n"
        with self.assertRaises(GhNotAuthenticated):
            Gh(fake(4, "", err)).check_auth()

    def test_check_auth_http_401(self):
        out = "HTTP/2.0 401 Unauthorized\n\n{}"
        with self.assertRaises(GhNotAuthenticated):
            Gh(fake(1, out, "gh: Bad credentials (HTTP 401)")).check_auth()

    def test_check_auth_other_failure_is_gherror(self):
        with self.assertRaises(ghcli.GhError) as cm:
            Gh(fake(1, "", "dial tcp: no route to host")).check_auth()
        self.assertNotIsInstance(cm.exception, GhNotAuthenticated)

    def test_gh_not_installed(self):
        def runner(args):
            raise FileNotFoundError("gh")

        with self.assertRaises(GhNotInstalled):
            Gh(runner).check_auth()


SAML = {
    "data": {"viewer": {"login": "x"}, "organization": None},
    "errors": [
        {
            "type": "FORBIDDEN",
            "message": "Resource protected by organization SAML enforcement. "
            "You must grant your OAuth token access to this organization.",
        }
    ],
}


class GraphqlTests(unittest.TestCase):
    def test_graphql_saml_error(self):
        # gh exits 1 when the payload has errors; stdout still has the JSON.
        with self.assertRaises(SsoRequired):
            Gh(fake(1, json.dumps(SAML), "")).graphql("query{}", {})

    def test_graphql_returns_data(self):
        out = json.dumps({"data": {"viewer": {"login": "x"}}})
        self.assertEqual(
            Gh(fake(0, out)).graphql("query{}", {}), {"viewer": {"login": "x"}}
        )

    def test_graphql_other_errors_raise_gherror(self):
        out = json.dumps({"errors": [{"message": "boom"}]})
        with self.assertRaises(ghcli.GhError) as cm:
            Gh(fake(1, out)).graphql("query{}", {})
        self.assertNotIsInstance(cm.exception, SsoRequired)

    def test_graphql_nonjson_failure_raises_gherror(self):
        with self.assertRaises(ghcli.GhError):
            Gh(fake(1, "", "network down")).graphql("query{}", {})

    def test_graphql_variable_flags(self):
        r = fake(0, json.dumps({"data": {}}))
        Gh(r).graphql("q", {"n": 5, "b": True, "s": "x"})
        args = r.calls[0]
        self.assertEqual(args[:3], ["gh", "api", "graphql"])
        self.assertIn("query=q", args)
        # int/bool via -F, strings via -f
        self.assertEqual(args[args.index("n=5") - 1], "-F")
        self.assertEqual(args[args.index("b=true") - 1], "-F")
        self.assertEqual(args[args.index("s=x") - 1], "-f")


class GraphqlPartialTests(unittest.TestCase):
    def test_partial_returns_data_and_errors_without_raising(self):
        out = json.dumps(SAML)
        data, errors = Gh(fake(1, out)).graphql_partial("q", {})
        self.assertEqual(data["viewer"], {"login": "x"})
        self.assertEqual(len(errors), 1)
        self.assertIn("SAML", errors[0]["message"])

    def test_partial_no_errors(self):
        data, errors = Gh(fake(0, json.dumps({"data": {"a": 1}}))).graphql_partial("q", {})
        self.assertEqual((data, errors), ({"a": 1}, []))

    def test_partial_no_json_raises_gherror(self):
        with self.assertRaises(ghcli.GhError):
            Gh(fake(1, "", "network down")).graphql_partial("q", {})

    def test_partial_not_authenticated(self):
        with self.assertRaises(GhNotAuthenticated):
            Gh(fake(1, "", "To log in, run: gh auth login")).graphql_partial("q", {})

    def test_partial_not_installed(self):
        def runner(args):
            raise FileNotFoundError("gh")

        with self.assertRaises(GhNotInstalled):
            Gh(runner).graphql_partial("q", {})

    def test_graphql_unchanged_still_raises_sso(self):
        with self.assertRaises(SsoRequired):
            Gh(fake(1, json.dumps(SAML))).graphql("q", {})


class RestTests(unittest.TestCase):




    def test_default_runner_forces_utf8(self):
        import subprocess
        from unittest import mock
        with mock.patch.object(subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            ghcli.default_runner(["gh"])
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs.get("encoding"), "utf-8")
        self.assertEqual(kwargs.get("errors"), "replace")
        self.assertNotIn("text", kwargs)



class RestGetTests(unittest.TestCase):
    def test_rest_get_builds_get_with_fields_and_parses(self):
        r = fake(0, json.dumps({"total_count": 2, "items": []}))
        data = Gh(r).rest_get("search/commits", {"q": "author:x org:y", "per_page": 100, "page": 2})
        self.assertEqual(data["total_count"], 2)
        self.assertEqual(r.calls[0], ["gh", "api", "-X", "GET", "search/commits",
                                      "-f", "q=author:x org:y", "-f", "per_page=100", "-f", "page=2"])

    def test_rest_get_saml_raises_sso_required(self):
        with self.assertRaises(SsoRequired):
            Gh(fake(1, '{"message":"Resource protected by organization SAML enforcement."}',
                    "gh: HTTP 403")).rest_get("search/commits", {})

    def test_rest_get_secondary_rate_limit(self):
        out = '{"message":"You have exceeded a secondary rate limit. Please wait a few minutes"}'
        with self.assertRaises(ghcli.RateLimited) as ctx:
            Gh(fake(1, out, "gh: You have exceeded a secondary rate limit. (HTTP 403)")).rest_get("search/commits", {})
        self.assertIsInstance(ctx.exception, ghcli.GhError)
        self.assertEqual(str(ctx.exception), "limite de busca do GitHub atingido; tente de novo em alguns minutos")

    def test_rest_get_http_429_and_abuse_are_rate_limit(self):
        for err in ("gh: HTTP 429", "gh: You have triggered an abuse detection mechanism (HTTP 403)",
                    "gh: API rate limit exceeded (HTTP 403)"):
            with self.assertRaises(ghcli.RateLimited):
                Gh(fake(1, "", err)).rest_get("search/commits", {})

    def test_rest_get_plain_403_is_not_rate_limit(self):
        out = '{"message":"Although you appear to have the correct authorization credentials, the organization has an IP allow list enabled"}'
        with self.assertRaises(ghcli.GhError) as ctx:
            Gh(fake(1, out, "gh: HTTP 403")).rest_get("search/commits", {})
        self.assertNotIsInstance(ctx.exception, ghcli.RateLimited)

    def test_rest_get_other_error(self):
        with self.assertRaises(ghcli.GhError) as ctx:
            Gh(fake(1, "", "gh: HTTP 500")).rest_get("search/commits", {})
        self.assertNotIsInstance(ctx.exception, ghcli.RateLimited)

    def test_rest_get_invalid_json(self):
        with self.assertRaises(ghcli.GhError):
            Gh(fake(0, "nao-json")).rest_get("search/commits", {})

    def test_rest_get_not_authenticated(self):
        with self.assertRaises(GhNotAuthenticated):
            Gh(fake(1, "", "gh: HTTP 401 Bad credentials")).rest_get("search/commits", {})


class GraphqlRateLimitTests(unittest.TestCase):
    def test_graphql_secondary_rate_limit_without_json(self):
        with self.assertRaises(ghcli.RateLimited):
            Gh(fake(1, "", "gh: You have exceeded a secondary rate limit (HTTP 403)")).graphql("q", {})

    def test_graphql_rate_limited_error_type(self):
        out = json.dumps({"errors": [{"type": "RATE_LIMITED", "message": "API rate limit exceeded for user"}]})
        with self.assertRaises(ghcli.RateLimited):
            Gh(fake(0, out)).graphql("q", {})

    def test_graphql_rate_limit_json_body(self):
        out = json.dumps({"message": "You have exceeded a secondary rate limit."})
        with self.assertRaises(ghcli.RateLimited):
            Gh(fake(1, out, "gh: HTTP 403")).graphql("q", {})
        with self.assertRaises(ghcli.RateLimited):
            Gh(fake(1, out, "gh: HTTP 403")).graphql_partial("q", {})

    def test_graphql_plain_403_is_not_rate_limit(self):
        with self.assertRaises(ghcli.GhError) as ctx:
            Gh(fake(1, "", "gh: HTTP 403")).graphql("q", {})
        self.assertNotIsInstance(ctx.exception, ghcli.RateLimited)

    def test_partial_rate_limit_without_json(self):
        with self.assertRaises(ghcli.RateLimited):
            Gh(fake(1, "", "gh: secondary rate limit (HTTP 403)")).graphql_partial("q", {})

    def test_no_dead_slurp_code(self):
        self.assertFalse(hasattr(Gh, "rest_paginated"))
        self.assertFalse(hasattr(ghcli, "GhTooOld"))


if __name__ == "__main__":
    unittest.main()
