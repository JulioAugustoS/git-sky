"""Thin wrapper around the `gh` CLI. Stdlib only; runner is injectable for tests."""
from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Callable, Dict, List, Optional, Tuple

Runner = Callable[[List[str]], Tuple[int, str, str]]


class GhError(Exception):
    pass


class GhNotInstalled(GhError):
    pass


class GhNotAuthenticated(GhError):
    pass


class MissingScope(GhError):
    def __init__(self, scope: str):
        super().__init__("token sem o escopo %s" % scope)
        self.scope = scope


class GhTooOld(GhError):
    """gh sem `--slurp` (< 2.48). A mensagem não carrega nomes de repo e pode ser exibida."""

    def __init__(self):
        super().__init__("atualize o gh (≥ 2.48)")


class RateLimited(GhError):
    """Limite (primário ou secundário) da busca do GitHub. Mensagem segura para exibir."""

    def __init__(self):
        super().__init__("limite de busca do GitHub atingido; tente de novo em alguns minutos")


class SsoRequired(GhError):
    def __init__(self, org: Optional[str] = None):
        super().__init__("SAML SSO exigido para a organização")
        self.org = org


def default_runner(args: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


_SCOPES_HEADER_RE = re.compile(r"^x-oauth-scopes:[ \t]*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)
_RATE_RE = re.compile(r"rate limit|HTTP 403|HTTP 429", re.IGNORECASE)
_UNAUTH_RE = re.compile(r"gh auth login|not logged|HTTP 401|401 Unauthorized|Bad credentials", re.IGNORECASE)


class Gh:
    def __init__(self, runner: Runner = default_runner):
        self._run = runner

    def _exec(self, args: List[str]) -> Tuple[int, str, str]:
        try:
            return self._run(args)
        except FileNotFoundError:
            raise GhNotInstalled("gh não encontrado no PATH") from None

    def check_auth(self) -> List[str]:
        # Scopes of the ACTIVE token come from the X-OAuth-Scopes response header.
        rc, out, err = self._exec(["gh", "api", "-i", "user"])
        if rc != 0:
            if _UNAUTH_RE.search("%s\n%s" % (out, err)):
                raise GhNotAuthenticated("gh não está autenticado (gh auth login)")
            raise GhError("falha em gh api user (código %d): %s" % (rc, err.strip()[:200]))
        m = _SCOPES_HEADER_RE.search(out.replace("\r", "").split("\n\n", 1)[0])
        if not m:
            # fine-grained PATs / app tokens send no scopes header: nothing to verify
            return []
        scopes = [x.strip() for x in m.group(1).split(",") if x.strip()]
        if "read:org" not in scopes and "admin:org" not in scopes:
            raise MissingScope("read:org")
        return scopes

    def graphql(self, query: str, variables: dict) -> dict:
        args = ["gh", "api", "graphql", "-f", "query=%s" % query]
        for key, value in variables.items():
            if isinstance(value, bool):
                args += ["-F", "%s=%s" % (key, "true" if value else "false")]
            elif isinstance(value, int):
                args += ["-F", "%s=%d" % (key, value)]
            else:
                args += ["-f", "%s=%s" % (key, value)]
        rc, out, err = self._exec(args)
        try:
            payload = json.loads(out) if out.strip() else None
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise GhError("falha em gh api graphql (código %d): %s" % (rc, err.strip()[:200]))
        errors = payload.get("errors")
        if errors:
            if any("SAML" in str(e.get("message", "")) for e in errors if isinstance(e, dict)):
                raise SsoRequired()
            msgs = "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))
            raise GhError("erro GraphQL: %s" % msgs[:300])
        if rc != 0:
            raise GhError("falha em gh api graphql (código %d): %s" % (rc, err.strip()[:200]))
        return payload.get("data") or {}

    def graphql_partial(self, query: str, variables: dict) -> Tuple[dict, List[dict]]:
        """Como `graphql`, mas devolve (data, errors) sem levantar por erros GraphQL.

        Útil quando parte da resposta é válida (ex.: uma org com SAML entre várias).
        Ainda levanta GhNotInstalled e GhError se não houver JSON algum.
        """
        args = ["gh", "api", "graphql", "-f", "query=%s" % query]
        for key, value in variables.items():
            if isinstance(value, bool):
                args += ["-F", "%s=%s" % (key, "true" if value else "false")]
            elif isinstance(value, int):
                args += ["-F", "%s=%d" % (key, value)]
            else:
                args += ["-f", "%s=%s" % (key, value)]
        rc, out, err = self._exec(args)
        try:
            payload = json.loads(out) if out.strip() else None
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            if _UNAUTH_RE.search("%s\n%s" % (out, err)):
                raise GhNotAuthenticated("gh não está autenticado (gh auth login)")
            raise GhError("falha em gh api graphql (código %d): %s" % (rc, err.strip()[:200]))
        errors = [e for e in (payload.get("errors") or []) if isinstance(e, dict)]
        data = payload.get("data") or {}
        if rc != 0 and not data and not errors:
            raise GhError("falha em gh api graphql (código %d): %s" % (rc, err.strip()[:200]))
        return data, errors

    def rest_paginated(self, path: str) -> List[dict]:
        rc, out, err = self._exec(["gh", "api", "--paginate", "--slurp", path])
        if rc != 0:
            if "SAML" in out or "SAML" in err:
                raise SsoRequired()
            if re.search(r"unknown flag", err, re.IGNORECASE):
                raise GhTooOld()
            raise GhError("falha em gh api %s (código %d): %s" % (path, rc, err.strip()[:200]))
        try:
            pages = json.loads(out)
        except ValueError:
            raise GhError("resposta inválida de gh api %s" % path) from None
        items: List[dict] = []
        for page in pages:
            if isinstance(page, list):
                items.extend(page)
            else:
                items.append(page)
        return items

    def rest_get(self, path: str, params: Dict[str, Any]) -> dict:
        """`gh api -X GET path -f k=v ...` (uma página, sem --paginate). Devolve o JSON."""
        args = ["gh", "api", "-X", "GET", path]
        for key, value in params.items():
            args += ["-f", "%s=%s" % (key, value)]
        rc, out, err = self._exec(args)
        if rc != 0:
            text = "%s\n%s" % (out, err)
            if "SAML" in text:
                raise SsoRequired()
            if _UNAUTH_RE.search(text):
                raise GhNotAuthenticated("gh não está autenticado (gh auth login)")
            if _RATE_RE.search(text):
                raise RateLimited()
            raise GhError("falha em gh api %s (código %d): %s" % (path, rc, err.strip()[:200]))
        try:
            payload = json.loads(out)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise GhError("resposta inválida de gh api %s" % path)
        return payload
