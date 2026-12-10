"""Top-N processos por CPU, memoria e GPU, pelos contadores do Windows.

Uma unica consulta PDH fica aberta a vida inteira do leitor, com tres
contadores curinga adicionados por `AddEnglishCounter`. Medido nesta maquina,
em 14 a 16/09/2026:

- o leitor antigo, via `psutil`, gastava ~1,2 s de CPU por leitura; este gasta
  7,8 ms. A aba Ao vivo chama o leitor a cada segundo, entao a janela aberta
  custava ~10% da maquina.
- nome de contador em ingles FALHA num Windows em portugues quando passa por
  `ExpandCounterPath`; `AddEnglishCounter` aceita o nome em ingles em qualquer
  idioma do sistema.
- o `\\Process(*)` antigo colapsa processos repetidos e sumia com o Chrome e o
  Claude. O `\\Process V2(*)` poe o PID no nome da instancia e bate com o
  `psutil`. Existe a partir do Windows 11.

Ausencia e' `None`, nunca lista vazia: `None` = a metrica nao foi medida
(primeira passada, erro do Windows, ou
CPU e GPU depois de um vao -- ver `VAO_S`); `[]` = medida, e ninguem passou de
zero.
"""

import os
import time

CAMINHOS = {
    "cpu": r"\Process V2(*)\% Processor Time",
    "memoria": r"\Process V2(*)\Working Set - Private",
    "gpu": r"\GPU Engine(*)\Utilization Percentage",
}

METRICAS = ("cpu", "memoria", "gpu")

# Reserva para Windows 10, que nao tem o `\Process V2(*)` (medido em
# 13/11/2026 num Windows 10 22H2: "O objeto especificado nao foi encontrado").
# O `\Process(*)` antigo so' colapsava porque o `GetFormattedCounterArray` do
# pywin32 devolve um dict por NOME; lido como LISTA (`ler_array_pdh`), na mesma
# coleta e na mesma ordem do `ID Process`, cada instancia ganha o seu PID e a
# matriz sai no formato `"nome:pid"` do V2. Medido no mini PC: 14,6 ms por
# leitura (o `psutil` levava 220 ms), 216 instancias alinhadas nos 3 contadores
# e PID batendo com o `psutil` em todos os processos reais.
CAMINHOS_V1 = {
    "cpu": r"\Process(*)\% Processor Time",
    "memoria": r"\Process(*)\Working Set - Private",
    "pid": r"\Process(*)\ID Process",
}

BYTES_POR_MB = 1024 * 1024

# Emenda de 16/09/2026: um contador que falhou ao abrir (o Windows ainda
# terminando de subir os servicos no logon, por exemplo) ficava ausente ate o
# proximo logon -- 10 das 22 sessoes desta maquina passam de 24 h. Enquanto
# `_erros_de_abertura` estiver preenchido, o leitor conta as leituras e, ao
# chegar aqui, descarta a consulta para a leitura seguinte reabrir e semear.
# 120 leituras do laco de 5 s = 10 minutos.
REABRIR_CONTADORES_FALTANTES_A_CADA = 120

# CPU e GPU sao taxas sobre o intervalo entre duas coletas. O processo sobrevive
# a suspensao -- congela no `sleep` e acorda horas depois com a MESMA consulta
# aberta -- e o intervalo passa a incluir a noite dormida: a primeira leitura
# sairia quase nula e seria gravada como medida. Acima deste intervalo de
# relogio de PAREDE (o mesmo limiar do `VAO_S` do coletor), CPU e GPU daquela
# leitura viram `None`. Relogio de parede, e nao `time.monotonic`: os dois
# incluem o tempo dormido, mas so o de parede enxerga um AJUSTE do relogio (NTP,
# fuso), e ai nao se sabe sobre quanto tempo a taxa foi calculada. A memoria
# e' instantanea e continua valendo.
VAO_S = 60.0


def ordenar_top(medidas, n):
    """Maior primeiro; empate desempatado por nome para a tela nao piscar.

    Zero e' descartado: um processo parado nao merece ocupar uma das duas
    linhas visiveis.
    """
    validos = [(nome, valor) for nome, valor in medidas.items() if valor]
    validos.sort(key=lambda par: (-par[1], par[0]))
    return validos[:n]


