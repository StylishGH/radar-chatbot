"""Compara quatro jeitos de decidir, sobre os mesmos anúncios inventados.

    python avaliar.py --conjunto teste --saida resultados/teste.csv
"""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from revisor.modelo import perguntar
from revisor.regras import impedimento, ler_titulo
from revisor.revisar import conferir

JEITOS = {
    "so_regras": "Só regras",
    "so_modelo": "Só modelo",
    "modelo_com_dados": "Modelo com os dados do título",
    "completo": "Modelo com os dados + conferência",
}


def medir(linhas: list[dict], jeito: str) -> dict:
    certos = sum(l[jeito] == "sim" and l["publicar"] == "sim" for l in linhas)
    errados = sum(l[jeito] == "sim" and l["publicar"] == "nao" for l in linhas)
    perdidos = sum(l[jeito] == "nao" and l["publicar"] == "sim" for l in linhas)
    precisao = certos / (certos + errados) if certos + errados else 0.0
    recall = certos / (certos + perdidos) if certos + perdidos else 0.0
    f1 = 2 * precisao * recall / (precisao + recall) if precisao + recall else 0.0
    return {"certos": certos, "errados": errados, "perdidos": perdidos,
            "precisao": precisao, "recall": recall, "f1": f1}


def decidir(oferta: dict) -> dict:
    titulo, preco = oferta["titulo"], float(oferta["preco"])
    sem = perguntar(titulo, preco)
    com = perguntar(titulo, preco, ler_titulo(titulo))
    final, motivo = conferir(titulo, preco, com)
    texto = lambda valor: "sim" if valor else "nao"
    return {**oferta, "so_regras": texto(impedimento(titulo, preco) is None),
            "so_modelo": texto(sem["publicar"]), "modelo_com_dados": texto(com["publicar"]),
            "completo": texto(final), "motivo_final": motivo}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--conjunto", choices=["ajuste", "teste"], required=True)
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    with open(Path(__file__).parent / "dados" / "ofertas.csv", encoding="utf-8", newline="") as arquivo:
        ofertas = [o for o in csv.DictReader(arquivo, delimiter=";") if o["conjunto"] == args.conjunto]
    with ThreadPoolExecutor(2) as fila:
        linhas = list(fila.map(decidir, ofertas))
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with open(args.saida, "w", encoding="utf-8", newline="") as arquivo:
        saida = csv.DictWriter(arquivo, fieldnames=list(linhas[0]), delimiter=";", lineterminator="\n")
        saida.writeheader()
        saida.writerows(linhas)
    print(f"{len(linhas)} anúncios, {sum(l['publicar'] == 'sim' for l in linhas)} publicáveis")
    for jeito, nome in JEITOS.items():
        m = medir(linhas, jeito)
        print(f"{nome}: precisão {m['precisao']:.0%}, recall {m['recall']:.0%}, F1 {m['f1']:.2f} "
              f"({m['certos']} certas, {m['errados']} publicadas por engano, {m['perdidos']} perdidas)")


if __name__ == "__main__":
    main()
