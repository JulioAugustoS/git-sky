"""Thin wrapper around the `gh` CLI. Stdlib only; runner is injectable for tests."""
from __future__ import annotations

import json
import re
import subprocess
from typing import Callable, List, Optional, Tuple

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


class SsoRequired(GhError):
    def __init__(self, org: Optional[str] = None):
        super().__init__("SAML SSO exigido para a organização")
        self.org = org


def default_runner(args: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(args, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


_SCOPES_RE = re.compile(r"Token scopes:\s*(.*)")


def _parse_scopes(text: str) -> List[str]:
    m = _SCOPES_RE.search(text)
    if not m:
        return []
    return re.findall(r"[\w:.\-]+", m.group(1).replace("'", " ").replace('"', " "))


class Gh:
    def __init__(self, runner: Runner = default_runner):
        self._run = runner

    def _exec(self, args: List[str]) -> Tuple[int, str, str]:
        try:
            return self._run(args)
        except FileNotFoundError:
            raise GhNotInstalled("gh não encontrado no PATH") from None

    def check_auth(self) -> List[str]:
        rc, out, err = self._exec(["gh", "auth", "status"])
        text = "%s\n%s" % (out, err)
        if rc != 0 and not _SCOPES_RE.search(text):
            raise GhNotAuthenticated("gh não está autenticado (gh auth login)")
        scopes = _parse_scopes(text)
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

    def rest_paginated(self, path: str) -> List[dict]:
        rc, out, err = self._exec(["gh", "api", "--paginate", "--slurp", path])
        if rc != 0:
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
