import sqlite3

import pytest

from mypc_monitor import banco


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def _pico(**mudancas):
    pico = {
        "motivo": 1,
        "cpu_uso": 94.5,
        "cpu_temp": 81.0,
        "cpu_sem_dono": 12.3,
        "processos": [
            {"nome": "Chrome", "pid": 100, "pai": "explorer", "cpu": 40.25,
             "alvo": "https://exemplo"},
            {"nome": "chrome", "pid": 101, "pai": None, "cpu": 10.0,
             "alvo": None},
        ],
    }
    pico.update(mudancas)
    return pico


def _contagens(conexao):
    return (
        conexao.execute("SELECT COUNT(*) FROM picos").fetchone()[0],
        conexao.execute("SELECT COUNT(*) FROM picos_processos").fetchone()[0],
    )


def test_migra_banco_antigo_sem_perder_a_linha(tmp_path):
    caminho = tmp_path / "antigo.db"
    cru = sqlite3.connect(caminho)
    cru.execute(
        "CREATE TABLE processos_leituras ("
        "timestamp REAL PRIMARY KEY, medidas INTEGER NOT NULL)"
    )
    cru.execute("INSERT INTO processos_leituras VALUES (500.0, 7)")
    cru.commit()
    cru.close()

    conexao = banco.abrir(caminho)
    try:
        colunas = {
            l[1] for l in conexao.execute("PRAGMA table_info(processos_leituras)")
        }
        assert "cpu_sem_dono" in colunas
        tabelas = {
            l[0] for l in conexao.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"picos", "picos_processos"} <= tabelas
        assert conexao.execute(
            "SELECT timestamp, medidas, cpu_sem_dono FROM processos_leituras"
        ).fetchall() == [(500.0, 7, None)]
    finally:
        conexao.close()

    segunda = banco.abrir(caminho)
    try:
        assert segunda.execute(
            "SELECT COUNT(*) FROM processos_leituras"
        ).fetchone()[0] == 1
    finally:
        segunda.close()


def _sem_dono(conexao):
    return conexao.execute(
        "SELECT cpu_sem_dono FROM processos_leituras"
    ).fetchone()[0]


def test_cpu_sem_dono_grava_escalado(conexao):
    banco.gravar_processos(conexao, 1000.0, {}, cpu_sem_dono=7.3)
    assert _sem_dono(conexao) == 73


def test_cpu_sem_dono_none_grava_null(conexao):
    banco.gravar_processos(conexao, 1000.0, {})
    assert _sem_dono(conexao) is None


def test_cpu_sem_dono_zero_e_zero(conexao):
    banco.gravar_processos(conexao, 1000.0, {}, cpu_sem_dono=0.0)
    assert _sem_dono(conexao) == 0


def test_ida_e_volta_do_pico(conexao):
    banco.gravar_pico(conexao, 2000.0, _pico())
    banco.gravar_pico(
        conexao, 2100.0,
        _pico(motivo=2, cpu_temp=None, cpu_sem_dono=None, processos=[]),
    )
    lidos = banco.ler_picos(conexao, 0, 3000)
    assert [p["timestamp"] for p in lidos] == [2000.0, 2100.0]
    primeiro, segundo = lidos
    assert primeiro["motivo"] == 1
    assert primeiro["cpu_uso"] == pytest.approx(94.5)
    assert primeiro["cpu_temp"] == pytest.approx(81.0)
    assert primeiro["cpu_sem_dono"] == pytest.approx(12.3)
    assert primeiro["processos"] == [
        {"nome": "Chrome", "pid": 100, "pai": "explorer",
         "cpu": pytest.approx(40.25), "alvo": "https://exemplo"},
        {"nome": "Chrome", "pid": 101, "pai": None,
         "cpu": pytest.approx(10.0), "alvo": None},
    ]
    assert segundo["motivo"] == 2
    assert segundo["cpu_temp"] is None
    assert segundo["cpu_sem_dono"] is None
    assert segundo["processos"] == []
    # Chrome e chrome: um so' nome_id.
    assert conexao.execute(
        "SELECT COUNT(DISTINCT nome_id) FROM picos_processos "
        "WHERE nome_id IN (SELECT id FROM processos_nomes "
        "WHERE nome = 'Chrome' COLLATE NOCASE)"
    ).fetchone()[0] == 1


def test_regravar_substitui_o_conjunto(conexao):
    banco.gravar_pico(conexao, 2000.0, _pico())
    banco.gravar_pico(
        conexao, 2000.0,
        _pico(processos=[{"nome": "ffmpeg", "pid": 7, "pai": None,
                          "cpu": 5.0, "alvo": None}]),
    )
    lidos = banco.ler_picos(conexao, 0, 3000)
    assert len(lidos) == 1
    assert [p["nome"] for p in lidos[0]["processos"]] == ["ffmpeg"]
    assert _contagens(conexao) == (1, 1)


def test_falha_no_meio_nao_deixa_linha_nenhuma(conexao):
    ruim = _pico(processos=[
        {"nome": "chrome", "pid": 1, "pai": None, "cpu": 1.0, "alvo": None},
        {"nome": "claude", "pai": None, "cpu": 1.0, "alvo": None},  # sem pid
    ])
    with pytest.raises(KeyError):
        banco.gravar_pico(conexao, 2000.0, ruim)
    assert _contagens(conexao) == (0, 0)


def test_falha_ao_regravar_preserva_a_foto_anterior(conexao):
    banco.gravar_pico(conexao, 2000.0, _pico())
    ruim = _pico(processos=[{"nome": "x", "cpu": 1.0}])
    with pytest.raises(KeyError):
        banco.gravar_pico(conexao, 2000.0, ruim)
    assert _contagens(conexao) == (1, 2)


def test_ler_picos_respeita_desde_e_ate(conexao):
    for t in (100.0, 200.0, 300.0):
        banco.gravar_pico(conexao, t, _pico())
    assert [p["timestamp"] for p in banco.ler_picos(conexao, 150, 300)] == [
        200.0, 300.0,
    ]
    assert [p["timestamp"] for p in banco.ler_picos(conexao, 100, 200)] == [
        100.0, 200.0,
    ]


def test_podar_apaga_fotos_velhas_e_mantem_as_recentes(conexao):
    agora = 10_000_000.0
    velha = agora - banco.RETENCAO_PICOS_S - 10
    recente = agora - 3600
    banco.gravar_pico(conexao, velha, _pico())
    banco.gravar_pico(conexao, recente, _pico())
    apagadas = banco.podar(conexao, agora)
    assert apagadas == 0  # so' amostras de sensores
    assert [p["timestamp"] for p in banco.ler_picos(conexao, 0, agora)] == [
        recente,
    ]
    assert _contagens(conexao) == (1, 2)


def test_podar_picos_independe_da_retencao_dos_sensores(conexao):
    agora = 10_000_000.0
    banco.gravar_pico(conexao, agora - banco.RETENCAO_PICOS_S - 10, _pico())
    banco.podar(conexao, agora, retencao_s=10 * 365 * 24 * 3600)
    assert _contagens(conexao) == (0, 0)
