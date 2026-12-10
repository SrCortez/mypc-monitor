"""Ferramenta de conserto dos dados ja gravados (auditoria de 22/10/2026,
Task 4). Banco sintetico feito com `banco.abrir` e a captura REAL do Event Log
desta maquina (`eventos-hibrido-capturado.json`), lida pelo `eventos.ler` de
verdade atraves de um log injetado."""

import datetime as _dt
import hashlib
import json
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from mypc_monitor import agregacao, banco, conserto, eventos, instancia, sessoes

RAIZ = Path(__file__).resolve().parent.parent
CAPTURA_HIBRIDA = Path(__file__).parent / "dados" / "eventos-hibrido-capturado.json"

# Alinhado ao inicio de um minuto (armadilha: 1_000_000_000 % 60 == 40).
BASE = 1_000_000_020


class _Bruto:
    def __init__(self, e):
        self.EventID = e["id"]
        self.SourceName = e["origem"]
        self.TimeGenerated = _dt.datetime.fromtimestamp(e["quando"])
        self.StringInserts = None if e["inserts"] is None else tuple(e["inserts"])


class _Log:
    """Do mais novo para o mais antigo, em lotes, como o BACKWARDS_READ."""

    def __init__(self, capturados):
        self.restantes = [_Bruto(e) for e in reversed(capturados)]

    def ler(self, _tamanho=None):
        lote, self.restantes = self.restantes[:7], self.restantes[7:]
        return lote

    def fechar(self):
        pass


def _capturados():
    return json.loads(CAPTURA_HIBRIDA.read_text(encoding="utf-8"))


def _ler_eventos():
    capturados = _capturados()
    return eventos.ler(abrir_log=lambda: _Log(capturados))


AGORA = max(e["quando"] for e in _capturados()) + 3600
PRIMEIRO_BOOT = min(e["quando"] for e in _ler_eventos() if e["tipo"] == "boot")


def _amostra(**valores):
    base = {
        "cpu_uso": 12.5, "cpu_temp": 45.0, "cpu_clock": 3700.0, "cpu_watts": 30.0,
        "gpu_uso": 3.0, "gpu_temp": 40.0, "gpu_clock": 210.0, "gpu_watts": 15.0,
        "gpu_vram_mb": 900.0, "ram_uso": 40.0, "ram_mb": 12000.0,
        "disco_leitura_kbs": 10.0, "disco_escrita_kbs": 20.0,
        "rede_baixada_kbs": 1.0, "rede_enviada_kbs": 2.0,
        "ventoinha_cpu_rpm": 900.0, "ventoinha_gpu_rpm": 0.0,
        "gpu_vram_total_mb": 8192.0,
    }
    base.update(valores)
    return base


# Minuto A (BASE): zeros impossiveis + a amostra do segundo 59,5, que o lote
# antigo (`ler_intervalo(desde, limite - 1)`) deixava de fora.
MINUTO_A = BASE
AMOSTRAS_A = [
    (MINUTO_A + 0.3, _amostra(cpu_temp=0.0, gpu_uso=0.0)),
    (MINUTO_A + 5.3, _amostra(cpu_clock=0.0, ventoinha_cpu_rpm=0.0)),
    (MINUTO_A + 10.3, _amostra(gpu_temp=-1.0, gpu_clock=0.0, cpu_watts=0.0)),
    (MINUTO_A + 15.3, _amostra(cpu_temp=50.0)),
    (MINUTO_A + 59.5, _amostra(cpu_uso=90.0, cpu_temp=70.0)),
]
# Minuto B: ja resumido certo, sem zero impossivel nem segundo 59.
MINUTO_B = BASE + 60
AMOSTRAS_B = [
    (MINUTO_B + 1.0, _amostra(cpu_uso=20.0)),
    (MINUTO_B + 6.0, _amostra(cpu_uso=30.0)),
]
# Minuto C: tem bruto e ainda nao tem resumo (o coletor o resume depois).
MINUTO_C = BASE + 120
AMOSTRAS_C = [(MINUTO_C + 2.0, _amostra(cpu_temp=0.0))]
# Minuto E: o unico defeito do resumo antigo e' o zero impossivel dentro da
# media -- so' a regra da Task 2 o faz divergir.
MINUTO_E = BASE + 180
AMOSTRAS_E = [(MINUTO_E + 1.0, _amostra(cpu_temp=0.0)), (MINUTO_E + 6.0, _amostra())]
# Minuto D: so' resumo, o bruto ja foi podado -- fica como esta.
MINUTO_D = BASE - 3600