ESPECIAIS = ("_total", "idle")


def separar_instancia(instancia):
    """`"chrome:1234"` -> `("chrome", 1234)`. Sem PID valido -> `None`.

    O `\\Process V2(*)` poe o PID no nome da instancia -- e' o que impede
    processos repetidos de colapsarem, o defeito medido no `\\Process(*)`,
    que sumia com o Chrome e o Claude. `_Total` vem sem PID nenhum; `Idle` vem
    COM PID (`Idle:0`), e por isso e' descartado pelo nome, nao aqui.
    """
    nome, separador, pid = instancia.rpartition(":")
    if separador == "" or nome == "" or not pid.isdigit():
        return None
    return nome, int(pid)


def _e_especial(nome):
    return nome.lower() in ESPECIAIS


def somar_por_nome(matriz, escala):
    """Soma por nome, descartando `_Total` e `Idle`.

    Os dois vem numa escala diferente da dos processos e nao servem para nada:
    medido, o `_Total` dividido pelos 12 nucleos deu 8,3% com a maquina a ~55%
    (consistente com o corte em 100 da falta de `PDH_FMT_NOCAP100`,
    corrigido em 17/10/2026 -- nao re-medido; numa leitura sem o corte, em
    17/10, o `_Total` passou de 1000).
    `escala` converte a unidade do contador: `1 / nucleos` para CPU (o contador
    e' relativo a UM nucleo e passa de 100%), `1 / 1048576` para memoria.
    """
    somas = {}
    for instancia, valor in matriz.items():
        separado = separar_instancia(instancia)
        if separado is None:
            continue
        nome, _pid = separado
        if _e_especial(nome):
            continue
        somas[nome] = somas.get(nome, 0.0) + valor * escala
    return somas


def mapa_pid_nome(matriz):
    """`{pid: nome}` a partir da matriz do `\\Process V2(*)`.

    E' o que tira o `psutil` do caminho quente: a GPU so traz o PID, e o nome
    sai daqui. Medido: resolveu todos os PIDs com GPU acima de zero.
    """
    mapa = {}
    for instancia in matriz:
        separado = separar_instancia(instancia)
        if separado is None:
            continue
        nome, pid = separado
        if _e_especial(nome):
            continue
        mapa[pid] = nome
    return mapa


def _motor_da_instancia(instancia):
    """`pid_<pid>_luid_<a>_<b>_phys_<p>_eng_<e>_engtype_<tipo>` ->
    `(pid, (a, b, p, e))`, ou `None` se o formato nao bater.

    Cada marcador e' procurado pelo nome, nao pela posicao: o tipo do motor vem
    por ultimo e uma divisao posicional quebraria se ele mudasse de forma.
    """
    partes = instancia.split("_")
    try:
        pid = int(partes[partes.index("pid") + 1])
        luid = partes.index("luid")
        motor = (
            partes[luid + 1],
            partes[luid + 2],
            partes[partes.index("phys") + 1],
            partes[partes.index("eng") + 1],
        )
    except (ValueError, IndexError):
        return None
    return pid, motor


def gpu_por_nome(matriz_gpu, pid_nome):
    """Utilizacao de GPU por nome, pelo MOTOR MAIS OCUPADO.

    E' a convencao do Gerenciador de Tarefas, segundo a equipe do DirectX da
    Microsoft. O leitor antigo somava os motores de um processo e chegou a
    `ffmpeg=166,2%`. Aqui soma-se POR MOTOR entre os PIDs do mesmo nome -- dois
    processos no mesmo motor dividem aquele motor -- e o valor do nome e' o
    maior desses totais. Um motor fisico nao passa de 100%, entao o resultado
    tambem nao. Nenhum corte em 100: um valor acima disso seria defeito, e
    cortar o esconderia.

    Instancia cujo PID nao esta no mapa (o processo morreu entre as leituras)
    e' descartada, nao atribuida a ninguem.
    """
    por_nome = {}
    for instancia, valor in matriz_gpu.items():
        separado = _motor_da_instancia(instancia)
        if separado is None:
            continue
        pid, motor = separado
        nome = pid_nome.get(pid)
        if nome is None:
            continue
        motores = por_nome.setdefault(nome, {})
        motores[motor] = motores.get(motor, 0.0) + valor
    return {nome: max(motores.values()) for nome, motores in por_nome.items()}


