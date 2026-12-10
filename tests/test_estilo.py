import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QRectF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import estilo  # noqa: E402
from mypc_monitor.gui.cartao import Cartao  # noqa: E402
from mypc_monitor.gui.medidor import Medidor  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def cores_desenhadas(pixmap):
    imagem = pixmap.toImage()
    return {
        imagem.pixel(x, y)
        for y in range(0, imagem.height(), 3)
        for x in range(0, imagem.width(), 3)
    }


def test_paleta_e_escura():
    # O fundo tem de ser mais escuro que o texto -- se um dia alguem inverter
    # a paleta sem trocar a folha, o texto some no fundo.
    assert estilo.FUNDO < estilo.TEXTO


def test_folha_menciona_a_cor_de_fundo():
    assert estilo.FUNDO in estilo.FOLHA


def test_folha_define_o_numero_principal_maior_que_o_rotulo():
    # O bug era `30%` sair do mesmo tamanho de `CPU`.
    import re

    def corpo(seletor):
        bloco = re.search(rf"{seletor}\s*\{{([^}}]*)\}}", estilo.FOLHA).group(1)
        return int(re.search(r"font-size:\s*(\d+)px", bloco).group(1))

    assert corpo(r"QLabel#valor") > corpo(r"QLabel#titulo")


def test_area_do_medidor_e_quadrada_mesmo_em_widget_largo(aplicacao):
    # O arco saia eliptico porque a area usava largura e altura direto.
    medidor = Medidor()
    medidor.resize(300, 120)
    area = medidor._area()
    assert area.width() == area.height()
    assert isinstance(area, QRectF)


def test_area_do_medidor_fica_centralizada(aplicacao):
    medidor = Medidor()
    medidor.resize(300, 120)
    area = medidor._area()
    assert area.center().x() == pytest.approx(150.0, abs=1.0)


def test_medidor_escreve_o_numero_na_cor_de_texto(aplicacao):
    medidor = Medidor()
    medidor.resize(160, 160)
    medidor.atualizar({"chave": "cpu", "titulo": "CPU", "valor": 50.0,
                       "unidade": "%", "detalhe": "", "serie": [50.0],
                       "cor": "#4fd1e0"})
    from PyQt6.QtGui import QColor

    assert QColor(estilo.TEXTO).rgb() in cores_desenhadas(medidor.grab())


def test_cartao_nao_desenha_grafico_com_fundo_preto(aplicacao):
    # O pyqtgraph vem com fundo preto; num painel escuro-azulado isso vira
    # um retangulo gritante.
    estilo.aplicar(Cartao())
    cartao = Cartao()
    cartao.resize(240, 160)
    cartao.atualizar({"chave": "cpu", "titulo": "CPU", "valor": 30.0,
                      "unidade": "%", "detalhe": "60 °C", "serie": [20.0, 30.0],
                      "cor": "#4fd1e0"})
    from PyQt6.QtGui import QColor

    assert QColor("#000000").rgb() not in cores_desenhadas(cartao.grab())


def test_paleta_unica_das_series_tem_uma_cor_por_peca():
    # Visual Cockpit (09/12/2026): cada peca tem a MESMA cor em todo grafico.
    pecas = ("cpu", "gpu", "memoria", "vram", "alerta")
    assert set(estilo.SERIES) >= set(pecas)
    cores = [estilo.SERIES[p].lower() for p in pecas]
    assert len(set(cores)) == len(cores)


def test_folha_usa_a_fonte_do_windows_11_e_estiliza_o_menu():
    assert "Segoe UI Variable" in estilo.FOLHA
    assert "#menu" in estilo.FOLHA and "#itemMenu" in estilo.FOLHA


def _cartao_pronto(cor):
    cartao = Cartao()
    estilo.aplicar(cartao)
    cartao.resize(240, 160)
    cartao.atualizar({"chave": "cpu", "titulo": "CPU", "valor": 30.0,
                      "unidade": "%", "detalhe": "60 °C", "serie": [20.0, 30.0],
                      "cor": cor})
    return cartao


def test_cartao_tem_faixa_no_topo_na_cor_da_peca(aplicacao):
    from PyQt6.QtGui import QColor

    cartao = _cartao_pronto(estilo.SERIES["gpu"])
    imagem = cartao.grab().toImage()
    meio = imagem.width() // 2
    assert QColor(imagem.pixel(meio, 0)).name() == estilo.SERIES["gpu"]
    assert QColor(imagem.pixel(meio, 1)).name() == estilo.SERIES["gpu"]
    assert QColor(imagem.pixel(meio, 6)).name() != estilo.SERIES["gpu"]


def test_numero_do_cartao_fica_na_cor_do_texto(aplicacao):
    # No Cockpit a cor da peca vai na faixa e no grafico; o numero e' neutro.
    cartao = _cartao_pronto(estilo.SERIES["gpu"])
    assert estilo.SERIES["gpu"] not in cartao._valor.styleSheet()


def _cartao_serie(serie, unidade="%"):
    cartao = Cartao()
    cartao.atualizar({"chave": "cpu", "titulo": "CPU", "valor": serie[-1],
                      "unidade": unidade, "detalhe": "", "serie": serie,
                      "cor": estilo.SERIES["cpu"]})
    return cartao


def test_tendencia_compara_com_o_inicio_da_serie():
    assert _cartao_serie([10.0, 12.0, 30.0]).texto_tendencia() == "▲ 20 pts no último minuto"
    assert _cartao_serie([40.0, 35.0, 25.0]).texto_tendencia() == "▼ 15 pts no último minuto"
    assert _cartao_serie([40.0, 40.4]).texto_tendencia() == "estável no último minuto"


def test_tendencia_sem_dado_ou_fora_de_porcentagem_fica_vazia():
    assert _cartao_serie([None, 30.0]).texto_tendencia() == ""
    assert _cartao_serie([30.0]).texto_tendencia() == ""
    assert _cartao_serie([800.0, 900.0], unidade="MB").texto_tendencia() == ""


def test_mini_grafico_nao_tem_caixa_de_fundo_propria(aplicacao):
    # A caixa escura atras do mini-grafico era o visual antigo; na maquete
    # o grafico fica direto sobre o cartao.
    cartao = _cartao_serie([10.0, 30.0])
    assert "transparent" in cartao._grafico.styleSheet()


def test_tema_segue_o_windows_e_a_variavel_manda(monkeypatch):
    monkeypatch.delenv("MYPC_TEMA", raising=False)
    assert estilo.tema_do_sistema(lambda: 1) == "claro"
    assert estilo.tema_do_sistema(lambda: 0) == "escuro"

    def falha():
        raise OSError("sem chave")
    assert estilo.tema_do_sistema(falha) == "escuro"
    monkeypatch.setenv("MYPC_TEMA", "claro")
    assert estilo.tema_do_sistema(lambda: 0) == "claro"


def test_tema_claro_tem_fundo_claro_e_as_mesmas_chaves():
    claro, escuro = estilo.TEMAS["claro"], estilo.TEMAS["escuro"]
    assert claro.keys() == escuro.keys()
    assert claro["SERIES"].keys() == escuro["SERIES"].keys()
    assert claro["FUNDO"] > claro["TEXTO"]
