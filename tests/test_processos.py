import json
from pathlib import Path

import pytest

from mypc_monitor import processos

CAPTURA = Path(__file__).parent / "dados" / "pdh-processos-capturado.json"


@pytest.fixture(scope="module")
def captura():
    return json.loads(CAPTURA.read_text(encoding="utf-8"))


def instancia_gpu(pid, motor, tipo="3D"):
    """Nome de instancia no formato REAL do `\\GPU Engine(*)` desta maquina."""
    return f"pid_{pid}_luid_0x00000000_0x0001334C_phys_0_eng_{motor}_engtype_{tipo}"


def test_ordena_do_maior_para_o_menor_e_corta_em_n():
    medidas = {"a.exe": 5.0, "b.exe": 90.0, "c.exe": 40.0}
    assert processos.ordenar_top(medidas, 2) == [("b.exe", 90.0), ("c.exe", 40.0)]


def test_ordenar_top_com_menos_itens_que_n():
    assert processos.ordenar_top({"a.exe": 1.0}, 2) == [("a.exe", 1.0)]


def test_ordenar_top_sem_medidas():
    assert processos.ordenar_top({}, 2) == []


def test_ordenar_top_descarta_zero():
    # Um processo com 0% nao merece ocupar uma das duas linhas da tela.
    medidas = {"a.exe": 0.0, "b.exe": 3.0}
    assert processos.ordenar_top(medidas, 2) == [("b.exe", 3.0)]


def test_empate_ordena_por_nome_para_nao_piscar_na_tela():
    medidas = {"z.exe": 10.0, "a.exe": 10.0}
    assert processos.ordenar_top(medidas, 2) == [("a.exe", 10.0), ("z.exe", 10.0)]


# --- funcoes puras de agregacao, contra a captura real ---

def test_separar_instancia_com_pid():
    assert processos.separar_instancia("chrome:1234") == ("chrome", 1234)


def test_separar_instancia_sem_pid_valido():
    # `_Total` vem sem `:` na captura real.
    assert processos.separar_instancia("_Total") is None
    assert processos.separar_instancia("nome:abc") is None
    assert processos.separar_instancia(":123") is None


def test_somar_por_nome_descarta_total_e_idle_da_captura_real(captura):
    # `Idle` vem COM PID (`Idle:0`) e `_Total` SEM -- dois formatos, e os dois
    # tem de sair. Deixar o `Idle` entrar poe o tempo ocioso do processador em
    # primeiro lugar no top de CPU, que era um defeito do leitor antigo.
    # As duas primeiras assercoes impedem este teste de passar por vacuidade.
    assert "Idle:0" in captura["cpu"]
    assert "_Total" in captura["cpu"]
    somas = processos.somar_por_nome(captura["cpu"], 1.0)
    assert not any(nome.lower() in ("idle", "_total") for nome in somas)


def test_somar_por_nome_agrupa_os_pids_do_mesmo_nome(captura):
    pids = {k: v for k, v in captura["cpu"].items() if k.startswith("svchost:")}
    assert len(pids) == 87
    somas = processos.somar_por_nome(captura["cpu"], 1.0)
    assert somas["svchost"] == pytest.approx(sum(pids.values()))


def test_top5_de_cpu_da_captura_real(captura):
    somas = processos.somar_por_nome(captura["cpu"], 1.0 / captura["nucleos"])
    top = processos.ordenar_top(somas, 5)
    assert [nome for nome, _ in top] == [
        "claude", "vmmemWSL", "git", "MsMpEng", "explorer",
    ]
    assert [valor for _, valor in top] == pytest.approx(
        [8.652891, 8.333333, 7.383455, 6.68397, 4.45598], abs=1e-5
    )


