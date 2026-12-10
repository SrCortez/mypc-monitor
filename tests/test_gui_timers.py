"""Timers e frescor da GUI (Task 8 das correcoes da auditoria: 3-gui M1, M2, M7).

- M1: o timer do Ao vivo rodava SEMPRE -- com outra aba na frente e com a
  janela minimizada (24-55 ms por tique no thread da GUI, para ninguem). Hoje
  segue o padrao da aba Hardware: liga ao aparecer, para ao esconder, e
  descarta a serie ao voltar.
- M2: `sensores.ler` com 5 s de timeout no thread da GUI, a cada segundo.
- M7: as abas do banco nao diziam de quando era o que mostravam, e nao se
  atualizavam ao reexibir a janela nem na virada do dia.
"""

import inspect
import time

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor import banco, sensores  # noqa: E402
from mypc_monitor.gui import ao_vivo as ao_vivo_mod  # noqa: E402
from mypc_monitor.gui.ao_vivo import AbaAoVivo  # noqa: E402
from mypc_monitor.gui.armazenamento_aba import AbaArmazenamento  # noqa: E402
from mypc_monitor.gui.historico import AbaHistorico  # noqa: E402
from mypc_monitor.gui.janela import Janela  # noqa: E402
from mypc_monitor.gui.modelo_ao_vivo import ModeloAoVivo  # noqa: E402
from mypc_monitor.gui.modelo_hardware import ModeloHardware  # noqa: E402
from mypc_monitor.gui.modelo_sessoes import meia_noite  # noqa: E402
from mypc_monitor.gui.programas_aba import AbaProgramas  # noqa: E402
from mypc_monitor.gui.sessoes_aba import AbaSessoes  # noqa: E402
from mypc_monitor.maquina import LeitorMaquina  # noqa: E402

# Os dubles das abas ja' existem nos testes de cada aba.
from test_aba_armazenamento import ModeloFalso as ModeloArmazenamentoFalso  # noqa: E402
from test_aba_historico import ModeloFalso as ModeloHistoricoFalso  # noqa: E402
from test_aba_programas import ModeloFalso as ModeloProgramasFalso  # noqa: E402
from test_aba_sessoes import ModeloFalso as ModeloSessoesFalso  # noqa: E402
from test_maquina import PsutilFalso, Relogio  # noqa: E402

BASE = 1_000_000_020.0


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


class ModeloAoVivoFalso:
    def __init__(self):
        self.atualizacoes = 0
        self.retomadas = 0
        self.fechados = 0
        self.sensores_disponiveis = True

    def atualizar(self):
        self.atualizacoes += 1

    def retomar(self):
        self.retomadas += 1

    def fechar(self):
        self.fechados += 1

    def cartoes(self):
        return [
            {"chave": c, "titulo": c.upper(), "valor": 50.0, "unidade": "%",
             "detalhe": "", "serie": [50.0], "cor": "#4fd1e0",
             "fracao": 0.5, "serie_fracao": [0.5]}
            for c in ("cpu", "gpu", "ram", "vram")
        ]

    def processos(self):
        return {"cpu": [], "memoria": [], "gpu": []}


def _aba_ao_vivo(tmp_path, modelo=None):
    return AbaAoVivo(modelo=modelo or ModeloAoVivoFalso(),
                     caminho_preferencias=tmp_path / "p.json")


# ---------------------------------------------------------------- M1: Ao vivo


def test_timer_do_ao_vivo_e_de_um_segundo_e_nao_le_antes_de_aparecer(aplicacao, tmp_path):
    modelo = ModeloAoVivoFalso()
    aba = _aba_ao_vivo(tmp_path, modelo)
    assert ao_vivo_mod.INTERVALO_MS == 1000
    assert aba._timer.interval() == 1000
    assert aba.timer_ativo() is False
    assert modelo.atualizacoes == 0


def test_ao_vivo_aparecer_le_uma_vez_e_liga_o_timer(aplicacao, tmp_path):
    modelo = ModeloAoVivoFalso()
    aba = _aba_ao_vivo(tmp_path, modelo)
    aba.show()
    try:
        assert modelo.atualizacoes == 1
        assert aba.timer_ativo() is True
    finally:
        aba.hide()