class LeitorProcessos:
    def __init__(self, pdh=None, nucleos=None, relogio=None, ler_array=None):
        self._pdh = pdh
        # A reserva so' entra onde o V2 nao existe: num Windows 11, um V2 que
        # falhou ao abrir no logon deve ser tentado de novo
        # (`REABRIR_CONTADORES_FALTANTES_A_CADA`), nao trocado pelo antigo.
        # Testes ligam a reserva injetando `ler_array`.
        if ler_array is not None:
            self._reserva_v1 = True
        else:
            self._reserva_v1 = pdh is None and windows_sem_process_v2()
        self._ler_array = ler_array if ler_array is not None else ler_array_pdh
        self._v1 = {}
        self._nucleos = nucleos
        self._relogio = relogio if relogio is not None else time.time
        self._ultima_coleta = None
        self._consulta = None
        self._contadores = {}
        self._erros_de_abertura = {}
        self._semeado = False
        self._leituras_com_falta = 0
        self.ultimo_erro = None
        # Da ULTIMA leitura: soma de todos os nomes (% da maquina, antes do
        # `ordenar_top`) e a matriz `{"nome:pid": valor}` crua. `None` quando
        # a CPU nao foi medida (semeadura, vao, erro).
        self.ultima_soma_cpu = None
        self.ultima_matriz_cpu = None

    def maiores_instancias(self, n):
        """`[(nome, pid, cpu_pct)]` da ultima leitura, maior primeiro.

        Descarta `_Total`/`Idle` e zeros; `cpu_pct` na mesma escala de
        `ultima_soma_cpu`. `None` se a ultima leitura nao mediu a CPU.
        """
        matriz = self.ultima_matriz_cpu
        if matriz is None:
            return None
        escala = 1.0 / self._nucleos_logicos()
        itens = []
        for instancia, valor in matriz.items():
            separado = separar_instancia(instancia)
            if separado is None:
                continue
            nome, pid = separado
            if _e_especial(nome):
                continue
            cpu_pct = valor * escala
            if cpu_pct:
                itens.append((nome, pid, cpu_pct))
        itens.sort(key=lambda item: (-item[2], item[0], item[1]))
        return itens[:n]

    def ler(self, n=2):
        sem_medida = {metrica: None for metrica in METRICAS}
        self.ultima_soma_cpu = None
        self.ultima_matriz_cpu = None
        try:
            pdh = self._modulo_pdh()
            if self._consulta is None:
                self._abrir(pdh)
            pdh.CollectQueryData(self._consulta)
        except Exception as erro:
            self.ultimo_erro = f"consulta de processos -- {erro}"
            self._descartar_consulta()
            return sem_medida

        agora = self._relogio()
        anterior = self._ultima_coleta
        self._ultima_coleta = agora
        # Relogio que voltou para tras (ajuste de NTP, fuso) tambem: nao se
        # sabe sobre quanto tempo a taxa foi calculada.
        intervalo_valido = (
            anterior is not None and 0 <= agora - anterior <= VAO_S
        )

        if not self._semeado:
            # Contador de percentual mede ENTRE duas coletas: a primeira leitura
            # levanta PDH_INVALID_DATA. Semear nao e' falha nem zero -- mas um
            # contador que nao existe (Windows anterior ao 11) ja e' sabido
            # neste instante, e nao pode esperar a segunda leitura para
            # aparecer em `ultimo_erro`.
            self._semeado = True
            if self._erros_de_abertura:
                self.ultimo_erro = "; ".join(
                    f"{metrica}: {erro}"
                    for metrica, erro in self._erros_de_abertura.items()
                )
            else:
                self.ultimo_erro = None
            self._talvez_reabrir_contadores_faltantes()
            return sem_medida

        matrizes = {}
        erros = []
        pid_v1 = None
        for metrica in METRICAS:
            if metrica in self._v1:
                try:
                    if pid_v1 is None:
                        pid_v1 = self._ler_array(self._v1["pid"], pdh.PDH_FMT_DOUBLE)
                    formato = pdh.PDH_FMT_DOUBLE
                    if metrica == "cpu":
                        formato = formato | getattr(pdh, "PDH_FMT_NOCAP100", 0x8000)
                    matrizes[metrica] = matriz_por_pid(
                        self._ler_array(self._v1[metrica], formato), pid_v1)
                except Exception as erro:
                    matrizes[metrica] = None
                    erros.append(f"{metrica} (Process antigo): {erro}")
                continue
            if metrica not in self._contadores:
                matrizes[metrica] = None
                erros.append(f"{metrica}: {self._erros_de_abertura[metrica]}")
                continue
            # So' a CPU pede `PDH_FMT_NOCAP100`: sem ele o PDH corta cada
            # instancia de `% Processor Time` em 100 -- UM nucleo, 8,3% da
            # maquina com 12. Medido em 17/10/2026: `ffmpeg` 100,0 com corte x
            # 403,3 sem; o top de CPU gravado de 17/09 a 17/10/2026 esta
            # cortado. GPU (motor mais ocupado, limitada por construcao) e
            # memoria (bytes) ficam no formato de antes.
            formato = pdh.PDH_FMT_DOUBLE
            if metrica == "cpu":
                formato = formato | getattr(pdh, "PDH_FMT_NOCAP100", 0x8000)
            try:
                matrizes[metrica] = pdh.GetFormattedCounterArray(
                    self._contadores[metrica], formato
                )
            except Exception as erro:
                matrizes[metrica] = None
                erros.append(f"{metrica}: {erro}")

        resultado = {}
        cpu = matrizes["cpu"]
        memoria = matrizes["memoria"]
        gpu = matrizes["gpu"]
        if cpu is None or not intervalo_valido:
            resultado["cpu"] = None
        else:
            por_nome = somar_por_nome(cpu, 1.0 / self._nucleos_logicos())
            self.ultima_matriz_cpu = cpu
            self.ultima_soma_cpu = sum(por_nome.values())
            resultado["cpu"] = ordenar_top(por_nome, n)
        resultado["memoria"] = (
            None if memoria is None
            else ordenar_top(somar_por_nome(memoria, 1.0 / BYTES_POR_MB), n)
        )
        # Sem a matriz de CPU nao ha mapa PID -> nome, e sem nome nao ha como
        # atribuir a GPU a ninguem.
        resultado["gpu"] = (
            None if gpu is None or cpu is None or not intervalo_valido
            else ordenar_top(gpu_por_nome(gpu, mapa_pid_nome(cpu)), n)
        )
        self.ultimo_erro = "; ".join(erros) if erros else None
        self._talvez_reabrir_contadores_faltantes()
        return resultado

    def fechar(self):
        """Libera a consulta PDH. Chamar ao encerrar a interface."""
        self._descartar_consulta()

    def _modulo_pdh(self):
        if self._pdh is None:
            import win32pdh

            self._pdh = win32pdh
        return self._pdh

    def _abrir(self, pdh):
        """Cada contador e' adicionado sozinho: um que nao existe (o `Process
        V2` num Windows anterior ao 11) nao pode levar os outros junto."""
        self._consulta = pdh.OpenQuery()
        self._contadores = {}
        self._erros_de_abertura = {}
        for metrica, caminho in CAMINHOS.items():
            try:
                self._contadores[metrica] = pdh.AddEnglishCounter(
                    self._consulta, caminho
                )
            except Exception as erro:
                self._erros_de_abertura[metrica] = str(erro)
        self._v1 = {}
        faltam = [m for m in ("cpu", "memoria") if m in self._erros_de_abertura]
        if faltam and self._reserva_v1:
            # Windows sem `Process V2`: tenta a reserva. Ela so' vale inteira
            # (sem o `ID Process` nao ha PID, e sem PID os nomes colapsam).
            try:
                v1 = {"pid": pdh.AddEnglishCounter(self._consulta, CAMINHOS_V1["pid"])}
                for metrica in faltam:
                    v1[metrica] = pdh.AddEnglishCounter(self._consulta, CAMINHOS_V1[metrica])
            except Exception:
                v1 = {}
            if v1:
                self._v1 = v1
                for metrica in faltam:
                    del self._erros_de_abertura[metrica]
        self._semeado = False
        self._leituras_com_falta = 0

    def _descartar_consulta(self):
        if self._consulta is None:
            return
        try:
            self._modulo_pdh().CloseQuery(self._consulta)
        except Exception:
            pass
        self._consulta = None
        self._contadores = {}
        self._erros_de_abertura = {}
        self._v1 = {}
        self._semeado = False
        self._leituras_com_falta = 0

    def _talvez_reabrir_contadores_faltantes(self):
        """Enquanto faltar contador, conta as leituras; ao chegar no
        intervalo, descarta a consulta para a leitura seguinte reabrir e
        semear -- e' a unica chance de um contador que falhou ao abrir voltar
        a existir sem esperar o proximo logon."""
        if not self._erros_de_abertura:
            return
        self._leituras_com_falta += 1
        if self._leituras_com_falta >= REABRIR_CONTADORES_FALTANTES_A_CADA:
            self._descartar_consulta()

    def _nucleos_logicos(self):
        if self._nucleos is not None:
            return self._nucleos
        contagem = os.cpu_count()
        return contagem if contagem is not None else 1


