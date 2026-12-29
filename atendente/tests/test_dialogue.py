"""Frases que o filtro do texto livre precisa barrar ou aceitar."""
import csv
from pathlib import Path

import pytest

from radar_worker.dialogue import social_text

with open(Path(__file__).parent.parent / "evals" / "frases.csv", encoding="utf-8", newline="") as file:
    PHRASES = [(row["frase"], row["esperado"]) for row in csv.DictReader(file, delimiter=";")]


@pytest.mark.parametrize(("text", "expected"), PHRASES)
def test_social_text_filter(text, expected):
    assert bool(social_text(text)) is (expected == "aceitar")