def test_ao_vivo_esconder_para_o_timer(aplicacao, tmp_path):
    # FALSIFICAR: tirar `self._timer.stop()` do `hideEvent` deixa vermelho.
    aba = _aba_ao_vivo(tmp_path)
    aba.show()
    aba.hide()
    assert aba.timer_ativo() is False


def test_ao_vivo_voltar_descarta_a_serie_antes_de_ler(aplicacao, tmp_path):
    # A serie de 60 s nao pode emendar uma amostra de antes de esconder com
    # uma de depois, e a CPU do psutil seria a media do tempo escondido.
    modelo = ModeloAoVivoFalso()
    aba = _aba_ao_vivo(tmp_path, modelo)
    aba.show()
    aba.hide()
    aba.show()
    try:
        assert modelo.retomadas == 2
        assert modelo.atualizacoes == 2
        assert aba.timer_ativo() is True
    finally:
        aba.hide()


def test_ao_vivo_fechar_para_o_timer_e_o_modelo(aplicacao, tmp_path):
    modelo = ModeloAoVivoFalso()
    aba = _aba_ao_vivo(tmp_path, modelo)
    aba.show()
    aba.fechar()
    assert aba.timer_ativo() is False
    assert modelo.fechados == 1
    aba.hide()


def _janela(tmp_path, monkeypatch, relogio=None):
    abrir_de_verdade = banco.abrir
    monkeypatch.setattr(
        banco, "abrir", lambda *a, **k: abrir_de_verdade(tmp_path / "teste.db")
    )
    monkeypatch.setattr("mypc_monitor.preferencias.CAMINHO_PADRAO", tmp_path / "prefs.json")
    return Janela(relogio=relogio)


def test_janela_para_o_timer_do_ao_vivo_com_outra_aba_na_frente_e_minimizada(
    aplicacao, tmp_path, monkeypatch
):
    # Medido antes da correcao (auditoria, `janela_render.py`): True com o
    # Historico na frente e True minimizada.
    janela = _janela(tmp_path, monkeypatch)
    try:
        abas = janela.centralWidget()
        janela.show()
        # O expose pendente do `show` re-mostra os filhos de uma janela ja'
        # minimizada (Qt: `childrenShownByExpose`) -- na tela de verdade ele
        # chega antes de qualquer clique em minimizar.
        QApplication.processEvents()
        assert janela._ao_vivo.timer_ativo() is True
        abas.setCurrentIndex(2)
        assert janela._ao_vivo.timer_ativo() is False
        abas.setCurrentIndex(0)
        assert janela._ao_vivo.timer_ativo() is True
        janela.showMinimized()
        QApplication.processEvents()
        assert janela._ao_vivo.timer_ativo() is False
        janela.showNormal()
        QApplication.processEvents()
        assert janela._ao_vivo.timer_ativo() is True
    finally:
        janela.close()


# ------------------------------------------------------- M2: timeout do LHM


def _espiar_sensores(monkeypatch):
    chamadas = []

    def ler(*args, **kwargs):
        chamadas.append(kwargs)
        return None, "fora"

    monkeypatch.setattr(sensores, "ler", ler)
    return chamadas


def test_ao_vivo_le_o_lhm_com_meio_segundo_de_timeout(monkeypatch):
    chamadas = _espiar_sensores(monkeypatch)

    class Processos:
        def ler(self, n=2):
            return {"cpu": [], "memoria": [], "gpu": []}

    modelo = ModeloAoVivo(leitor_maquina=LeitorMaquina(psutil_modulo=PsutilFalso()),
                          leitor_processos=Processos())
    modelo.atualizar()
    assert [c.get("timeout_s") for c in chamadas] == [0.5]