def test_top5_de_memoria_da_captura_real(captura):
    somas = processos.somar_por_nome(captura["memoria"], 1.0 / (1024 * 1024))
    top = processos.ordenar_top(somas, 5)
    assert [nome for nome, _ in top] == [
        "claude", "Memory Compression", "vmmemWSL", "java", "chrome",
    ]
    assert [valor for _, valor in top] == pytest.approx(
        [2820.617188, 2654.65625, 2260.425781, 1445.929688, 854.945312], abs=1e-5
    )


def test_mapa_pid_nome_da_captura_real(captura):
    mapa = processos.mapa_pid_nome(captura["cpu"])
    assert mapa[14448] == "programa-10"
    assert mapa[16580] == "claude"
    assert mapa[1760] == "dwm"
    assert mapa[4] == "System"
    # `Idle:0` e' descartado: nenhuma GPU pode ser atribuida ao ocioso.
    assert 0 not in mapa


def test_gpu_da_captura_real_usa_o_motor_mais_ocupado(captura):
    # `claude` e `dwm` tem dois motores ativos na captura (3D e Copy). Pelo
    # motor mais ocupado dao 0.825447 e 0.664462; somando motores dariam
    # 0.842816 e 0.684468 -- e' essa diferenca que faz o teste poder falhar.
    mapa = processos.mapa_pid_nome(captura["cpu"])
    top = processos.ordenar_top(processos.gpu_por_nome(captura["gpu"], mapa), 5)
    assert [nome for nome, _ in top] == ["programa-10", "claude", "dwm", "System"]
    assert [valor for _, valor in top] == pytest.approx(
        [11.654531, 0.825447, 0.664462, 0.544475], abs=1e-5
    )


def test_gpu_com_varios_motores_nao_soma_os_motores():
    # O defeito medido no leitor antigo: `ffmpeg=166,2%`. 3D, decodificacao e
    # codificacao de video sao motores diferentes e nao somam.
    matriz = {
        instancia_gpu(50, 0, "3D"): 90.0,
        instancia_gpu(50, 1, "VideoDecode"): 70.0,
        instancia_gpu(50, 2, "VideoEncode"): 6.0,
    }
    assert processos.gpu_por_nome(matriz, {50: "ffmpeg"}) == {"ffmpeg": 90.0}


def test_gpu_soma_pids_do_mesmo_nome_no_mesmo_motor():
    # Dois PIDs do Chrome no mesmo motor dividem aquele motor: soma. Num motor
    # diferente vale o maior dos totais por motor.
    matriz = {
        instancia_gpu(10, 0): 20.0,
        instancia_gpu(11, 0): 15.0,
        instancia_gpu(11, 3, "Copy"): 30.0,
    }
    resultado = processos.gpu_por_nome(matriz, {10: "chrome", 11: "chrome"})
    assert resultado == {"chrome": 35.0}


def test_gpu_descarta_pid_fora_do_mapa():
    # O processo morreu entre as duas leituras: nao se atribui a ninguem.
    matriz = {instancia_gpu(10, 0): 20.0, instancia_gpu(99, 0): 50.0}
    assert processos.gpu_por_nome(matriz, {10: "chrome"}) == {"chrome": 20.0}


def test_gpu_ignora_instancia_fora_do_formato():
    matriz = {"lixo": 50.0, "pid_abc_luid_x": 40.0, instancia_gpu(10, 0): 5.0}
    assert processos.gpu_por_nome(matriz, {10: "chrome"}) == {"chrome": 5.0}


# --- LeitorProcessos pelo Process V2 ---

