import pytest

from mypc_monitor import banco
from mypc_monitor.gui.modelo_programas import CLOCK_NOMINAL_HZ, ModeloProgramas, somar_programas
from mypc_monitor.gui.modelo_sessoes import SEGUNDOS_POR_DIA, meia_noite

BASE = 1_000_000_020.0


def em_uso(inicio, fim):
    return {"inicio": inicio, "fim": fim, "estado": "em_uso", "origem": "coletor", "motivo_fim": None}


def ocioso(inicio, fim):
    return {"inicio": inicio, "fim": fim, "estado": "ocioso", "origem": "coletor", "motivo_fim": None}


def srum(hora_fim, nome, cpu=None, enviados=None, recebidos=None, entrada=None):
    return {"hora_fim": hora_fim, "nome": nome, "cpu_ciclos": cpu,
            "bytes_enviados": enviados, "bytes_recebidos": recebidos, "entrada_s": entrada}


def por_nome(linhas):
    return {linha["nome"]: linha for linha in linhas}


def test_so_conta_o_foco_dentro_do_em_uso():
    focos = [(BASE, "claude"), (BASE + 5, "claude"), (BASE + 10, "claude")]
    linhas = somar_programas(focos, [em_uso(BASE, BASE + 10), ocioso(BASE + 10, BASE + 100)], [], BASE)
    assert por_nome(linhas)["claude"]["uso_s"] == 10.0
    assert por_nome(linhas)["claude"]["origens"] == {"coletor"}


def test_na_frente_sem_ninguem_conta_zero_nao_ausencia():
    # Chrome aberto na frente a madrugada inteira: medido, e zero. Nao `None`.
    linhas = somar_programas([(BASE, "chrome")], [ocioso(BASE, BASE + 100)], [], BASE)
    assert por_nome(linhas)["chrome"]["uso_s"] == 0.0


def test_foco_nulo_nao_vira_programa():
    linhas = somar_programas([(BASE, None)], [em_uso(BASE, BASE + 10)], [], BASE)
    assert linhas == []


def test_foco_antes_do_periodo_nao_conta_uso():
    # Carregado so' para saber se o coletor cobriu a hora do SRUM.
    linhas = somar_programas([(BASE - 5, "claude")], [em_uso(BASE - 100, BASE + 100)], [], BASE)
    assert linhas == [] or por_nome(linhas)["claude"]["uso_s"] == 0.0


def test_srum_preenche_so_a_hora_que_o_coletor_nao_cobriu():
    hora = BASE + 7200
    focos = [(hora - 60, "claude")]
    linhas = somar_programas(
        focos, [em_uso(hora - 100, hora)],
        [srum(hora, "claude", entrada=500), srum(hora + 3600, "claude", entrada=300)], BASE,
    )
    claude = por_nome(linhas)["claude"]
    assert claude["uso_s"] == 5.0 + 300
    assert claude["origens"] == {"coletor", "srum"}


def test_srum_so_da_hora_sem_coletor_e_marcado_como_srum():
    linhas = somar_programas([], [], [srum(BASE + 3600, "chrome", entrada=227)], BASE)
    assert por_nome(linhas)["chrome"]["uso_s"] == 227
    assert por_nome(linhas)["chrome"]["origens"] == {"srum"}


def test_entrada_nula_do_srum_nao_e_uso_zero():
    # Hora com mais de 7 dias: o SRUM so' tem CPU. Sem nenhuma medicao de uso
    # no periodo, o uso e' `None` -- regra 1.
    linhas = somar_programas([], [], [srum(BASE + 3600, "claude", cpu=CLOCK_NOMINAL_HZ * 3600)], BASE)
    claude = por_nome(linhas)["claude"]
    assert claude["uso_s"] is None
    assert claude["cpu_nucleo_h"] == pytest.approx(1.0)


def test_cpu_e_rede_somam_e_nulo_continua_nulo():
    linhas = somar_programas([], [], [
        srum(BASE + 3600, "a", cpu=10, enviados=1, recebidos=2),
        srum(BASE + 7200, "a", cpu=20, enviados=None, recebidos=4),
        srum(BASE + 3600, "b", entrada=0),
    ], BASE)
    a, b = por_nome(linhas)["a"], por_nome(linhas)["b"]
    assert a["rede_bytes"] == 7
    assert a["cpu_nucleo_h"] == pytest.approx(30 / CLOCK_NOMINAL_HZ / 3600)
    assert b["cpu_nucleo_h"] is None
    assert b["rede_bytes"] is None
    assert b["uso_s"] == 0


def test_nomes_com_caixa_diferente_sao_o_mesmo_programa():
    linhas = somar_programas(
        [(BASE, "Programa Exemplo")], [em_uso(BASE, BASE + 10)],
        [srum(BASE + 3600, "programa exemplo", cpu=5)], BASE,
    )
    assert len(linhas) == 1
    assert linhas[0]["nome"] == "Programa Exemplo"


def test_ordem_por_uso_depois_cpu_depois_nome():
    linhas = somar_programas(
        [(BASE, "b"), (BASE + 5, "b"), (BASE + 10, "a")], [em_uso(BASE, BASE + 20)],
        [srum(BASE + 3600, "c", cpu=100), srum(BASE + 3600, "d", cpu=200)], BASE,
    )
    assert [l["nome"] for l in linhas] == ["b", "a", "d", "c"]


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_modelo_le_do_banco(conexao):
    banco.gravar_foco(conexao, BASE, "claude")
    banco.gravar_intervalo(conexao, em_uso(BASE - 10, BASE + 10))
    banco.gravar_srum_horas(conexao, {(BASE + 3600, "claude"): {
        "cpu_ciclos": 5, "bytes_enviados": None, "bytes_recebidos": None, "entrada_s": None}})
    banco.iniciar_importacao_srum(conexao, 50.0)
    modelo = ModeloProgramas(conexao)
    modelo.carregar(BASE, BASE + 86400)
    assert modelo.linhas()[0]["nome"] == "claude"
    assert modelo.linhas()[0]["uso_s"] == 5.0
    assert modelo.primeiro_foco == BASE
    assert modelo.ultima_importacao["estado"] == "rodando"


def test_dias_medidos_conta_dias_locais_com_foco(conexao):
    # Foco em 2 dos 3 dias do periodo -- o terceiro dia nao tem medicao
    # nenhuma (nem coletor nem SRUM), entao nao pode entrar na conta.
    inicio = meia_noite(BASE)
    banco.gravar_foco(conexao, inicio + 10, "claude")
    banco.gravar_foco(conexao, inicio + SEGUNDOS_POR_DIA + 10, "claude")
    modelo = ModeloProgramas(conexao)
    modelo.carregar(inicio, inicio + 3 * SEGUNDOS_POR_DIA)
    assert modelo.dias_medidos == 2
    assert modelo.dias_do_periodo == 3


def test_dias_medidos_ignora_srum_sem_entrada(conexao):
    # Uma hora do SRUM que so' tem CPU (sem `entrada_s`) nao mede uso --
    # regra 1 tambem vale para a cobertura, nao so' para os valores da tabela.
    banco.gravar_srum_horas(conexao, {(BASE + 3600, "claude"): {
        "cpu_ciclos": 5, "bytes_enviados": None, "bytes_recebidos": None, "entrada_s": None}})
    modelo = ModeloProgramas(conexao)
    modelo.carregar(BASE, BASE + 86400)
    assert modelo.dias_medidos == 0
