import pytest

from mypc_monitor import agregacao


def linha(timestamp, **valores):
    base = {"timestamp": timestamp}
    base.update(valores)
    return base


def test_minuto_de_trunca_para_o_minuto():
    assert agregacao.minuto_de(1_000_000_037.9) == 1_000_000_020
    assert agregacao.minuto_de(1_000_000_020.0) == 1_000_000_020


def test_colunas_sao_media_e_pico_de_cada_campo():
    from mypc_monitor import campos

    assert len(agregacao.COLUNAS) == len(campos.NOMES) * 2
    assert agregacao.COLUNAS[0] == f"{campos.NOMES[0]}_media"
    assert agregacao.COLUNAS[1] == f"{campos.NOMES[0]}_pico"


def test_resume_media_e_pico():
    linhas = [
        linha(0, cpu_uso=10.0),
        linha(5, cpu_uso=20.0),
        linha(10, cpu_uso=60.0),
    ]
    resumo = agregacao.resumir(linhas)
    assert resumo["cpu_uso_media"] == pytest.approx(30.0)
    assert resumo["cpu_uso_pico"] == pytest.approx(60.0)


def test_ausencia_nao_entra_na_media():
    # Tres leituras, uma vazia: a media e' sobre DUAS, nao sobre tres.
    linhas = [linha(0, cpu_temp=60.0), linha(5, cpu_temp=None), linha(10, cpu_temp=70.0)]
    assert agregacao.resumir(linhas)["cpu_temp_media"] == pytest.approx(65.0)


def test_campo_todo_vazio_continua_vazio():
    linhas = [linha(0, cpu_temp=None), linha(5, cpu_temp=None)]
    resumo = agregacao.resumir(linhas)
    assert resumo["cpu_temp_media"] is None
    assert resumo["cpu_temp_pico"] is None


def test_zero_e_valor_legitimo_na_media():
    # Nao usar teste de falsy: 0% de GPU e' leitura, nao ausencia.
    linhas = [linha(0, gpu_uso=0.0), linha(5, gpu_uso=0.0)]
    resumo = agregacao.resumir(linhas)
    assert resumo["gpu_uso_media"] == 0.0
    assert resumo["gpu_uso_pico"] == 0.0


def test_resumir_sem_linhas_devolve_tudo_vazio():
    resumo = agregacao.resumir([])
    assert set(resumo) == set(agregacao.COLUNAS)
    assert set(resumo.values()) == {None}


def test_agrupa_por_minuto():
    linhas = [linha(0, cpu_uso=1.0), linha(30, cpu_uso=2.0), linha(60, cpu_uso=3.0)]
    grupos = agregacao.agrupar_por_minuto(linhas)
    assert sorted(grupos) == [0, 60]
    assert len(grupos[0]) == 2
    assert len(grupos[60]) == 1