class PdhV2Falso:
    """Duble do `win32pdh`. O handle de contador e' o proprio caminho, e
    `matrizes` e' o que `GetFormattedCounterArray` devolve para cada um.

    Imita o corte do PDH real (medido em 17/10/2026): um contador de
    percentual formatado SEM `PDH_FMT_NOCAP100` sai limitado a 100 por
    instancia. `formatos` guarda o formato pedido para cada contador."""

    PDH_FMT_DOUBLE = 0x200
    PDH_FMT_NOCAP100 = 0x8000
    PERCENTUAIS = (
        processos.CAMINHOS["cpu"], processos.CAMINHOS["gpu"],
    )

    def __init__(self, matrizes, falham_ao_adicionar=(), falham_ao_ler=(),
                 abrir_falha=False, falha_coleta_na_chamada=None):
        self.formatos = {}
        self.matrizes = dict(matrizes)
        self.falham_ao_adicionar = set(falham_ao_adicionar)
        self.falham_ao_ler = set(falham_ao_ler)
        self.abrir_falha = abrir_falha
        self.falha_coleta_na_chamada = falha_coleta_na_chamada
        self.coletas = 0
        self.consultas_abertas = 0
        self.consultas_fechadas = 0

    def OpenQuery(self):
        if self.abrir_falha:
            raise OSError("PDH indisponivel")
        self.consultas_abertas += 1
        return "consulta"

    def AddEnglishCounter(self, _consulta, caminho):
        if caminho in self.falham_ao_adicionar:
            raise OSError(f"O objeto especificado nao foi encontrado: {caminho}")
        return caminho

    def CollectQueryData(self, _consulta):
        self.coletas += 1
        if self.coletas == self.falha_coleta_na_chamada:
            raise OSError("PDH_INVALID_DATA")

    def GetFormattedCounterArray(self, contador, formato):
        self.formatos[contador] = formato
        if contador in self.falham_ao_ler:
            raise OSError("Os dados retornados nao sao validos.")
        matriz = dict(self.matrizes[contador])
        if contador in self.PERCENTUAIS and not formato & self.PDH_FMT_NOCAP100:
            matriz = {chave: min(valor, 100.0) for chave, valor in matriz.items()}
        return matriz

    def CloseQuery(self, _consulta):
        self.consultas_fechadas += 1


def pdh_da_captura(captura, **opcoes):
    return PdhV2Falso({
        processos.CAMINHOS["cpu"]: captura["cpu"],
        processos.CAMINHOS["memoria"]: captura["memoria"],
        processos.CAMINHOS["gpu"]: captura["gpu"],
    }, **opcoes)


def test_primeira_leitura_so_semeia_e_devolve_none(captura):
    # Contador de percentual mede ENTRE duas coletas: a primeira leitura
    # levanta PDH_INVALID_DATA. Semear nao e' falha -- e nao e' zero.
    pdh = pdh_da_captura(captura)
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    assert leitor.ler(n=5) == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is None
    assert pdh.coletas == 1


def test_segunda_leitura_devolve_o_top_da_captura_real(captura):
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert [nome for nome, _ in leitura["cpu"]] == [
        "claude", "vmmemWSL", "git", "MsMpEng", "explorer",
    ]
    assert leitura["memoria"][0][0] == "claude"
    assert leitura["memoria"][0][1] == pytest.approx(2820.617188, abs=1e-5)
    assert leitura["gpu"][0][0] == "programa-10"
    assert leitura["gpu"][0][1] == pytest.approx(11.654531, abs=1e-5)
    assert leitor.ultimo_erro is None


def test_mantem_uma_consulta_so_entre_leituras(captura):
    # Recriar a consulta a cada leitura zeraria a medida: todo `ler` voltaria a
    # ser uma primeira passada.
    pdh = pdh_da_captura(captura)
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    for _ in range(4):
        leitor.ler(n=5)
    assert pdh.consultas_abertas == 1
    assert pdh.coletas == 4


def test_cpu_e_dividida_pelos_nucleos():
    pdh = PdhV2Falso({
        processos.CAMINHOS["cpu"]: {"render:10": 200.0},
        processos.CAMINHOS["memoria"]: {"render:10": 1048576.0},
        processos.CAMINHOS["gpu"]: {},
    })
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] == [("render", 50.0)]
    assert leitura["memoria"] == [("render", 1.0)]