def _resumo_antigo(amostras):
    """O resumo como o coletor antigo gravava: sem a amostra do segundo 59
    e com os zeros impossiveis dentro da media."""
    linhas = [
        dict(amostra, timestamp=ts) for ts, amostra in amostras
        if ts < agregacao.minuto_de(ts) + 59
    ]
    return agregacao.resumir(linhas)


SESSAO_ANTES_DA_JANELA = {
    "inicio": PRIMEIRO_BOOT - 10 * 86400, "fim": PRIMEIRO_BOOT - 9 * 86400,
    "estado": "ligado", "origem": sessoes.ORIGEM_EVENT_LOG,
    "motivo_fim": "desligamento",
}
SESSOES_COLETOR = [
    {"inicio": PRIMEIRO_BOOT + 100.5, "fim": PRIMEIRO_BOOT + 900.25,
     "estado": "em_uso", "origem": sessoes.ORIGEM_COLETOR, "motivo_fim": None},
    {"inicio": PRIMEIRO_BOOT + 900.25, "fim": PRIMEIRO_BOOT + 4000.0,
     "estado": "ocioso", "origem": sessoes.ORIGEM_COLETOR, "motivo_fim": None},
    {"inicio": AGORA - 600.0, "fim": AGORA - 5.0,
     "estado": "em_uso", "origem": sessoes.ORIGEM_COLETOR, "motivo_fim": None},
]
# O que o leitor antigo gravou: suspensoes de segundos que eram desligamentos
# hibridos, e uma sessao com inicio errado atravessando dias.
SESSOES_ERRADAS = [
    {"inicio": PRIMEIRO_BOOT + 5 * 86400, "fim": PRIMEIRO_BOOT + 5 * 86400 + 6,
     "estado": "suspenso", "origem": sessoes.ORIGEM_EVENT_LOG, "motivo_fim": None},
    {"inicio": PRIMEIRO_BOOT + 3 * 86400 + 17, "fim": PRIMEIRO_BOOT + 20 * 86400,
     "estado": "ligado", "origem": sessoes.ORIGEM_EVENT_LOG,
     "motivo_fim": "inesperado"},
]


def _criar_banco(tmp_path):
    caminho = tmp_path / "monitor.db"
    conexao = banco.abrir(caminho)
    for ts, amostra in AMOSTRAS_A + AMOSTRAS_B + AMOSTRAS_C + AMOSTRAS_E:
        banco.gravar(conexao, ts, amostra)
    banco.gravar_minuto(conexao, MINUTO_A, _resumo_antigo(AMOSTRAS_A))
    banco.gravar_minuto(conexao, MINUTO_B, _resumo_antigo(AMOSTRAS_B))
    banco.gravar_minuto(conexao, MINUTO_E, _resumo_antigo(AMOSTRAS_E))
    banco.gravar_minuto(conexao, MINUTO_D, {"cpu_uso_media": 7.0, "cpu_uso_pico": 9.0})
    for intervalo in [SESSAO_ANTES_DA_JANELA] + SESSOES_COLETOR + SESSOES_ERRADAS:
        banco.gravar_intervalo(conexao, intervalo)
    conexao.close()
    return caminho


