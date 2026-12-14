"""Modelo da aba Hardware: le as fontes ao vivo e monta o que a tela mostra.

Mostra o que a aba Ao vivo nao mostra: consumo em watts, RPM das ventoinhas,
disco, rede e o top 15 de processos. Le direto das fontes, nao do banco -- a
aba precisa funcionar com o coletor parado.

Cada fonte e' lida no proprio `try`: uma que falha nao pode apagar a leitura
boa das outras (regra 2), e a mensagem de aviso diz QUAL falhou.

`iniciar`/`parar` existem porque a aba so' le enquanto esta visivel. Parar
descarta leitores E series: disco e rede sao taxas entre duas leituras, e
calcular uma taxa sobre o intervalo de minutos em que a aba ficou escondida
seria mentir (mesma familia da suspensao).
"""

from mypc_monitor import local
from mypc_monitor.gui.modelo_ao_vivo import ler_sensores_gui
from mypc_monitor.maquina import LeitorMaquina
from mypc_monitor.processos import LeitorProcessos

JANELA_S = 60
TOP_PROCESSOS = 15

AVISO_SENSORES = (
    "LibreHardwareMonitor não está respondendo — consumo e ventoinhas indisponíveis"
)

# chave, titulo, campo da fonte, unidade, cor. CPU e GPU seguem a identidade
# das duas pecas nas outras abas; disco e rede repetem o par verde/violeta.
from mypc_monitor.gui import estilo  # noqa: E402

CARTOES = (
    ("consumo_cpu", "CPU · consumo", "cpu_watts", "W", estilo.SERIES["cpu"]),
    ("consumo_gpu", "GPU · consumo", "gpu_watts", "W", estilo.SERIES["gpu"]),
    ("ventoinha_cpu", "Ventoinha CPU", "ventoinha_cpu_rpm", "RPM", estilo.SERIES["cpu"]),
    ("ventoinha_gpu", "Ventoinha GPU", "ventoinha_gpu_rpm", "RPM", estilo.SERIES["gpu"]),
    ("disco_leitura", "Disco · leitura", "disco_leitura_kbs", "KB/s", estilo.SERIES["vram"]),
    ("disco_escrita", "Disco · escrita", "disco_escrita_kbs", "KB/s", estilo.SERIES["memoria"]),
    ("rede_baixada", "Rede · baixada", "rede_baixada_kbs", "KB/s", estilo.SERIES["vram"]),
    ("rede_enviada", "Rede · enviada", "rede_enviada_kbs", "KB/s", estilo.SERIES["memoria"]),
)

_PROCESSOS_VAZIOS = {"cpu": [], "memoria": [], "gpu": []}


def _maquina_sem_cpu():
    # A aba nao usa cpu_uso; ler CPU aqui zeraria o baseline do psutil da
    # aba Ao vivo (global por thread).
    return LeitorMaquina(ler_cpu=False)


class ModeloHardware:
    def __init__(self, ler_sensores=None, criar_maquina=None, criar_processos=None):
        # 0,5 s, e nao os 5 s do coletor: le no thread da GUI (auditoria 3-gui M2).
        self._ler_sensores = ler_sensores if ler_sensores is not None else ler_sensores_gui
        self._criar_maquina = (
            criar_maquina if criar_maquina is not None else _maquina_sem_cpu
        )
        self._criar_processos = (
            criar_processos if criar_processos is not None else LeitorProcessos
        )
        # Sem cartao para o que o `local.json` diz que a maquina nao tem.
        self._sem_sensor = local.campos_sem_sensor()
        self._ativo = False
        self._maquina = None
        self._processos = None
        self.sensores_disponiveis = False
        self._zerar()

    def _zerar(self):
        self._series = {chave: [] for chave, *_ in CARTOES}
        self._ultimo = {}
        self._processos_atuais = {chave: [] for chave in _PROCESSOS_VAZIOS}
        self._falha_maquina = None
        self._falha_processos = None
        self.sensores_disponiveis = False

    def iniciar(self):
        self.parar()
        self._ativo = True
        try:
            self._maquina = self._criar_maquina()
        except Exception as erro:
            self._falha_maquina = str(erro)
        try:
            self._processos = self._criar_processos()
        except Exception as erro:
            self._falha_processos = str(erro)

    def parar(self):
        processos = self._processos
        self._ativo = False
        self._maquina = None
        self._processos = None
        self._zerar()
        if processos is not None:
            fechar = getattr(processos, "fechar", None)
            if fechar is not None:
                try:
                    fechar()
                except Exception:
                    # Estado ja foi limpo acima; uma falha ao fechar a consulta PDH nao e acionavel
                    pass

    def atualizar(self):
        if not self._ativo:
            self.iniciar()
        valores = {}
        if self._maquina is not None:
            try:
                valores.update(self._maquina.ler())
                self._falha_maquina = None
            except Exception as erro:
                self._falha_maquina = str(erro)
        try:
            lidos, _motivo = self._ler_sensores()
        except Exception:
            lidos = None
        self.sensores_disponiveis = lidos is not None
        if lidos is not None:
            valores.update(lidos)
        if self._processos is not None:
            try:
                self._processos_atuais = self._processos.ler(n=TOP_PROCESSOS)
                self._falha_processos = None
            except Exception as erro:
                self._processos_atuais = {chave: [] for chave in _PROCESSOS_VAZIOS}
                self._falha_processos = str(erro)
        self._ultimo = valores
        for chave, _titulo, campo, _unidade, _cor in CARTOES:
            serie = self._series[chave]
            serie.append(valores.get(campo))
            del serie[:-JANELA_S]

    def cartoes(self):
        return [
            {
                "chave": chave,
                "titulo": titulo,
                "valor": self._ultimo.get(campo),
                "unidade": unidade,
                "detalhe": "",
                "serie": list(self._series[chave]),
                "cor": cor,
                # Nenhum destes tem maximo conhecido; inventar um enganaria.
                "fracao": None,
            }
            for chave, titulo, campo, unidade, cor in CARTOES
            if campo not in self._sem_sensor
        ]

    def processos(self):
        return self._processos_atuais

    def aviso(self):
        partes = []
        if not self.sensores_disponiveis:
            partes.append(AVISO_SENSORES)
        if self._falha_maquina is not None:
            partes.append(f"falha ao ler disco e rede -- {self._falha_maquina}")
        if self._falha_processos is not None:
            partes.append(f"falha ao ler os processos -- {self._falha_processos}")
        return " · ".join(partes)
