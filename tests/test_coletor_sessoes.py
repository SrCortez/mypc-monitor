import time

import pytest

from mypc_monitor import banco
from mypc_monitor.coletor import Coletor


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_sessao_de_mais_de_um_dia_continua_sendo_corrigida(conexao):
    # O defeito que este teste existe para pegar: ancorada em MAX(fim), a
    # janela de releitura cai DEPOIS do boot numa sessao longa, o boot some
    # dos eventos lidos, e a sessao congela com o `fim` velho para sempre.
    # 10 das 22 sessoes desta maquina passam de 24 h -- e' o caso comum.
    boot = 1_000_000_000.0
    eventos_lidos = [{"quando": boot, "tipo": "boot"}]
    janelas = []

    def ler_eventos(desde=None):
        janelas.append(desde)
        return [e for e in eventos_lidos if desde is None or e["quando"] >= desde]

    coletor = Coletor(conexao, ler_eventos=ler_eventos)

    # TRES chamadas, e as tres importam. Com duas o defeito nao aparece: na
    # segunda, `MAX(fim) - 1 dia` ainda alcanca o boot, porque `MAX(fim)`
    # vale `boot + 60`. So na TERCEIRA a ancora ja andou para
    # `boot + 3 dias - 1 dia`, que e' depois do boot.
    coletor.importar_sessoes(boot + 60)
    coletor.importar_sessoes(boot + 3 * 86400)
    coletor.importar_sessoes(boot + 4 * 86400)

    assert janelas[0] is None
    assert janelas[2] is not None and janelas[2] <= boot
    abertas = [
        i for i in banco.ler_sessoes(conexao, 0, boot + 5 * 86400)
        if i["estado"] == "ligado"
    ]
    assert len(abertas) == 1
    assert abertas[0]["inicio"] == boot
    # Com a ancora velha isto daria `boot + 3 * 86400`: a terceira
    # importacao nao teria escrito nada.
    assert abertas[0]["fim"] == boot + 4 * 86400


def test_importacao_espera_uma_hora_entre_tentativas(conexao):
    chamadas = []
    coletor = Coletor(conexao, ler_eventos=lambda desde=None: chamadas.append(desde) or [])

    coletor._talvez_importar_sessoes(1_000_000_000.0)
    coletor._talvez_importar_sessoes(1_000_000_010.0)
    assert len(chamadas) == 1
    coletor._talvez_importar_sessoes(1_000_000_000.0 + 3600.0)
    assert len(chamadas) == 2


def test_falha_ao_importar_vira_aviso_e_nao_derruba(conexao):
    avisos = []

    def explodir(desde=None):
        raise OSError("Event Log indisponivel")

    coletor = Coletor(conexao, ler_eventos=explodir, avisar=avisos.append)
    coletor._talvez_importar_sessoes(1_000_000_000.0)
    assert len(avisos) == 1
    assert "sessoes" in avisos[0]


# --- A sessao que caiu termina no ultimo sinal de vida (spec §3a.1) --------

def _ligados(conexao):
    return conexao.execute(
        "SELECT inicio, fim, motivo_fim FROM sessoes WHERE estado = 'ligado' "
        "AND origem = 'event_log' ORDER BY inicio"
    ).fetchall()


def test_queda_termina_na_ultima_amostra_e_fica_estavel_nas_reimportacoes(conexao):
    boot1 = 1_000_000_000.0
    ultima = boot1 + 3600.0
    boot2 = boot1 + 7200.0
    lidos = [{"quando": boot1, "tipo": "boot"}]

    def ler_eventos(desde=None):
        return [e for e in lidos if desde is None or e["quando"] >= desde]

    coletor = Coletor(conexao, ler_eventos=ler_eventos)
    for ts in (boot1 + 60.0, boot1 + 1800.0, ultima):
        banco.gravar(conexao, ts, {"cpu_uso": 10.0})
    banco.gravar_intervalo(conexao, {
        "inicio": boot1 + 60.0, "fim": ultima - 2.0, "estado": "em_uso",
        "origem": "coletor", "motivo_fim": None,
    })
    # Antes da queda: a sessao aberta, fim provisorio.
    coletor.importar_sessoes(ultima)
    assert _ligados(conexao) == [(boot1, ultima, None)]

    # A maquina cai sem registrar nada e liga de novo em boot2.
    lidos.append({"quando": boot2, "tipo": "boot"})
    banco.gravar(conexao, boot2 + 40.0, {"cpu_uso": 10.0})
    coletor.importar_sessoes(boot2 + 60.0)
    esperado = [(boot1, ultima, "inesperado"), (boot2, boot2 + 60.0, None)]
    assert _ligados(conexao) == esperado

    # Horas depois, com muito mais dado da sessao nova no banco: a velha
    # nao se move, e nao sobra linha nenhuma dela com o fim antigo.
    for passo in range(1, 20):
        banco.gravar(conexao, boot2 + 60.0 + 5.0 * passo, {"cpu_uso": 10.0})
    banco.gravar_intervalo(conexao, {
        "inicio": boot2 + 40.0, "fim": boot2 + 3 * 3600.0, "estado": "em_uso",
        "origem": "coletor", "motivo_fim": None,
    })
    coletor.importar_sessoes(boot2 + 3 * 3600.0)
    coletor.importar_sessoes(boot2 + 4 * 3600.0)
    assert _ligados(conexao) == [(boot1, ultima, "inesperado"), (boot2, boot2 + 4 * 3600.0, None)]
    assert conexao.execute(
        "SELECT COUNT(*) FROM sessoes WHERE origem = 'event_log' AND inicio = ?", (boot1,)
    ).fetchone()[0] == 1


def test_queda_relida_do_zero_da_o_mesmo_fim(conexao):
    # O recuo de `importar_sessoes` sem sessao aberta rele 1 dia antes do
    # ultimo evento: a mesma queda pode ser derivada de novo de uma janela
    # que a ve inteira. O fim tem de sair igual.
    boot1 = 1_000_000_000.0
    boot2 = boot1 + 7200.0
    lidos = [{"quando": boot1, "tipo": "boot"}, {"quando": boot2, "tipo": "boot"},
             {"quando": boot2 + 3600.0, "tipo": "desligamento"}]
    banco.gravar(conexao, boot1 + 1000.0, {"cpu_uso": 10.0})
    banco.gravar(conexao, boot2 + 100.0, {"cpu_uso": 10.0})
    coletor = Coletor(conexao, ler_eventos=lambda desde=None: list(lidos))
    coletor.importar_sessoes(boot2 + 4000.0)
    primeiro = _ligados(conexao)
    coletor.importar_sessoes(boot2 + 8000.0)
    assert _ligados(conexao) == primeiro
    assert primeiro[0] == (boot1, boot1 + 1000.0, "inesperado")
