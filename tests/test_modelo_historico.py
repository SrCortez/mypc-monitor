import pytest

from mypc_monitor import banco
from mypc_monitor.gui.modelo_historico import (
    MAXIMO_PONTOS, ModeloHistorico, escolher_resolucao, marcar_buracos,
    reamostrar, trecho_do_ponto,
)


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_periodo_curto_usa_o_bruto():
    assert escolher_resolucao(6 * 3600) == "5s"


def test_periodo_longo_usa_o_resumo_de_minuto():
    assert escolher_resolucao(7 * 86400) == "1min"
    assert escolher_resolucao(30 * 86400) == "1min"


def test_reamostrar_reduz_ao_maximo_pedido():
    pontos = [(float(i), float(i)) for i in range(1000)]
    assert len(reamostrar(pontos, 100)) <= 100


def test_reamostrar_preserva_o_pico_do_balde():
    # Media esconderia o pico, que e' o que importa em temperatura e uso.
    pontos = [(0.0, 10.0), (1.0, 90.0), (2.0, 20.0), (3.0, 30.0)]
    reduzidos = reamostrar(pontos, 2)
    assert 90.0 in [valor for _, valor in reduzidos]


def test_reamostrar_mantem_balde_vazio_como_vazio():
    # Buraco continua buraco: nao herda valor do vizinho.
    #
    # Os dados TEM de deixar um balde inteiro sem valor valido. Com 4 pontos
    # e maximo=2, os dois None caem um em cada balde e cada balde ainda tem
    # um vizinho valido -- a assercao nunca e' atingida, e o teste passaria
    # com a heranca ligada ou desligada. Sao 6 pontos e maximo=3 para o
    # buraco ocupar o balde do meio inteiro.
    pontos = [
        (0.0, 10.0), (1.0, 20.0), (2.0, None),
        (3.0, None), (4.0, 50.0), (5.0, 60.0),
    ]
    reduzidos = reamostrar(pontos, 3)
    assert [valor for _, valor in reduzidos] == [20.0, None, 60.0]


def test_reamostrar_nao_perde_o_ultimo_ponto():
    # `int(maximo * tamanho)` nao e' `len(pontos)`: a multiplicacao em ponto
    # flutuante deixa resto e `int` trunca. Com 15 pontos e maximo=11 o
    # ponto 14 sumia do resultado -- nem virava buraco, sumia. Medido: 3.520
    # combinacoes ate 3.000 x 50 perdiam o ultimo ponto, que em producao e'
    # a leitura MAIS RECENTE do periodo.
    pontos = [(float(i), float(i)) for i in range(15)]
    reduzidos = reamostrar(pontos, 11)
    assert reduzidos[-1][1] == 14.0


def test_reamostrar_zero_e_zero_e_nao_ausencia():
    # Um balde so de zeros tem pico ZERO, nao None. Se `max(validos) if
    # validos` virasse teste de falsy, o zero legitimo viraria buraco.
    pontos = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (3.0, 5.0)]
    reduzidos = reamostrar(pontos, 2)
    assert reduzidos[0][1] == 0.0
    assert reduzidos[0][1] is not None


def test_reamostrar_abaixo_do_maximo_devolve_igual():
    pontos = [(0.0, 1.0), (1.0, 2.0)]
    assert reamostrar(pontos, 100) == pontos


def test_marcar_buracos_insere_none_onde_a_serie_salta():
    # Minuto sem nenhuma amostra nao vira linha zerada em `amostras_1min`:
    # ele nao existe. Sem isto, o grafico liga os dois lados do vao com uma
    # reta e inventa dado que ninguem mediu. Visto na tela em 06/09/2026,
    # num vao real de 3 minutos.
    pontos = [(0.0, 10.0), (60.0, 20.0), (300.0, 30.0)]
    assert marcar_buracos(pontos, 60.0) == [
        (0.0, 10.0), (60.0, 20.0), (120.0, None), (300.0, 30.0)
    ]