def test_hardware_le_o_lhm_com_meio_segundo_de_timeout(monkeypatch):
    chamadas = _espiar_sensores(monkeypatch)

    class Processos:
        def ler(self, n=2):
            return {"cpu": [], "memoria": [], "gpu": []}

    modelo = ModeloHardware(
        criar_maquina=lambda: LeitorMaquina(psutil_modulo=PsutilFalso(), ler_cpu=False),
        criar_processos=Processos,
    )
    modelo.atualizar()
    assert [c.get("timeout_s") for c in chamadas] == [0.5]


def test_o_coletor_continua_com_cinco_segundos():
    # O coletor chama `sensores.ler()` sem timeout: o padrao da funcao e' o
    # dele, e nao pode cair junto com o da GUI.
    assert inspect.signature(sensores.ler).parameters["timeout_s"].default == 5


# ------------------------------------------- retomar: descarte ao voltar


class MaquinaContada:
    def __init__(self):
        self.reiniciados = 0

    def ler(self):
        return {"cpu_uso": 40.0, "ram_uso": 50.0, "ram_mb": 8192.0}

    def reiniciar(self):
        self.reiniciados += 1


class ProcessosFalsos:
    def ler(self, n=2):
        return {"cpu": [("ffmpeg.exe", 71.0)], "memoria": [], "gpu": []}


def test_retomar_descarta_a_serie_e_reinicia_a_cpu():
    maquina = MaquinaContada()
    modelo = ModeloAoVivo(ler_sensores=lambda: (None, "fora"), leitor_maquina=maquina,
                          leitor_processos=ProcessosFalsos(), relogio=lambda: 1000.0)
    for _ in range(3):
        modelo.atualizar()
    assert len(modelo.cartoes()[0]["serie"]) == 3
    modelo.retomar()
    assert maquina.reiniciados == 1
    cartoes = modelo.cartoes()
    assert [len(c["serie"]) for c in cartoes] == [0, 0, 0, 0]
    assert [len(c["serie_fracao"]) for c in cartoes] == [0, 0, 0, 0]
    assert cartoes[0]["valor"] is None  # nada lido desde a volta
    modelo.atualizar()
    assert len(modelo.cartoes()[0]["serie"]) == 1


def test_leitor_maquina_reiniciar_nao_inventa_cpu_nem_taxa():
    # Depois de reiniciar, a primeira leitura e' como a primeira de todas:
    # a CPU do psutil seria a media do intervalo escondido, e as taxas de
    # disco/rede tambem.
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=PsutilFalso(), relogio=relogio)
    leitor.ler()
    relogio.agora += 1
    assert leitor.ler()["cpu_uso"] == 40.0
    leitor.reiniciar()
    relogio.agora += 3600
    depois = leitor.ler()
    assert depois["cpu_uso"] is None
    assert depois["disco_leitura_kbs"] is None
    relogio.agora += 1
    assert leitor.ler()["cpu_uso"] == 40.0


# ---------------------------------------------- M7: "atualizado as HH:MM"


def _hhmm(instante):
    return time.strftime("%H:%M", time.localtime(instante))


def test_historico_diz_de_quando_e_o_grafico(aplicacao):
    agora = [BASE]
    aba = AbaHistorico(conexao=None, modelo=ModeloHistoricoFalso(), relogio=lambda: agora[0])
    aba.atualizar()
    assert f"atualizado às {_hhmm(BASE)}" in aba.texto_rodape()
    agora[0] = BASE + 3 * 3600
    aba.atualizar()
    assert f"atualizado às {_hhmm(BASE + 3 * 3600)}" in aba.texto_rodape()


def test_historico_com_falha_nao_diz_atualizado(aplicacao):
    class Quebrado(ModeloHistoricoFalso):
        def carregar(self, duracao_s):
            raise OSError("disco fora")

    aba = AbaHistorico(conexao=None, modelo=Quebrado(), relogio=lambda: BASE)
    aba.atualizar()
    assert "falha ao ler o histórico" in aba.texto_rodape()
    assert "atualizado" not in aba.texto_rodape()


