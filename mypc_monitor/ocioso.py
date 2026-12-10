"""Tempo desde a ultima entrada de teclado ou mouse.

E' o unico jeito de separar "o computador estava ligado" de "eu estava
usando". Nada no Windows registra isso retroativamente -- so existe daqui
para a frente, enquanto o coletor estiver rodando.

Confirmado nesta maquina em 05/09/2026: GetLastInputInfo devolveu 30,7 s.
"""

import ctypes

LIMIAR_S = 300.0


class _UltimaEntrada(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def _kernel32_do_windows():
    """`GetTickCount64`, nao `GetTickCount`, e com o `restype` DECLARADO.

    O `restype` padrao do ctypes e' assinado de 32 bits -- o `GetTickCount`
    de 32 bits passa a devolver negativo depois de 24,9 dias de uptime, e a
    subtracao daria um `ocioso_s` absurdamente negativo: como negativo e'
    menor que `LIMIAR_S`, a maquina constaria como "em uso" para sempre, sem
    erro nenhum. Confirmado nesta maquina: o `restype` padrao de
    `GetTickCount` e' mesmo `c_long`. `GetTickCount64` com `c_ulonglong`
    elimina o defeito do SINAL -- existe desde o Vista.

    Correcao de 23/10/2026 (auditoria 1-coletor-banco, I2): esta docstring
    dizia que o `GetTickCount64` "elimina a classe inteira". Nao elimina: o
    outro lado da subtracao, `LASTINPUTINFO.dwTime`, continua um DWORD do
    relogio de 32 bits. Ver `segundos_desde_ultima_entrada` para a volta dos
    49,7 dias.
    """
    kernel32 = ctypes.windll.kernel32
    kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    return kernel32


def segundos_desde_ultima_entrada(user32=None, kernel32=None):
    """Nunca lanca: sem user32 ou com a chamada falhando, devolve None --
    "nao sei" nao e' "zero segundos ocioso"."""
    try:
        user32 = user32 if user32 is not None else ctypes.windll.user32
        kernel32 = kernel32 if kernel32 is not None else _kernel32_do_windows()
        info = _UltimaEntrada()
        info.cbSize = ctypes.sizeof(_UltimaEntrada)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        # `dwTime` e' DWORD: da a volta em 2**32 ms (49,7 dias de uptime). O
        # `GetTickCount64` nao da. Subtrair os dois direto, depois da volta,
        # dava ~4,29 milhoes de segundos com a ultima entrada ha 5 s -- a
        # maquina constaria "ociosa" para sempre, sem erro. Os dois em 32
        # bits e a diferenca modulo 2**32 valem em qualquer uptime (a
        # ociosidade real nunca chega perto de 49,7 dias).
        agora_32 = kernel32.GetTickCount64() & 0xFFFFFFFF
        return ((agora_32 - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return None