def test_marcar_buracos_nao_reage_a_jitter_do_coletor():
    # Um passo e meio e' atraso do coletor, nao ausencia de dado.
    pontos = [(0.0, 10.0), (90.0, 20.0)]
    assert marcar_buracos(pontos, 60.0) == pontos


def test_marcar_buracos_com_menos_de_dois_pontos():
    assert marcar_buracos([], 60.0) == []
    assert marcar_buracos([(0.0, 1.0)], 60.0) == [(0.0, 1.0)]


def test_o_buraco_sobrevive_a_reducao(conexao):
    """O teste que faltava, e sem o qual o defeito nao aparece.

    Marcar buracos ANTES de reduzir nao funciona: o unico `None` do vao cai
    num balde com vizinhos validos e o `max(validos)` o engole. Com a serie
    abaixo de MAXIMO_PONTOS o `reamostrar` nem reduz, entao o defeito fica
    invisivel -- foi o que aconteceu na conferencia visual de 06/09/2026,
    com o banco tendo so 12 h de historia. Este teste forca a reducao.
    """
    base = 1_000_000_020.0
    # 3.000 minutos, bem acima de MAXIMO_PONTOS, com um vao de 5 horas.
    for indice in range(3000):
        minuto = base + indice * 60.0
        if 1000 <= indice < 1300:
            continue  # o vao: 300 minutos sem NENHUMA linha na tabela
        banco.gravar_minuto(conexao, minuto, {"cpu_uso_pico": 50.0})
    modelo = ModeloHistorico(conexao, relogio=lambda: base + 3000 * 60.0)
    modelo.carregar(30 * 86400)
    serie = modelo.series()["cpu_uso"]
    assert len(serie) <= MAXIMO_PONTOS + 10
    assert any(valor is None for _, valor in serie), (
        "o vao de 5 horas sumiu depois da reducao"
    )


def test_reducao_sem_vao_nao_gera_buraco_falso(conexao):
    """A outra metade da protecao, e sem ela o `fator` some sem ninguem ver.

    Medido: trocando `passo * fator` por `passo` cru, os 16 testes deste
    arquivo continuavam VERDES -- inclusive o de cima. E em producao, numa
    serie densa e SEM vao nenhum, a partir de ~5.000 minutos o limite fixo
    fica menor que o espaco normal entre representantes de balde e quase
    todo ponto vira buraco: 1.999 de 2.000 marcados `None`, o grafico
    inteiro apagado. Mentir dizendo que nao ha dado e' tao grave quanto
    mentir ligando os dois lados de um vao.
    """
    base = 1_000_000_020.0
    for indice in range(10_000):
        banco.gravar_minuto(conexao, base + indice * 60.0, {"cpu_uso_pico": 50.0})
    modelo = ModeloHistorico(conexao, relogio=lambda: base + 10_000 * 60.0)
    modelo.carregar(30 * 86400)
    serie = modelo.series()["cpu_uso"]
    assert serie
    assert not any(valor is None for _, valor in serie), (
        "buraco inventado numa serie continua"
    )


def test_carrega_do_bruto_em_periodo_curto(conexao):
    agora = 1_000_000_000.0
    for segundo in range(0, 300, 5):
        banco.gravar(conexao, agora - 300 + segundo, {"cpu_uso": 40.0})
    modelo = ModeloHistorico(conexao, relogio=lambda: agora)
    modelo.carregar(6 * 3600)
    assert modelo.resolucao_atual == "5s"
    assert modelo.series()["cpu_uso"]


def test_carrega_do_resumo_em_periodo_longo(conexao):
    agora = 1_000_000_000.0
    for indice in range(120):
        banco.gravar_minuto(
            conexao, int(agora) - 120 * 60 + indice * 60,
            {"cpu_uso_media": 30.0, "cpu_uso_pico": 80.0},
        )
    modelo = ModeloHistorico(conexao, relogio=lambda: agora)
    modelo.carregar(7 * 86400)
    assert modelo.resolucao_atual == "1min"
    # O grafico mostra o PICO: e' o que revela throttling.
    # `if valor is not None`, nunca `if valor`: um zero legitimo seria
    # descartado da lista antes da checagem, e o teste passaria a mentir.
    assert 80.0 in [
        valor for _, valor in modelo.series()["cpu_uso"] if valor is not None
    ]


