"""Chave "Overlay" no canto da barra de abas: liga e desliga o overlay de
hardware, que e' outro processo (`overlay_controle`).

A chave mostra a ESCOLHA gravada (`overlay_preferencias.ligado`), nao se ha
um processo vivo neste instante: logo depois de marcar, o overlay leva ~1 s
para subir, e uma chave que seguisse o processo desmarcaria sozinha nesse
intervalo. O desligar pela bandeja do overlay tambem grava a escolha, e o
timer traz essa mudanca para ca.
"""

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QCheckBox

from mypc_monitor.gui import overlay_controle, overlay_preferencias

INTERVALO_MS = 3000

DICA = (
    "Liga ou desliga o overlay de CPU, GPU, RAM e temperatura sobre as outras "
    "janelas.\nA escolha vale também no próximo logon."
)


class ChaveOverlay(QCheckBox):
    def __init__(self, caminho_preferencias=None, esta_aberto=None, abrir=None,
                 fechar=None, parent=None):
        super().__init__("Overlay", parent)
        self._caminho = caminho_preferencias
        self._esta_aberto = esta_aberto if esta_aberto is not None else overlay_controle.aberto
        self._abrir = abrir if abrir is not None else overlay_controle.abrir_processo
        self._fechar = fechar if fechar is not None else overlay_controle.pedir_para_fechar
        self.setToolTip(DICA)
        self.sincronizar()
        # `clicked` e nao `toggled`: so' o clique do dono liga ou desliga;
        # `sincronizar` mexe no estado sem disparar nada.
        self.clicked.connect(self._ao_clicar)

        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self.sincronizar)
        self._timer.start()

    def sincronizar(self):
        ligado = overlay_preferencias.ligado(self._caminho)
        if self.isChecked() != ligado:
            self.blockSignals(True)
            self.setChecked(ligado)
            self.blockSignals(False)

    def _ao_clicar(self, marcada):
        if marcada:
            abriu = overlay_controle.ligar(
                self._caminho, esta_aberto=self._esta_aberto, abrir=self._abrir
            )
            if not abriu:
                overlay_preferencias.definir_ligado(False, self._caminho)
                self.sincronizar()
                self.setToolTip(f"{DICA}\n\nNão consegui abrir o overlay.")
                return
        else:
            overlay_controle.desligar(self._caminho, fechar=self._fechar)
        self.setToolTip(DICA)

    def parar(self):
        self._timer.stop()
