import time

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import programas_aba  # noqa: E402
from mypc_monitor.gui.programas_aba import AbaProgramas  # noqa: E402
from mypc_monitor.gui.modelo_sessoes import SEGUNDOS_POR_DIA, meia_noite  # noqa: E402

BASE = 1_000_000_020.0


class RelogioAvancavel:
    """Um relogio de teste que pode ser adiantado -- para provar que os
    rotulos do seletor acompanham a virada do dia numa aba que fica aberta
    24/7, em vez de ficarem presos ao instante da construcao."""

    def __init__(self, inicio):
        self.agora = inicio

    def __call__(self):
        return self.agora


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


class ModeloFalso:
    def __init__(self, linhas=None, erro=None):
        self._linhas = linhas if linhas is not None else [
            {"nome": "claude", "uso_s": 5400.0, "origens": {"coletor"}, "cpu_nucleo_h": 1.26, "rede_bytes": 3 * 1024 ** 3},
            {"nome": "chrome", "uso_s": 227.0, "origens": {"srum"}, "cpu_nucleo_h": None, "rede_bytes": None},
            {"nome": "svchost", "uso_s": None, "origens": set(), "cpu_nucleo_h": 0.5, "rede_bytes": 512},
        ]
        self.erro = erro
        self.carregados = []
        self.primeiro_foco = BASE
        self.ultima_importacao = {"inicio": BASE, "fim": BASE + 20, "estado": "ok",
                                  "etapa": None, "motivo": None, "horas": 1440}
        # Cobertura plena por padrao: os testes que nao mexem nisso nao
        # precisam ver a linha de cobertura.
        self.dias_medidos = 3
        self.dias_do_periodo = 3

    def carregar(self, desde, ate):
        if self.erro is not None:
            raise self.erro
        self.carregados.append((desde, ate))

    def linhas(self):
        return list(self._linhas)


def test_formatar_bytes():
    assert programas_aba.formatar_bytes(None) == "—"
    assert programas_aba.formatar_bytes(0) == "0 MB"
    assert programas_aba.formatar_bytes(512) == "<1 MB"
    assert programas_aba.formatar_bytes(5 * 1024 ** 2) == "5 MB"
    assert programas_aba.formatar_bytes(3 * 1024 ** 3) == "3,0 GB"


def test_uso_marca_a_origem():
    assert programas_aba.texto_uso({"uso_s": 5400.0, "origens": {"coletor"}}) == "1h30"
    assert programas_aba.texto_uso({"uso_s": 227.0, "origens": {"srum"}}) == "0h03 (SRUM)"
    assert programas_aba.texto_uso({"uso_s": 400.0, "origens": {"srum", "coletor"}}) == "0h06 (parte SRUM)"
    assert programas_aba.texto_uso({"uso_s": None, "origens": set()}) == "—"
    assert programas_aba.texto_uso({"uso_s": 0.0, "origens": set()}) == "0h00"


def test_cpu_e_estimativa_com_virgula():
    assert programas_aba.texto_cpu({"cpu_nucleo_h": 1.26}) == "1,3 h"
    assert programas_aba.texto_cpu({"cpu_nucleo_h": None}) == "—"


def test_texto_importacao():
    assert programas_aba.texto_importacao(None) == "SRUM ainda não importado"
    quando = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    ok = {"inicio": BASE, "fim": BASE + 1, "estado": "ok", "etapa": None, "motivo": None, "horas": 1440}
    assert programas_aba.texto_importacao(ok) == f"SRUM importado em {quando} · 1440 horas"
    ruim = dict(ok, estado="quarentena", etapa="extrair", motivo="sem privilégio de administrador")
    assert programas_aba.texto_importacao(ruim) == (
        f"SRUM em quarentena desde {quando} (extrair) -- sem privilégio de administrador"
    )


def test_cabecalho_diz_de_onde_vem_o_uso():
    quando = time.strftime("%d/%m %H:%M", time.localtime(BASE))
    assert quando in programas_aba.texto_cabecalho(BASE)
    assert "SRUM" in programas_aba.texto_cabecalho(BASE)
    assert "ainda não" in programas_aba.texto_cabecalho(None)


def test_periodos_comecam_por_hoje_e_terminam_nos_ultimos_30_dias():
    lista = programas_aba.periodos(BASE + 12 * 3600)
    assert lista[0][0] == "Hoje"
    assert lista[1][0] == "Ontem"
    assert [rotulo for rotulo, _d, _a in lista[-2:]] == ["Últimos 7 dias", "Últimos 30 dias"]
    for _rotulo, desde, ate in lista:
        assert desde < ate


def test_tabela_mostra_as_linhas_do_modelo(aplicacao):
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(), relogio=lambda: BASE)
    aba.atualizar()
    assert aba.celulas()[0] == ["claude", "1h30", "1,3 h", "3,0 GB"]
    assert aba.celulas()[1] == ["chrome", "0h03 (SRUM)", "—", "—"]
    assert aba.celulas()[2][1] == "—"