def test_periodo_longo_le_so_as_colunas_de_pico(conexao, monkeypatch):
    # Task 8 das correcoes da auditoria (3-gui I4): `ler_minutos` desescala
    # as 36 colunas e o grafico usa 4 -- 85% do tempo de 30 dias. O periodo
    # longo tem de passar pela leitura so' dos picos, e nunca pela completa.
    agora = 1_000_000_020.0
    banco.gravar_minuto(conexao, int(agora) - 120, {"cpu_uso_pico": 80.0, "gpu_temp_pico": 0.0})

    def proibido(*args, **kwargs):
        raise AssertionError("ler_minutos completo no Historico")

    monkeypatch.setattr(banco, "ler_minutos", proibido)
    modelo = ModeloHistorico(conexao, relogio=lambda: agora)
    modelo.carregar(30 * 86400)
    series = modelo.series()
    assert series["cpu_uso"] == [(int(agora) - 120, 80.0)]
    assert series["gpu_temp"] == [(int(agora) - 120, 0.0)]
    assert series["cpu_temp"] == [(int(agora) - 120, None)]


def test_periodo_sem_dado_devolve_series_vazias(conexao):
    modelo = ModeloHistorico(conexao, relogio=lambda: 1_000_000_000.0)
    modelo.carregar(86400)
    assert modelo.series()["cpu_uso"] == []
    assert modelo.pontos == 0


def test_series_trazem_as_quatro_curvas(conexao):
    modelo = ModeloHistorico(conexao, relogio=lambda: 1_000_000_000.0)
    modelo.carregar(86400)
    assert set(modelo.series()) == {"cpu_uso", "cpu_temp", "gpu_uso", "gpu_temp"}


def test_trecho_do_ponto_vai_ate_o_proximo_ponto_desenhado():
    # O balde real, e nao `instante + janela_s`: `janela_s` e' media global e
    # pode superestimar o balde em ate ~40% (divida de 12/09/2026).
    instantes = [100.0, 111.0, 121.0]
    assert trecho_do_ponto(instantes, 0, 10.8) == (100.0, 111.0)
    assert trecho_do_ponto(instantes, 1, 10.8) == (111.0, 121.0)


def test_trecho_do_ultimo_ponto_usa_a_janela():
    instantes = [100.0, 111.0, 121.0]
    assert trecho_do_ponto(instantes, 2, 10.8) == (121.0, pytest.approx(131.8))


def test_trecho_do_ponto_pula_o_marcador_de_buraco():
    # O marcador de `marcar_buracos` fica DENTRO do balde do ponto anterior
    # quando o balde atravessa um vao (achado 1 da revisao do ramo): o balde
    # termina no proximo ponto REAL, nao no marcador.
    instantes = [0.0, 300.0, 600.0, 36000.0]
    assert trecho_do_ponto(instantes, 1, 300.0, {600.0}) == (300.0, 36000.0)


def test_trecho_do_ponto_so_com_marcadores_depois_usa_a_janela():
    # Nao acontece na pratica (o marcador sempre tem um ponto real depois),
    # mas a regra fica definida: sem ponto real adiante, `janela_s`.
    instantes = [0.0, 300.0, 600.0]
    assert trecho_do_ponto(instantes, 1, 50.0, {600.0}) == (300.0, 350.0)


