import time

import pytest

pytest.importorskip("PyQt6")

import pyqtgraph as pg  # noqa: E402
from PyQt6.QtCore import QEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import historico  # noqa: E402
from mypc_monitor.gui.historico import AbaHistorico  # noqa: E402
from mypc_monitor.gui.modelo_historico import PERIODOS  # noqa: E402


# Base ALINHADA AO MINUTO: `1_000_000_000 % 60 == 40`, e um instante que nao
# comeca em segundo zero faria o teste de formato comparar coisas diferentes.
# O esperado e' montado com o mesmo `strftime` do codigo, nunca com string
# escrita a mao -- a suite roda em qualquer fuso.
BASE = 1_000_000_020.0


class ModeloFalso:
    def __init__(self):
        self.carregou = []
        self.resolucao_atual = "5s"
        self.pontos = 3
        # 5.0 == o passo cru de "5s": nao dispara o modo intervalo. Os sete
        # testes de cursor que ja existiam foram escritos antes da emenda de
        # 12/09/2026 e provam o formato SEM reducao -- um `janela_s` que
        # disparasse o modo intervalo mudaria o que eles provam.
        self.janela_s = 5.0
        self.consultas_processos = []
        self.processos = {
            "leituras": 2,
            "cpu": [("chrome", 12.0)],
            "memoria": [("claude", 2100.0)],
            "gpu": None,
        }
        self.erro_processos = None
        self.marcadores = set()

    def carregar(self, duracao_s):
        self.carregou.append(duracao_s)

    def series(self):
        return {
            "cpu_uso": [(0.0, 10.0), (1.0, None), (2.0, 30.0)],
            "cpu_temp": [(0.0, 60.0), (1.0, 61.0), (2.0, 62.0)],
            "gpu_uso": [],
            "gpu_temp": [],
        }

    def processos_entre(self, desde, ate):
        self.consultas_processos.append((desde, ate))
        if self.erro_processos is not None:
            raise self.erro_processos
        return self.processos


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_comeca_no_primeiro_periodo(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    assert aba.periodo_atual == PERIODOS[0][1]


def test_atualizar_pede_o_periodo_atual(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.atualizar()
    assert modelo.carregou[-1] == aba.periodo_atual


def test_trocar_periodo_recarrega(aplicacao):
    modelo = ModeloFalso()
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.trocar_periodo(PERIODOS[2][1])
    assert aba.periodo_atual == PERIODOS[2][1]
    assert modelo.carregou[-1] == PERIODOS[2][1]


def test_rodape_mostra_resolucao_e_pontos(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    rodape = aba.texto_rodape()
    assert "5s" in rodape
    assert "3" in rodape


def test_periodo_sem_dado_avisa(aplicacao):
    modelo = ModeloFalso()
    modelo.pontos = 0
    modelo.series = lambda: {c: [] for c in ("cpu_uso", "cpu_temp", "gpu_uso", "gpu_temp")}
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.atualizar()
    assert "sem dado" in aba.texto_rodape().lower()


def test_buraco_vira_nan_na_curva(aplicacao):
    # connect="finite" so interrompe a linha se o valor for NaN, nao None.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    valores = aba.valores_desenhados("cpu_uso")
    assert any(valor != valor for valor in valores)  # NaN != NaN


def test_eixo_de_baixo_mostra_data_e_hora(aplicacao):
    # Sem isto o eixo X mostra o epoch cru -- "1.78865e+09" de ponta a
    # ponta, ilegivel justamente na aba cujo assunto e' QUANDO as coisas
    # aconteceram. Visto na tela nas quatro capturas da primeira rodada.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    eixo = aba._plot.getAxis("bottom")
    assert isinstance(eixo, pg.DateAxisItem)


def test_indice_de_lista_vazia_e_ausente():
    assert historico.indice_mais_proximo([], 5.0) is None


def test_indice_de_um_ponto_so():
    assert historico.indice_mais_proximo([1000.0], 5.0) == 0


def test_indice_com_acerto_exato():
    assert historico.indice_mais_proximo([1000.0, 1005.0, 1010.0], 1005.0) == 1


def test_indice_empatado_fica_com_o_primeiro():
    # "A que der" faria a linha piscar entre dois pontos com o mouse parado.
    assert historico.indice_mais_proximo([1000.0, 1005.0, 1010.0], 1002.5) == 0
    assert historico.indice_mais_proximo([1000.0, 1005.0, 1010.0], 1002.6) == 1


def test_indice_antes_do_primeiro_gruda_no_primeiro():
    assert historico.indice_mais_proximo([1000.0, 1005.0, 1010.0], 0.0) == 0


def test_indice_depois_do_ultimo_gruda_no_ultimo():
    assert historico.indice_mais_proximo([1000.0, 1005.0, 1010.0], 99999.0) == 2


def test_texto_do_ponto_mostra_os_quatro_valores():
    valores = {"cpu_uso": 34.0, "cpu_temp": 61.0,
               "gpu_uso": 12.0, "gpu_temp": 38.0}
    texto = historico.texto_do_ponto(BASE, valores, "1min")
    assert "CPU 34% · 61°C" in texto
    assert "GPU 12% · 38°C" in texto


def test_texto_do_ponto_com_buraco_mostra_traco():
    # Buraco desenhado chega como NaN; curva mais curta chega como None. Os
    # dois sao ausencia, e ausencia nao vira numero.
    valores = {"cpu_uso": float("nan"), "cpu_temp": None,
               "gpu_uso": 12.0, "gpu_temp": 38.0}
    texto = historico.texto_do_ponto(BASE, valores, "1min")
    assert f"CPU {historico.TRACO} · {historico.TRACO}" in texto


def test_texto_do_ponto_com_zero_mostra_zero():
    # A regra numero um do projeto, na direcao que passa despercebida: um
    # sensor que leu 0% e' um FATO medido, e virar `—` apagaria esse fato.
    valores = {"cpu_uso": 0.0, "cpu_temp": 0.0,
               "gpu_uso": 0.0, "gpu_temp": 0.0}
    texto = historico.texto_do_ponto(BASE, valores, "1min")
    assert "CPU 0% · 0°C" in texto
    assert historico.TRACO not in texto


def test_instante_mostra_segundos_na_resolucao_de_5s():
    # `07:12` numa serie de 5 s esconderia doze amostras atras do mesmo
    # rotulo, e o usuario nao teria como saber em qual a linha esta.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE + 35, valores, "5s")
    esperado = time.strftime("%d/%m %H:%M:%S", time.localtime(BASE + 35))
    assert texto.startswith(esperado)


def test_instante_para_no_minuto_na_resolucao_de_1min():
    # O contrario: `07:12:00` prometeria precisao que o resumo nao tem.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE, valores, "1min")
    esperado = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    assert texto.startswith(esperado)
    # Contar os dois-pontos, e nao procurar a string dos segundos: `BASE`
    # cai num segundo zero, entao "00" pode aparecer na HORA ou no MINUTO e
    # o teste falharia por acaso, dependendo do fuso de quem roda.
    hora = texto.split()[1]
    assert hora.count(":") == 1, hora


def test_texto_do_ponto_com_janela_none_preserva_formato_antigo():
    # A emenda de 12/09/2026 acrescenta o quarto parametro, mas quem chama
    # com tres argumentos (todo o codigo escrito antes da emenda, e o
    # ModeloFalso deste arquivo) nao pode ver o formato mudar.
    valores = {c: 1.0 for c in historico.CORES}
    com_none_explicito = historico.texto_do_ponto(BASE, valores, "1min", None)
    sem_o_parametro = historico.texto_do_ponto(BASE, valores, "1min")
    assert com_none_explicito == sem_o_parametro
    assert "pico" not in com_none_explicito


def test_texto_do_ponto_5s_sem_reducao_nao_marca_pico():
    # Linha 1 da tabela da emenda: amostra crua, nada muda.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE + 35, valores, "5s", janela_s=5.0)
    esperado_instante = time.strftime("%d/%m %H:%M:%S", time.localtime(BASE + 35))
    assert texto.startswith(f"{esperado_instante}   ")
    assert "pico" not in texto
    assert "–" not in texto


def test_texto_do_ponto_5s_reduzida_vira_intervalo_com_pico():
    # Linha 2: janela_s (10 s) maior que o passo cru (5 s) -- o instante
    # exato deixou de ser verdade, e o rodape precisa dizer isso.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE + 35, valores, "5s", janela_s=10.0)
    inicio = time.strftime("%d/%m %H:%M:%S", time.localtime(BASE + 35))
    fim = time.strftime("%H:%M:%S", time.localtime(BASE + 35 + 10.0))
    assert texto.startswith(f"{inicio}–{fim} · pico   ")
    # O fim mostra so a hora -- nao repete a data.
    assert texto.split("–")[1].split(" ")[0] == fim


def test_texto_do_ponto_1min_sem_reducao_marca_pico():
    # Linha 3: mesmo sem reducao, o valor JA e' o pico do minuto (o modelo
    # le as colunas `_pico`), entao o rodape marca `pico` mesmo assim.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE, valores, "1min", janela_s=60.0)
    esperado_instante = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    assert texto.startswith(f"{esperado_instante} · pico   ")
    assert "–" not in texto


def test_texto_do_ponto_1min_reduzida_vira_intervalo_com_pico():
    # Linha 4: reducao em cima do resumo por minuto -- intervalo E pico.
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(BASE, valores, "1min", janela_s=180.0)
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    fim = time.strftime("%H:%M", time.localtime(BASE + 180.0))
    assert texto.startswith(f"{inicio}–{fim} · pico   ")
    assert texto.split("–")[1].split(" ")[0] == fim


def test_cursor_mostra_os_valores_do_ponto(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    rodape = aba.texto_rodape()
    assert "30%" in rodape    # cpu_uso no indice 2
    assert "62°C" in rodape   # cpu_temp no indice 2


def test_cursor_gruda_no_ponto_real(aplicacao):
    # 1.9 nao e' um instante que existe. A linha vai para 2.0, que existe.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(1.9)
    assert aba.linha_visivel()
    assert aba.posicao_da_linha() == 2.0


def test_cursor_sobre_buraco_mostra_traco(aplicacao):
    # O indice 1 de cpu_uso e' None no ModeloFalso, e vira NaN ao desenhar.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(1.0)
    assert f"CPU {historico.TRACO}" in aba.texto_rodape()


def test_curva_mais_curta_vira_traco(aplicacao):
    # `gpu_uso` e `gpu_temp` do ModeloFalso sao listas vazias. Indexar as
    # quatro com o mesmo indice nao pode estourar -- e a coluna de tracos
    # deixa a divergencia VISIVEL, em vez de silenciosa.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(0.0)
    assert f"GPU {historico.TRACO} · {historico.TRACO}" in aba.texto_rodape()


def test_mover_cursor_para_usa_o_trecho_do_ponto_no_rodape(aplicacao):
    # CORRECAO DE TESTE (auditoria 3-gui I1, 23/10/2026). Este teste se
    # chamava `test_mover_cursor_para_repassa_a_janela_s_do_modelo` e cobrava
    # o comportamento ERRADO: que o rodape montasse o fim do ponto como
    # `instante + janela_s`. Ele so' conferia "pico" e "–" no ultimo ponto
    # (2.0), onde as duas contas coincidem, entao nunca distinguiria. O fim
    # certo e' o de `trecho_do_ponto` -- o proximo ponto REAL --, o mesmo
    # que o painel de processos usa logo abaixo. Agora o cursor vai ao
    # ponto 0.0, cujo trecho termina em 1.0 e NAO em 0.0 + 180.
    modelo = ModeloFalso()
    modelo.resolucao_atual = "1min"
    modelo.janela_s = 180.0  # reducao: pico + intervalo
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.atualizar()
    aba.mover_cursor_para(0.0)
    rodape = aba.texto_rodape()
    assert "pico" in rodape
    fim_certo = time.strftime("%H:%M", time.localtime(1.0))
    fim_errado = time.strftime("%H:%M", time.localtime(0.0 + 180.0))
    assert fim_certo != fim_errado
    assert f"–{fim_certo} · pico" in rodape
    assert f"–{fim_errado} · pico" not in rodape


def test_sair_do_grafico_volta_ao_rodape_de_resolucao(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    aba.sair_do_grafico()
    assert not aba.linha_visivel()
    assert "5s" in aba.texto_rodape()
    assert "3 pontos" in aba.texto_rodape()


def test_serie_vazia_nao_quebra_o_cursor(aplicacao):
    modelo = ModeloFalso()
    modelo.pontos = 0
    modelo.series = lambda: {c: [] for c in historico.CORES}
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    assert not aba.linha_visivel()
    assert "sem dado" in aba.texto_rodape().lower()


def test_trocar_periodo_esconde_a_linha(aplicacao):
    # Sem isto a linha ficaria sobre um instante do periodo ANTIGO, e o
    # rodape mostraria valores que ja nao estao na tela.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    aba.trocar_periodo(PERIODOS[2][1])
    assert not aba.linha_visivel()
    assert "5s" in aba.texto_rodape()


class ModeloQueFalha(ModeloFalso):
    """Simula uma leitura de banco que estoura -- achado 2 da revisao final:
    `atualizar` guardava o erro no rodape mas retornava ANTES de esconder a
    linha, deixando a serie do periodo ANTERIOR visivel e vulneravel a ser
    sobrescrita pelo proximo movimento do mouse."""

    def carregar(self, duracao_s):
        self.carregou.append(duracao_s)
        raise RuntimeError("banco indisponivel")


def test_falha_de_leitura_mostra_o_erro_no_rodape(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloQueFalha())
    aba.atualizar()
    assert "falha ao ler o histórico" in aba.texto_rodape()


def test_falha_de_leitura_esconde_a_linha(aplicacao):
    # Antes da correcao, uma leitura boa seguida de falha deixava a linha
    # visivel sobre um instante do periodo ANTERIOR.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    assert aba.linha_visivel()

    aba._modelo = ModeloQueFalha()
    aba.atualizar()
    assert not aba.linha_visivel()


def test_mover_mouse_depois_da_falha_nao_apaga_o_aviso(aplicacao):
    # `sigMouseMoved` dispara a cada pixel. Sem a correcao, o proximo
    # `mover_cursor_para` sobrescrevia o aviso de erro com o texto de
    # resolucao (ou pior, com valores da serie velha).
    aba = AbaHistorico(conexao=None, modelo=ModeloQueFalha())
    aba.atualizar()
    aba.mover_cursor_para(0.0)
    assert "falha ao ler o histórico" in aba.texto_rodape()

    aba.sair_do_grafico()
    assert "falha ao ler o histórico" in aba.texto_rodape()


def test_leitura_boa_depois_da_falha_limpa_o_aviso(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloQueFalha())
    aba.atualizar()
    assert "falha ao ler o histórico" in aba.texto_rodape()

    aba._modelo = ModeloFalso()
    aba.atualizar()
    rodape = aba.texto_rodape()
    assert "falha ao ler o histórico" not in rodape
    assert "5s" in rodape


def test_linha_nao_entra_no_enquadramento_automatico(aplicacao):
    # `ignoreBounds=True` no addItem da linha: sem isto, a linha entra na
    # lista `vb.addedItems` do pyqtgraph, e e' exatamente essa lista que o
    # auto-range percorre para calcular o enquadramento. O efeito real e' no
    # eixo Y: medido, `InfiniteLine.dataBounds(0)` (eixo X) e' `None` -- em X
    # a linha nao tem limite --, mas `dataBounds(1)` (eixo Y) devolve
    # `(0, 0)`, e o enquadramento passaria a ser obrigado a incluir o zero.
    # Um teste com `viewRange()` antes/depois de `mover_cursor_para` NAO pega
    # essa regressao: o `InfiniteLine` fica gridado a instantes que ja estao
    # dentro do intervalo desenhado, entao o enquadramento em X nao muda
    # mesmo sem o `ignoreBounds` (medido). A lista `addedItems` e' o unico
    # jeito de flagrar a falta do parametro -- ela e' povoada no exato
    # instante do `addItem`, antes de qualquer movimento de mouse.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    vb = aba._plot.getPlotItem().vb
    assert aba._linha not in vb.addedItems


def test_sair_do_grafico_pelo_evento_leave_de_verdade(aplicacao):
    # Todos os outros testes de saida chamam `sair_do_grafico()` direto --
    # nenhum passa por um QEvent de verdade. Um erro no tipo do evento
    # (`Enter` em vez de `Leave`) ou na comparacao `objeto is self._plot`
    # passaria despercebido, e a linha ficaria congelada no ultimo ponto
    # para sempre, que e' exatamente o bug que o `eventFilter` existe para
    # evitar.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(2.0)
    assert aba.linha_visivel()

    evento = QEvent(QEvent.Type.Leave)
    QApplication.sendEvent(aba._plot, evento)

    assert not aba.linha_visivel()
    assert "5s" in aba.texto_rodape()
    assert "3 pontos" in aba.texto_rodape()


def aba_com_cursor(modelo=None):
    modelo = modelo if modelo is not None else ModeloFalso()
    aba = AbaHistorico(conexao=None, modelo=modelo)
    aba.atualizar()
    return aba, modelo


def test_fora_do_grafico_o_painel_convida(aplicacao):
    aba, _ = aba_com_cursor()
    assert aba.texto_cabecalho_processos() == historico.CONVITE_PROCESSOS


def test_cursor_mostra_os_processos_do_trecho(aplicacao):
    aba, modelo = aba_com_cursor()
    aba.mover_cursor_para(0.1)
    # O ModeloFalso tem instantes 0, 1, 2: o ponto 0 vai ate o ponto 1.
    assert modelo.consultas_processos == [(0.0, 1.0)]
    assert "chrome" in aba.texto_processos()
    assert "claude" in aba.texto_processos()
    assert "não medido" in aba.texto_processos()
    assert "2 leituras" in aba.texto_cabecalho_processos()


def test_so_consulta_quando_o_indice_muda(aplicacao):
    # `sigMouseMoved` dispara a cada pixel.
    aba, modelo = aba_com_cursor()
    aba.mover_cursor_para(0.1)
    aba.mover_cursor_para(0.2)
    aba.mover_cursor_para(0.3)
    assert len(modelo.consultas_processos) == 1
    aba.mover_cursor_para(2.0)
    assert len(modelo.consultas_processos) == 2
    assert modelo.consultas_processos[-1] == (2.0, 2.0 + modelo.janela_s)


def test_sair_do_grafico_esquece_o_indice(aplicacao):
    aba, modelo = aba_com_cursor()
    aba.mover_cursor_para(0.1)
    aba.sair_do_grafico()
    assert aba.texto_cabecalho_processos() == historico.CONVITE_PROCESSOS
    assert set(aba.texto_processos().split(" | ")) == {""}
    aba.mover_cursor_para(0.1)
    assert len(modelo.consultas_processos) == 2


def test_trocar_de_periodo_esquece_o_indice(aplicacao):
    # O indice 0 do periodo novo e' OUTRO trecho -- nao pode reaproveitar o
    # resultado do periodo antigo.
    aba, modelo = aba_com_cursor()
    aba.mover_cursor_para(0.1)
    aba.trocar_periodo(PERIODOS[1][1])
    aba.mover_cursor_para(0.1)
    assert len(modelo.consultas_processos) == 2


def test_trecho_sem_leitura_diz_sem_registro(aplicacao):
    modelo = ModeloFalso()
    modelo.processos = {"leituras": 0, "cpu": None, "memoria": None, "gpu": None}
    aba, _ = aba_com_cursor(modelo)
    aba.mover_cursor_para(0.1)
    assert aba.texto_cabecalho_processos() == historico.SEM_REGISTRO_PROCESSOS
    assert set(aba.texto_processos().split(" | ")) == {""}


def test_falha_na_consulta_nao_derruba_o_cursor(aplicacao):
    modelo = ModeloFalso()
    modelo.erro_processos = RuntimeError("banco fechado")
    aba, _ = aba_com_cursor(modelo)
    aba.mover_cursor_para(0.1)
    assert aba.texto_cabecalho_processos() == "falha ao ler os processos -- banco fechado"
    assert aba.linha_visivel()
    assert "CPU" in aba.texto_rodape()


def test_cabecalho_de_processos_no_singular():
    texto = historico.texto_cabecalho_processos(BASE, BASE + 5, "5s", 1)
    assert texto.endswith("· 1 leitura")


def test_cabecalho_de_processos_mostra_o_trecho():
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    fim = time.strftime("%H:%M", time.localtime(BASE + 300))
    texto = historico.texto_cabecalho_processos(BASE, BASE + 300, "1min", 60)
    assert texto == f"processos · média {inicio}–{fim} · 60 leituras"


class ModeloComMarcador(ModeloFalso):
    """Um vao entre 300 e 36000, com o marcador de `marcar_buracos` em 600 --
    dentro do balde do ponto 300, como o modelo real faz."""

    def __init__(self):
        super().__init__()
        self.marcadores = {600.0}

    def series(self):
        linha = [(0.0, 10.0), (300.0, 20.0), (600.0, None), (36000.0, 90.0)]
        return {
            "cpu_uso": list(linha),
            "cpu_temp": [(t, None if v is None else 60.0) for t, v in linha],
            "gpu_uso": [],
            "gpu_temp": [],
        }


def test_ponto_antes_do_marcador_consulta_ate_o_proximo_ponto_real(aplicacao):
    aba, modelo = aba_com_cursor(ModeloComMarcador())
    aba.mover_cursor_para(300.0)
    assert modelo.consultas_processos == [(300.0, 36000.0)]


def test_cursor_sobre_o_marcador_nao_consulta_e_diz_sem_registro(aplicacao):
    aba, modelo = aba_com_cursor(ModeloComMarcador())
    aba.mover_cursor_para(600.0)
    assert modelo.consultas_processos == []
    assert aba.texto_cabecalho_processos() == historico.SEM_REGISTRO_PROCESSOS
    assert set(aba.texto_processos().split(" | ")) == {""}
    # O cursor continua valendo: a linha fica no marcador. CORRECAO DE TESTE
    # (auditoria 3-gui M4, 23/10/2026): esta linha cobrava os tracos do
    # buraco no rodape ("CPU — · —" com um intervalo e "pico"), que sugeriam
    # minutos de leitura onde nao ha nenhuma. Agora o rodape diz
    # "sem registro de ... a ..." ate o proximo ponto real.
    assert aba.linha_visivel()
    assert aba.texto_rodape().startswith("sem registro de ")
    assert historico.TRACO not in aba.texto_rodape()


def test_falha_de_leitura_esquece_os_marcadores(aplicacao):
    modelo = ModeloComMarcador()
    aba, _ = aba_com_cursor(modelo)
    modelo.carregar = lambda duracao_s: (_ for _ in ()).throw(RuntimeError("x"))
    aba.atualizar()
    assert aba._marcadores == set()


def test_cabecalho_de_processos_que_vira_o_dia_mostra_a_data_no_fim():
    # Depois do achado 1, um trecho que atravessa a noite e' comum: sem a
    # data no fim, "10/09 22:00–08:03" parece voltar no tempo.
    ate = BASE + 86400
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    fim = time.strftime("%d/%m %H:%M", time.localtime(ate))
    texto = historico.texto_cabecalho_processos(BASE, ate, "1min", 60)
    assert texto == f"processos · média {inicio}–{fim} · 60 leituras"


def test_cabecalho_de_processos_que_vira_o_dia_em_5s_mostra_segundos():
    ate = BASE + 86400
    inicio = time.strftime("%d/%m %H:%M:%S", time.localtime(BASE))
    fim = time.strftime("%d/%m %H:%M:%S", time.localtime(ate))
    texto = historico.texto_cabecalho_processos(BASE, ate, "5s", 2)
    assert texto == f"processos · média {inicio}–{fim} · 2 leituras"


# --- Auditoria 3-gui I1/M4/I5 (23/10/2026) -------------------------------

DIA = 86400.0


class ModeloComVaoReduzido(ModeloFalso):
    """Vista reduzida (1 min x fator 3) com um vao de dois dias: o ponto
    BASE+300 e' o ultimo balde antes do desligamento, o marcador cai DENTRO
    dele (BASE+600, como `marcar_buracos` faz) e o proximo ponto real so'
    vem dois dias depois. E' o caso de 19/10 19:12 -> 21/10 19:15 do banco
    real."""

    def __init__(self):
        super().__init__()
        self.resolucao_atual = "1min"
        self.janela_s = 180.0
        self.marcadores = {BASE + 600.0}

    def series(self):
        linha = [
            (BASE, 10.0), (BASE + 300.0, 20.0), (BASE + 600.0, None),
            (BASE + 2 * DIA, 90.0), (BASE + 2 * DIA + 180.0, 15.0),
        ]
        return {
            "cpu_uso": list(linha),
            "cpu_temp": [(t, None if v is None else 60.0) for t, v in linha],
            "gpu_uso": [],
            "gpu_temp": [],
        }


def test_rodape_do_ponto_antes_do_vao_vai_ate_o_proximo_ponto_real(aplicacao):
    # I1: o rodape dizia `instante + janela_s` (BASE+300 .. BASE+480) e o
    # pico desenhado e' de dois dias depois. O fim tem de ser o proximo ponto
    # REAL, com a data, porque o dia muda.
    aba, _ = aba_com_cursor(ModeloComVaoReduzido())
    aba.mover_cursor_para(BASE + 300.0)
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE + 300.0))
    fim = time.strftime("%d/%m %H:%M", time.localtime(BASE + 2 * DIA))
    assert aba.texto_rodape().startswith(f"{inicio}–{fim} · pico   ")


def test_rodape_e_painel_dizem_o_mesmo_intervalo(aplicacao):
    aba, _ = aba_com_cursor(ModeloComVaoReduzido())
    aba.mover_cursor_para(BASE + 300.0)
    intervalo_rodape = aba.texto_rodape().split(" · pico")[0]
    assert f"média {intervalo_rodape} ·" in aba.texto_cabecalho_processos()


def test_rodape_sobre_o_marcador_diz_sem_registro_ate_o_proximo_ponto(aplicacao):
    # M4: sobre o marcador, o rodape mostrava "19:12–19:15 · pico CPU — · —".
    aba, _ = aba_com_cursor(ModeloComVaoReduzido())
    aba.mover_cursor_para(BASE + 600.0)
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE + 600.0))
    fim = time.strftime("%d/%m %H:%M", time.localtime(BASE + 2 * DIA))
    assert aba.texto_rodape() == f"sem registro de {inicio} a {fim}"
    assert aba.linha_visivel()


def test_rodape_reduzido_no_mesmo_dia_mostra_so_a_hora_no_fim(aplicacao):
    aba, _ = aba_com_cursor(ModeloComVaoReduzido())
    aba.mover_cursor_para(BASE)
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    fim = time.strftime("%H:%M", time.localtime(BASE + 300.0))
    assert aba.texto_rodape().startswith(f"{inicio}–{fim} · pico   ")


def test_texto_do_ponto_com_ate_que_vira_o_dia_mostra_a_data_no_fim():
    valores = {c: 1.0 for c in historico.CORES}
    texto = historico.texto_do_ponto(
        BASE, valores, "1min", janela_s=180.0, ate=BASE + 2 * DIA
    )
    inicio = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    fim = time.strftime("%d/%m %H:%M", time.localtime(BASE + 2 * DIA))
    assert texto.startswith(f"{inicio}–{fim} · pico   ")


def test_constante_do_fim_do_corte_e_17_10_2026_10_13_43():
    assert historico.INICIO_CPU_SEM_CORTE == 1792242823
    assert time.strftime(
        "%d/%m/%Y %H:%M:%S", time.localtime(historico.INICIO_CPU_SEM_CORTE)
    ) == "17/10/2026 10:13:43"


def test_aviso_de_cpu_cortada_antes_do_fim_do_corte():
    # I5: antes de 17/10 10:13:43 cada processo esta' gravado em no maximo um
    # nucleo -- o painel mostraria "ffmpeg 7,5%" sem dizer isso.
    aviso = historico.aviso_de_cpu_cortada(historico.INICIO_CPU_SEM_CORTE - 1)
    assert "cortada em 1 núcleo (8,3%)" in aviso
    assert "17/10/2026 10:13" in aviso


def test_sem_aviso_de_cpu_cortada_a_partir_do_fim_do_corte():
    assert historico.aviso_de_cpu_cortada(historico.INICIO_CPU_SEM_CORTE) == ""
    assert historico.aviso_de_cpu_cortada(historico.INICIO_CPU_SEM_CORTE + DIA) == ""


def test_cabecalho_do_painel_avisa_da_cpu_cortada(aplicacao):
    # ModeloComVaoReduzido usa BASE (2001), antes do fim do corte.
    aba, _ = aba_com_cursor(ModeloComVaoReduzido())
    aba.mover_cursor_para(BASE)
    cabecalho = aba.texto_cabecalho_processos()
    assert cabecalho.startswith("processos · média ")
    assert "cortada em 1 núcleo (8,3%)" in cabecalho


class ModeloDepoisDoCorte(ModeloFalso):
    def series(self):
        t = float(historico.INICIO_CPU_SEM_CORTE)
        return {
            "cpu_uso": [(t, 10.0), (t + 5, 20.0)],
            "cpu_temp": [(t, 60.0), (t + 5, 61.0)],
            "gpu_uso": [],
            "gpu_temp": [],
        }


def test_cabecalho_do_painel_sem_aviso_depois_do_corte(aplicacao):
    aba, _ = aba_com_cursor(ModeloDepoisDoCorte())
    aba.mover_cursor_para(float(historico.INICIO_CPU_SEM_CORTE))
    assert "cortada" not in aba.texto_cabecalho_processos()
    assert "2 leituras" in aba.texto_cabecalho_processos()


def _destruir(aba):
    # Com dois graficos ligados no eixo X, deixar a aba para o coletor de
    # lixo destruia as pecas fora de ordem, e um teste de OUTRO arquivo, ao
    # processar eventos, pintava uma linha de cursor sem ViewBox: o Qt
    # abortava o processo (so' na suite inteira). Destruir aqui, na hora.
    aba.deleteLater()
    QApplication.processEvents()


def test_temperatura_tem_grafico_proprio_ligado_no_tempo(aplicacao):
    # Visual Cockpit: % e °C da mesma peca tem a MESMA cor; no mesmo grafico
    # se embaralhavam (prova visual de 09/12/2026). Temperatura vai para um
    # segundo grafico, que anda junto no eixo do tempo.
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    uso = {id(c) for c in aba._plot.getPlotItem().listDataItems()}
    temp = {id(c) for c in aba._plot_temp.getPlotItem().listDataItems()}
    assert {id(aba._curvas["cpu_uso"]), id(aba._curvas["gpu_uso"])} <= uso
    assert {id(aba._curvas["cpu_temp"]), id(aba._curvas["gpu_temp"])} <= temp
    assert not uso & temp
    assert aba._plot_temp.getPlotItem().getViewBox().linkedView(0) is aba._plot.getPlotItem().getViewBox()
    _destruir(aba)


def test_cursor_aparece_nos_dois_graficos(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.atualizar()
    aba.mover_cursor_para(aba._instantes[1])
    assert aba._linha.isVisible() and aba._linha_temp.isVisible()
    assert aba._linha_temp.value() == aba._linha.value()
    aba.sair_do_grafico()
    assert not aba._linha_temp.isVisible()
    _destruir(aba)


def test_dica_de_arrastar_so_nos_periodos_longos(aplicacao):
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.show()
    aplicacao.processEvents()
    dicas = {}
    for rotulo, duracao in PERIODOS:
        aba.trocar_periodo(duracao)
        aplicacao.processEvents()
        dicas[rotulo] = aba._dica_arrastar.isVisible()
    assert dicas["7 dias"] and dicas["30 dias"]
    assert not any(v for r, v in dicas.items() if r not in ("7 dias", "30 dias"))
    assert "arraste" in aba._dica_arrastar.text().lower()
    aba.close()


def test_trocar_periodo_reenquadra_mesmo_depois_de_arrastar(aplicacao):
    # Achado do dono (23/12/2026): arrastado em 7 dias, o grafico de 24 h e o
    # de 6 h abriam na faixa antiga, vazios, com os dados fora da vista.
    agora = BASE + 30 * 86400
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso(), relogio=lambda: agora)
    aba.show()
    aplicacao.processEvents()
    for _rotulo, duracao in PERIODOS:
        aba._plot.setXRange(BASE, BASE + 3600, padding=0)  # "arrastou"
        aba.trocar_periodo(duracao)
        aplicacao.processEvents()
        inicio, fim = aba._plot.getViewBox().viewRange()[0]
        assert inicio == pytest.approx(agora - duracao, abs=1)
        assert fim == pytest.approx(agora, abs=1)
    aba.close()


def test_recarregar_no_mesmo_periodo_nao_desfaz_o_arraste(aplicacao):
    agora = BASE + 30 * 86400
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso(), relogio=lambda: agora)
    aba.trocar_periodo(PERIODOS[2][1])
    aba._plot.setXRange(BASE, BASE + 3600, padding=0)
    aba.atualizar()
    assert aba._plot.getViewBox().viewRange()[0][0] == pytest.approx(BASE, abs=1)


def test_eixo_de_data_em_portugues(aplicacao):
    import datetime
    aba = AbaHistorico(conexao=None, modelo=ModeloFalso())
    aba.show()
    aplicacao.processEvents()
    eixo = aba._plot.getAxis("bottom")
    assert isinstance(eixo, historico.EixoData)
    eixo.setZoomLevelForDensity(2 * 86400 / 1300)  # ~2 dias: rotulo "dia-da-semana dia"
    # quinta, 17/12/2026 00:00 local; passo de 1 dia -> formato "%a %d"
    quinta = datetime.datetime(2026, 12, 17).timestamp()
    textos = eixo.tickStrings([quinta], 1, 86400)
    assert textos == ["qui 17"]
    eixo.setZoomLevelForDensity(365 * 86400 / 1300)  # um ano: rotulos de mes
    meses = eixo.tickStrings([datetime.datetime(2026, 12, 1).timestamp()], 1, 30 * 86400)
    assert meses == ["dez"]


def test_traduz_dias_e_meses():
    assert historico.traduzir_data("Thu 17") == "qui 17"
    assert historico.traduzir_data("Sat 19") == "sáb 19"
    assert historico.traduzir_data("Feb") == "fev"
    assert historico.traduzir_data("10:00") == "10:00"
