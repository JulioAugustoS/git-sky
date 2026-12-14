"""Monta o HTML offline do git-sky a partir de dados.json + textos + avatares.

Tudo vai embutido num único arquivo: fontes em data URI, dados num bloco
`<script type="application/json">` com `<`, `>`, `&`, U+2028 e U+2029 escapados.
O template só renderiza texto via `textContent`.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import re
from typing import Any, Dict, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "assets"))
FONTS_DIR = os.path.join(ASSETS, "fonts")
TEMPLATE_PATH = os.path.join(ASSETS, "template.html")

FONT_FILES = {
    "serif": "InstrumentSerif-Regular.ttf",
    "serif_italic": "InstrumentSerif-Italic.ttf",
    "mono": "JetBrainsMono[wght].ttf",
}
TEXT_FILES = {
    "nota": "nota.txt",
    "legenda_stories": "legenda-stories.txt",
    "legenda_linkedin": "legenda-linkedin.txt",
}
AVATAR_FILES = {"org": "avatar-org.png", "person": "avatar-pessoa.png"}

DATA_MARKER = "__GITSKY_DATA__"
FONTS_MARKER = "/*__GITSKY_FONTS__*/"

_JSON_ESCAPES = {
    "<": "\\u003c", ">": "\\u003e", "&": "\\u0026",
    " ": "\\u2028", " ": "\\u2029",
}


def load_template() -> str:
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        return fh.read()


def load_fonts() -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for key, name in FONT_FILES.items():
        with open(os.path.join(FONTS_DIR, name), "rb") as fh:
            out[key] = fh.read()
    return out


def safe_json(value: Any) -> str:
    """JSON seguro para dentro de `<script>`: sem `</script>`, `<!--` nem separadores JS."""
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return re.sub("[<>&  ]", lambda m: _JSON_ESCAPES[m.group(0)], raw)


def image_mime(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None  # SVG e desconhecidos ficam de fora (nada de markup ativo)


def _data_uri(data: Optional[bytes]) -> Optional[str]:
    if not data:
        return None
    mime = image_mime(data)
    if mime is None:
        return None
    return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))


def initials(text: Optional[str]) -> str:
    words = re.findall(r"[^\W_]+", text or "", re.UNICODE)
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _clean_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.replace("\r\n", "\n").strip()
    return value or None


def _font_css(fonts: Dict[str, bytes]) -> str:
    faces = [
        ("Instrument Serif", "normal", "400", "serif"),
        ("Instrument Serif", "italic", "400", "serif_italic"),
        ("JetBrains Mono", "normal", "100 800", "mono"),
    ]
    css = []
    for family, style, weight, key in faces:
        data = base64.b64encode(fonts[key]).decode("ascii")
        css.append("@font-face{font-family:'%s';font-style:%s;font-weight:%s;font-display:block;"
                   "src:url(data:font/ttf;base64,%s) format('truetype');}" % (family, style, weight, data))
    return "\n".join(css)


def build_html(dados: Dict[str, Any], texts: Dict[str, str], template: str,
               fonts: Dict[str, bytes], avatars: Dict[str, bytes]) -> str:
    dados = copy.deepcopy(dados)
    org = dados.get("org")
    person = dados.get("person") or {}
    # URLs remotas nunca entram no HTML: avatares só como data URI
    person.pop("avatar_url", None)
    if org:
        org.pop("avatar_url", None)
    payload = {
        "dados": dados,
        "texts": {k: _clean_text(texts.get(k)) for k in TEXT_FILES},
        "avatars": {
            "org": _data_uri(avatars.get("org")) if org else None,
            "person": _data_uri(avatars.get("person")),
        },
        "initials": {
            "org": initials((org or {}).get("name") or (org or {}).get("login")) if org else None,
            "person": initials(person.get("name") or person.get("login")),
        },
    }
    if DATA_MARKER not in template or FONTS_MARKER not in template:
        raise ValueError("template sem marcadores do git-sky")
    out = template.replace(FONTS_MARKER, _font_css(fonts), 1)
    return out.replace(DATA_MARKER, safe_json(payload), 1)


def output_filename(dados: Dict[str, Any]) -> str:
    org = dados.get("org")
    slug = "voce"
    if org and org.get("login"):
        slug = re.sub(r"[^a-z0-9]+", "-", str(org["login"]).lower()).strip("-") or "org"
    return "git-sky-%s-%d.html" % (slug, int(dados["year"]))


def read_inputs(saida: str) -> Dict[str, Any]:
    """Lê dados.json (obrigatório), textos e avatares (opcionais) de `saida`."""
    with open(os.path.join(saida, "dados.json"), encoding="utf-8") as fh:
        dados = json.load(fh)
    texts: Dict[str, str] = {}
    for key, name in TEXT_FILES.items():
        path = os.path.join(saida, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                texts[key] = fh.read()
    avatars: Dict[str, bytes] = {}
    for key, name in AVATAR_FILES.items():
        path = os.path.join(saida, name)
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                avatars[key] = fh.read()
    return {"dados": dados, "texts": texts, "avatars": avatars}


def montar(saida: str) -> str:
    """Gera `<saida>/git-sky-<org|voce>-<ano>.html` e devolve o caminho."""
    inputs = read_inputs(saida)
    html = build_html(inputs["dados"], inputs["texts"], load_template(), load_fonts(), inputs["avatars"])
    path = os.path.join(saida, output_filename(inputs["dados"]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return path