def test_balde_que_atravessa_o_vao_inclui_as_linhas_depois_dele(conexao):
    """Achado 1 da revisao do ramo, no modelo com banco de verdade.

    `reamostrar` corta baldes por POSICAO na lista, entao um balde pode ter
    linhas dos dois lados de um desligamento. O marcador cai em `primeiro
    instante do balde + passo * fator`, DENTRO dele; se o trecho do ponto
    parasse no marcador, as linhas depois do vao -- em geral o pico do boot,
    que e' o que o grafico desenhou -- ficariam fora do painel.

    3.001 linhas de 5 s (acima de MAXIMO_PONTOS, senao nao ha reducao e
    nenhum balde atravessa nada), com um vao de 1 h depois da posicao 1000.
    """
    agora = 1_000_000_020.0 + 6 * 3600 - 60
    antes_do_vao = 1001
    total = 3001
    inicio = agora - (total * 5.0 + 3600.0)
    instantes = []
    for posicao in range(total):
        vao = 3600.0 if posicao >= antes_do_vao else 0.0
        instantes.append(inicio + posicao * 5.0 + vao)
    for posicao, instante in enumerate(instantes):
        # O pico logo depois do vao, como o boot faz.
        valor = 90.0 if posicao == antes_do_vao else 10.0
        banco.gravar(conexao, instante, {"cpu_uso": valor})
    modelo = ModeloHistorico(conexao, relogio=lambda: agora)
    modelo.carregar(6 * 3600)
    assert modelo.resolucao_atual == "5s"

    # Os baldes, calculados aqui e nao pelo `reamostrar`: posicoes
    # `[int(k * tamanho), int((k + 1) * tamanho))`.
    tamanho = total / MAXIMO_PONTOS
    ultimo_antes = antes_do_vao - 1
    balde = next(
        k for k in range(MAXIMO_PONTOS)
        if int(k * tamanho) <= ultimo_antes < int((k + 1) * tamanho)
    )
    comeco, fim = int(balde * tamanho), int((balde + 1) * tamanho)
    # Pre-condicao: o balde atravessa o vao. Sem isto o teste nao prova nada.
    assert comeco <= ultimo_antes and fim - 1 >= antes_do_vao
    marcador = instantes[comeco] + 5.0 * tamanho
    # Contagem E valor: so o marcador do vao, nenhum outro.
    assert len(modelo.marcadores) == 1
    assert next(iter(modelo.marcadores)) == pytest.approx(marcador)

    desenhados = [instante for instante, _ in modelo.series()["cpu_uso"]]
    indice = desenhados.index(instantes[comeco])
    desde, ate = trecho_do_ponto(
        desenhados, indice, modelo.janela_s, modelo.marcadores
    )
    depois_do_vao = instantes[antes_do_vao:fim]
    assert len(depois_do_vao) >= 1
    assert all(desde <= instante < ate for instante in depois_do_vao)
    # E o trecho termina onde o proximo balde comeca -- nao engole o vizinho.
    assert ate == instantes[fim]


def test_serie_sem_vao_nao_tem_marcadores(conexao):
    agora = 1_000_000_020.0
    for segundo in range(0, 300, 5):
        banco.gravar(conexao, agora - 300 + segundo, {"cpu_uso": 40.0})
    modelo = ModeloHistorico(conexao, relogio=lambda: agora)
    assert modelo.marcadores == set()
    modelo.carregar(6 * 3600)
    assert modelo.marcadores == set()


def test_processos_entre_le_do_banco(conexao):
    base = 1_000_000_020.0
    banco.gravar_processos(conexao, base, {"cpu": [("a", 10.0)], "memoria": None, "gpu": None})
    modelo = ModeloHistorico(conexao)
    resumo = modelo.processos_entre(base, base + 5)
    assert resumo["leituras"] == 1
    assert resumo["cpu"] == [("a", pytest.approx(10.0))]


def test_processos_entre_mostra_tres_por_metrica(conexao):
    base = 1_000_000_020.0
    banco.gravar_processos(conexao, base, {
        "cpu": [("a", 4.0), ("b", 3.0), ("c", 2.0), ("d", 1.0)],
        "memoria": None, "gpu": None,
    })
    resumo = ModeloHistorico(conexao).processos_entre(base, base + 5)
    assert len(resumo["cpu"]) == 3
