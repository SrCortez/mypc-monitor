"""Prova o motivo da correcao: o intervalo em curso e' gravado a cada
amostra, nao so na transicao -- senao ele se perde toda vez que o coletor
morre, e o coletor reinicia a cada logon nesta maquina."""

import pytest

from mypc_monitor import banco
from mypc_monitor.coletor import Coletor


class MaquinaFalsa:
    def ler(self):
        return {"cpu_uso": 40.0}


def sensores_ok(_url=None):
    return {"cpu_temp": 62.0}, ""


def sem_eventos(desde=None):
    return []


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_o_intervalo_em_curso_e_gravado_sem_esperar_a_transicao(conexao):
    # O defeito que isto pega: gravar so na transicao perde o intervalo
    # aberto toda vez que o coletor morre -- e ele reinicia a cada logon.
    coletor = Coletor(
        conexao,
        ler_sensores=sensores_ok,
        leitor_maquina=MaquinaFalsa(),
        ler_eventos=sem_eventos,
        ler_ocioso=lambda: 1.0,
    )
    coletor._registrar_uso(1000.0)
    coletor._registrar_uso(1005.0)
    # Nenhuma transicao aconteceu, e mesmo assim ja ha linha no banco.
    linhas = [
        i for i in banco.ler_sessoes(conexao, 0, 2000.0)
        if i["origem"] == "coletor"
    ]
    assert len(linhas) == 1
    assert linhas[0]["inicio"] == 1000.0
    assert linhas[0]["fim"] == 1005.0
    assert linhas[0]["estado"] == "em_uso"


def test_falha_ao_registrar_uso_avisa_uma_vez_e_avisa_a_volta(conexao):
    # Regra do projeto: aviso repetitivo so na transicao de estado. Sem isso
    # sao 17.280 linhas identicas por dia contra um anel de log de 1 MB x 3 --
    # em dois dias a propria mensagem repetida despeja todo o diagnostico
    # anterior. `montar_amostra` e `gravar` ja tem a flag; este nao tinha.
    avisos = []
    quebrado = [True]

    class ConexaoQuebrada:
        def __init__(self, real):
            self._real = real

        def execute(self, *args, **kwargs):
            if quebrado[0]:
                raise RuntimeError("disco fora do ar")
            return self._real.execute(*args, **kwargs)

        def commit(self):
            return self._real.commit()

    coletor = Coletor(
        ConexaoQuebrada(conexao),
        ler_sensores=sensores_ok,
        leitor_maquina=MaquinaFalsa(),
        ler_eventos=sem_eventos,
        ler_ocioso=lambda: 1.0,
        avisar=avisos.append,
    )
    for instante in (1000.0, 1005.0, 1010.0, 1015.0):
        coletor._registrar_uso(instante)
    assert len([a for a in avisos if "registrar o uso" in a]) == 1

    quebrado[0] = False
    coletor._registrar_uso(1020.0)
    assert any("voltei a conseguir registrar o uso" in a for a in avisos)


def test_reescrever_o_em_curso_nao_duplica_linha(conexao):
    coletor = Coletor(
        conexao,
        ler_sensores=sensores_ok,
        leitor_maquina=MaquinaFalsa(),
        ler_eventos=sem_eventos,
        ler_ocioso=lambda: 1.0,
    )
    for instante in (1000.0, 1005.0, 1010.0, 1015.0):
        coletor._registrar_uso(instante)
    linhas = [
        i for i in banco.ler_sessoes(conexao, 0, 2000.0)
        if i["origem"] == "coletor"
    ]
    assert len(linhas) == 1
    assert linhas[0]["fim"] == 1015.0