# O `\Process V2(*)` chegou no Windows 11 (build 22000).
BUILD_COM_PROCESS_V2 = 22000


def windows_sem_process_v2():
    try:
        import sys

        return sys.getwindowsversion().build < BUILD_COM_PROCESS_V2
    except Exception:
        return False


def matriz_por_pid(valores, pids):
    """Junta duas listas `[(nome, valor)]` da MESMA coleta, na mesma ordem, em
    `{"nome:pid": valor}` (o formato do `Process V2`). Listas desalinhadas
    (tamanho ou nome diferente na mesma posicao) levantam: melhor `None` que
    atribuir CPU ao processo errado."""
    if len(valores) != len(pids):
        raise ValueError(f"instancias desalinhadas: {len(valores)} x {len(pids)}")
    matriz = {}
    for (nome, valor), (nome_pid, pid) in zip(valores, pids):
        if nome != nome_pid:
            raise ValueError(f"instancias desalinhadas: {nome!r} x {nome_pid!r}")
        # `chrome#3` so' aparece em caminho de contador, mas por garantia.
        base = nome.split("#", 1)[0]
        chave = f"{base}:{int(pid)}"
        matriz[chave] = matriz.get(chave, 0.0) + valor
    return matriz


def ler_array_pdh(contador, formato):
    """`PdhGetFormattedCounterArrayW` como LISTA `[(nome, valor)]`, com nomes
    repetidos preservados -- o que o pywin32 nao faz (devolve dict por nome).
    `contador` e' o handle inteiro que o `win32pdh.AddEnglishCounter` devolve."""
    import ctypes
    from ctypes import wintypes

    class _Valor(ctypes.Union):
        _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                    ("largeValue", ctypes.c_longlong), ("AnsiStringValue", ctypes.c_char_p),
                    ("WideStringValue", ctypes.c_wchar_p)]

    class _Formatado(ctypes.Structure):
        _fields_ = [("CStatus", wintypes.DWORD), ("value", _Valor)]

    class _Item(ctypes.Structure):
        _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _Formatado)]

    pdh_dll = ctypes.WinDLL("pdh")
    funcao = pdh_dll.PdhGetFormattedCounterArrayW
    funcao.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    funcao.restype = wintypes.LONG
    pdh_more_data = 0x800007D2
    tamanho = wintypes.DWORD(0)
    quantos = wintypes.DWORD(0)
    codigo = funcao(contador, formato, ctypes.byref(tamanho), ctypes.byref(quantos), None)
    if codigo & 0xFFFFFFFF != pdh_more_data:
        raise OSError(f"PdhGetFormattedCounterArrayW: 0x{codigo & 0xFFFFFFFF:08X}")
    memoria = (ctypes.c_byte * tamanho.value)()
    codigo = funcao(contador, formato, ctypes.byref(tamanho), ctypes.byref(quantos), memoria)
    if codigo != 0:
        raise OSError(f"PdhGetFormattedCounterArrayW: 0x{codigo & 0xFFFFFFFF:08X}")
    itens = ctypes.cast(memoria, ctypes.POINTER(_Item))
    return [(itens[i].szName, itens[i].FmtValue.value.doubleValue)
            for i in range(quantos.value)]