def _hash(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


def _tudo(caminho):
    conexao = sqlite3.connect(caminho)
    try:
        return {
            tabela: conexao.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2").fetchall()
            for tabela in ("amostras_5s", "amostras_1min", "sessoes")
        }
    finally:
        conexao.close()


def _sessoes(caminho, origem):
    conexao = sqlite3.connect(caminho)
    try:
        return conexao.execute(
            "SELECT inicio, fim, estado, origem, motivo_fim FROM sessoes "
            "WHERE origem = ? ORDER BY inicio, estado", (origem,)
        ).fetchall()
    finally:
        conexao.close()


class _Saida:
    def __init__(self):
        self.linhas = []

    def __call__(self, texto=""):
        self.linhas.append(str(texto))

    @property
    def texto(self):
        return "\n".join(self.linhas)


def _rodar(caminho, aplicar, saida=None, motivos=None, tomar=None, ler=None):
    nome = f"Local\\MyPCMonitorTesteConserto-{uuid.uuid4().hex}"
    return conserto.executar(
        caminho_db=caminho, aplicar=aplicar,
        ler_eventos=ler if ler is not None else _ler_eventos,
        agora=AGORA,
        motivos_para_recusar=motivos if motivos is not None else (lambda: []),
        tomar=tomar if tomar is not None else (lambda: instancia.tomar(nome)),
        soltar=instancia.soltar,
        escrever=saida if saida is not None else _Saida(),
    )


# --- dry-run ----------------------------------------------------------------

def test_dry_run_nao_escreve_nada_e_relata_o_que_faria(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)
    saida = _Saida()

    assert _rodar(caminho, aplicar=False, saida=saida) == 0

    assert _hash(caminho) == antes
    assert not (tmp_path / "backup").exists()
    # cpu_temp: 3 (A, C e E), gpu_temp: 1, cpu_clock: 1.
    assert "cpu_temp: 3" in saida.texto
    assert "gpu_temp: 1" in saida.texto
    assert "cpu_clock: 1" in saida.texto
    assert "SIMULACAO" in saida.texto
    # A e E divergem (E so' pelo zero); B esta certo; C nao tem resumo.
    assert "minutos diferentes do resumo atual: 2 antes" in saida.texto
    assert "ainda sem resumo (ficam para o coletor): 1" in saida.texto


def test_dry_run_recusa_banco_inexistente_sem_cria_lo(tmp_path):
    caminho = tmp_path / "nao-existe.db"
    saida = _Saida()
    assert _rodar(caminho, aplicar=False, saida=saida) == 1
    assert not caminho.exists()


# --- (a) zeros impossiveis --------------------------------------------------

def test_aplicar_anula_so_os_zeros_impossiveis(tmp_path):
    caminho = _criar_banco(tmp_path)
    assert _rodar(caminho, aplicar=True) == 0

    conexao = banco.abrir(caminho)
    try:
        linhas = {l["timestamp"]: l for l in banco.ler_intervalo(conexao, BASE - 10, BASE + 1000)}
    finally:
        conexao.close()
    assert linhas[MINUTO_A + 0.3]["cpu_temp"] is None
    assert linhas[MINUTO_A + 0.3]["gpu_uso"] == 0.0          # 0% de GPU e' leitura
    assert linhas[MINUTO_A + 5.3]["cpu_clock"] is None
    assert linhas[MINUTO_A + 5.3]["ventoinha_cpu_rpm"] == 0.0  # ventoinha parada
    assert linhas[MINUTO_A + 10.3]["gpu_temp"] is None
    assert linhas[MINUTO_A + 10.3]["gpu_clock"] == 0.0
    assert linhas[MINUTO_A + 10.3]["cpu_watts"] == 0.0
    assert linhas[MINUTO_A + 15.3]["cpu_temp"] == 50.0
    assert linhas[MINUTO_C + 2.0]["cpu_temp"] is None
    # Contagem, nao so' predicado: nenhum outro valor virou None.
    nulos = sum(1 for l in linhas.values() for k, v in l.items() if v is None)
    assert linhas[MINUTO_E + 1.0]["cpu_temp"] is None
    assert nulos == 5


# --- (b) reagregacao --------------------------------------------------------

def test_aplicar_reagrega_os_minutos_que_ainda_tem_bruto(tmp_path):
    caminho = _criar_banco(tmp_path)
    assert _rodar(caminho, aplicar=True) == 0

    conexao = banco.abrir(caminho)
    try:
        minutos = {m["minuto"]: m for m in banco.ler_minutos(conexao, MINUTO_D, MINUTO_E)}
    finally:
        conexao.close()
    a = minutos[MINUTO_A]
    # A amostra do segundo 59,5 entrou (pico de CPU 90) ...
    assert a["cpu_uso_pico"] == 90.0
    # ... e os zeros sairam da media: temperaturas validas 45, 50, 45, 70.
    assert a["cpu_temp_media"] == pytest.approx((45.0 + 50.0 + 45.0 + 70.0) / 4, abs=0.05)
    assert a["cpu_clock_media"] == 3700.0
    # Zero legitimo continua na media: gpu_uso 0, 3, 3, 3, 3.
    assert a["gpu_uso_media"] == pytest.approx(12.0 / 5, abs=0.05)
    assert minutos[MINUTO_B]["cpu_uso_pico"] == 30.0
    assert minutos[MINUTO_E]["cpu_temp_media"] == 45.0
    assert MINUTO_C not in minutos            # sem resumo continua sem
    assert minutos[MINUTO_D]["cpu_uso_media"] == 7.0  # sem bruto, intocado


# --- (c) sessoes ------------------------------------------------------------

def test_aplicar_refaz_as_sessoes_do_event_log_e_nao_toca_nas_do_coletor(tmp_path):
    caminho = _criar_banco(tmp_path)
    coletor_antes = _sessoes(caminho, sessoes.ORIGEM_COLETOR)
    assert len(coletor_antes) == 3

    assert _rodar(caminho, aplicar=True) == 0

    assert _sessoes(caminho, sessoes.ORIGEM_COLETOR) == coletor_antes
    esperadas = sorted(
        (i["inicio"], i["fim"], i["estado"], i["origem"], i["motivo_fim"])
        for i in sessoes.derivar(_ler_eventos(), AGORA)
    )
    gravadas = _sessoes(caminho, sessoes.ORIGEM_EVENT_LOG)
    # A sessao anterior a janela do Event Log fica: o log nao a cobre mais.
    antes_da_janela = (
        SESSAO_ANTES_DA_JANELA["inicio"], SESSAO_ANTES_DA_JANELA["fim"], "ligado",
        sessoes.ORIGEM_EVENT_LOG, "desligamento",
    )
    assert gravadas == sorted([antes_da_janela] + esperadas)
    # As erradas sumiram, inclusive a suspensao de 6 s.
    assert not any(g[2] == "suspenso" and g[1] - g[0] < 60 for g in gravadas)


def test_aplicar_deixa_a_sessao_corrente_aberta_como_o_coletor_espera(tmp_path):
    caminho = _criar_banco(tmp_path)
    assert _rodar(caminho, aplicar=True) == 0

    ultimo_boot = max(e["quando"] for e in _ler_eventos() if e["tipo"] == "boot")
    conexao = banco.abrir(caminho)
    try:
        assert banco.inicio_sessao_aberta(conexao) == ultimo_boot
        abertas = conexao.execute(
            "SELECT inicio, fim FROM sessoes WHERE estado = 'ligado' AND motivo_fim IS NULL"
        ).fetchall()
    finally:
        conexao.close()
    assert abertas == [(ultimo_boot, AGORA)]


def test_recusa_sem_boot_no_event_log_e_nao_escreve(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)
    saida = _Saida()
    assert _rodar(caminho, aplicar=True, saida=saida, ler=lambda: []) == 1
    assert _hash(caminho) == antes
    assert not (tmp_path / "backup").exists()
    assert "Event Log" in saida.texto


# --- idempotencia e copia ---------------------------------------------------

def test_rodar_duas_vezes_da_o_mesmo_resultado(tmp_path):
    caminho = _criar_banco(tmp_path)
    assert _rodar(caminho, aplicar=True) == 0
    primeira = _tudo(caminho)
    saida = _Saida()
    assert _rodar(caminho, aplicar=True, saida=saida) == 0
    assert _tudo(caminho) == primeira
    assert "minutos diferentes do resumo atual: 0" in saida.texto


def test_aplicar_faz_a_copia_de_seguranca_antes_de_escrever(tmp_path):
    caminho = _criar_banco(tmp_path)
    original = _tudo(caminho)
    assert _rodar(caminho, aplicar=True) == 0

    carimbo = _dt.datetime.fromtimestamp(AGORA).strftime("%Y%m%d-%H%M")
    copia = tmp_path / "backup" / f"monitor-{carimbo}.db"
    assert copia.exists()
    assert _tudo(copia) == original
    # Segunda rodada no mesmo minuto nao sobrescreve a primeira copia.
    assert _rodar(caminho, aplicar=True) == 0
    assert (tmp_path / "backup" / f"monitor-{carimbo}-2.db").exists()
    assert _tudo(copia) == original


# --- guardas ----------------------------------------------------------------

def test_recusa_quando_uma_guarda_diz_que_o_coletor_roda(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)
    saida = _Saida()
    codigo = _rodar(
        caminho, aplicar=True, saida=saida,
        motivos=lambda: ["a tarefa agendada do coletor esta rodando"],
    )
    assert codigo == 1
    assert _hash(caminho) == antes
    assert not (tmp_path / "backup").exists()
    assert "a tarefa agendada do coletor esta rodando" in saida.texto


def test_recusa_quando_a_trava_ja_esta_tomada(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)
    assert _rodar(caminho, aplicar=True, tomar=lambda: None) == 1
    assert _hash(caminho) == antes


def test_recusa_quando_a_trava_falha(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)

    def falha():
        raise OSError(87, "parametro invalido")

    assert _rodar(caminho, aplicar=True, tomar=falha) == 1
    assert _hash(caminho) == antes


def test_dry_run_roda_mesmo_com_o_coletor_ligado(tmp_path):
    caminho = _criar_banco(tmp_path)
    assert _rodar(
        caminho, aplicar=False, motivos=lambda: ["coletor rodando"], tomar=lambda: None,
    ) == 0


def _motivos(**kw):
    padrao = {
        "coletor_rodando": lambda: False,
        "ler_tarefas": lambda: [{"Nome": "MyPC Monitor - Coletor", "Existe": True,
                                 "Estado": "Ready"}],
        "listar_processos": lambda: [],
        "meu_pid": 1,
    }
    padrao.update(kw)
    return conserto.motivos_para_recusar(**padrao)


def test_guardas_limpas_nao_recusam():
    assert _motivos() == []


def test_guarda_do_mutex():
    assert len(_motivos(coletor_rodando=lambda: True)) == 1

    def falha():
        raise OSError(5, "acesso negado")

    # "Nao sei" e' recusa.
    assert len(_motivos(coletor_rodando=falha)) == 1


def test_guarda_da_tarefa_agendada():
    rodando = [{"Nome": "MyPC Monitor - Coletor", "Existe": True, "Estado": "Running"}]
    assert len(_motivos(ler_tarefas=lambda: rodando)) == 1
    assert _motivos(ler_tarefas=lambda: [{"Nome": "MyPC Monitor - Coletor",
                                          "Existe": False}]) == []

    def falha():
        raise RuntimeError("o PowerShell nao respondeu em 30 s")

    assert len(_motivos(ler_tarefas=falha)) == 1


def test_guarda_dos_processos():
    coletor = (4924, "pythonw.exe", [r"C:\Program Files\Python312\pythonw.exe",
                                     r"C:\Users\user\projetos\mypc-monitor\monitor.py",
                                     "coletar"])
    outros = [
        (12468, "python.exe", ["python.exe", r"C:\x\outro-projeto\monitor_sistema.py", "coletar"]),
        (28908, "pythonw.exe", ["pythonw.exe", "monitor.py", "interface"]),
        (7324, "pythonw.exe", ["pythonw.exe", "-m", "coletor", "bot"]),
        (1, "python.exe", ["python.exe", "monitor.py", "coletar"]),  # este processo
    ]
    assert _motivos(listar_processos=lambda: outros) == []
    assert len(_motivos(listar_processos=lambda: outros + [coletor])) == 1
    # O importador do SRUM e a varredura de discos tambem escrevem no banco.
    srum = (99, "python.exe", ["python.exe", "monitor.py", "importar-srum"])
    assert len(_motivos(listar_processos=lambda: [srum])) == 1
    # Python com linha de comando ilegivel: nao da para saber -- recusa.
    assert len(_motivos(listar_processos=lambda: [(77, "pythonw.exe", None)])) == 1
    assert _motivos(listar_processos=lambda: [(78, "svchost.exe", None)]) == []


# --- linha de comando -------------------------------------------------------

def test_cli_com_evtx_inexistente_recusa(tmp_path):
    caminho = _criar_banco(tmp_path)
    antes = _hash(caminho)
    concluido = subprocess.run(
        [sys.executable, str(RAIZ / "ferramentas" / "consertar_dados.py"),
         "--db", str(caminho), "--evtx", str(tmp_path / "nao-existe.evtx")],
        capture_output=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert concluido.returncode == 1, concluido.stdout + concluido.stderr
    assert "nao-existe.evtx" in concluido.stdout
    assert _hash(caminho) == antes


# --- (c) a sessao que caiu termina no ultimo sinal de vida (spec §3a.1) ----

def _queda_de_17_10():
    """A queda real da captura que termina em 17/10 (boot das 23:06): a
    unica dentro dos 14 dias do relatorio com `AGORA` da captura."""
    quedas = [
        i for i in sessoes.derivar(_ler_eventos(), AGORA)
        if i["estado"] == "ligado" and i["motivo_fim"] == sessoes.MOTIVO_INESPERADO
        and _dt.datetime.fromtimestamp(i["fim"]).strftime("%Y-%m-%d") == "2026-10-17"
    ]
    assert len(quedas) == 1
    return quedas[0]["inicio"], quedas[0]["fim"]


def test_conserto_termina_a_queda_no_ultimo_sinal_e_o_relatorio_mostra(tmp_path):
    inicio, boot = _queda_de_17_10()
    ultima = boot - 5400.0  # 1,5 h antes do boot
    caminho = _criar_banco(tmp_path)
    conexao = banco.abrir(caminho)
    banco.gravar(conexao, inicio + 600.0, _amostra())
    banco.gravar(conexao, ultima, _amostra())
    conexao.close()

    saida = _Saida()
    assert _rodar(caminho, aplicar=True, saida=saida) == 0
    queda = [g for g in _sessoes(caminho, sessoes.ORIGEM_EVENT_LOG)
             if g[0] == inicio and g[2] == "ligado"]
    assert queda == [(inicio, ultima, "ligado", sessoes.ORIGEM_EVENT_LOG, "inesperado")]
    # O relatorio por dia conta a queda ate o sinal: 1,5 h a menos em 17/10
    # do que a derivacao que fecha no boot.
    no_boot = dict(conserto.ligado_por_dia(
        sessoes.derivar(_ler_eventos(), AGORA) + SESSOES_COLETOR, AGORA,
    ))["2026-10-17"]
    linha = [l for l in saida.linhas if l.strip().startswith("2026-10-17")]
    assert len(linha) == 1, linha
    depois = float(linha[0].split()[3])
    assert depois == pytest.approx(round((no_boot - 5400.0) / 3600, 1)), (linha, no_boot)
    assert no_boot - 5400.0 > 0
    # As sessoes do coletor seguem intocadas.
    assert _sessoes(caminho, sessoes.ORIGEM_COLETOR) == sorted(
        (s["inicio"], s["fim"], s["estado"], s["origem"], s["motivo_fim"]) for s in SESSOES_COLETOR
    )

    # Rodar de novo nao muda nada: o fim novo e' estavel.
    primeira = _tudo(caminho)
    saida2 = _Saida()
    assert _rodar(caminho, aplicar=True, saida=saida2) == 0
    assert _tudo(caminho) == primeira
    linha2 = [l for l in saida2.linhas if l.strip().startswith("2026-10-17")]
    assert linha2[0].rstrip().endswith("+0.0 h"), linha2


def test_relatorio_lista_cada_queda_cujo_fim_muda(tmp_path):
    # O dono precisa ver, antes e depois do --aplicar, quais quedas encolhem
    # e quanto (no banco real, 26/09 perde 25 h). Aqui: a linha antiga da
    # queda de 17/10 gravada no boot, como o codigo anterior gravava.
    inicio, boot = _queda_de_17_10()
    ultima = boot - 5400.0
    caminho = _criar_banco(tmp_path)
    conexao = banco.abrir(caminho)
    banco.gravar(conexao, ultima, _amostra())
    banco.gravar_intervalo(conexao, {
        "inicio": inicio, "fim": boot, "estado": "ligado",
        "origem": sessoes.ORIGEM_EVENT_LOG, "motivo_fim": sessoes.MOTIVO_INESPERADO,
    })
    conexao.close()

    titulo = "    quedas (inesperado) que passam a terminar no ultimo sinal de vida:"
    esperada = (f"      inicio {conserto._quando(inicio)}: fim {conserto._quando(boot)} -> "
                f"{conserto._quando(ultima)}  (-1.5 h)")
    simulacao = _Saida()
    assert _rodar(caminho, aplicar=False, saida=simulacao) == 0
    assert f"{titulo} 1" in simulacao.linhas
    assert esperada in simulacao.linhas

    aplicada = _Saida()
    assert _rodar(caminho, aplicar=True, saida=aplicada) == 0
    assert f"{titulo} 1" in aplicada.linhas
    assert esperada in aplicada.linhas

    # Depois de aplicado nao ha mais o que mudar.
    de_novo = _Saida()
    assert _rodar(caminho, aplicar=True, saida=de_novo) == 0
    assert f"{titulo} 0" in de_novo.linhas
