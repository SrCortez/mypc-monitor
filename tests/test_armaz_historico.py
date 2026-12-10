import sqlite3
import time

import pytest

from mypc_monitor import banco
from mypc_monitor.armazenamento import historico

BASE = 1_000_000_020.0


@pytest.fixture
def con(tmp_path):
    c = banco.abrir(tmp_path / "m.db")
    yield c
    c.close()


def resumo(total=100, pastas=None, categorias=None):
    return {"total": total, "livre": 40, "usado": 60, "arquivos": 7,
            "pulados_reparse": 1, "sem_permissao": 2, "duracao_s": 3.5,
            "categorias": categorias if categorias is not None else {"videos": 50, "outros": 10},
            "pastas": pastas if pastas is not None else {"C:\\": 60, "C:\\Renders": 50}}


def test_banco_abrir_cria_as_tabelas(con):
    nomes = {l[0] for l in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"armaz_discos_dia", "armaz_categorias_dia", "armaz_pastas_dia", "armaz_caminhos",
            "armaz_pedidos", "armaz_progresso", "armaz_alertas"} <= nomes


def test_grava_e_le_o_dia(con):
    historico.gravar_dia(con, "2026-09-30", "C:", resumo())
    lido = historico.ler_dia(con, "C:", "2026-09-30")
    assert lido["total"] == 100
    assert lido["categorias"] == {"videos": 50, "outros": 10}
    assert lido["pastas"] == {"C:\\": 60, "C:\\Renders": 50}


def test_dia_sem_linha_e_none_e_nao_zero(con):
    historico.gravar_dia(con, "2026-09-30", "C:", resumo())
    assert historico.ler_dia(con, "C:", "2026-09-29") is None
    assert historico.ler_dia(con, "E:", "2026-09-30") is None


def test_segunda_varredura_do_dia_substitui_a_primeira(con):
    historico.gravar_dia(con, "2026-09-30", "C:", resumo(pastas={"C:\\": 60, "C:\\Velha": 30}))
    historico.gravar_dia(con, "2026-09-30", "C:", resumo(total=200, pastas={"C:\\": 70}))
    lido = historico.ler_dia(con, "C:", "2026-09-30")
    assert lido["total"] == 200
    assert lido["pastas"] == {"C:\\": 70}
    assert historico.dias(con, "C:") == ["2026-09-30"]


def test_caminho_repetido_nao_duplica(con):
    historico.gravar_dia(con, "2026-09-29", "C:", resumo())
    historico.gravar_dia(con, "2026-09-30", "C:", resumo())
    n = con.execute("SELECT COUNT(*) FROM armaz_caminhos").fetchone()[0]
    assert n == 2


def test_pedido_ciclo(con):
    pid = historico.pedir(con, BASE, "botao")
    assert historico.proximo_pendente(con)["id"] == pid
    historico.marcar(con, pid, "rodando", BASE + 1)
    assert historico.proximo_pendente(con) is None
    assert historico.varredura_em_curso(con, BASE + 2)["id"] == pid
    historico.marcar(con, pid, "concluido", BASE + 100)
    ultimo = historico.ultimo_pedido(con)
    assert ultimo["estado"] == "concluido"
    assert ultimo["concluido_em"] == BASE + 100
    assert historico.varredura_em_curso(con, BASE + 101) is None


def test_varredura_rodando_ha_muito_tempo_vira_morta(con):
    pid = historico.pedir(con, BASE, "diaria")
    historico.marcar(con, pid, "rodando", BASE)
    assert historico.varredura_em_curso(con, BASE + historico.VARREDURA_MORTA_S + 1) is None
    assert historico.ultimo_pedido(con)["estado"] == "morto"


def test_houve_diaria(con):
    dia = historico.dia_de(BASE)
    assert historico.houve_diaria(con, dia) is False
    historico.pedir(con, BASE, "botao")
    assert historico.houve_diaria(con, dia) is False
    historico.pedir(con, BASE, "diaria")
    assert historico.houve_diaria(con, dia) is True


def test_progresso(con):
    historico.gravar_progresso(con, "C:", "rodando", 5000, BASE)
    historico.gravar_progresso(con, "C:", "concluido", 9000, BASE + 5)
    historico.gravar_progresso(con, "Y:", "erro", 0, BASE, erro="disco sumiu")
    p = historico.ler_progresso(con)
    assert p["C:"]["arquivos"] == 9000
    assert p["C:"]["estado"] == "concluido"
    assert p["Y:"]["erro"] == "disco sumiu"


def test_alerta(con):
    assert historico.ler_alerta(con, "E:") is None
    historico.gravar_alerta(con, "E:", True, BASE)
    assert historico.ler_alerta(con, "E:") == {"abaixo": True, "desde": BASE, "avisado": False,
                                               "tentativas": 0}
    historico.gravar_alerta(con, "E:", True, BASE, avisado=True, tentativas=2)
    assert historico.ler_alerta(con, "E:")["avisado"] is True
    assert historico.ler_alerta(con, "E:")["tentativas"] == 2
    historico.gravar_alerta(con, "E:", False, BASE + 10)
    assert historico.ler_alerta(con, "E:")["abaixo"] is False


def test_ultimo_pedido_relevante_pula_os_ignorados(con):
    assert historico.ultimo_pedido_relevante(con) is None
    erro = historico.pedir(con, BASE, "botao")
    historico.marcar(con, erro, "com_erro", BASE + 1, erro="boom")
    ign = historico.pedir(con, BASE + 2, "botao")
    historico.marcar(con, ign, "ignorado", BASE + 3)
    assert historico.ultimo_pedido(con)["estado"] == "ignorado"
    relevante = historico.ultimo_pedido_relevante(con)
    assert relevante["id"] == erro and relevante["estado"] == "com_erro"


