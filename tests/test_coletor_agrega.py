import pytest

from mypc_monitor import agregacao, banco
from mypc_monitor.coletor import AGREGA_A_CADA_S, Coletor


class MaquinaFalsa:
    def ler(self):
        return {"cpu_uso": 40.0}


def sensores_ok(_url=None):
    return {"cpu_temp": 62.0}, ""


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def montar(conexao, relogio):
    return Coletor(conexao, ler_sensores=sensores_ok,
                   leitor_maquina=MaquinaFalsa(), relogio=relogio,
                   avisar=lambda _: None)


# O timestamp-base TEM de ser inicio de minuto. `1_000_000_000 % 60 == 40`:
# usando-o, as 12 amostras de um "minuto" cairiam em DOIS minutos e os testes
# falhariam por desalinhamento, nao pelo que se propoem a verificar.
MINUTO = 1_000_000_020  # % 60 == 0


def test_resume_minutos_fechados(conexao):
    for segundo in range(0, 60, 5):
        banco.gravar(conexao, MINUTO + segundo, {"cpu_uso": 50.0})
    # Agora estamos no minuto SEGUINTE: o de MINUTO ja fechou.
    coletor = montar(conexao, lambda: MINUTO + 90.0)
    coletor._talvez_agregar(MINUTO + 90.0)

    minutos = banco.ler_minutos(conexao, 0, 2_000_000_000)
    assert [m["minuto"] for m in minutos] == [MINUTO]
    assert minutos[0]["cpu_uso_media"] == pytest.approx(50.0)


def test_nao_resume_o_minuto_em_curso(conexao):
    # O minuto atual ainda esta recebendo amostras: resumir agora daria uma
    # media parcial que nunca seria corrigida, porque o agregador nao volta.
    banco.gravar(conexao, MINUTO + 10, {"cpu_uso": 50.0})
    coletor = montar(conexao, lambda: MINUTO + 30.0)
    coletor._talvez_agregar(MINUTO + 30.0)
    assert banco.ler_minutos(conexao, 0, 2_000_000_000) == []


def test_nao_reprocessa_minuto_ja_resumido(conexao):
    for segundo in range(0, 60, 5):
        banco.gravar(conexao, MINUTO + segundo, {"cpu_uso": 50.0})
    coletor = montar(conexao, lambda: MINUTO + 90.0)
    coletor._talvez_agregar(MINUTO + 90.0)

    # A segunda chamada precisa passar da trava de hora em hora, senao o
    # teste passaria por causa DELA e nao do nao-reprocessamento.
    banco.gravar(conexao, MINUTO, {"cpu_uso": 99.0})
    coletor._talvez_agregar(MINUTO + 90.0 + AGREGA_A_CADA_S + 10)
    minutos = banco.ler_minutos(conexao, 0, 2_000_000_000)
    assert minutos[0]["cpu_uso_media"] == pytest.approx(50.0)


def test_agrega_so_de_hora_em_hora(conexao):
    chamadas = []
    coletor = montar(conexao, lambda: 1_000_000_000.0)
    coletor._agregar = lambda agora: chamadas.append(agora)

    coletor._talvez_agregar(1_000_000_000.0)
    coletor._talvez_agregar(1_000_000_060.0)
    assert len(chamadas) == 1

    coletor._talvez_agregar(1_000_003_700.0)
    assert len(chamadas) == 2


def test_agregacao_atrasada_e_feita_em_lotes(conexao):
    # Se a agregacao falhar por dias enquanto a coleta continua, a primeira
    # execucao boa nao pode puxar tudo de uma vez dentro do laco de 5 s.
    from mypc_monitor.coletor import MAXIMO_MINUTOS_POR_VEZ

    banco.gravar_minuto(conexao, MINUTO, {"cpu_uso_media": 1.0})
    atraso = (MAXIMO_MINUTOS_POR_VEZ + 100) * 60
    for passo in range(0, atraso, 60):
        banco.gravar(conexao, MINUTO + 60 + passo, {"cpu_uso": 50.0})

    coletor = montar(conexao, lambda: MINUTO + atraso + 120.0)
    coletor._talvez_agregar(MINUTO + atraso + 120.0)

    resumidos = banco.ler_minutos(conexao, 0, 2_000_000_000)
    # Exatamente o teto, mais o minuto que ja existia. `<= teto + 1` e `> 1`
    # passariam com um teto de 2: o par nao provava que o lote e' do tamanho
    # anunciado, so que ficou entre 2 e o teto.
    assert len(resumidos) == MAXIMO_MINUTOS_POR_VEZ + 1


