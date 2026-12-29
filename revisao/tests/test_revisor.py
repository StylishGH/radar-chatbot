import pytest

from avaliar import medir
from revisor.regras import impedimento, ler_titulo
from revisor.revisar import revisar


def aprova(marca, codigo):
    return lambda titulo, preco, dados: {"publicar": True, "marca": marca, "codigo": codigo, "motivo": "ok"}


@pytest.mark.parametrize("titulo,esperado", [
    ("Filtro de ar Filtrevo FN455 Celta Cód.77120", {"marca": "filtrevo", "codigo": "FN455", "peca": "filtro"}),
    ("Pastilhas de freio Frevanto FT1044", {"marca": "frevanto", "codigo": "FT1044", "peca": "pastilha"}),
    ("Pastilha de freio Gol G5", None),
    ("Kit pastilha FT-1020 e disco FT-3311 Frevanto", None),
])
def test_le_so_o_que_nao_e_ambiguo(titulo, esperado):
    assert ler_titulo(titulo) == esperado


@pytest.mark.parametrize("titulo,preco,trecho", [
    ("Chave para retirar filtro de óleo Filtrevo FN210", 35, "outro produto"),
    ("Filtro de óleo Filtrevo FN210 com avaria leve", 15, "avariado"),
    ("Par amortecedor Amorvix AX33010", 15, "preço"),
])
def test_a_regra_vence_a_aprovacao_do_modelo(titulo, preco, trecho):
    dados = ler_titulo(titulo)
    publicar, motivo = revisar(titulo, preco, aprova(dados["marca"], dados["codigo"]))
    assert not publicar and trecho in motivo


def test_codigo_inventado_pelo_modelo_nao_passa():
    titulo = "Filtro de ar Filtrevo FN455 Celta Cód.77120"
    assert revisar(titulo, 32, aprova("Filtrevo", "FN455"))[0]
    assert not revisar(titulo, 32, aprova("Filtrevo", "77120"))[0]
    assert not revisar(titulo, 32, aprova("Frevanto", "FN455"))[0]


def test_recusa_do_modelo_e_respeitada():
    recusa = lambda titulo, preco, dados: {"publicar": False, "marca": None, "codigo": None, "motivo": "dúvida"}
    assert impedimento("Filtro de óleo Filtrevo FN210", 25) is None
    assert not revisar("Filtro de óleo Filtrevo FN210", 25, recusa)[0]


def test_metricas():
    linhas = [{"publicar": p, "x": d} for p, d in [("sim", "sim"), ("sim", "sim"), ("sim", "nao"), ("nao", "sim"), ("nao", "nao")]]
    m = medir(linhas, "x")
    assert (m["certos"], m["errados"], m["perdidos"]) == (2, 1, 1)
    assert m["precisao"] == m["recall"] == pytest.approx(2 / 3)
