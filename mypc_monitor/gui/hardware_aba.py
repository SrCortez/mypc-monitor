"""Aba Hardware: o que o Ao vivo nao mostra -- watts, ventoinhas, disco, rede
e o top 15 de processos.

Tem timer PROPRIO, ligado so' enquanto a aba esta visivel; se pegasse carona
num timer da janela, leria (e abriria consultas de contadores do Windows)
com outra aba a frente, para ninguem. Desde 23/10/2026 o Ao vivo segue o
mesmo padrao -- antes o timer dele era da janela e rodava sempre (auditoria
3-gui M1). Esconder para o timer e descarta o estado do modelo, porque disco e
rede sao taxas entre duas leituras e nao podem cruzar o intervalo escondido.
"""

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from mypc_monitor.gui.cartao import Cartao
from mypc_monitor.gui.modelo_hardware import TOP_PROCESSOS, ModeloHardware
from mypc_monitor.gui.processos_painel import PainelProcessos

INTERVALO_MS = 1000
COLUNAS = 4


class AbaHardware(QWidget):
    def __init__(self, modelo=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloHardware()

        self._aviso = QLabel("")
        self._aviso.setObjectName("aviso")

        grade = QGridLayout()
        self._cartoes = []
        for indice in range(len(self._modelo.cartoes())):
            cartao = Cartao()
            grade.addWidget(cartao, indice // COLUNAS, indice % COLUNAS)
            self._cartoes.append(cartao)

        self._processos = PainelProcessos(linhas=TOP_PROCESSOS)

        raiz = QVBoxLayout(self)
        raiz.addWidget(self._aviso)
        raiz.addLayout(grade)
        raiz.addWidget(self._processos, 0)

        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self.atualizar)

    def showEvent(self, evento):
        super().showEvent(evento)
        self._modelo.iniciar()
        self.atualizar()
        self._timer.start()

    def hideEvent(self, evento):
        super().hideEvent(evento)
        self._timer.stop()
        self._modelo.parar()

    def fechar(self):
        self._timer.stop()
        self._modelo.parar()

    def atualizar(self):
        # Excecao numa funcao ligada a sinal do Qt nao deve subir: vira aviso,
        # como no Ao vivo.
        try:
            self._modelo.atualizar()
            cartoes = self._modelo.cartoes()
            processos = self._modelo.processos()
            aviso = self._modelo.aviso()
        except Exception as erro:
            self._aviso.setText(f"falha ao ler as fontes -- {erro}")
            return
        for widget, dados in zip(self._cartoes, cartoes):
            widget.atualizar(dados)
        self._processos.atualizar(processos)
        self._aviso.setText(aviso)

    def timer_ativo(self):
        return self._timer.isActive()

    def texto_aviso(self):
        return self._aviso.text()

    def textos_cartoes(self):
        return [cartao.texto_valor() for cartao in self._cartoes]

    def texto_processos(self):
        return self._processos.texto()
