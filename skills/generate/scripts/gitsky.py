"""CLI do git-sky.

Uso:
  gitsky.py coletar [--org LOGIN] [--ano N] [--tz IANA] [--saida DIR] [--sem-org]
                    [--branches "develop,stg,release/*" | --so-padrao]
  gitsky.py montar [--saida DIR] [--abrir]
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.request
import webbrowser
from datetime import datetime
from typing import Callable, List, Optional, Tuple

import build
import collect
from ghcli import (Gh, GhError, GhNotAuthenticated, GhNotInstalled, MissingScope, RateLimited,
                   SsoRequired)
import aggregate

SSO_URL = "https://github.com/settings/connections/applications"
SSO_HIDDEN_MSG = ("há org(s) que exigem SSO e não puderam ser listadas: "
                  "autorize o token do gh em %s" % SSO_URL)


def default_tz() -> str:
    """Fuso IANA do sistema (TZ ou /etc/localtime); `UTC` se não der para descobrir."""
    candidates = [os.environ.get("TZ", "")]
    try:
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            candidates.append(target.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    for name in candidates:
        name = name.lstrip(":")
        if name:
            try:
                aggregate.get_zone(name)
                return name
            except ValueError:
                continue
    return "UTC"


def default_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "git-sky"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # nosec - URL de avatar do próprio GitHub
        return resp.read()


def _avatar_url(url: str) -> str:
    return url + ("&" if "?" in url else "?") + "s=256"


def _save_avatar(fetch: Callable[[str], bytes], url: Optional[str], path: str, label: str) -> None:
    if not url:
        return
    try:
        data = fetch(_avatar_url(url))
        with open(path, "wb") as fh:
            fh.write(data)
    except Exception as err:  # rede/IO: o template cai nas iniciais
        print("aviso: não consegui baixar o avatar (%s): %s" % (label, type(err).__name__), file=sys.stderr)


def _error_message(err: Exception, org: Optional[str] = None) -> str:
    if isinstance(err, MissingScope):
        return "rode: gh auth refresh -s read:org"
    if isinstance(err, SsoRequired):
        return ("a org%s exige SSO: autorize o token do gh em %s "
                "(ou rode gh auth refresh) e tente de novo" % (" (%s)" % org if org else "", SSO_URL))
    if isinstance(err, RateLimited):
        return str(err)
    if isinstance(err, GhNotAuthenticated):
        return "rode: gh auth login"
    if isinstance(err, GhNotInstalled):
        return "gh não encontrado: instale em https://cli.github.com e rode: gh auth login"
    # texto de GhError pode conter caminhos com nomes de repo: só o tipo
    return "falha ao consultar o GitHub (%s); confira a conexão e o login do gh" % type(err).__name__


def _coletar(args: argparse.Namespace, gh: Gh, now: Optional[datetime],
             fetch: Callable[[str], bytes], sleep: Callable[[float], None],
             monotonic: Callable[[], float]) -> int:
    tz = args.tz or default_tz()
    try:
        zone = aggregate.get_zone(tz)
    except ValueError:
        print("fuso inválido: %s" % tz, file=sys.stderr)
        return 1
    now = now or datetime.now(zone)
    year = args.ano or now.year

    try:
        gh.check_auth()
        if not args.org:
            orgs, sso_hidden = collect.list_orgs_ex(gh, year, now, sleep, monotonic)
            if not orgs:
                if sso_hidden:
                    print(SSO_HIDDEN_MSG)
                print("Você não faz parte de nenhuma org visível para este token.")
                return 1
            print("Suas orgs em %d:" % year)
            for o in orgs:
                if o.get("sso_required"):
                    print("  %s  (exige SSO — autorize o token)" % o["login"])
                else:
                    print("  %s  %d contribuições" % (o["login"], o["contributions"]))
            if sso_hidden:
                print(SSO_HIDDEN_MSG)
            print("escolha uma org com --org")
            return 2
        dados = collect.collect(gh, args.org, year, tz, now, hide_org=args.sem_org,
                                sleep=sleep, monotonic=monotonic, branches=args.branch_patterns)
    except collect.OrgNotFound as err:
        print("org não encontrada entre as suas orgs: %s (rode sem --org para listar)" % args.org,
              file=sys.stderr)
        if err.sso_hidden:
            print(SSO_HIDDEN_MSG, file=sys.stderr)
        return 1
    except ValueError as err:
        print(str(err), file=sys.stderr)
        return 1
    except GhError as err:
        print(_error_message(err, args.org), file=sys.stderr)
        return 1

    saida = os.path.abspath(os.path.expanduser(args.saida))
    os.makedirs(saida, exist_ok=True)
    path = os.path.join(saida, "dados.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(dados, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    # nunca deixar avatar nem texto (nota/legendas) de execução anterior: podem ser de outra org
    for stale in ("avatar-org.png", "avatar-pessoa.png",
                  "nota.txt", "legenda-stories.txt", "legenda-linkedin.txt"):
        try:
            os.remove(os.path.join(saida, stale))
        except FileNotFoundError:
            pass
    if dados["org"]:
        _save_avatar(fetch, dados["org"]["avatar_url"], os.path.join(saida, "avatar-org.png"), "org")
    _save_avatar(fetch, dados["person"]["avatar_url"], os.path.join(saida, "avatar-pessoa.png"), "pessoa")

    t = dados["totals"]
    print("commits %d · PRs %d (%d merged) · reviews %d · issues %d · repos %d"
          % (t["commits"], t["prs_opened"], t["prs_merged"], t["prs_reviewed"], t["issues"], t["repos"]))
    print("persona: %s" % dados["persona"]["name"])
    print("gravado em %s" % path)
    return 0


def _montar(args: argparse.Namespace, opener: Callable[[str], object]) -> int:
    saida = os.path.abspath(os.path.expanduser(args.saida))
    if not os.path.isfile(os.path.join(saida, "dados.json")):
        print("não achei dados.json em %s; rode primeiro: gitsky.py coletar --org <org>" % saida,
              file=sys.stderr)
        return 1
    try:
        path = build.montar(saida)
    except (ValueError, KeyError, TypeError) as err:  # JSONDecodeError é ValueError
        print("dados.json inválido em %s (%s); rode de novo: gitsky.py coletar --org <org>"
              % (saida, type(err).__name__), file=sys.stderr)
        return 1
    print("cartões gerados em %s" % path)
    if args.abrir:
        opener(pathlib.Path(path).as_uri())
    return 0


def _branch_patterns(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Tuple[str, ...]:
    """Padrões de branch do `coletar`: lista padrão, `--branches` ou nada (`--so-padrao`)."""
    if args.so_padrao and args.branches is not None:
        parser.error("use --branches ou --so-padrao, não os dois")
    if args.so_padrao:
        return ()
    if args.branches is None:
        return collect.DEFAULT_BRANCHES
    patterns = tuple(p.strip() for p in args.branches.split(",") if p.strip())
    if not patterns:
        parser.error("--branches vazio: passe ao menos um padrão (ou use --so-padrao)")
    return patterns


def main(argv: Optional[List[str]] = None, gh: Optional[Gh] = None,
         now: Optional[datetime] = None,
         fetch: Optional[Callable[[str], bytes]] = None,
         opener: Optional[Callable[[str], object]] = None,
         sleep: Optional[Callable[[float], None]] = None,
         monotonic: Optional[Callable[[], float]] = None) -> int:
    parser = argparse.ArgumentParser(prog="gitsky")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coletar", help="coleta contribuições de uma org e grava dados.json")
    c.add_argument("--org", help="login da org")
    c.add_argument("--ano", type=int, help="ano (padrão: o atual)")
    c.add_argument("--tz", help="fuso IANA (padrão: o do sistema)")
    c.add_argument("--saida", default="~/git-sky", help="pasta de saída (padrão: ~/git-sky)")
    c.add_argument("--sem-org", action="store_true", help="não inclui nome/avatar da org")
    c.add_argument("--branches", metavar="PADRÕES",
                   help="branches lidas além da padrão, separadas por vírgula (glob; substitui a lista "
                        "padrão: %s)" % ",".join(collect.DEFAULT_BRANCHES))
    c.add_argument("--so-padrao", action="store_true",
                   help="só a branch padrão de cada repo (sem branches de integração)")
    m = sub.add_parser("montar", help="gera o HTML dos cartões a partir de dados.json")
    m.add_argument("--saida", default="~/git-sky", help="pasta com dados.json (padrão: ~/git-sky)")
    m.add_argument("--abrir", action="store_true", help="abre o HTML no navegador")
    args = parser.parse_args(argv)
    if args.cmd == "coletar":
        args.branch_patterns = _branch_patterns(c, args)
    if args.cmd == "montar":
        return _montar(args, opener or webbrowser.open)
    return _coletar(args, gh or Gh(), now, fetch or default_fetch,
                    sleep or time.sleep, monotonic or time.monotonic)


if __name__ == "__main__":
    sys.exit(main())