def test_agregacao_atravessa_vao_maior_que_o_teto(conexao):
    # O defeito critico da revisao do ramo: com a janela ancorada em
    # `ultimo_minuto_resumido + 60` e limitada a 24 h, um vao maior que o teto
    # faz a janela cair INTEIRA dentro do vao -- nada e' lido, o ultimo minuto
    # nao avanca, e a proxima execucao repete a mesma janela. Para sempre.
    #
    # A primeira agregacao e' o que ancora `ultimo_minuto_resumido`. Sem ela o
    # `ultimo` seria None, o teto nem se aplicaria, e o defeito nao apareceria
    # -- foi assim que ele passou pela revisao da Tarefa 3.
    for segundo in range(0, 10 * 60, 5):
        banco.gravar(conexao, MINUTO + segundo, {"cpu_uso": 50.0})
    coletor = montar(conexao, lambda: MINUTO + 11 * 60.0)
    coletor._agregar(MINUTO + 11 * 60.0)
    assert banco.ultimo_minuto_resumido(conexao) == MINUTO + 9 * 60

    vao = 3 * 86400
    for segundo in range(0, 10 * 60, 5):
        banco.gravar(conexao, MINUTO + vao + segundo, {"cpu_uso": 70.0})

    agora = MINUTO + vao + 11 * 60.0
    for _ in range(6):
        coletor._agregar(agora)

    # Atravessou o vao: o ultimo minuto resumido esta do outro lado.
    assert banco.ultimo_minuto_resumido(conexao) == MINUTO + vao + 9 * 60


def test_primeira_passada_com_1min_vazia_respeita_o_teto(conexao):
    # Com `amostras_1min` vazia o teto nao se aplicava, e `ler_intervalo(0,
    # agora)` puxava a tabela bruta INTEIRA para a memoria dentro do laco de
    # 5 s.
    from mypc_monitor.coletor import MAXIMO_MINUTOS_POR_VEZ

    minutos_de_bruto = MAXIMO_MINUTOS_POR_VEZ + 100
    for passo in range(minutos_de_bruto):
        banco.gravar(conexao, MINUTO + passo * 60, {"cpu_uso": 50.0})

    agora = MINUTO + minutos_de_bruto * 60 + 120.0
    coletor = montar(conexao, lambda: agora)
    coletor._agregar(agora)

    resumidos = banco.ler_minutos(conexao, 0, 2_000_000_000)
    assert len(resumidos) == MAXIMO_MINUTOS_POR_VEZ


def test_falha_ao_agregar_nao_derruba_a_amostra(conexao):
    avisos = []
    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(),
                      relogio=lambda: 1_000_000_000.0, avisar=avisos.append)

    def explodir(_agora):
        raise RuntimeError("agregacao quebrou")

    coletor._agregar = explodir
    assert coletor.uma_amostra() is True
    assert any("agrega" in aviso for aviso in avisos)


def test_amostra_no_ultimo_segundo_do_lote_entra_no_minuto(conexao):
    # Fase real do laco: as amostras nao caem em :00, :05 ... -- caem em
    # :04,3, :09,3 ... :59,3. O teto do lote era `limite - 1`, como se o
    # timestamp fosse inteiro, e a amostra das :59,3 ficava de fora do
    # minuto PARA SEMPRE (a passada seguinte comeca no minuto seguinte).
    # Medido no banco real: 13/09 10:39 com pico 52,0% no bruto e 33,4% em
    # amostras_1min. O pico aqui esta justamente no segundo 59,3.
    instantes = [MINUTO + 4.3 + 5 * passo for passo in range(12)]
    assert instantes[-1] == pytest.approx(MINUTO + 59.3)
    for instante in instantes[:-1]:
        banco.gravar(conexao, instante, {"cpu_uso": 30.0})
    banco.gravar(conexao, instantes[-1], {"cpu_uso": 52.0})

    coletor = montar(conexao, lambda: MINUTO + 90.0)
    coletor._talvez_agregar(MINUTO + 90.0)

    minutos = banco.ler_minutos(conexao, 0, 2_000_000_000)
    assert [m["minuto"] for m in minutos] == [MINUTO]
    assert minutos[0]["cpu_uso_pico"] == pytest.approx(52.0)
    # Valor gravado em INTEGER escalado (regra 5): uma casa decimal.
    assert minutos[0]["cpu_uso_media"] == pytest.approx(
        (30.0 * 11 + 52.0) / 12, abs=0.05
    )