def test_cpu_e_formatada_com_nocap100_e_memoria_e_gpu_nao():
    # Sem `PDH_FMT_NOCAP100` o PDH corta cada instancia de `% Processor Time`
    # em 100 -- um nucleo, 8,3% da maquina com 12 nucleos. Medido em
    # 17/10/2026: `ffmpeg` 100,0 com corte x 403,3 sem. GPU e memoria seguem
    # no formato de antes: a GPU ja e' limitada por construcao (motor mais
    # ocupado) e memoria nao e' percentual.
    pdh = PdhV2Falso({
        processos.CAMINHOS["cpu"]: {"render:10": 50.0},
        processos.CAMINHOS["memoria"]: {"render:10": 1048576.0},
        processos.CAMINHOS["gpu"]: {},
    })
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitor.ler(n=5)
    cpu = processos.CAMINHOS["cpu"]
    assert pdh.formatos[cpu] == pdh.PDH_FMT_DOUBLE | pdh.PDH_FMT_NOCAP100
    assert pdh.formatos[processos.CAMINHOS["memoria"]] == pdh.PDH_FMT_DOUBLE
    assert pdh.formatos[processos.CAMINHOS["gpu"]] == pdh.PDH_FMT_DOUBLE


def test_processo_acima_de_um_nucleo_nao_e_cortado_depois_da_leitura():
    # 400 = quatro nucleos inteiros = 33,3% da maquina com 12. `Idle:0` e
    # `_Total` tambem passam de 100 sem o corte e continuam fora do top, da
    # soma e de `maiores_instancias`.
    pdh = PdhV2Falso({
        processos.CAMINHOS["cpu"]: {
            "chrome:1": 400.0, "git:2": 60.0, "Idle:0": 700.0, "_Total": 1160.0,
        },
        processos.CAMINHOS["memoria"]: {"chrome:1": 1048576.0},
        processos.CAMINHOS["gpu"]: {},
    })
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert [nome for nome, _ in leitura["cpu"]] == ["chrome", "git"]
    assert leitura["cpu"][0][1] == pytest.approx(400.0 / 12)
    assert leitor.ultima_soma_cpu == pytest.approx(460.0 / 12)
    assert leitor.maiores_instancias(5) == [
        ("chrome", 1, pytest.approx(400.0 / 12)),
        ("git", 2, pytest.approx(60.0 / 12)),
    ]


def test_medido_e_ninguem_acima_de_zero_devolve_lista_vazia():
    # A regra numero um: `[]` e' "medido, ninguem consumiu"; `None` seria "nao
    # sei". O leitor antigo devolvia lista vazia nos dois casos.
    pdh = PdhV2Falso({
        processos.CAMINHOS["cpu"]: {"parado:10": 0.0},
        processos.CAMINHOS["memoria"]: {"parado:10": 0.0},
        processos.CAMINHOS["gpu"]: {instancia_gpu(10, 0): 0.0},
    })
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    assert leitor.ler(n=5) == {"cpu": [], "memoria": [], "gpu": []}


def test_erro_ao_ler_uma_metrica_so_ela_vira_none(captura):
    pdh = pdh_da_captura(captura, falham_ao_ler=[processos.CAMINHOS["memoria"]])
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert leitura["memoria"] is None
    assert leitura["cpu"] is not None and len(leitura["cpu"]) == 5
    assert leitura["gpu"] is not None and len(leitura["gpu"]) == 4
    assert "memoria" in leitor.ultimo_erro


def test_erro_na_cpu_tambem_derruba_a_gpu(captura):
    # Sem a matriz de CPU nao ha mapa PID -> nome, e sem nome nao ha como
    # atribuir a GPU a ninguem.
    pdh = pdh_da_captura(captura, falham_ao_ler=[processos.CAMINHOS["cpu"]])
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] is None
    assert leitura["gpu"] is None
    assert leitura["memoria"] is not None and len(leitura["memoria"]) == 5


