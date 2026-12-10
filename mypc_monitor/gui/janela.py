"""Janela principal: Ao vivo, Hardware, Historico, Sessoes, Programas e Armazenamento."""

import time
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMainWindow

from mypc_monitor.gui.ao_vivo import AbaAoVivo
from mypc_monitor.gui.armazenamento_aba import AbaArmazenamento
from mypc_monitor.gui.chave_overlay import ChaveOverlay
from mypc_monitor.gui.hardware_aba import AbaHardware
from mypc_monitor.gui.modelo_sessoes import dia_de
from mypc_monitor.gui.navegacao import Navegacao
from mypc_monitor.gui.programas_aba import AbaProgramas
from mypc_monitor.gui.sessoes_aba import AbaSessoes

# A virada do dia e' conferida a cada minuto, e nao com um disparo unico na
# meia-noite: o processo sobrevive a suspensao (armadilha do CLAUDE.md), e um
# disparo agendado para as 00:00 de ontem nao diz nada ao acordar hoje.
INTERVALO_DIA_MS = 60_000

# Versionado no repositorio, gerado por `ferramentas/gerar_icone.py`. Assim a
# aplicacao nao depende do Pillow em tempo de execucao.
CAMINHO_ICONE = Path(__file__).resolve().parent / "icone.ico"


class Janela(QMainWindow):
    def __init__(self, parent=None, relogio=None):
        super().__init__(parent)
        self._agora = relogio if relogio is not None else time.time
        self.setWindowTitle("MyPC Monitor")
        # `QIcon` de caminho inexistente devolve um icone vazio em silencio,
        # entao a checagem e' o que separa "sem icone" de "arquivo sumiu".
        if CAMINHO_ICONE.exists():
            self.setWindowIcon(QIcon(str(CAMINHO_ICONE)))
        self.resize(940, 640)

        from mypc_monitor.gui import estilo

        estilo.aplicar(self)

        from mypc_monitor import banco
        from mypc_monitor.gui.historico import AbaHistorico

        # Sem guarda, o disco `E:` fora do ar derrubava a janela INTEIRA --
        # justamente na hora em que se quer olhar a tela. A aba Ao vivo le os
        # sensores direto e nao precisa de banco; as outras duas, sim, e por
        # isso so entram se houve conexao. (As duas ja tratam falha no
        # `atualizar`; o que faltava era a janela sobreviver ao `abrir`.)
        try:
            self._conexao = banco.abrir()
        except Exception:
            self._conexao = None
        self._ao_vivo = AbaAoVivo()
        self._hardware = AbaHardware()
        self._historico = None
        self._sessoes = None
        self._programas = None
        self._armazenamento = None
        # Menu lateral recolhivel no lugar das abas do topo (visual Cockpit).
        abas = Navegacao()
        abas.addTab(self._ao_vivo, "Ao vivo", "Agora, atualizado a cada segundo")
        abas.addTab(self._hardware, "Hardware", "Consumo, ventoinhas, disco, rede e processos")
        if self._conexao is not None:
            self._historico = AbaHistorico(self._conexao)
            self._sessoes = AbaSessoes(self._conexao)
            self._programas = AbaProgramas(self._conexao)
            abas.addTab(self._historico, "Histórico", "Uso e temperatura ao longo do tempo")
            abas.addTab(self._sessoes, "Sessões", "Quanto tempo o computador ficou ligado e em uso por dia")
            abas.addTab(self._programas, "Programas", "Tempo de uso, CPU e rede por programa")
            from mypc_monitor import local

            # Desligada no `local.json` (outra maquina): as regras padrao sao
            # do PC principal, entao a aba nem existe.
            if local.armazenamento_ligado():
                self._armazenamento = AbaArmazenamento(self._conexao)
                abas.addTab(self._armazenamento, "Armazenamento", "Espaço dos discos, a partir de uma foto diária")
        abas.currentChanged.connect(self._ao_trocar_aba)
        # Visivel de qualquer aba (no rodape do menu): o overlay nao pertence a nenhuma delas.
        self._chave_overlay = ChaveOverlay()
        abas.setCornerWidget(self._chave_overlay, Qt.Corner.TopRightCorner)
        self.setCentralWidget(abas)

        # O timer do Ao vivo e' da propria aba, ligado so' com ela visivel
        # (auditoria 3-gui M1) -- antes ficava aqui e rodava sempre.

        # As abas do banco so' leem ao serem escolhidas; a janela fica aberta
        # dias. Recarregam tambem ao reexibir a janela e na virada do dia
        # (auditoria 3-gui M7), e cada uma diz "atualizado as HH:MM".
        self._dia = dia_de(self._agora())
        self._timer_dia = QTimer(self)
        self._timer_dia.setInterval(INTERVALO_DIA_MS)
        self._timer_dia.timeout.connect(self._conferir_dia)
        self._timer_dia.start()

    def _conferir_dia(self):
        dia = dia_de(self._agora())
        if dia == self._dia:
            return
        self._dia = dia
        # Minimizada, ninguem ve: a restauracao recarrega.
        if not self.isMinimized():
            self._recarregar_aba_atual()

    def changeEvent(self, evento):
        super().changeEvent(evento)
        if evento.type() != QEvent.Type.WindowStateChange:
            return
        estava_minimizada = bool(evento.oldState() & Qt.WindowState.WindowMinimized)
        if estava_minimizada and not self.isMinimized():
            self._recarregar_aba_atual()

    def _recarregar_aba_atual(self):
        self._ao_trocar_aba(self.centralWidget().currentIndex())

    def _ao_trocar_aba(self, indice):
        escolhida = self.centralWidget().widget(indice)
        # `is not None` antes da comparacao: sem banco as duas sao None, e
        # `escolhida is None` nunca acontece, mas a intencao fica explicita.
        if self._historico is not None and escolhida is self._historico:
            self._historico.atualizar()
        elif self._sessoes is not None and escolhida is self._sessoes:
            self._sessoes.atualizar()
        elif self._programas is not None and escolhida is self._programas:
            self._programas.atualizar()
        elif self._armazenamento is not None and escolhida is self._armazenamento:
            self._armazenamento.atualizar()

    def closeEvent(self, evento):
        self._timer_dia.stop()
        self._chave_overlay.parar()  # fechar a janela NAO fecha o overlay
        self._ao_vivo.fechar()
        self._hardware.fechar()
        if self._armazenamento is not None:
            self._armazenamento.fechar()
        if self._conexao is not None:
            self._conexao.close()
        super().closeEvent(evento)
