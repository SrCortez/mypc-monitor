"""Picos de CPU e temperatura: quando fotografar e como descrever um processo.

Privacidade: a linha de comando de um processo pode conter token, senha e
chave de API. Daqui nunca sai nada dela alem do NOME do arquivo de script
(sem diretorio e sem os argumentos que vem depois).
"""

import re
import time

import psutil

LIMITE_CPU_PCT = 90.0
LIMITE_TEMP_C = 90.0
INTERVALO_MINIMO_S = 15.0
TETO_DIARIO = 500
PROCESSOS_POR_FOTO = 20
MOTIVO_CPU = 1
MOTIVO_TEMP = 2
EXTENSOES_DE_SCRIPT = (".py", ".js", ".ps1", ".bat", ".cmd", ".sh")
# Unicas opcoes toleradas antes do script: nenhuma recebe valor. Qualquer
# outra opcao pode ter um valor (token, senha) e encerra a busca.
OPCOES_SEM_VALOR = ("-u", "-B", "-O", "-E", "-S", "-s", "-I")
TAMANHO_MAXIMO_ALVO = 80
NOME_DE_ARQUIVO = re.compile(r"[\w.\- ]+")


def alvo_do_script(argumentos):
    """Nome do arquivo de script na linha de comando, ou None.

    `argumentos` e a lista completa (posicao 0 e o executavel). Pula opcoes
    (comecam com '-') e olha so o primeiro argumento posicional: se ele nao
    for um arquivo de script, devolve None sem olhar mais nada.
    """
    if not argumentos:
        return None
    for argumento in argumentos[1:]:
        if argumento in OPCOES_SEM_VALOR:
            continue
        if not argumento or argumento.startswith("-"):
            return None
        # URL nunca e' script local, e a query dela (`?token=...`) vazaria
        # junto com o "nome" depois da ultima barra.
        if "://" in argumento:
            return None
        nome = argumento.replace("\\", "/").rsplit("/", 1)[-1]
        # So' nome de arquivo comum: `?`, `=`, `&`, `:` e afins podem trazer
        # valor de parametro (senha, token) e derrubam o alvo inteiro.
        if not NOME_DE_ARQUIVO.fullmatch(nome):
            return None
        if nome.lower().endswith(EXTENSOES_DE_SCRIPT):
            return nome[:TAMANHO_MAXIMO_ALVO]
        return None
    return None


def descrever_processo(pid):
    """(pai, alvo) do processo; cada metade vira None se nao der para obter."""
    pai = None
    alvo = None
    try:
        processo = psutil.Process(pid)
    except Exception:
        return (None, None)
    try:
        nome = processo.parent().name()
        if nome.lower().endswith(".exe"):
            nome = nome[:-4]
        pai = nome
    except Exception:
        pai = None
    try:
        alvo = alvo_do_script(processo.cmdline())
    except Exception:
        alvo = None
    return (pai, alvo)


class GatilhoDePico:
    def __init__(self, limite_cpu=LIMITE_CPU_PCT, limite_temp=LIMITE_TEMP_C,
                 intervalo_s=INTERVALO_MINIMO_S, teto_diario=TETO_DIARIO):
        self._limite_cpu = limite_cpu
        self._limite_temp = limite_temp
        self._intervalo_s = intervalo_s
        self._teto_diario = teto_diario
        self._ultimo = None
        self._dia = None
        self._contagem = 0
        self._teto_atingido = False

    @property
    def teto_atingido(self):
        return self._teto_atingido

    def decidir(self, agora, cpu_uso, cpu_temp):
        dia = time.localtime(agora)[:3]
        if dia != self._dia:
            self._dia = dia
            self._contagem = 0
            self._teto_atingido = False
        motivos = 0
        if cpu_uso is not None and cpu_uso >= self._limite_cpu:
            motivos |= MOTIVO_CPU
        if cpu_temp is not None and cpu_temp >= self._limite_temp:
            motivos |= MOTIVO_TEMP
        if motivos == 0:
            return 0
        if self._ultimo is not None and agora - self._ultimo < self._intervalo_s:
            return 0
        if self._contagem >= self._teto_diario:
            self._teto_atingido = True
            return 0
        self._ultimo = agora
        self._contagem += 1
        return motivos


def _num(valor, sufixo):
    """Numero com virgula decimal; ausente (None) e' traco, zero e' zero."""
    if valor is None:
        return "—"
    return f"{valor:.1f}".replace(".", ",") + sufixo


def formatar(lista_de_picos, horas):
    """Texto das fotos de pico para o terminal."""
    if not lista_de_picos:
        return f"Nenhum pico nas últimas {horas:g} horas."
    linhas = []
    for pico in lista_de_picos:
        quando = time.strftime("%d/%m %H:%M:%S", time.localtime(pico["timestamp"]))
        motivos = []
        if pico["motivo"] & MOTIVO_CPU:
            motivos.append("CPU")
        if pico["motivo"] & MOTIVO_TEMP:
            motivos.append("temperatura")
        linhas.append(
            f"{quando}  {' + '.join(motivos)}  "
            f"CPU {_num(pico['cpu_uso'], '%')}  "
            f"temp {_num(pico['cpu_temp'], ' °C')}  "
            f"sem dono {_num(pico['cpu_sem_dono'], '%')}"
        )
        for processo in pico["processos"]:
            partes = [f"  {processo['nome']}:{processo['pid']}"]
            if processo["pai"] is not None:
                partes.append(f"(pai {processo['pai']})")
            if processo["alvo"] is not None:
                partes.append(processo["alvo"])
            partes.append(_num(processo["cpu"], "%"))
            linhas.append(" ".join(partes))
    return "\n".join(linhas)
