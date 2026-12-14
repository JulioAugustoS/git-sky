from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest
from datetime import date, timedelta

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_build`
    from tests import _path  # noqa: F401

import build
import gitsky

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def sample_dados(kind: str = "normal") -> dict:
    """dados.json sintético no shape de collect.collect (sem dado real)."""
    year = 2026
    start = date(year, 1, 1)
    days = []
    for i in range(348):
        d = start + timedelta(days=i)
        if kind == "zero":
            count = 0
        else:
            count = 0 if d.weekday() >= 5 or (i * 7919) % 11 == 0 else (i * 31) % 9 + 1
        days.append({"date": d.isoformat(), "count": count})
    active = sum(1 for d in days if d["count"] > 0)
    zero = kind == "zero"
    dados = {
        "version": "0.1.0", "year": year, "tz": "America/Sao_Paulo",
        "window": {"from": "2026-01-01", "to": "2026-12-14", "partial": True, "days_elapsed": 348},
        "person": {"login": "astro-dev", "name": "Astro Dev",
                   "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4"},
        "org": {"login": "acme", "name": "Acme Labs",
                "avatar_url": "https://avatars.githubusercontent.com/u/2?v=4"},
        "totals": {"commits": 0 if zero else 1284, "prs_opened": 0 if zero else 87,
                   "prs_merged": 0 if zero else 79, "merge_rate": 0.0 if zero else 0.908,
                   "prs_reviewed": 0 if zero else 142, "reviews": 0 if zero else 203,
                   "issues": 0 if zero else 12, "repos": 0 if zero else 14,
                   "lines_added": 0 if zero else 48213, "lines_deleted": 0 if zero else 19870,
                   "contributions": sum(d["count"] for d in days)},
        "calendar": {"days": days, "active_days": active, "longest_streak": 0 if zero else 23,
                     "biggest_day": None if zero else {"date": "2026-03-10", "count": 41}},
        "first_commit": None if zero else "2026-01-05",
        "languages": [] if zero else [
            {"name": "TypeScript", "pct": 48.2}, {"name": "Go", "pct": 21.5},
            {"name": "Python", "pct": 12.0}, {"name": "Shell", "pct": 4.1}, {"name": "HCL", "pct": 2.3}],
        "clock": None if zero else {"by_hour": [0, 0, 1, 0, 0, 0, 0, 2, 9, 30, 64, 80, 41, 55, 96,
                                                120, 88, 70, 31, 12, 8, 3, 1, 0],
                                    "peak_hour": 15, "shift": "tarde"},
        "persona": {"id": "cometa", "name": "Cometa",
                    "line": "Passagens intensas, brilho que fica na memória."} if zero else
                   {"id": "estrela-guia", "name": "Estrela-guia",
                    "line": "Você iluminou o caminho dos outros mais do que o seu."},
        "limits": ["commits contam só a branch padrão; squash merge conta 1"],
    }
    if kind == "hostil":
        dados["person"]["name"] = "</script><script>alert(1)</script>"
        dados["person"]["login"] = "um-login-bem-comprido-demais-x"
        dados["org"]["login"] = "organizacao-com-nome-muito-longo-mesmo"
        dados["org"]["name"] = "<img src=x onerror=alert(2)> &   Org"
    return dados


def fonts() -> dict:
    return {k: b"FONT" + k.encode() for k in build.FONT_FILES}


def embedded(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="gitsky-data">(.*?)</script>', html, re.S)
    assert m, "bloco gitsky-data ausente"
    return json.loads(m.group(1))


class BuildHtmlTests(unittest.TestCase):
    def setUp(self):
        self.template = build.load_template()

    def html(self, dados=None, texts=None, avatars=None):
        return build.build_html(dados or sample_dados(), texts or {}, self.template, fonts(), avatars or {})

    def test_html_has_no_external_urls(self):
        out = self.html(avatars={"org": PNG, "person": PNG})
        allowed = ("https://github.com/JulioAugustoS/git-sky", "https://github.com/JulioAugustoS",
                   "http://www.w3.org/")
        for m in re.finditer(r"https?://[^\s\"'<>)]*", out):
            self.assertTrue(m.group(0).startswith(allowed), m.group(0))
        lowered = out.lower()
        for needle in ("<link", 'src="http', "src='http", "@import", "url(http", "url('http", 'url("http'):
            self.assertNotIn(needle, lowered)
        self.assertNotIn("avatars.githubusercontent.com", out)

    def test_avatar_embedded_or_initials(self):
        out = self.html(avatars={"org": PNG})
        self.assertIn("data:image/png;base64,", out)
        data = embedded(out)
        self.assertTrue(data["avatars"]["org"].startswith("data:image/png;base64,"))
        self.assertIsNone(data["avatars"]["person"])
        no_avatar = embedded(self.html())
        self.assertIsNone(no_avatar["avatars"]["org"])
        self.assertEqual(no_avatar["initials"]["org"], "AL")
        self.assertEqual(no_avatar["initials"]["person"], "AD")

    def test_avatar_jpeg_mime(self):
        data = embedded(self.html(avatars={"person": JPEG}))
        self.assertTrue(data["avatars"]["person"].startswith("data:image/jpeg;base64,"))

    def test_avatar_unknown_bytes_ignored(self):
        data = embedded(self.html(avatars={"person": b"<svg onload=alert(1)>"}))
        self.assertIsNone(data["avatars"]["person"])

    def test_org_hidden_never_embeds_org_avatar(self):
        dados = sample_dados()
        dados["org"] = None
        out = self.html(dados=dados, avatars={"org": PNG})
        data = embedded(out)
        self.assertIsNone(data["avatars"]["org"])
        self.assertIsNone(data["dados"]["org"])

    def test_script_injection_escaped(self):
        out = self.html(dados=sample_dados("hostil"))
        self.assertNotIn("</script><script>alert(1)", out)
        self.assertNotIn("<img src=x", out)
        self.assertNotIn(" ", out)
        data = embedded(out)
        self.assertEqual(data["dados"]["person"]["name"], "</script><script>alert(1)</script>")

    def test_fonts_embedded(self):
        out = self.html()
        self.assertIn("@font-face", out)
        self.assertIn("data:font/ttf;base64,", out)

    def test_texts_injected(self):
        texts = {"nota": "Um ano de céu limpo.", "legenda_stories": "meu ano 🌌",
                 "legenda_linkedin": "Retrospectiva <b>2026</b>"}
        out = self.html(texts=texts)
        data = embedded(out)
        self.assertEqual(data["texts"], texts)
        self.assertNotIn("<b>2026</b>", out)

    def test_empty_texts_become_null(self):
        data = embedded(self.html(texts={"nota": "  \n "}))
        self.assertIsNone(data["texts"]["nota"])
        self.assertIsNone(data["texts"]["legenda_stories"])

    def test_avatar_urls_not_embedded(self):
        data = embedded(self.html())
        self.assertNotIn("avatar_url", data["dados"]["person"])
        self.assertNotIn("avatar_url", data["dados"]["org"])

    def test_does_not_mutate_input(self):
        dados = sample_dados()
        before = copy.deepcopy(dados)
        self.html(dados=dados)
        self.assertEqual(dados, before)

    def test_template_exposes_js_contract(self):
        for needle in ("window.GITSKY", "window.__cards", "window.__setFormat", "window.__render"):
            self.assertIn(needle, self.template)

    def test_persona_hidden_when_zero_contributions(self):
        t = self.template
        self.assertIn("var hasActivity = n(t.contributions) > 0", t)
        self.assertIn("id: 'persona', label: 'a constelação do seu ano', show: hasActivity", t)
        self.assertIn("if (hasActivity) {", t)

    def test_no_forbidden_words(self):
        out = self.html()
        self.assertNotIn("wrapped", out.lower())
        self.assertIn("Projeto não oficial, sem vínculo com o GitHub, Inc.", out)
        self.assertIn("@JulioAugustoS", out)

    def test_output_filename(self):
        dados = sample_dados()
        dados["org"]["login"] = "acme"
        self.assertEqual(build.output_filename(dados), "git-sky-acme-2026.html")
        dados["org"] = None
        self.assertEqual(build.output_filename(dados), "git-sky-voce-2026.html")

    def test_output_filename_sanitized(self):
        dados = sample_dados()
        dados["org"]["login"] = "../Ev il"
        name = build.output_filename(dados)
        self.assertNotIn("/", name)
        self.assertTrue(re.fullmatch(r"git-sky-[a-z0-9-]+-2026\.html", name), name)


class MontarCliTests(unittest.TestCase):
    def run_cli(self, argv, opener=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = gitsky.main(argv, opener=opener)
        return code, out.getvalue(), err.getvalue()

    def test_montar_writes_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "dados.json"), "w", encoding="utf-8") as fh:
                json.dump(sample_dados(), fh)
            with open(os.path.join(tmp, "nota.txt"), "w", encoding="utf-8") as fh:
                fh.write("Nota do ano.\n")
            with open(os.path.join(tmp, "avatar-org.png"), "wb") as fh:
                fh.write(PNG)
            opened = []
            code, out, _ = self.run_cli(["montar", "--saida", tmp, "--abrir"], opener=opened.append)
            self.assertEqual(code, 0)
            path = os.path.join(tmp, "git-sky-acme-2026.html")
            self.assertTrue(os.path.isfile(path))
            with open(path, encoding="utf-8") as fh:
                html = fh.read()
            data = embedded(html)
            self.assertEqual(data["texts"]["nota"], "Nota do ano.")
            self.assertTrue(data["avatars"]["org"].startswith("data:image/png;base64,"))
            self.assertIn("data:font/ttf;base64,", html)
            self.assertEqual(len(opened), 1)
            self.assertTrue(opened[0].startswith("file://"))
            self.assertIn(path, out)

    def test_montar_missing_dados(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = self.run_cli(["montar", "--saida", tmp])
            self.assertEqual(code, 1)
            self.assertIn("rode primeiro: gitsky.py coletar --org <org>", err)

    def test_montar_invalid_dados(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "dados.json"), "w", encoding="utf-8") as fh:
                fh.write("{quebrado")
            code, _, err = self.run_cli(["montar", "--saida", tmp])
            self.assertEqual(code, 1)
            self.assertIn("dados.json", err)


if __name__ == "__main__":
    unittest.main()
