"""Trava de instancia unica do coletor (auditoria 5-instalacao I4).

`MultipleInstancesPolicy=IgnoreNew` so' vale dentro do Agendador: um
`python monitor.py coletar` rodado a mao com o coletor da tarefa ativo punha
dois escritores no mesmo banco -- amostras em dobro (timestamps REAL
distintos, entao sem colisao de PK que denunciasse) e o SRUM importado duas
vezes. Um mutex com nome resolve sem arquivo de trava: o Windows o solta
sozinho quando o processo morre, inclusive por `taskkill` ou queda, entao
nunca sobra uma trava velha bloqueando o proximo logon.

`Local\\` e' por sessao de logon: a tarefa agendada roda na sessao interativa
do dono, a mesma do terminal onde ele digitaria `coletar` ou rodaria uma
ferramenta de conserto.

O coletor roda ELEVADO (`/RL HIGHEST`) e um terminal comum nao: o mutex criado
pelo processo elevado pode recusar acesso ao nao elevado. Por isso
`ERROR_ACCESS_DENIED` conta como "ja existe" nas duas funcoes -- o objeto
esta la, so' nao e' nosso. O erro oposto (dizer "nao tem coletor" com um
rodando) e' o que deixaria uma ferramenta escrever no banco por baixo dele.
"""

import ctypes
from ctypes import wintypes

NOME_MUTEX = "Local\\MyPCMonitorColetor"

ERROR_FILE_NOT_FOUND = 2
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000


def _kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # HANDLE e' um ponteiro: com o `restype` padrao (c_int, 32 bits) um handle
    # de 64 bits seria truncado -- mesma familia do `GetTickCount` assinado.
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def tomar(nome=None):
    """Cria o mutex e devolve o handle (a trava), ou `None` se outro processo
    -- ou este mesmo -- ja o tem. Quem recebe a trava a mantem enquanto
    coleta e chama `soltar` ao terminar.

    Levanta `OSError` se o Windows recusar por outro motivo: quem chama decide
    (o coletor segue sem trava em vez de nao coletar -- regra 2)."""
    nome = nome if nome is not None else NOME_MUTEX
    kernel32 = _kernel32()
    handle = kernel32.CreateMutexW(None, False, nome)
    erro = ctypes.get_last_error()
    if not handle:
        if erro == ERROR_ACCESS_DENIED:
            return None
        raise OSError(erro, f"CreateMutexW falhou ({erro})")
    if erro == ERROR_ALREADY_EXISTS:
        # O handle devolvido aponta para o mutex do OUTRO; segura-lo manteria
        # o mutex vivo depois de o outro terminar.
        kernel32.CloseHandle(handle)
        return None
    return handle


def soltar(trava):
    if trava:
        try:
            _kernel32().CloseHandle(trava)
        except Exception:
            pass


def coletor_rodando(nome=None):
    """True se algum processo tem o mutex do coletor. So' consulta: abre e
    fecha na hora, nunca fica com a trava.

    Ferramentas que escrevem no banco (a de conserto dos dados) usam isto
    para se recusar a rodar com o coletor ativo."""
    return existe(nome if nome is not None else NOME_MUTEX)


def existe(nome):
    """True se algum processo tem o mutex `nome` (o do overlay usa isto
    tambem). Acesso negado conta como existe -- ver o topo do modulo."""
    kernel32 = _kernel32()
    handle = kernel32.OpenMutexW(SYNCHRONIZE, False, nome)
    if handle:
        kernel32.CloseHandle(handle)
        return True
    erro = ctypes.get_last_error()
    if erro == ERROR_FILE_NOT_FOUND:
        return False
    if erro == ERROR_ACCESS_DENIED:
        return True
    raise OSError(erro, f"OpenMutexW falhou ({erro})")
