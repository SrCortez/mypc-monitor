"""Modelo da aba Ao vivo: le as fontes e monta o que a tela mostra.

Os tres layouts (cartoes, medidores, graficos) desenham ESTE modelo. Se cada
um buscasse os proprios dados, o mesmo erro precisaria ser corrigido em tres
lugares. E' tambem a unica parte da aba testavel sem abrir janela.

Le direto das fontes, nao do banco: a aba precisa funcionar com o coletor
parado.
"""

import time

from mypc_monitor import local, sensores
from mypc_monitor.maquina import LeitorMaquina
from mypc_monitor.processos import LeitorProcessos

JANELA_S = 60

# A GUI chama o LHM no proprio thread a cada segundo: com o LHM travado
# aceitando conexao sem responder, os 5 s padrao (que sao os do coletor)
# congelariam a janela 5 s por tique (auditoria 3-gui M2). Local, o LHM
# responde em milissegundos.
TIMEOUT_SENSORES_GUI_S = 0.5


def ler_sensores_gui():
    # `sensores.ler` procurado a CADA chamada, e nao guardado na construcao:
    # e' o que deixa o teste trocar a funcao e conferir o timeout.
    return sensores.ler(timeout_s=TIMEOUT_SENSORES_GUI_S)

# Paleta unica do visual Cockpit (estilo.SERIES).
from mypc_monitor.gui import estilo  # noqa: E402

TOP_PROCESSOS_AO_VIVO = 5

_CORES = {
    "cpu": estilo.SERIES["cpu"],
    "gpu": estilo.SERIES["gpu"],
    "ram": estilo.SERIES["memoria"],
    "vram": estilo.SERIES["vram"],
}

_CAMPO_PRINCIPAL = {
    "cpu": "cpu_uso",
    "gpu": "gpu_uso",
    "ram": "ram_uso",
    "vram": "gpu_vram_mb",
}


