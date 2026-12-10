import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui.hardware_aba import INTERVALO_MS, AbaHardware  # noqa: E402
from mypc_monitor.gui.modelo_hardware import CARTOES  # noqa: E402


class ModeloFalso:
    def __init__(self):
        self.atualizacoes = 0
        self.iniciados = 0
        self.parados = 0
        self.texto_aviso = ""
        self.explodir = None

    def iniciar(self):
        self.iniciados += 1

    def parar(self):
        self.parados += 1

    def atualizar(self):
        self.atualizacoes += 1
        if self.explodir is not None:
            raise self.explodir

    def cartoes(self):
        return [
            {"chave": chave, "titulo": titulo, "valor": 50.0, "unidade": unidade,
             "detalhe": "", "serie": [50.0], "cor": cor, "fracao": None}
            for chave, titulo, _campo, unidade, cor in CARTOES
        ]

    def processos(self):
        return {
            "cpu": [(f"cpu{i}.exe", 10.0) for i in range(20)],
            "memoria": [(f"mem{i}.exe", 500.0) for i in range(20)],
            "gpu": [(f"gpu{i}.exe", 5.0) for i in range(20)],
        }

    def aviso(self):
        return self.texto_aviso


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_o_timer_e_de_um_segundo(aplicacao):
    assert INTERVALO_MS == 1000
    aba = AbaHardware(modelo=ModeloFalso())
    assert aba._timer.interval() == 1000


def test_aba_nova_nao_le_nada_ate_ficar_visivel(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    assert aba.timer_ativo() is False
    assert modelo.atualizacoes == 0
    assert modelo.iniciados == 0


def test_ficar_visivel_inicia_o_modelo_le_uma_vez_e_liga_o_timer(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    aba.show()
    try:
        assert modelo.iniciados == 1
        assert modelo.atualizacoes == 1
        assert aba.timer_ativo() is True
    finally:
        aba.hide()


def test_esconder_para_o_timer_e_descarta_o_estado_do_modelo(aplicacao):
    # FALSIFICAR: tirar `self._timer.stop()` do `hideEvent` deve deixar este
    # vermelho; tirar `self._modelo.parar()` tambem.
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    aba.show()
    aba.hide()
    assert aba.timer_ativo() is False
    assert modelo.parados == 1


def test_voltar_a_ficar_visivel_reinicia_o_modelo(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    aba.show()
    aba.hide()
    aba.show()
    try:
        assert modelo.iniciados == 2
        assert aba.timer_ativo() is True
    finally:
        aba.hide()


def test_fechar_para_o_timer_e_o_modelo(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    aba.fechar()
    assert aba.timer_ativo() is False
    assert modelo.parados == 1


def test_atualizar_desenha_os_oito_cartoes(aplicacao):
    aba = AbaHardware(modelo=ModeloFalso())
    aba.atualizar()
    textos = aba.textos_cartoes()
    assert len(textos) == 8
    assert textos[0] == "50 W"
    assert textos[2] == "50 RPM"
    assert textos[4] == "50 KB/s"


def test_o_painel_de_processos_mostra_quinze_linhas_por_coluna(aplicacao):
    aba = AbaHardware(modelo=ModeloFalso())
    aba.atualizar()
    linhas = aba.texto_processos().split(" | ")
    assert len(linhas) == 45
    assert "cpu14.exe" in aba.texto_processos()
    assert "cpu15.exe" not in aba.texto_processos()


def test_aviso_do_modelo_aparece_e_some(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHardware(modelo=modelo)
    modelo.texto_aviso = "algo falhou"
    aba.atualizar()
    assert aba.texto_aviso() == "algo falhou"
    modelo.texto_aviso = ""
    aba.atualizar()
    assert aba.texto_aviso() == ""


def test_excecao_no_modelo_vira_aviso_e_nao_sobe(aplicacao):
    modelo = ModeloFalso()
    modelo.explodir = RuntimeError("boom")
    aba = AbaHardware(modelo=modelo)
    aba.atualizar()
    assert "falha ao ler as fontes" in aba.texto_aviso()
    assert "boom" in aba.texto_aviso()


def test_excecao_do_leitor_na_ocultacao_nao_sobe(aplicacao):
    from mypc_monitor.gui.modelo_hardware import ModeloHardware

    class ProcessosFalsos:
        def ler(self, n=None):
            return {"cpu": [], "memoria": [], "gpu": []}

        def fechar(self):
            raise OSError("PDH query failed")

    def criar_processos_que_falha():
        return ProcessosFalsos()

    modelo = ModeloHardware(criar_processos=criar_processos_que_falha)
    aba = AbaHardware(modelo=modelo)
    aba.show()
    aba.hide()
    assert aba.timer_ativo() is False
