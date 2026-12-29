"""O que dá para verificar sem modelo. Marcas, formatos e faixas de preço são inventados."""
import re
import unicodedata

# Cada fabricante escreve o código de um jeito. Isso separa o código da peça de um número qualquer.
MARCAS = {
    "frevanto": re.compile(r"\bFT-?\d{4}\b", re.I),
    "filtrevo": re.compile(r"\bFN\d{3}\b", re.I),
    "amorvix": re.compile(r"\bAX\d{5}\b", re.I),
}
# Peça e faixa de preço plausível, em reais.
PECAS = {
    "pastilha": (20, 300),
    "disco": (60, 700),
    "filtro": (10, 120),
    "amortecedor": (120, 1500),
}
USADO = re.compile(r"\b(?:usad[oa]s?|recondicionad[oa]s?|avariad[oa]s?|avaria|defeito|sucata)\b")
OUTRO_PRODUTO = re.compile(r"\b(?:chave|miniatura|chaveiro|adesivo|parafusos?|caixa vazia|manual)\b")


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sem_acento.lower()


def chave(codigo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", codigo.upper())


def ler_titulo(titulo: str) -> dict | None:
    """Marca, código e peça, só quando não há ambiguidade. Na dúvida, devolve None."""
    texto = normalizar(titulo)
    marcas = [marca for marca in MARCAS if re.search(rf"\b{marca}\b", texto)]
    pecas = [peca for peca in PECAS if re.search(rf"\b{peca}(?:s|es)?\b", texto)]
    if len(marcas) != 1 or len(pecas) != 1:
        return None
    codigos = {chave(codigo) for codigo in MARCAS[marcas[0]].findall(titulo)}
    if len(codigos) != 1:
        return None
    return {"marca": marcas[0], "codigo": codigos.pop(), "peca": pecas[0]}


def impedimento(titulo: str, preco: float) -> str | None:
    """Motivo para não publicar, mesmo que o modelo aprove."""
    texto = normalizar(titulo)
    if USADO.search(texto):
        return "o título indica produto usado ou avariado"
    if OUTRO_PRODUTO.search(texto):
        return "o título parece ser de outro produto"
    dados = ler_titulo(titulo)
    if dados is None:
        return "marca, código ou peça sem confirmação no título"
    minimo, maximo = PECAS[dados["peca"]]
    if not minimo <= preco <= maximo:
        return "preço fora do esperado para a peça"
    return None
