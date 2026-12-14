"""Personalidade do ano (regras puras, sem I/O) para o git-sky.

Regras avaliadas em ordem; a primeira que bater vence. `cometa` é o fallback.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

Totals = Dict[str, Any]
Calendar = Dict[str, Any]
Clock = Optional[Dict[str, Any]]
Predicate = Callable[[Totals, Calendar, Clock], bool]


def _num(d: Dict[str, Any], key: str) -> float:
    value = d.get(key, 0)
    return value if value is not None else 0


def _estrela_guia(t: Totals, c: Calendar, k: Clock) -> bool:
    reviewed = _num(t, "prs_reviewed")
    return reviewed >= 10 and reviewed >= _num(t, "prs_opened")


def _coruja(t: Totals, c: Calendar, k: Clock) -> bool:
    return k is not None and k.get("shift") == "madrugada"


def _supernova(t: Totals, c: Calendar, k: Clock) -> bool:
    opened = _num(t, "prs_opened")
    if opened < 5:
        return False  # também evita divisão por zero
    lines = _num(t, "lines_added") + _num(t, "lines_deleted")
    return lines / opened >= 800


def _orbita(t: Totals, c: Calendar, k: Clock) -> bool:
    return _num(c, "longest_streak") >= 15


def _navegador(t: Totals, c: Calendar, k: Clock) -> bool:
    return _num(t, "repos") >= 10


def _cometa(t: Totals, c: Calendar, k: Clock) -> bool:
    return True


RULES: List[Tuple[str, str, str, Predicate]] = [
    ("estrela-guia", "Estrela-guia",
     "Você iluminou o caminho dos outros mais do que o seu.", _estrela_guia),
    ("coruja", "Coruja de constelação",
     "Seu céu mais movimentado foi quando todo mundo dormia.", _coruja),
    ("supernova", "Supernova",
     "Quando você aparecia, era em explosão.", _supernova),
    ("orbita", "Órbita estável",
     "Constância de planeta: dia após dia, no mesmo traçado.", _orbita),
    ("navegador", "Navegador",
     "Você cruzou mais céus do que a maioria vê num ano.", _navegador),
    ("cometa", "Cometa",
     "Passagens intensas, brilho que fica na memória.", _cometa),
]


def pick(totals: Totals, calendar: Calendar, clock: Clock) -> Dict[str, str]:
    """Retorna a primeira personalidade cuja regra bate: {"id","name","line"}."""
    for rule_id, name, line, predicate in RULES:
        if predicate(totals, calendar, clock):
            return {"id": rule_id, "name": name, "line": line}
    raise AssertionError("regra de fallback ausente")  # inalcançável: cometa é sempre True