def test_contador_que_nao_existe_vira_none_para_sempre(captura):
    # O caso do Windows anterior ao 11: o conjunto `Process V2` nao existe. Nao
    # testado de verdade -- esta maquina e' Windows 11 -- e por isso o leitor
    # trata a falha tanto ao adicionar quanto ao ler.
    pdh = pdh_da_captura(captura, falham_ao_adicionar=[
        processos.CAMINHOS["cpu"], processos.CAMINHOS["memoria"],
    ])
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    for _ in range(3):
        leitura = leitor.ler(n=5)
    assert leitura == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is not None


def test_erro_de_abertura_ja_aparece_na_semeadura(captura):
    # O caso do Windows anterior ao 11: o `Process V2` nao existe, e isso ja
    # e' sabido no instante de abrir a consulta -- antes de qualquer
    # semeadura. Semear nao e' falha, mas um contador que nao existe JA e'.
    pdh = pdh_da_captura(captura, falham_ao_adicionar=[
        processos.CAMINHOS["cpu"], processos.CAMINHOS["memoria"],
    ])
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitura = leitor.ler(n=5)
    assert leitura == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is not None
    assert "cpu" in leitor.ultimo_erro


def test_falha_ao_abrir_a_consulta_nao_levanta(captura):
    leitor = processos.LeitorProcessos(
        pdh=pdh_da_captura(captura, abrir_falha=True), nucleos=12
    )
    assert leitor.ler(n=5) == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is not None


class PdhReabreDepois:
    """Falha ao adicionar `memoria` so na PRIMEIRA abertura -- simula o
    contador que nao pode ser aberto no logon mas existe de verdade (o
    Windows acabou de terminar de subir os servicos, por exemplo)."""

    PDH_FMT_DOUBLE = 0x200
    PDH_FMT_NOCAP100 = 0x8000

    def __init__(self):
        self.aberturas = 0
        self.consultas_fechadas = 0
        self.coletas = 0

    def OpenQuery(self):
        self.aberturas += 1
        return f"consulta{self.aberturas}"

    def AddEnglishCounter(self, _consulta, caminho):
        if caminho == processos.CAMINHOS["memoria"] and self.aberturas == 1:
            raise OSError("O objeto especificado nao foi encontrado")
        return caminho

    def CollectQueryData(self, _consulta):
        self.coletas += 1

    def GetFormattedCounterArray(self, contador, _formato):
        if contador == processos.CAMINHOS["cpu"]:
            return {"proc:10": 50.0}
        if contador == processos.CAMINHOS["memoria"]:
            return {"proc:10": 1048576.0}
        return {}

    def CloseQuery(self, _consulta):
        self.consultas_fechadas += 1


def test_contador_que_falhou_ao_abrir_e_tentado_de_novo_depois_do_intervalo():
    # Emenda de 16/09/2026: um contador que nao pode ser adicionado ficava
    # ausente ate o proximo logon -- 10 das 22 sessoes desta maquina passam de
    # 24 h. Com `_erros_de_abertura` preenchido, o leitor descarta a consulta
    # a cada `REABRIR_CONTADORES_FALTANTES_A_CADA` leituras, e a leitura
    # seguinte reabre e semeia.
    pdh = PdhReabreDepois()
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4)
    for _ in range(processos.REABRIR_CONTADORES_FALTANTES_A_CADA):
        leitor.ler(n=5)
    # Ainda dentro do intervalo: memoria continua ausente, uma unica consulta.
    assert pdh.aberturas == 1
    assert "memoria" in (leitor.ultimo_erro or "")

    reabertura = leitor.ler(n=5)
    # Esta e' a leitura que reabre e semeia: as tres metricas voltam `None`,
    # sem erro, exatamente como a primeira leitura do leitor real.
    assert reabertura == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is None
    assert pdh.aberturas == 2

    leitura = leitor.ler(n=5)
    assert leitura["memoria"] == [("proc", pytest.approx(1.0))]
    assert leitor.ultimo_erro is None