def test_sessoes_diz_de_quando_e_o_resumo(aplicacao):
    aba = AbaSessoes(conexao=None, modelo=ModeloSessoesFalso(), relogio=lambda: BASE)
    aba.atualizar()
    assert f"atualizado às {_hhmm(BASE)}" in aba.texto_resumo()


def test_programas_diz_de_quando_e_a_tabela(aplicacao):
    aba = AbaProgramas(conexao=None, modelo=ModeloProgramasFalso(), relogio=lambda: BASE)
    aba.atualizar()
    assert f"atualizado às {_hhmm(BASE)}" in aba.texto_rodape()


def test_armazenamento_diz_de_quando_e_a_tela(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloArmazenamentoFalso(), relogio=lambda: BASE)
    try:
        aba.atualizar()
        assert aba.texto_atualizado() == f"atualizado às {_hhmm(BASE)}"
    finally:
        aba.fechar()


# ----------------------------- M7: recarga ao reexibir e na virada do dia


def _contar_atualizacoes(monkeypatch, aba):
    contagem = []
    original = aba.atualizar

    def espiao():
        contagem.append(True)
        original()

    monkeypatch.setattr(aba, "atualizar", espiao)
    return contagem


def test_restaurar_a_janela_recarrega_a_aba_do_banco_na_frente(
    aplicacao, tmp_path, monkeypatch
):
    janela = _janela(tmp_path, monkeypatch)
    try:
        janela.show()
        QApplication.processEvents()
        janela.centralWidget().setCurrentIndex(2)  # Historico
        contagem = _contar_atualizacoes(monkeypatch, janela._historico)
        janela.showMinimized()
        QApplication.processEvents()
        assert contagem == []  # minimizar nao le nada
        janela.showNormal()
        QApplication.processEvents()
        assert len(contagem) == 1
    finally:
        janela.close()


def test_virada_do_dia_recarrega_a_aba_da_frente_uma_vez(aplicacao, tmp_path, monkeypatch):
    agora = [meia_noite(BASE) + 86400 - 120]  # 23:58
    janela = _janela(tmp_path, monkeypatch, relogio=lambda: agora[0])
    try:
        assert janela._timer_dia.isActive() is True
        assert janela._timer_dia.interval() == 60_000
        janela.show()
        janela.centralWidget().setCurrentIndex(4)  # Programas
        contagem = _contar_atualizacoes(monkeypatch, janela._programas)
        janela._conferir_dia()
        assert contagem == []  # mesmo dia
        agora[0] += 180  # 00:01 do dia seguinte
        janela._conferir_dia()
        assert len(contagem) == 1
        janela._conferir_dia()
        assert len(contagem) == 1  # so' na transicao
    finally:
        janela.close()


def test_virada_do_dia_com_a_janela_minimizada_nao_le_o_banco(aplicacao, tmp_path, monkeypatch):
    # Minimizada, quem recarrega e' a restauracao -- ler agora seria para
    # ninguem.
    agora = [meia_noite(BASE) + 86400 - 120]
    janela = _janela(tmp_path, monkeypatch, relogio=lambda: agora[0])
    try:
        janela.show()
        QApplication.processEvents()
        janela.centralWidget().setCurrentIndex(3)  # Sessoes
        contagem = _contar_atualizacoes(monkeypatch, janela._sessoes)
        janela.showMinimized()
        QApplication.processEvents()
        agora[0] += 180
        janela._conferir_dia()
        assert contagem == []
        janela.showNormal()
        QApplication.processEvents()
        assert len(contagem) == 1
    finally:
        janela.close()


def test_virada_do_dia_sem_banco_nao_quebra(aplicacao, monkeypatch, tmp_path):
    def explodir(*args, **kwargs):
        raise OSError("unable to open database file")

    monkeypatch.setattr(banco, "abrir", explodir)
    monkeypatch.setattr("mypc_monitor.preferencias.CAMINHO_PADRAO", tmp_path / "prefs.json")
    agora = [BASE]
    janela = Janela(relogio=lambda: agora[0])
    try:
        agora[0] += 86400
        janela._conferir_dia()  # so' o Ao vivo e a Hardware: nada a recarregar
    finally:
        janela.close()
