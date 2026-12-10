"""Qual programa esta na frente (spec 2026-09-18, tempo por programa).

Medido nesta maquina em 18/09/2026: 0,024 ms por leitura. O coletor roda na
sessao do usuario (tarefa agendada `Interactive`); numa sessao de servico o
`GetForegroundWindow` devolveria nulo SEM erro, e o recurso gravaria "nada na
frente" para sempre.
"""

import ctypes
import ctypes.wintypes as wt
import ntpath

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TAMANHO_DO_CAMINHO = 1024
# A tela de bloqueio tem janela e processo, mas nao e' programa do usuario.
PROGRAMAS_SEM_USO = {"lockapp"}


def nome_do_caminho(caminho):
    """Nome do executavel sem `.exe` -- o mesmo formato de `processos_nomes`
    (`chrome`, `claude`, `Programa Exemplo`)."""
    base = ntpath.basename(caminho)
    if base.lower().endswith(".exe"):
        return base[:-4]
    return base


class ApiWindows:
    """`restype` e `argtypes` DECLARADOS: o padrao do ctypes e' `c_int` de 32
    bits, e um HWND ou HANDLE de 64 bits sairia truncado -- a armadilha do
    `GetTickCount`, em outra roupa."""

    def __init__(self):
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._user32.GetForegroundWindow.argtypes = []
        self._user32.GetForegroundWindow.restype = wt.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wt.DWORD
        self._kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        self._kernel32.OpenProcess.restype = wt.HANDLE
        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD),
        ]
        self._kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
        self._kernel32.CloseHandle.argtypes = [wt.HANDLE]
        self._kernel32.CloseHandle.restype = wt.BOOL

    def janela_da_frente(self):
        return self._user32.GetForegroundWindow()

    def pid_da_janela(self, janela):
        pid = wt.DWORD(0)
        self._user32.GetWindowThreadProcessId(janela, ctypes.byref(pid))
        return pid.value

    def caminho_do_processo(self, pid):
        processo = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if processo is None:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(TAMANHO_DO_CAMINHO)
            tamanho = wt.DWORD(TAMANHO_DO_CAMINHO)
            if not self._kernel32.QueryFullProcessImageNameW(
                processo, 0, buffer, ctypes.byref(tamanho)
            ):
                return None
            return buffer.value
        finally:
            self._kernel32.CloseHandle(processo)


class LeitorFoco:
    def __init__(self, api=None):
        self._api = api

    def ler(self):
        """Nome do programa na frente, ou `None` quando nao ha programa
        legivel na frente -- area de trabalho sem janela, processo protegido,
        ou tela bloqueada (o `LockApp.exe` tem janela e processo, entao e'
        filtrado pelo nome). `None` e' LEITURA feita; so' uma falha inesperada
        da API levanta, e o coletor trata isso como "nao lido"."""
        api = self._api_do_windows()
        janela = api.janela_da_frente()
        if janela is None or janela == 0:
            return None
        pid = api.pid_da_janela(janela)
        if pid == 0:
            return None
        caminho = api.caminho_do_processo(pid)
        if caminho is None or caminho == "":
            return None
        nome = nome_do_caminho(caminho)
        if nome.lower() in PROGRAMAS_SEM_USO:
            return None
        return nome

    def _api_do_windows(self):
        if self._api is None:
            self._api = ApiWindows()
        return self._api
