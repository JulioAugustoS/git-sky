from __future__ import annotations

import unittest

try:
    import _path  # noqa: F401
except ImportError:  # executed as `python -m unittest tests.test_persona`
    from tests import _path  # noqa: F401

from persona import pick


def totals(**kw):
    base = {
        "commits": 0, "prs_opened": 0, "prs_merged": 0, "merge_rate": 0.0,
        "prs_reviewed": 0, "reviews": 0, "issues": 0, "repos": 0,
        "lines_added": 0, "lines_deleted": 0, "contributions": 0,
    }
    base.update(kw)
    return base


def calendar(longest_streak=0):
    return {"days": [], "active_days": 0, "longest_streak": longest_streak,
            "biggest_day": None}


class PickTests(unittest.TestCase):
    def test_estrela_guia(self):
        r = pick(totals(prs_reviewed=10, prs_opened=0), calendar(), None)
        self.assertEqual(r["id"], "estrela-guia")
        self.assertEqual(r["name"], "Estrela-guia")
        self.assertEqual(r["line"], "Você iluminou o caminho dos outros mais do que o seu.")

    def test_coruja(self):
        r = pick(totals(), calendar(), {"by_hour": [0] * 24, "peak_hour": 3, "shift": "madrugada"})
        self.assertEqual(r["id"], "coruja")
        self.assertEqual(r["name"], "Coruja de constelação")
        self.assertEqual(r["line"], "Seu céu mais movimentado foi quando todo mundo dormia.")

    def test_supernova(self):
        r = pick(totals(prs_opened=5, lines_added=4000, lines_deleted=0), calendar(), None)
        self.assertEqual(r["id"], "supernova")
        self.assertEqual(r["name"], "Supernova")
        self.assertEqual(r["line"], "Quando você aparecia, era em explosão.")

    def test_orbita(self):
        r = pick(totals(), calendar(longest_streak=15), None)
        self.assertEqual(r["id"], "orbita")
        self.assertEqual(r["name"], "Órbita estável")
        self.assertEqual(r["line"], "Constância de planeta: dia após dia, no mesmo traçado.")

    def test_navegador(self):
        r = pick(totals(repos=10), calendar(), None)
        self.assertEqual(r["id"], "navegador")
        self.assertEqual(r["name"], "Navegador")
        self.assertEqual(r["line"], "Você cruzou mais céus do que a maioria vê num ano.")

    def test_cometa_fallback(self):
        r = pick(totals(), calendar(), {"by_hour": [0] * 24, "peak_hour": 15, "shift": "tarde"})
        self.assertEqual(r["id"], "cometa")
        self.assertEqual(r["name"], "Cometa")
        self.assertEqual(r["line"], "Passagens intensas, brilho que fica na memória.")

    def test_priority_review_beats_night(self):
        r = pick(
            totals(prs_reviewed=10, prs_opened=0),
            calendar(),
            {"by_hour": [0] * 24, "peak_hour": 2, "shift": "madrugada"},
        )
        self.assertEqual(r["id"], "estrela-guia")

    def test_all_zero_is_cometa(self):
        r = pick(totals(), calendar(), None)
        self.assertEqual(r["id"], "cometa")

    def test_missing_keys_default_to_zero(self):
        r = pick({}, {}, None)
        self.assertEqual(r["id"], "cometa")

    def test_clock_without_shift_does_not_crash(self):
        r = pick(totals(), calendar(), {"by_hour": [0] * 24, "peak_hour": None})
        self.assertEqual(r["id"], "cometa")

    def test_returns_new_dict_with_exact_keys(self):
        r = pick(totals(), calendar(), None)
        self.assertEqual(set(r.keys()), {"id", "name", "line"})


if __name__ == "__main__":
    unittest.main()