def test_falha_na_coleta_fecha_a_consulta_e_reabre_na_leitura_seguinte(captura):
    # `CollectQueryData` pode falhar isolada (medido: 1 em 600 leituras nesta
    # maquina). O `except` de `ler` descarta a consulta -- sem isso a proxima
    # leitura reaproveitaria uma consulta que pode estar num estado invalido.
    # A leitura seguinte reabre e semeia (tres `None`, sem erro), e so a
    # depois volta a trazer dados de verdade.
    pdh = pdh_da_captura(captura, falha_coleta_na_chamada=2)
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    assert leitor.ler(n=5) == {"cpu": None, "memoria": None, "gpu": None}  # semeia
    falha = leitor.ler(n=5)  # CollectQueryData #2 falha
    assert falha == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is not None
    assert pdh.consultas_fechadas == 1

    reabertura = leitor.ler(n=5)
    assert reabertura == {"cpu": None, "memoria": None, "gpu": None}
    assert leitor.ultimo_erro is None
    assert pdh.consultas_abertas == 2

    leitura = leitor.ler(n=5)
    assert leitura["cpu"] is not None and len(leitura["cpu"]) == 5


def test_nucleos_logicos_usa_os_cpu_count_quando_nao_injetado(monkeypatch):
    # Todo outro teste injeta `nucleos` -- trocar `os.cpu_count()` por `1` no
    # codigo de producao deixava a suite inteira verde. So este teste, com
    # `nucleos` de fato ausente, pega isso.
    monkeypatch.setattr(processos.os, "cpu_count", lambda: 8)
    pdh = PdhV2Falso({
        processos.CAMINHOS["cpu"]: {"render:10": 400.0},
        processos.CAMINHOS["memoria"]: {"render:10": 1048576.0},
        processos.CAMINHOS["gpu"]: {},
    })
    leitor = processos.LeitorProcessos(pdh=pdh)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] == [("render", pytest.approx(50.0))]


def test_fechar_libera_a_consulta(captura):
    pdh = pdh_da_captura(captura)
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitor.fechar()
    leitor.fechar()
    assert pdh.consultas_fechadas == 1


class RelogioFalso:
    def __init__(self, inicio=1000.0):
        self.agora = inicio

    def __call__(self):
        return self.agora


def leitor_com_relogio(captura):
    relogio = RelogioFalso()
    leitor = processos.LeitorProcessos(
        pdh=pdh_da_captura(captura), nucleos=12, relogio=relogio
    )
    leitor.ler(n=5)  # semeia
    return leitor, relogio


def test_leitura_depois_de_um_vao_nao_mede_cpu_nem_gpu(captura):
    # O processo sobrevive a suspensao: congela no `sleep` e acorda horas
    # depois com a MESMA consulta PDH aberta. CPU e GPU sao taxas sobre o
    # intervalo entre duas coletas -- e esse intervalo inclui a noite dormida,
    # entao a primeira leitura sairia quase nula e seria gravada como medida.
    # A memoria e' instantanea e continua valendo.
    leitor, relogio = leitor_com_relogio(captura)
    relogio.agora += 8 * 3600
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] is None
    assert leitura["gpu"] is None
    assert leitura["memoria"][0][0] == "claude"
    assert leitor.ultimo_erro is None


def test_leitura_seguinte_ao_vao_volta_a_medir(captura):
    leitor, relogio = leitor_com_relogio(captura)
    relogio.agora += 8 * 3600
    leitor.ler(n=5)
    relogio.agora += 5
    leitura = leitor.ler(n=5)
    assert leitura["cpu"][0][0] == "claude"
    assert leitura["gpu"][0][0] == "programa-10"


def test_intervalo_no_limite_do_vao_ainda_mede(captura):
    leitor, relogio = leitor_com_relogio(captura)
    relogio.agora += processos.VAO_S
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] is not None
    assert leitura["gpu"] is not None