class ModeloAoVivo:
    def __init__(self, ler_sensores=None, leitor_maquina=None,
                 leitor_processos=None, relogio=None):
        self._ler_sensores = ler_sensores if ler_sensores is not None else ler_sensores_gui
        self._maquina = leitor_maquina if leitor_maquina is not None else LeitorMaquina()
        self._processos = (
            leitor_processos if leitor_processos is not None else LeitorProcessos()
        )
        self._relogio = relogio if relogio is not None else time.time
        # O que o `local.json` diz que esta maquina nao tem (GPU dedicada num
        # mini PC) nao ganha cartao: um traco eterno parecia defeito.
        self._sem_sensor = local.campos_sem_sensor()
        self._series = {chave: [] for chave in _CORES}
        # A mesma serie em fracao de 0 a 1, amostra por amostra, pela regra
        # de `_fracao`: e' o que o layout "Graficos grandes" desenha numa
        # escala unica de 0-100 (auditoria 3-gui I2). A VRAM em MB plotada
        # nessa escala ficava inteira fora da area.
        self._series_fracao = {chave: [] for chave in _CORES}
        self._ultimo = {}
        self._processos_atuais = {"cpu": [], "memoria": [], "gpu": []}
        self.sensores_disponiveis = False

    def retomar(self):
        """A aba voltou a ficar visivel: descarta o que foi lido ANTES de ela
        esconder. A serie emendaria amostras separadas pelo tempo escondido,
        e a primeira CPU do psutil seria a media desse tempo. A consulta de
        processos (PDH) fica aberta -- reabrir custa caro -- e ela mesma ja'
        descarta uma taxa medida sobre mais de 60 s (`processos.VAO_S`)."""
        self._series = {chave: [] for chave in _CORES}
        self._series_fracao = {chave: [] for chave in _CORES}
        self._ultimo = {}
        self._processos_atuais = {"cpu": [], "memoria": [], "gpu": []}
        reiniciar = getattr(self._maquina, "reiniciar", None)
        if reiniciar is not None:
            reiniciar()

    def atualizar(self):
        valores = dict(self._maquina.ler())
        lidos, _motivo = self._ler_sensores()
        self.sensores_disponiveis = lidos is not None
        if lidos is not None:
            valores.update(lidos)
        self._ultimo = valores
        self._processos_atuais = self._processos.ler(n=TOP_PROCESSOS_AO_VIVO)
        for chave in _CORES:
            serie = self._series[chave]
            serie.append(self._valor_principal(chave, valores))
            del serie[:-JANELA_S]
            fracoes = self._series_fracao[chave]
            fracoes.append(self._fracao(chave))
            del fracoes[:-JANELA_S]

    def cartoes(self):
        valores = self._ultimo
        cartoes = [
            self._cartao("cpu", "CPU", "%", self._detalhe_cpu(valores)),
            self._cartao("gpu", "GPU", "%", self._detalhe_gpu(valores)),
            self._cartao("ram", "Memória", "%", self._detalhe_ram(valores)),
            self._cartao("vram", "VRAM", "MB", self._detalhe_vram(valores)),
        ]
        return [c for c in cartoes
                if _CAMPO_PRINCIPAL[c["chave"]] not in self._sem_sensor]

    def processos(self):
        return self._processos_atuais

    def fechar(self):
        """Libera a consulta de contadores do Windows."""
        fechar = getattr(self._processos, "fechar", None)
        if fechar is not None:
            fechar()

    def _cartao(self, chave, titulo, unidade, detalhe):
        return {
            "chave": chave,
            "titulo": titulo,
            "valor": self._valor_principal(chave, self._ultimo),
            "unidade": unidade,
            "detalhe": detalhe,
            "serie": list(self._series[chave]),
            "serie_fracao": list(self._series_fracao[chave]),
            "cor": _CORES[chave],
            "fracao": self._fracao(chave),
        }

    def _fracao(self, chave):
        """Quanto do maximo esta em uso, de 0 a 1 -- ou None se nao der para
        saber. Quem sabe o SIGNIFICADO de cada numero e' o modelo: a VRAM vem
        em megabytes, e dividir por 100 como se fosse porcentagem enchia o
        medidor sempre."""
        valor = self._valor_principal(chave, self._ultimo)
        if valor is None:
            return None
        if chave == "vram":
            total = self._ultimo.get("gpu_vram_total_mb")
            if not total:
                return None
            return max(0.0, min(1.0, valor / total))
        return max(0.0, min(1.0, valor / 100.0))

    @staticmethod
    def _valor_principal(chave, valores):
        return valores.get(_CAMPO_PRINCIPAL[chave])

    def _detalhe_cpu(self, valores):
        return self._juntar([
            self._graus(valores.get("cpu_temp")),
            self._giga_hertz(valores.get("cpu_clock")),
        ])

    def _detalhe_gpu(self, valores):
        return self._juntar([
            self._graus(valores.get("gpu_temp")),
            self._giga_hertz(valores.get("gpu_clock")),
        ])

    def _detalhe_ram(self, valores):
        megabytes = valores.get("ram_mb")
        if megabytes is None:
            return ""
        return f"{megabytes / 1024:.1f} GB".replace(".", ",")

    def _detalhe_vram(self, valores):
        total = valores.get("gpu_vram_total_mb")
        if total is None:
            return ""
        return f"de {total / 1024:.1f} GB".replace(".", ",")

    @staticmethod
    def _juntar(partes):
        """Campo nao lido some do detalhe -- nunca vira o texto 'None'."""
        return " · ".join(parte for parte in partes if parte)

    @staticmethod
    def _graus(valor):
        return None if valor is None else f"{valor:.0f} °C"

    @staticmethod
    def _giga_hertz(valor):
        if valor is None:
            return None
        return f"{valor / 1000:.1f} GHz".replace(".", ",")
