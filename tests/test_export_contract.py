from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_export_contract`
    from tests import _path  # noqa: F401

import build

SAFARI = ("Seu navegador bloqueou a imagem. Abra este arquivo no Chrome, Edge ou Firefox para salvar. "
          "No iPhone, todos os navegadores usam o mesmo motor do Safari: abra no computador.")


def parse_pdf(data: bytes) -> dict:
    """Valida um PDF 1.4 mínimo: cabeçalho, xref com offsets exatos, trailer e startxref."""
    assert data.startswith(b"%PDF-1.4\n"), data[:16]
    assert data.rstrip().endswith(b"%%EOF")
    m = re.search(rb"startxref\n(\d+)\n%%EOF\s*$", data)
    assert m, "startxref ausente"
    xref_at = int(m.group(1))
    assert data[xref_at:xref_at + 5] == b"xref\n", data[xref_at:xref_at + 20]
    head = re.match(rb"xref\n0 (\d+)\n", data[xref_at:])
    assert head, "cabeçalho da xref"
    size = int(head.group(1))
    pos = xref_at + head.end()
    entries = [data[pos + 20 * i: pos + 20 * (i + 1)] for i in range(size)]
    assert entries[0] == b"0000000000 65535 f \n", entries[0]
    for num, entry in enumerate(entries[1:], start=1):
        em = re.match(rb"(\d{10}) 00000 n \n$", entry)
        assert em, (num, entry)
        off = int(em.group(1))
        expected = b"%d 0 obj" % num
        assert data[off:off + len(expected)] == expected, (num, off, data[off:off + 16])
    trailer = data[pos + 20 * size:]
    tm = re.match(rb"trailer\n<< /Size (\d+) /Root 1 0 R >>\n", trailer)
    assert tm and int(tm.group(1)) == size, trailer[:60]
    pages = re.findall(rb"/Type /Page\b", data)
    count = re.search(rb"/Type /Pages /Kids \[[^\]]*\] /Count (\d+)", data)
    assert count, "objeto Pages"
    boxes = re.findall(rb"/MediaBox \[0 0 (\d+) (\d+)\]", data)
    return {"objects": size - 1, "pages": len(pages), "count": int(count.group(1)), "boxes": boxes}


class ExportContractTests(unittest.TestCase):
    def setUp(self):
        self.template = build.load_template()

    def test_export_api_defined(self):
        self.assertTrue("window.__retrato" in self.template, "window.__retrato")
        self.assertTrue("window.__carrossel" in self.template, "window.__carrossel")
        self.assertTrue("function buildPdf" in self.template, "function buildPdf")

    def test_safari_warning_text(self):
        self.assertTrue(SAFARI in self.template, SAFARI)

    def test_export_ui_labels(self):
        for label in ("Salvar pra story", "Baixar todos (ZIP)", "Baixar carrossel (PDF)", "Salvar pôster 4:5",
                      "Copiar legenda", "salvar este cartão"):
            self.assertTrue(label in self.template, label)

    def test_svg_image_warmed_before_draw(self):
        # R13: a imagem SVG passa pelo aquecimento (draw descartável + nova carga) antes do drawImage final
        self.assertTrue("function warmImg" in self.template, "function warmImg")
        self.assertTrue("warmImg('data:image/svg+xml" in self.template, "snapshot usa warmImg")

    def test_credit_on_exported_images(self):
        self.assertTrue("@JulioAugustoS · git-sky" in self.template, "@JulioAugustoS · git-sky")

    def test_csp_stays_offline(self):
        m = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', self.template)
        self.assertTrue(m)
        csp = m.group(1)
        self.assertIn("default-src 'none'", csp)
        self.assertNotRegex(csp, r"https?:")
        self.assertNotIn("connect-src", csp)

    def test_identities_keep_original_case(self):
        # org e login não passam pelo text-transform: lowercase dos rótulos
        self.assertTrue(re.search(r"\.lbl\.id\s*\{[^}]*text-transform:\s*none", self.template), ".lbl.id")
        self.assertTrue("lbl(orgName, 'id')" in self.template, "lbl(orgName, 'id')")
        self.assertTrue("lbl('@' + login, 'id')" in self.template, "lbl('@' + login, 'id')")


@unittest.skipUnless(shutil.which("node"), "node ausente: buildPdf validado só no navegador")
class BuildPdfTests(unittest.TestCase):
    """Executa a função pura buildPdf do template (via node) e valida os bytes em Python."""

    def run_build_pdf(self, pages: int, width: int = 1080, height: int = 1350) -> bytes:
        template = build.load_template()
        m = re.search(r"/\* buildPdf:start \*/(.*?)/\* buildPdf:end \*/", template, re.S)
        self.assertTrue(m, "marcadores buildPdf:start/end ausentes")
        # JPEGs falsos (só bytes): buildPdf não decodifica, só embute
        script = m.group(1) + """
var jpegs = [];
for (var i = 0; i < %d; i++) jpegs.push(new Uint8Array([0xff, 0xd8, 0xff, 0xe0, i, 0x00, 0x0a, 0xff, 0xd9]));
process.stdout.write(Buffer.from(buildPdf(jpegs, %d, %d)).toString('base64'));
""" % (pages, width, height)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pdf.js")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(script)
            out = subprocess.run(["node", path], capture_output=True, check=True, timeout=30)
        import base64
        return base64.b64decode(out.stdout)

    def test_valid_pdf_with_one_page_per_image(self):
        info = parse_pdf(self.run_build_pdf(13))
        self.assertEqual(info["pages"], 13)
        self.assertEqual(info["count"], 13)
        self.assertEqual(info["objects"], 2 + 3 * 13)
        self.assertEqual(set(info["boxes"]), {(b"1080", b"1350")})

    def test_single_page(self):
        data = self.run_build_pdf(1)
        info = parse_pdf(data)
        self.assertEqual(info["pages"], 1)
        self.assertIn(b"/Filter /DCTDecode", data)
        self.assertIn(b"/ColorSpace /DeviceRGB", data)
        self.assertIn(b"/BitsPerComponent 8", data)
        self.assertIn(b"q 1080 0 0 1350 0 0 cm /Im0 Do Q", data)

    def test_rejects_empty_and_more_than_15(self):
        for pages in (0, 16):
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_build_pdf(pages)


@unittest.skipUnless(shutil.which("node"), "node ausente: buildZip validado só no navegador")
class BuildZipTests(unittest.TestCase):
    """Executa a função pura buildZip do template (via node) e valida o ZIP com zipfile."""

    def run_build_zip(self, entries: list) -> bytes:
        import base64
        import json
        template = build.load_template()
        m = re.search(r"/\* buildZip:start \*/(.*?)/\* buildZip:end \*/", template, re.S)
        self.assertTrue(m, "marcadores buildZip:start/end ausentes")
        payload = json.dumps([[n, base64.b64encode(b).decode()] for n, b in entries])
        script = m.group(1) + """
var entries = %s.map(function (e) { return { name: e[0], bytes: new Uint8Array(Buffer.from(e[1], 'base64')) }; });
process.stdout.write(Buffer.from(buildZip(entries)).toString('base64'));
""" % payload
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "zip.js")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(script)
            out = subprocess.run(["node", path], capture_output=True, check=True, timeout=30)
        return base64.b64decode(out.stdout)

    def test_valid_zip_keeps_order_names_and_bytes(self):
        import io
        import zipfile
        files = [("01-abertura.png", b"\x89PNG\r\n\x1a\nAAA"), ("02-primeira-luz.png", bytes(range(256)) * 40),
                 ("14-poster.png", b"")]
        data = self.run_build_zip(files)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), [n for n, _ in files])
            for n, b in files:
                self.assertEqual(z.read(n), b)
                self.assertEqual(z.getinfo(n).compress_type, zipfile.ZIP_STORED)

    def test_utf8_names(self):
        import io
        import zipfile
        data = self.run_build_zip([("03-relógio.png", b"x")])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(z.namelist(), ["03-relógio.png"])

    def test_rejects_empty(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_build_zip([])


if __name__ == "__main__":
    unittest.main()
