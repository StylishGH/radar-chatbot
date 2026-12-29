"""Junta as duas partes: o modelo opina, o código confere.

    python -m revisor.revisar "Chave para retirar filtro de óleo Filtrevo FN210" 35
"""
import sys

from .modelo import perguntar
from .regras import chave, impedimento, ler_titulo, normalizar


def conferir(titulo: str, preco: float, resposta: dict) -> tuple[bool, str]:
    """A aprovação do modelo só vale se o anúncio provar o que ele disse."""
    if resposta.get("publicar") is not True:
        return False, f"modelo recusou: {resposta.get('motivo')}"
    if motivo := impedimento(titulo, preco):
        return False, f"barrada pela regra: {motivo}"
    dados = ler_titulo(titulo)
    if normalizar(resposta.get("marca") or "") != dados["marca"]:
        return False, "barrada pela regra: a marca do modelo não é a do título"
    if chave(resposta.get("codigo") or "") != dados["codigo"]:
        return False, "barrada pela regra: o código do modelo não é o do título"
    return True, "aprovada pelo modelo e confirmada no título"


def revisar(titulo: str, preco: float, modelo=perguntar) -> tuple[bool, str]:
    return conferir(titulo, preco, modelo(titulo, preco, ler_titulo(titulo)))


if __name__ == "__main__":
    publicar, motivo = revisar(sys.argv[1], float(sys.argv[2]))
    print("PUBLICAR" if publicar else "NÃO PUBLICAR", "|", motivo)