def test_relogio_que_volta_para_tras_nao_mede_cpu_nem_gpu(captura):
    # Um ajuste do relogio de parede (NTP, fuso) torna o intervalo negativo: o
    # leitor nao sabe sobre quanto tempo a taxa foi calculada.
    leitor, relogio = leitor_com_relogio(captura)
    relogio.agora -= 30
    leitura = leitor.ler(n=5)
    assert leitura["cpu"] is None
    assert leitura["gpu"] is None
    assert leitura["memoria"] is not None


def test_relogio_padrao_e_o_de_parede(captura, monkeypatch):
    # O relogio de parede, e nao o `time.monotonic`: os dois incluem o tempo
    # dormido, mas so o de parede enxerga um AJUSTE do relogio (NTP, fuso),
    # que e' o caso do "relogio que volta para tras".
    relogio = RelogioFalso()
    monkeypatch.setattr(processos.time, "time", relogio)
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    relogio.agora -= 30
    assert leitor.ler(n=5)["cpu"] is None


def test_soma_de_cpu_cobre_todos_os_processos_e_nao_so_o_top5(captura):
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    leitura = leitor.ler(n=5)
    esperado = sum(
        processos.somar_por_nome(captura["cpu"], 1 / 12).values()
    )
    soma_top5 = sum(valor for _, valor in leitura["cpu"])
    assert leitor.ultima_soma_cpu == pytest.approx(esperado)
    assert leitor.ultima_soma_cpu > soma_top5


def test_maiores_instancias_somam_a_soma_total(captura):
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    leitor.ler(n=5)
    todas = leitor.maiores_instancias(10_000)
    assert sum(c for _, _, c in todas) == pytest.approx(leitor.ultima_soma_cpu)
    assert all(isinstance(pid, int) for _, pid, _ in todas)
    assert not any(processos._e_especial(nome) for nome, _, _ in todas)
    valores = [c for _, _, c in todas]
    assert valores == sorted(valores, reverse=True)
    assert len(leitor.maiores_instancias(3)) == 3


def test_soma_e_instancias_sao_none_na_semeadura_no_vao_e_no_erro_de_cpu(captura):
    def todos_none(leitor):
        assert leitor.ultima_soma_cpu is None
        assert leitor.ultima_matriz_cpu is None
        assert leitor.maiores_instancias(5) is None

    # semeadura
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    todos_none(leitor)

    # vao acima de VAO_S, depois de uma leitura que mediu
    leitor, relogio = leitor_com_relogio(captura)
    leitor.ler(n=5)
    assert leitor.ultima_soma_cpu is not None
    relogio.agora += 8 * 3600
    leitor.ler(n=5)
    todos_none(leitor)

    # erro na matriz de CPU
    pdh = pdh_da_captura(captura, falham_ao_ler=[processos.CAMINHOS["cpu"]])
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=12)
    leitor.ler(n=5)
    leitor.ler(n=5)
    todos_none(leitor)


def test_ler_continua_devolvendo_a_mesma_forma(captura):
    leitor = processos.LeitorProcessos(pdh=pdh_da_captura(captura), nucleos=12)
    leitor.ler(n=5)
    assert set(leitor.ler(n=5)) == {"cpu", "memoria", "gpu"}


# --- Reserva para Windows 10 (sem `\Process V2`) -----------------------------

V1 = processos.CAMINHOS_V1


def _pdh_windows10(gpu=None):
    r"""O V2 nao existe; o `\Process(*)` antigo sim. As listas do V1 vem do
    `ler_array` falso, com nomes repetidos como no PDH real."""
    pdh = PdhV2Falso(
        {processos.CAMINHOS["gpu"]: gpu or {}},
        falham_ao_adicionar=(processos.CAMINHOS["cpu"], processos.CAMINHOS["memoria"]),
    )
    listas = {
        V1["cpu"]: [("chrome", 150.0), ("chrome", 50.0), ("python", 20.0),
                    ("Idle", 300.0), ("_Total", 520.0)],
        V1["memoria"]: [("chrome", 100 * 1048576.0), ("chrome", 50 * 1048576.0),
                        ("python", 30 * 1048576.0), ("Idle", 0.0), ("_Total", 0.0)],
        V1["pid"]: [("chrome", 11.0), ("chrome", 12.0), ("python", 20.0),
                    ("Idle", 0.0), ("_Total", 0.0)],
    }
    formatos = {}

    def ler_array(contador, formato):
        formatos[contador] = formato
        return list(listas[contador])

    return pdh, ler_array, listas, formatos