def test_trocar_periodo_recarrega(aplicacao):
    modelo = ModeloFalso()
    aba = AbaProgramas(conexao=None, modelo=modelo, relogio=lambda: BASE)
    aba.trocar_periodo(len(programas_aba.periodos(BASE)) - 1)
    desde, ate = modelo.carregados[-1]
    assert ate - desde == pytest.approx(30 * 86400)


def test_falha_ao_carregar_avisa_e_limpa(aplicacao):
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(erro=RuntimeError("banco fechado")), relogio=lambda: BASE)
    aba.atualizar()
    assert aba.texto_cabecalho() == "falha ao ler os programas -- banco fechado"
    assert aba.celulas() == []


def test_rodape_mostra_a_importacao(aplicacao):
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(), relogio=lambda: BASE)
    aba.atualizar()
    assert aba.texto_rodape().startswith("SRUM importado em")


def test_cobertura_sem_medicao_nenhuma(aplicacao):
    modelo = ModeloFalso()
    modelo.dias_medidos = 0
    modelo.dias_do_periodo = 3
    aba = AbaProgramas(conexao=None, modelo=modelo, relogio=lambda: BASE)
    aba.atualizar()
    assert aba.texto_cobertura() == "sem medição de uso neste período"


def test_cobertura_parcial_diz_quantos_dias(aplicacao):
    modelo = ModeloFalso()
    modelo.dias_medidos = 2
    modelo.dias_do_periodo = 3
    aba = AbaProgramas(conexao=None, modelo=modelo, relogio=lambda: BASE)
    aba.atualizar()
    assert aba.texto_cobertura() == (
        "uso medido em 2 de 3 dias do período -- o total cobre só esses dias"
    )


def test_cobertura_completa_fica_vazia(aplicacao):
    modelo = ModeloFalso()
    modelo.dias_medidos = 3
    modelo.dias_do_periodo = 3
    aba = AbaProgramas(conexao=None, modelo=modelo, relogio=lambda: BASE)
    aba.atualizar()
    assert aba.texto_cobertura() == ""


def test_rotulos_do_seletor_acompanham_a_virada_do_dia(aplicacao):
    # Aba construida as 12h de um dia; o relogio adianta 24h (a app fica
    # aberta 24/7) e `atualizar()` roda de novo -- o rotulo do indice 2
    # ("2 dias atras") nao pode continuar preso ao dia da construcao.
    relogio = RelogioAvancavel(BASE + 12 * 3600)
    modelo = ModeloFalso()
    aba = AbaProgramas(conexao=None, modelo=modelo, relogio=relogio)
    relogio.agora += SEGUNDOS_POR_DIA
    aba.atualizar()

    esperado_desde = meia_noite(relogio.agora) - 2 * SEGUNDOS_POR_DIA
    esperado_rotulo = time.strftime("%d/%m", time.localtime(esperado_desde))
    assert aba.rotulo_do_periodo(2) == esperado_rotulo

    aba.trocar_periodo(2)
    desde, _ate = modelo.carregados[-1]
    assert desde == esperado_desde


def test_coluna_do_programa_tem_barra_do_tempo_em_uso(aplicacao):
    # Maquete Cockpit: cada programa com uma barra proporcional ao tempo na
    # frente, em violeta. Sem uso medido, sem barra (nunca barra zero).
    from mypc_monitor.gui.armazenamento_aba import PAPEL_FRACAO, DelegadoBarra
    from mypc_monitor.gui import estilo
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(), relogio=lambda: BASE)
    aba.atualizar()
    t = aba._tabela
    assert [t.item(i, 0).data(PAPEL_FRACAO) for i in range(3)] == [1.0, 227.0 / 5400.0, None]
    delegado = t.itemDelegateForColumn(0)
    assert isinstance(delegado, DelegadoBarra)
    assert delegado.cor == estilo.SERIES["memoria"]


def test_periodo_em_pilulas(aplicacao):
    from mypc_monitor.gui.componentes import Pilulas
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(), relogio=lambda: BASE)
    assert isinstance(aba._seletor, Pilulas)


def test_dias_soltos_ficam_numa_lista_e_nao_em_pilulas(aplicacao):
    # Maquete: poucas pilulas. Os dias anteriores (07/12, 06/12...) ficam
    # numa lista "Outro dia", que escolhe o mesmo periodo.
    aba = AbaProgramas(conexao=None, modelo=ModeloFalso(), relogio=lambda: BASE)
    aba.show()
    QApplication.processEvents()
    visiveis = [aba._seletor.itemText(i) for i in range(aba._seletor.count())
                if aba._seletor.botao(i).isVisible()]
    assert visiveis == ["Hoje", "Ontem", "Últimos 7 dias", "Últimos 30 dias"]
    assert aba._outro_dia.count() == programas_aba.DIAS_INDIVIDUAIS - 2 + 1
    aba._outro_dia.setCurrentIndex(1)
    assert aba._seletor.currentIndex() == 2
    aba.hide()
