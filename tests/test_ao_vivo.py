import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor import preferencias  # noqa: E402
from mypc_monitor.gui.ao_vivo import AbaAoVivo  # noqa: E402


class ModeloFalso:
    def __init__(self):
        self.atualizacoes = 0
        self.sensores_disponiveis = True

    def atualizar(self):
        self.atualizacoes += 1

    def cartoes(self):
        return [
            {"chave": c, "titulo": c.upper(), "valor": 50.0, "unidade": "%",
             "detalhe": "", "serie": [50.0], "cor": "#4fd1e0",
             "fracao": 0.5, "serie_fracao": [0.5]}
            for c in ("cpu", "gpu", "ram", "vram")
        ]

    def processos(self):
        return {"cpu": [], "memoria": [], "gpu": []}


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_comeca_no_layout_padrao(aplicacao, tmp_path):
    aba = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert aba.layout_atual == preferencias.LAYOUT_PADRAO == "cartoes"


def test_troca_de_layout(aplicacao, tmp_path):
    aba = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout("medidores")
    assert aba.layout_atual == "medidores"


def test_layout_escolhido_e_lembrado(aplicacao, tmp_path):
    caminho = tmp_path / "p.json"
    AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=caminho).trocar_layout("graficos")
    outra = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=caminho)
    assert outra.layout_atual == "graficos"


def test_layout_invalido_e_ignorado(aplicacao, tmp_path):
    aba = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout("holograma")
    assert aba.layout_atual == "cartoes"


def test_atualizar_pede_dados_ao_modelo_uma_vez(aplicacao, tmp_path):
    modelo = ModeloFalso()
    aba = AbaAoVivo(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    aba.atualizar()
    assert modelo.atualizacoes == 1


def test_avisa_quando_os_sensores_estao_fora(aplicacao, tmp_path):
    modelo = ModeloFalso()
    modelo.sensores_disponiveis = False
    aba = AbaAoVivo(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    aba.atualizar()
    assert "LibreHardwareMonitor" in aba.texto_aviso()


def test_sem_aviso_quando_os_sensores_respondem(aplicacao, tmp_path):
    aba = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    aba.atualizar()
    assert aba.texto_aviso() == ""


def test_widget_antigo_some_ao_trocar_de_layout(aplicacao, tmp_path):
    # deleteLater e' assincrono: sem hide() o widget antigo ficava sobreposto
    # ao novo ate o controle voltar ao laco de eventos.
    aba = AbaAoVivo(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    # A aba PRECISA estar visivel: num pai escondido `isVisible()` e' falso
    # para todo filho, com ou sem `hide()`, e o teste passaria sempre (era o
    # defeito anterior -- provado por mutacao, auditoria 5-instalacao M4).
    # `processEvents` depois do `show()`: no Qt offscreen o show pendente
    # ainda nao mostrou os filhos.
    aba.show()
    aplicacao.processEvents()
    aba.atualizar()
    antigos = list(aba._widgets)
    assert len(antigos) > 0
    assert all(widget.isVisible() for widget in antigos)  # a premissa do teste
    aba.trocar_layout("medidores")
    # SEM processEvents: o `deleteLater` ainda nao rodou, so' o `hide()` esconde.
    assert sum(1 for widget in antigos if not widget.isVisible()) == len(antigos)
    aba.close()


def test_fechar_desce_ate_o_leitor_de_processos(aplicacao, tmp_path):
    class ModeloQueFecha(ModeloFalso):
        def __init__(self):
            super().__init__()
            self.fechado = False

        def fechar(self):
            self.fechado = True

    modelo = ModeloQueFecha()
    aba = AbaAoVivo(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    aba.fechar()
    assert modelo.fechado is True


def test_atualizar_que_lanca_nao_derruba_a_janela(aplicacao, tmp_path):
    class ModeloExplosivo(ModeloFalso):
        def atualizar(self):
            raise RuntimeError("fonte sumiu")

    aba = AbaAoVivo(modelo=ModeloExplosivo(), caminho_preferencias=tmp_path / "p.json")
    aba.atualizar()  # nao pode lancar
    assert "fonte sumiu" in aba.texto_aviso() or aba.texto_aviso()


class ModeloComVram(ModeloFalso):
    """A VRAM como o modelo real a entrega: valor e serie em MB, fracao
    pelo total da placa (1086 de 8192 MB = 13,3%). Cores reais de
    `modelo_ao_vivo._CORES`."""

    def cartoes(self):
        return [
            {"chave": "cpu", "titulo": "CPU", "valor": 66.0, "unidade": "%",
             "detalhe": "", "serie": [60.0, 66.0], "cor": "#4fd1e0",
             "fracao": 0.66, "serie_fracao": [0.60, 0.66]},
            {"chave": "gpu", "titulo": "GPU", "valor": 0.0, "unidade": "%",
             "detalhe": "", "serie": [0.0, 0.0], "cor": "#f0b429",
             "fracao": 0.0, "serie_fracao": [0.0, 0.0]},
            {"chave": "ram", "titulo": "Memória", "valor": 55.0, "unidade": "%",
             "detalhe": "", "serie": [55.0, 55.0], "cor": "#a78bfa",
             "fracao": 0.55, "serie_fracao": [0.55, 0.55]},
            {"chave": "vram", "titulo": "VRAM", "valor": 1086.0, "unidade": "MB",
             "detalhe": "", "serie": [None, 1086.0], "cor": "#4ade80",
             "fracao": 1086.0 / 8192.0,
             "serie_fracao": [None, 1086.0 / 8192.0]},
        ]


def test_graficos_grandes_plotam_a_vram_em_percentual(aplicacao, tmp_path):
    # Auditoria 3-gui I2: com o eixo em 0-100, a VRAM plotada em MB (1086)
    # ficava inteira fora da area -- a faixa dizia "VRAM 1,1 GB" e nada na
    # tela a desenhava.
    aba = AbaAoVivo(modelo=ModeloComVram(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout("graficos")
    aba.atualizar()
    _x, y = aba._curvas["vram"].getData()
    assert y[0] != y[0]  # None vira NaN: buraco desenhado como buraco
    assert y[1] == pytest.approx(1086.0 / 8192.0 * 100)
    assert 0 <= y[1] <= 100


def test_graficos_grandes_mantem_os_percentuais(aplicacao, tmp_path):
    aba = AbaAoVivo(modelo=ModeloComVram(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout("graficos")
    aba.atualizar()
    _x, y = aba._curvas["cpu"].getData()
    assert list(y) == [pytest.approx(60.0), pytest.approx(66.0)]


def test_faixa_dos_graficos_grandes_tem_a_cor_de_cada_curva(aplicacao, tmp_path):
    # Quatro curvas e uma faixa de texto cinza: ciano, ambar, violeta e verde
    # nao eram identificaveis. Cada item da faixa leva a cor da sua curva.
    aba = AbaAoVivo(modelo=ModeloComVram(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout("graficos")
    aba.atualizar()
    faixa = aba._faixa.text()
    for dados in ModeloComVram().cartoes():
        assert f'<span style="color:{dados["cor"]}">{dados["titulo"]} ' in faixa
        cor_da_curva = aba._curvas[dados["chave"]].opts["pen"].color().name()
        assert cor_da_curva == dados["cor"]
    # A VRAM diz tambem a porcentagem, que e' o que a curva desenha.
    assert "VRAM 1,1 GB (13%)" in faixa