# ---- varredura morta (auditoria 4, I5) ----

def test_rodando_de_antes_do_boot_vira_morto_na_hora(con):
    pid = historico.pedir(con, BASE, "diaria")
    historico.marcar(con, pid, "rodando", BASE)
    historico.gravar_progresso(con, "C:", "rodando", 120000, BASE + 30)
    historico.gravar_progresso(con, "D:", "concluido", 5000, BASE + 20)
    # Reinicio 20 min depois; o coletor confere 30 min depois do inicio.
    assert historico.varredura_em_curso(con, BASE + 1800, boot_em=BASE + 1200) is None
    pedido = historico.ultimo_pedido(con)
    assert pedido["estado"] == "morto"
    assert "reinici" in pedido["erro"]
    progresso = historico.ler_progresso(con)
    assert progresso["C:"]["estado"] == "erro"
    assert progresso["C:"]["erro"] == "varredura morta"
    assert progresso["D:"]["estado"] == "concluido"


def test_rodando_depois_do_boot_continua_em_curso(con):
    pid = historico.pedir(con, BASE, "botao")
    historico.marcar(con, pid, "rodando", BASE + 1300)
    assert historico.varredura_em_curso(con, BASE + 1400, boot_em=BASE + 1200)["id"] == pid


def test_morta_por_tempo_tambem_limpa_o_progresso(con):
    pid = historico.pedir(con, BASE, "diaria")
    historico.marcar(con, pid, "rodando", BASE)
    historico.gravar_progresso(con, "C:", "rodando", 120000, BASE + 30)
    assert historico.varredura_em_curso(con, BASE + historico.VARREDURA_MORTA_S + 1) is None
    assert historico.ler_progresso(con)["C:"]["estado"] == "erro"


@pytest.mark.parametrize("estado,conta", [
    ("pendente", True), ("rodando", True), ("concluido", True), ("com_erro", True),
    ("morto", False), ("ignorado", False)])
def test_houve_diaria_so_conta_pedido_que_valeu(con, estado, conta):
    dia = historico.dia_de(BASE)
    pid = historico.pedir(con, BASE, "diaria")
    if estado != "pendente":
        historico.marcar(con, pid, estado, BASE + 1)
    assert historico.houve_diaria(con, dia) is conta


def test_houve_diaria_desiste_depois_de_tres_no_mesmo_dia(con):
    """Uma varredura que morre sempre nao pode virar laco o dia todo."""
    dia = historico.dia_de(BASE)
    for i in range(3):
        pid = historico.pedir(con, BASE + i, "diaria")
        historico.marcar(con, pid, "morto", BASE + i)
        esperado = i == 2
        assert historico.houve_diaria(con, dia) is esperado


def test_boot_em_e_passado_recente():
    agora = time.time()
    boot = historico.boot_em()
    assert boot < agora
    assert agora - boot < 365 * 86400


def test_tabela_de_alertas_antiga_ganha_as_colunas_novas(tmp_path):
    """CREATE TABLE IF NOT EXISTS nao altera tabela existente (armadilha paga)."""
    import sqlite3
    caminho = tmp_path / "velho.db"
    velho = sqlite3.connect(caminho)
    velho.execute("CREATE TABLE armaz_alertas (disco TEXT PRIMARY KEY, abaixo INTEGER, desde REAL)")
    velho.execute("INSERT INTO armaz_alertas VALUES ('E:', 1, ?)", (BASE,))
    velho.commit()
    velho.close()
    con = banco.abrir(caminho)
    try:
        colunas = {l[1] for l in con.execute("PRAGMA table_info(armaz_alertas)")}
        assert {"avisado", "tentativas"} <= colunas
        # Linha de antes da coluna: tratada como ja' avisada (nao reenvia).
        assert historico.ler_alerta(con, "E:") == {"abaixo": True, "desde": BASE, "avisado": True,
                                                   "tentativas": 0}
    finally:
        con.close()


class _ConexaoQueRegistra:
    """PRAGMA diz que nada existe; ALTER levanta 'duplicate column' como se
    outro processo (janela, executor, SRUM) tivesse ganhado a corrida."""

    def __init__(self):
        self.alters = []

    def execute(self, sql, *args):
        if sql.startswith("PRAGMA table_info"):
            return []
        if sql.startswith("ALTER TABLE"):
            self.alters.append(sql)
            raise sqlite3.OperationalError("duplicate column name: x")
        raise AssertionError(sql)

    def commit(self):
        pass


def test_migracao_de_armaz_alertas_tolera_a_corrida_de_outro_processo():
    """Coletor e janela abrem o banco no mesmo logon: quem perde a corrida do
    ALTER nao pode quebrar o `banco.abrir` (a janela subiria sem 4 abas)."""
    con = _ConexaoQueRegistra()
    banco._migrar_colunas_novas(con)  # nao pode levantar
    assert any("armaz_alertas" in a and "avisado" in a for a in con.alters)
    assert any("armaz_alertas" in a and "tentativas" in a for a in con.alters)


def test_reabrir_banco_com_colunas_ja_migradas_nao_levanta(tmp_path):
    banco.abrir(tmp_path / "m.db").close()
    con = banco.abrir(tmp_path / "m.db")
    try:
        historico.criar_tabelas(con)
        banco._migrar_colunas_novas(con)
    finally:
        con.close()
