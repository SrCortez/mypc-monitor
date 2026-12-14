"""Modelo do overlay: le a ultima amostra do banco e decide o que mostrar.

Nunca le sensores ao vivo -- so' consulta o que o coletor ja gravou (regra
do spec: zero carga nova no LibreHardwareMonitor ou no psutil). Por isso a
atualizacao anda no ritmo do coletor, ~5 s, nao 1 s.

`IDADE_MAXIMA_S` e' o mesmo limiar que `instalacao.IDADE_MAXIMA_AMOSTRA_S`
usa no diagnostico: acima disso, o coletor esta' parado, e mostrar o ultimo
numero visto mentiria sobre o estado atual da maquina (regra 1 ao contrario).
"""

from mypc_monitor import banco as banco_padrao
from mypc_monitor.gui.cartao import formatar_valor

IDADE_MAXIMA_S = 60

_CAMPOS = (
    ("cpu", "cpu_uso", "%"),
    ("gpu", "gpu_uso", "%"),
    ("ram", "ram_uso", "%"),
    ("cpu_temp", "cpu_temp", "°C"),
    ("gpu_temp", "gpu_temp", "°C"),
)

CAMPO_POR_CHAVE = {chave: campo for chave, campo, _unidade in _CAMPOS}

_TRACOS = {chave: "—" for chave, _campo, _unidade in _CAMPOS}


class ModeloOverlay:
    def __init__(self, conexao=None, ler_amostra=None, relogio=None):
        if ler_amostra is not None:
            self._ler_amostra = ler_amostra
        elif conexao is not None:
            self._ler_amostra = lambda: banco_padrao.ultima_amostra(conexao)
        else:
            self._ler_amostra = lambda: None
        import time as _time
        self._relogio = relogio if relogio is not None else _time.time
        self._textos = dict(_TRACOS)
        self._aviso = ""

    def atualizar(self):
        try:
            amostra = self._ler_amostra()
            self._aviso = ""
        except Exception as erro:
            self._textos = dict(_TRACOS)
            self._aviso = f"falha ao ler o banco -- {erro}"
            return
        agora = self._relogio()
        fresca = amostra is not None and (agora - amostra["timestamp"]) <= IDADE_MAXIMA_S
        # O motivo dos tracos (auditoria 3-gui M6): sem isto, banco vazio e
        # coletor parado davam os mesmos cinco "—" sem explicacao.
        if amostra is None:
            self._aviso = "nenhuma amostra no banco"
        elif not fresca:
            minutos = int((agora - amostra["timestamp"]) // 60)
            self._aviso = f"coletor parado há {minutos} min"
        textos = {}
        for chave, campo, unidade in _CAMPOS:
            valor = amostra.get(campo) if fresca else None
            textos[chave] = formatar_valor(valor, unidade)
        self._textos = textos

    def textos(self):
        return dict(self._textos)

    def aviso(self):
        return self._aviso


def leitor_com_reabertura(caminho_db=None):
    """Uma funcao 'ler_amostra' para ModeloOverlay que abre o banco so' de
    leitura sob demanda e tenta abrir de novo a cada chamada se a ultima
    tentativa falhou -- nunca fica presa numa conexao quebrada. E' o que da'
    ao overlay o "tenta de novo no proximo tique" que o spec promete quando
    o banco nao esta disponivel no momento em que o processo sobe (F1/F3: o
    overlay sobe na mesma tarefa agendada ONLOGON que o coletor, e o disco de dados pode
    nao estar pronto ainda, ou o arquivo nao ter sido criado).
    """
    estado = {"conexao": None}

    def ler():
        if estado["conexao"] is None:
            estado["conexao"] = banco_padrao.abrir_leitura(caminho_db)
        try:
            return banco_padrao.ultima_amostra(estado["conexao"])
        except Exception:
            estado["conexao"] = None
            raise

    return ler