def test_windows10_usa_o_process_antigo_com_pid_e_sem_erro():
    pdh, ler_array, _listas, formatos = _pdh_windows10()
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4, ler_array=ler_array,
                                       relogio=iter([0.0, 5.0]).__next__)
    assert leitor.ler(n=3) == {"cpu": None, "memoria": None, "gpu": None}  # semeia
    assert leitor.ultimo_erro is None  # a reserva cobriu o V2 que falta
    leitura = leitor.ler(n=3)
    # Os dois chrome somam (nao colapsam): (150 + 50) / 4 nucleos.
    assert leitura["cpu"] == [("chrome", 50.0), ("python", 5.0)]
    assert leitura["memoria"] == [("chrome", 150.0), ("python", 30.0)]
    assert leitor.ultimo_erro is None
    assert leitor.maiores_instancias(5) == [
        ("chrome", 11, 37.5), ("chrome", 12, 12.5), ("python", 20, 5.0)]
    # So' a CPU pede NOCAP100, como no V2.
    assert formatos[V1["cpu"]] & PdhV2Falso.PDH_FMT_NOCAP100
    assert not formatos[V1["memoria"]] & PdhV2Falso.PDH_FMT_NOCAP100


def test_windows10_gpu_acha_o_nome_pelo_pid_do_process_antigo():
    gpu = {"pid_12_luid_0x0_0x1_phys_0_eng_0_engtype_3D": 40.0}
    pdh, ler_array, _listas, _formatos = _pdh_windows10(gpu=gpu)
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4, ler_array=ler_array,
                                       relogio=iter([0.0, 5.0]).__next__)
    leitor.ler()
    assert leitor.ler()["gpu"] == [("chrome", 40.0)]


def test_windows10_listas_desalinhadas_viram_none_nunca_processo_errado():
    pdh, ler_array, listas, _formatos = _pdh_windows10()
    listas[V1["pid"]] = listas[V1["pid"]][1:]  # um processo nasceu entre as leituras
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4, ler_array=ler_array,
                                       relogio=iter([0.0, 5.0]).__next__)
    leitor.ler()
    leitura = leitor.ler()
    assert leitura["cpu"] is None and leitura["memoria"] is None
    assert "desalinhadas" in leitor.ultimo_erro


def test_sem_id_process_a_reserva_nao_entra_e_o_erro_do_v2_aparece():
    pdh = PdhV2Falso(
        {processos.CAMINHOS["gpu"]: {}},
        falham_ao_adicionar=(processos.CAMINHOS["cpu"], processos.CAMINHOS["memoria"],
                             V1["pid"]),
    )
    leitor = processos.LeitorProcessos(pdh=pdh, nucleos=4,
                                       ler_array=lambda *_: pytest.fail("nao devia ler"))
    leitor.ler()
    assert "cpu:" in leitor.ultimo_erro and "memoria:" in leitor.ultimo_erro


def test_matriz_por_pid_soma_o_mesmo_pid_e_tira_o_sufixo():
    assert processos.matriz_por_pid(
        [("a#1", 1.0), ("a", 2.0)], [("a#1", 7.0), ("a", 7.0)]) == {"a:7": 3.0}


def test_reserva_so_no_windows_sem_process_v2(monkeypatch):
    import sys
    from types import SimpleNamespace

    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=19045))
    assert processos.windows_sem_process_v2() is True
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=22631))
    assert processos.windows_sem_process_v2() is False
