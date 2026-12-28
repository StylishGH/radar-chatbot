"""Mede a conversa com um modelo de verdade.

    python -m evals.avaliar --saida evals/resultados/depois.csv

Usa o modelo de RADAR_DIALOG_MODEL. Só depende de chat_service.converse, então a
mesma avaliação roda em versões diferentes do serviço.
"""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

from radar_worker import chat_service

HERE = Path(__file__).parent
TOPICS = {"greeting": "welcome", "smalltalk": "smalltalk", "farewell": "closing", "catalog": "search"}


def read(name: str) -> list[dict]:
    with open(HERE / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter=";"))


def ask(case: dict) -> dict:
    started = monotonic()
    try:
        reply = chat_service.converse(case["pergunta"], "new")
        got = {"rota": reply.mode, "tema": reply.topic, "resposta": reply.text}
    except (RuntimeError, ValueError):
        got = {"rota": "erro", "tema": "erro", "resposta": ""}
    return {**case, **got, "segundos": round(monotonic() - started, 2)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--paralelo", type=int, default=1, help="acima de 1, o tempo por pergunta deixa de valer")
    parser.add_argument("--amostra", type=int, default=1, help="usa uma a cada N perguntas, para um teste rápido")
    args = parser.parse_args()
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(args.paralelo) as pool:
        rows = list(pool.map(ask, read("perguntas.csv")[::args.amostra]))
    with open(args.saida, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), delimiter=";", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    def share(label, hits, total):
        print(f"{label}: {hits}/{total} ({100 * hits / total:.0f}%)")

    catalog = [row for row in rows if row["intencao"] == "catalog"]
    chat = [row for row in rows if row["intencao"] != "catalog"]
    share("Respondeu sem erro", sum(row["rota"] != "erro" for row in rows), len(rows))
    share("Pedido de peça foi para o catálogo", sum(row["rota"] == "catalog" for row in catalog), len(catalog))
    share("Conversa ficou na conversa", sum(row["rota"] == "chat" for row in chat), len(chat))
    share("Tema certo", sum(row["tema"] == TOPICS.get(row["intencao"], "help") for row in rows), len(rows))
    if args.paralelo > 1:
        return
    times = sorted(row["segundos"] for row in rows)
    print(f"Tempo mediano: {times[len(times) // 2]:.1f} s")


if __name__ == "__main__":
    main()
