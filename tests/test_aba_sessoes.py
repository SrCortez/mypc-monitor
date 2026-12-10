import datetime as dt

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui.sessoes_aba import (  # noqa: E402
    COR_EM_USO, COR_QUEDA, FONTE_DO_AVISO, AbaSessoes, FaixaDoDia, aviso_html,
    indice_do_dia,
)

HORA = 3600.0
MEIA_NOITE_04 = dt.datetime(2026, 9, 4).timestamp()
MEIA_NOITE_05 = dt.datetime(2026, 9, 5).timestamp()


def um_dia(dia, ligado_h, em_uso_h, suspenso_h=0.0, ocioso_h=None,
           nao_medido_h=0.0, desligado_h=None, quedas=0, faixa=None,
           sessoes=None):
    """Um dicionario com todas as chaves que o modelo real entrega (ver
    `modelo_sessoes._detalhar_dia`)."""
    if ocioso_h is None and em_uso_h is not None:
        ocioso_h = max(0.0, ligado_h - em_uso_h - nao_medido_h)
    if desligado_h is None:
        desligado_h = max(0.0, 24 - ligado_h - suspenso_h)
    return {
        "dia": dia,
        "ligado_s": ligado_h * HORA,
        "em_uso_s": None if em_uso_h is None else em_uso_h * HORA,
        "ocioso_s": None if ocioso_h is None else ocioso_h * HORA,
        "nao_medido_s": nao_medido_h * HORA,
        "suspenso_s": suspenso_h * HORA,
        "desligado_s": desligado_h * HORA,
        "quedas": quedas,
        "faixa": faixa if faixa is not None else [],
        "sessoes": sessoes if sessoes is not None else [],
    }


class ModeloFalso:
    def __init__(self):
        self.total_ligado_s = 10 * 3600
        self.total_em_uso_s = 4 * 3600
        self.total_suspenso_s = 3600
        self.total_quedas = 0
        self.dias_com_uso_medido = 2
        self.dias_ligados = 2
        self.carregou = []
        self._dias = [
            um_dia("2026-09-04", 6, 2),
            um_dia("2026-09-05", 4, 2, suspenso_h=1),
        ]

    def carregar(self, dias):
        self.carregou.append(dias)

    def dias(self):
        return list(self._dias)


def sessao(inicio, fim, motivo_fim, aproximado=False):
    return {"inicio": inicio, "fim": fim, "motivo_fim": motivo_fim,
            "aproximado": aproximado}


ATRAVESSA = sessao(MEIA_NOITE_04 + 20 * HORA, MEIA_NOITE_05 + 2 * HORA,
                   "desligamento")


def modelo_com_quedas():
    """05/09 tem quatro sessoes, uma de cada jeito de terminar (a primeira
    vem de 04/09, atravessando a meia-noite)."""
    modelo = ModeloFalso()
    modelo._dias = [
        um_dia("2026-09-04", 4, 1, sessoes=[ATRAVESSA],
               faixa=[(20 * HORA, 24 * HORA, "ocioso")]),
        um_dia(
            "2026-09-05", 9, 3, quedas=1,
            faixa=[(0, 2 * HORA, "ocioso"), (8 * HORA, 11 * HORA, "em_uso")],
            sessoes=[
                ATRAVESSA,
                sessao(MEIA_NOITE_05 + 8 * HORA, MEIA_NOITE_05 + 9 * HORA,
                       "reinicio"),
                sessao(MEIA_NOITE_05 + 9 * HORA,
                       MEIA_NOITE_05 + 11 * HORA + 30 * 60,
                       "inesperado", aproximado=True),
                sessao(MEIA_NOITE_05 + 12 * HORA, MEIA_NOITE_05 + 15 * HORA,
                       None),
            ],
        ),
    ]
    modelo.total_quedas = 1
    return modelo


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def aba_pronta(modelo=None, relogio=None):
    aba = AbaSessoes(conexao=None, modelo=modelo or ModeloFalso(),
                     relogio=relogio)
    aba.atualizar()
    return aba


# --------------------------------------------------------------- de antes


def test_resumo_mostra_ligado_e_em_uso(aplicacao):
    resumo = aba_pronta().texto_resumo()
    assert "Ligado 10h00" in resumo and "Em uso 4h00" in resumo


def test_desenha_uma_barra_por_dia(aplicacao):
    assert aba_pronta().quantidade_de_barras() == 2


def test_sem_dado_nao_quebra(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = []
    modelo.total_ligado_s = 0
    modelo.total_em_uso_s = 0
    modelo.dias_com_uso_medido = 0
    aba = aba_pronta(modelo)
    assert aba.quantidade_de_barras() == 0
    assert aba.quantidade_de_avisos() == 0


def test_dia_sem_medicao_de_uso_nao_ganha_barra_de_uso(aplicacao):
    # `em_uso_s is None` e' "nao medimos", e nao pode virar barra de zero --
    # buraco desenhado como buraco. Era o caso de 13 dos 14 dias reais.
    modelo = ModeloFalso()
    modelo._dias = [
        um_dia("2026-09-04", 6, None, nao_medido_h=6),
        um_dia("2026-09-05", 4, 0.0, ocioso_h=4),
    ]
    modelo.dias_com_uso_medido = 1
    assert aba_pronta(modelo).alturas_de_uso() == [0.0]


def test_resumo_diz_em_quantos_dias_o_uso_foi_medido(aplicacao):
    # Sem isto, "Em uso 0h11 (14 dias)" le como duas semanas sem usar a
    # maquina, quando o registro de uso so existe desde ontem.
    modelo = ModeloFalso()
    modelo.dias_com_uso_medido = 1
    assert "uso medido em 1 de 2 dias ligados" in aba_pronta(modelo).texto_resumo()


def test_eixo_dos_dias_em_dd_mm(aplicacao):
    # Auditoria 3-gui M3: `dia[5:]` dava "09-04" (mes-dia), que quem le
    # dd/mm no resto do app entende como 9 de abril.
    assert aba_pronta().rotulos_do_eixo() == ["04/09", "05/09"]


def test_resumo_mostra_o_suspenso_a_parte(aplicacao):
    assert "Suspenso 1h00" in aba_pronta().texto_resumo()


def test_suspenso_tem_barra_propria(aplicacao):
    aba = aba_pronta()
    # Empilhada sobre o Ligado: 04/09 sem suspensao, 05/09 com 1 h.
    assert aba.alturas_de_suspenso() == [0.0, 1.0]
    assert aba.bases_de_suspenso() == [6.0, 4.0]


def test_aviso_de_um_dia_de_24_h_cabe_dentro_do_grafico(aplicacao):
    # Com o suspenso empilhado, todo dia sem desligamento chega a 24 h, e o
    # ⚠ fica ACIMA da barra. A legenda saiu da area do grafico (como no
    # Historico), entao o eixo nao precisa mais ir a 30 -- mas o ⚠ de um dia
    # de 24 h tem de caber. Medido na cena, nao no `viewRange`.
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-04", 6, 2),
                    um_dia("2026-09-05", 20, 2, suspenso_h=4, quedas=1)]
    aba = aba_pronta(modelo)
    aba.resize(900, 700)
    aba.show()
    QApplication.processEvents()
    try:
        vb = aba._plot.getPlotItem().vb
        (aviso,) = aba._avisos
        assert vb.sceneBoundingRect().contains(aviso.sceneBoundingRect())
    finally:
        aba.hide()


# --------------------------------------------------------------- periodo


def test_seletor_tem_14_e_30_dias_e_trocar_recarrega(aplicacao):
    modelo = ModeloFalso()
    aba = aba_pronta(modelo)
    assert aba.opcoes_de_periodo() == ["14 dias", "30 dias"]
    assert aba.periodo_dias() == 14
    assert modelo.carregou == [14]

    aba.escolher_periodo(30)
    assert aba.periodo_dias() == 30
    assert modelo.carregou[-1] == 30
    assert aba._seletor.currentText() == "30 dias"

    # Pelo seletor, como o dono faz.
    aba._seletor.setCurrentIndex(0)
    assert aba.periodo_dias() == 14
    assert modelo.carregou[-1] == 14
    # Uma troca, uma carga: o seletor nao pode disparar duas.
    assert modelo.carregou == [14, 30, 14]


def test_resumo_diz_o_periodo_escolhido(aplicacao):
    aba = aba_pronta()
    assert "(14 dias)" in aba.texto_resumo()
    aba.escolher_periodo(30)
    assert "(30 dias)" in aba.texto_resumo()


# --------------------------------------------------------------- resumo


def test_resumo_tem_ligado_em_uso_quedas_e_uso_medido(aplicacao):
    modelo = modelo_com_quedas()
    modelo.total_quedas = 3
    modelo.dias_com_uso_medido = 1
    resumo = aba_pronta(modelo).texto_resumo()
    assert "Ligado 10h00" in resumo
    assert "Em uso 4h00" in resumo
    assert "Quedas 3" in resumo
    assert "uso medido em 1 de 2 dias ligados" in resumo


def test_dia_desligado_inteiro_nao_vira_uso_nao_medido(aplicacao):
    # Revisao da Task 4: o banco real dizia "uso medido em 11 de 14 dias"
    # com 13/10, 14/10 e 20/10 desligados -- nao havia o que medir.
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-04", 0, None), um_dia("2026-09-05", 4, 2)]
    modelo.dias_ligados = 1
    modelo.dias_com_uso_medido = 1
    resumo = aba_pronta(modelo).texto_resumo()
    assert "uso medido em" not in resumo
    assert "(14 dias)" in resumo


def test_periodo_todo_desligado_diz_maquina_desligada(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-04", 0, None), um_dia("2026-09-05", 0, None)]
    modelo.total_ligado_s = modelo.total_em_uso_s = modelo.total_suspenso_s = 0
    modelo.dias_ligados = 0
    modelo.dias_com_uso_medido = 0
    assert "(14 dias · máquina desligada)" in aba_pronta(modelo).texto_resumo()


def test_sem_nenhum_dia_medido_o_uso_e_nao_medido_e_nao_zero(aplicacao):
    # Regra 1: sem medicao, "Em uso 0h00" afirmaria um zero que ninguem mediu.
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-04", 6, None, nao_medido_h=6),
                    um_dia("2026-09-05", 4, None, nao_medido_h=4)]
    modelo.total_em_uso_s = 0.0
    modelo.dias_com_uso_medido = 0
    resumo = aba_pronta(modelo).texto_resumo()
    assert "Em uso não medido" in resumo
    assert "Em uso 0h00" not in resumo


def test_resumo_mostra_quedas_zero_como_zero(aplicacao):
    # Zero e' zero: um periodo sem queda e' um fato, e o resumo diz.
    assert "Quedas 0" in aba_pronta().texto_resumo()


def test_resumo_sem_suspenso_nao_mostra_suspenso(aplicacao):
    # Spec §2.2: "suspenso quando houver".
    modelo = ModeloFalso()
    modelo.total_suspenso_s = 0.0
    assert "Suspenso" not in aba_pronta(modelo).texto_resumo()


def test_falha_ao_carregar_limpa_o_grafico(aplicacao):
    modelo = modelo_com_quedas()
    aba = aba_pronta(modelo)
    aba.fixar_dia(1)

    def quebra(_dias):
        raise OSError("disco fora")

    modelo.carregar = quebra
    aba.atualizar()
    assert "falha ao ler as sessões" in aba.texto_resumo()
    # Nada do periodo anterior fica na tela rotulado como se valesse.
    assert aba.quantidade_de_barras() == 0
    assert aba.quantidade_de_avisos() == 0
    assert aba.dia_fixado() is None


# --------------------------------------------------------------- avisos


def test_aviso_so_nos_dias_com_queda(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [
        um_dia("2026-09-03", 6, 2, quedas=2),
        um_dia("2026-09-04", 6, 2),
        um_dia("2026-09-05", 4, 2, quedas=1),
    ]
    aba = aba_pronta(modelo)
    # Conta os itens DESENHADOS no grafico, nao uma lista paralela.
    assert aba.quantidade_de_avisos() == 2
    assert [x for x, _ in aba.pontos_dos_avisos()] == [0, 2]


def test_aviso_fica_acima_da_barra_inteira(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-05", 20, 2, suspenso_h=3, quedas=1)]
    (x, y), = aba_pronta(modelo).pontos_dos_avisos()
    assert x == 0
    assert y >= 23  # ligado 20 + suspenso 3


def test_aviso_de_dia_sem_barra_fica_no_pe_da_coluna(aplicacao):
    # Caso raro do spec §7: queda contada num dia sem nenhuma sessao.
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-05", 0, None, quedas=1)]
    (_x, y), = aba_pronta(modelo).pontos_dos_avisos()
    assert y < 1


def test_aviso_some_ao_recarregar_sem_queda(aplicacao):
    modelo = modelo_com_quedas()
    aba = aba_pronta(modelo)
    assert aba.quantidade_de_avisos() == 1
    modelo._dias = [um_dia("2026-09-05", 4, 2)]
    aba.atualizar()
    assert aba.quantidade_de_avisos() == 0


# --------------------------------------------------------------- legenda


def test_legenda_tem_ligado_em_uso_suspenso_e_queda(aplicacao):
    # O texto que ESTA nos QLabels da tela, nao uma lista paralela.
    aba = aba_pronta()
    legenda = " ".join(r.text() for r in aba._rotulos_da_legenda)
    assert "Ligado" in legenda
    assert "Em uso" in legenda
    assert "Suspenso" in legenda
    assert "queda" in legenda


# --------------------------------------------------------------- dica


def test_indice_do_dia_pela_posicao_do_mouse():
    assert indice_do_dia(0.0, 3) == 0
    assert indice_do_dia(0.49, 3) == 0
    assert indice_do_dia(0.51, 3) == 1
    assert indice_do_dia(2.4, 3) == 2
    assert indice_do_dia(-0.6, 3) is None
    assert indice_do_dia(2.6, 3) is None
    assert indice_do_dia(0.0, 0) is None


def test_dica_de_dia_sem_uso_medido_diz_nao_medido(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [
        um_dia("2026-09-04", 6, None, nao_medido_h=6),
        um_dia("2026-09-05", 4, 2),
    ]
    dica = aba_pronta(modelo).texto_da_dica(0)
    linha_do_uso = [linha for linha in dica.splitlines() if "Em uso" in linha]
    assert linha_do_uso == ["Em uso: não medido"]
    assert "Ocioso: não medido" in dica


def test_dica_tem_todos_os_numeros_do_dia(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [
        um_dia("2026-09-05", ligado_h=7.5, em_uso_h=2.25, ocioso_h=4.75,
               nao_medido_h=0.5, suspenso_h=1.0, desligado_h=15.5, quedas=2),
        um_dia("2026-09-06", 1, 1),
    ]
    dica = aba_pronta(modelo).texto_da_dica(0)
    assert "05/09" in dica
    assert "Ligado: 7h30" in dica
    assert "Em uso: 2h15" in dica
    assert "Ocioso: 4h45" in dica
    assert "Não medido: 0h30" in dica
    assert "Suspenso: 1h00" in dica
    assert "Desligado: 15h30" in dica
    assert "2 quedas" in dica


def test_dica_esconde_nao_medido_e_quedas_quando_zero(aplicacao):
    dica = aba_pronta().texto_da_dica(0)
    assert "Não medido" not in dica
    assert "queda" not in dica


def test_dica_de_hoje_diz_que_o_desligado_e_ate_agora(aplicacao):
    aba = aba_pronta()
    # O ultimo dia da carga e' sempre hoje: o modelo carrega ate' agora.
    assert "até agora" in aba.texto_da_dica(1)
    assert "até agora" not in aba.texto_da_dica(0)


def test_dica_painel_e_grafico_leem_o_mesmo_dicionario(aplicacao):
    modelo = ModeloFalso()
    aba = aba_pronta(modelo)
    # Mexer no dicionario do modelo e recarregar: os tres mudam juntos.
    modelo._dias[0]["ligado_s"] = 7 * HORA + 13 * 60
    modelo._dias[0]["em_uso_s"] = 3 * HORA + 2 * 60
    aba.atualizar()
    assert "Ligado: 7h13" in aba.texto_da_dica(0)
    assert "Em uso: 3h02" in aba.texto_da_dica(0)
    assert "Ligado 7h13" in aba.texto_do_painel(0)
    assert "Em uso 3h02" in aba.texto_do_painel(0)
    # E o grafico: as mesmas horas nas barras.
    assert aba.bases_de_suspenso()[0] == pytest.approx(7 + 13 / 60)
    assert aba.alturas_de_uso()[0] == pytest.approx(3 + 2 / 60)


def test_numeros_batem_com_o_modelo_real(aplicacao, tmp_path):
    # A conta e' uma so', no modelo: o resumo e' a soma dos mesmos dias que a
    # dica e o painel mostram, e a queda conta onde a sessao terminou.
    from mypc_monitor import banco
    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes
    from mypc_monitor.gui.sessoes_aba import formatar_horas

    conexao = banco.abrir(tmp_path / "teste.db")
    try:
        agora = MEIA_NOITE_05 + 18 * HORA
        for inicio, fim, estado, origem, motivo in (
            (MEIA_NOITE_04 + 8 * HORA, MEIA_NOITE_04 + 13 * HORA, "ligado",
             "event_log", "inesperado"),
            (MEIA_NOITE_04 + 9 * HORA, MEIA_NOITE_04 + 10 * HORA, "em_uso",
             "coletor", None),
            (MEIA_NOITE_05 + 7 * HORA, agora, "ligado", "event_log", None),
            (MEIA_NOITE_05 + 7 * HORA, MEIA_NOITE_05 + 9 * HORA, "ocioso",
             "coletor", None),
        ):
            banco.gravar_intervalo(conexao, {
                "inicio": inicio, "fim": fim, "estado": estado,
                "origem": origem, "motivo_fim": motivo,
            })
        conexao.commit()
        modelo = ModeloSessoes(conexao, relogio=lambda: agora)
        aba = aba_pronta(modelo, relogio=lambda: agora)
        dias = modelo.dias()
        assert [d["dia"] for d in dias][-2:] == ["2026-09-04", "2026-09-05"]
        i04 = len(dias) - 2
        assert "Ligado: 5h00" in aba.texto_da_dica(i04)
        assert "Em uso: 1h00" in aba.texto_da_dica(i04)
        assert "1 queda" in aba.texto_da_dica(i04)
        assert "Ligado 5h00" in aba.texto_do_painel(i04)
        total = sum(d["ligado_s"] for d in dias)
        assert f"Ligado {formatar_horas(total)}" in aba.texto_resumo()
        assert "Quedas 1" in aba.texto_resumo()
        assert aba.posicoes_dos_avisos() == [i04]
    finally:
        conexao.close()


def test_sair_do_grafico_esconde_a_dica(aplicacao):
    # A armadilha do `sigMouseMoved`: ele nao dispara quando o mouse sai do
    # widget, e sem o `eventFilter` a caixinha ficaria congelada na tela.
    aba = aba_pronta(modelo_com_quedas())
    aba.mover_para_dia(1)
    assert aba.dica_visivel()
    QApplication.sendEvent(aba._plot, QEvent(QEvent.Type.Leave))
    assert not aba.dica_visivel()


def test_dica_mostra_o_texto_do_dia_sob_o_mouse(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.mover_para_dia(1)
    assert aba.texto_da_dica_na_tela() == aba.texto_da_dica(1)
    aba.mover_para_dia(None)
    assert not aba.dica_visivel()


# --------------------------------------------------------------- painel


def test_sem_nada_o_painel_convida(aplicacao):
    aba = aba_pronta()
    assert aba.dia_no_painel() is None
    assert "Passe o mouse" in aba.texto_do_painel_na_tela()


def test_sem_fixar_mover_o_mouse_troca_o_painel(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.mover_para_dia(0)
    assert aba.dia_no_painel() == 0
    aba.mover_para_dia(1)
    assert aba.dia_no_painel() == 1
    assert aba.texto_do_painel_na_tela() == aba.texto_do_painel(1)


def test_fixar_mostra_faixa_e_tabela_e_o_mouse_nao_troca(aplicacao):
    modelo = modelo_com_quedas()
    aba = aba_pronta(modelo)
    aba.fixar_dia(1)
    assert aba.dia_fixado() == 1
    assert aba.dia_no_painel() == 1
    assert aba.faixa_do_painel() == modelo._dias[1]["faixa"]
    assert len(aba.linhas_da_tabela()) == 4
    aba.mover_para_dia(0)
    assert aba.dia_no_painel() == 1
    # A caixinha continua acompanhando o mouse.
    assert aba.texto_da_dica_na_tela() == aba.texto_da_dica(0)


def test_clicar_no_mesmo_dia_solta_e_em_outro_troca(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.clicar_no_dia(1)
    assert aba.dia_fixado() == 1
    aba.clicar_no_dia(0)
    assert aba.dia_fixado() == 0
    aba.clicar_no_dia(0)
    assert aba.dia_fixado() is None
    aba.fixar_dia(1)
    aba.soltar_dia()
    assert aba.dia_fixado() is None


def test_recarregar_mantem_o_dia_fixado_pela_data(aplicacao):
    modelo = modelo_com_quedas()
    aba = aba_pronta(modelo)
    aba.fixar_dia(1)
    # Virou o dia: 05/09 agora e' o indice 0.
    modelo._dias = [modelo._dias[1], um_dia("2026-09-06", 2, 1)]
    aba.atualizar()
    assert aba.dia_fixado() == 0
    assert aba.texto_do_painel_na_tela() == aba.texto_do_painel(0)
    # E some se a data saiu do periodo.
    modelo._dias = [um_dia("2026-09-07", 2, 1)]
    aba.atualizar()
    assert aba.dia_fixado() is None


def test_painel_nao_muda_de_altura_ao_passar_o_mouse(aplicacao):
    # Visto na prova: o painel crescia ao mostrar o primeiro dia e mudava com
    # o numero de sessoes, e o grafico inteiro pulava enquanto o mouse andava
    # pelas barras -- a barra saia de baixo do mouse.
    aba = aba_pronta(modelo_com_quedas())
    aba.resize(900, 700)
    aba.show()
    QApplication.processEvents()
    try:
        alturas = [aba._plot.height()]
        for indice in (0, 1):
            aba.mover_para_dia(indice)
            QApplication.processEvents()
            alturas.append(aba._plot.height())
        assert len(set(alturas)) == 1, alturas
    finally:
        aba.hide()


def test_clique_de_verdade_na_barra_fixa_o_dia(aplicacao):
    # O caminho do mouse: posicao na cena -> dia. `clicar_no_dia` sozinho nao
    # prova que o clique sobre a barra 1 chega no dia 1.
    aba = aba_pronta(modelo_com_quedas())
    aba.resize(900, 600)
    aba.show()
    QApplication.processEvents()
    vb = aba._plot.getPlotItem().vb
    try:
        class Clique:
            def __init__(self, ponto):
                self._ponto = ponto

            def button(self):
                return Qt.MouseButton.LeftButton

            def scenePos(self):
                return self._ponto

        aba._ao_clicar(Clique(vb.mapViewToScene(QPointF(1.1, 3.0))))
        assert aba.dia_fixado() == 1
        aba._ao_mover_mouse(vb.mapViewToScene(QPointF(-0.1, 2.0)))
        assert aba.dica_visivel()
        assert aba.texto_da_dica_na_tela() == aba.texto_da_dica(0)
    finally:
        aba.hide()


# --------------------------------------------------------------- tabela


def test_tabela_traduz_como_terminou(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    como = [linha[3] for linha in aba.linhas_da_tabela()]
    assert como == [
        "desligou normal", "reiniciou", "caiu sem aviso ⚠", "em andamento",
    ]


def test_queda_em_vermelho_e_as_outras_nao(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    cores = [aba.cor_da_celula(linha, 3) for linha in range(4)]
    assert cores[2] == QColor(COR_QUEDA).name()
    assert all(cor != QColor(COR_QUEDA).name() for i, cor in enumerate(cores) if i != 2)


def test_hora_aproximada_ganha_til(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    linhas = aba.linhas_da_tabela()
    assert linhas[2][1] == "~11:30"
    assert linhas[2][2] == "~2h30"
    assert "~" not in linhas[1][1] and "~" not in linhas[1][2]


def test_sessao_que_atravessa_a_meia_noite_tem_data_nas_duas_pontas(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    ligou, desligou, duracao, _ = aba.linhas_da_tabela()[0]
    assert ligou == "04/09 20:00"
    assert desligou == "05/09 02:00"
    # A duracao e' a da sessao inteira, nao so' do pedaco do dia.
    assert duracao == "6h00"
    # As do proprio dia, so' a hora.
    assert aba.linhas_da_tabela()[1][:2] == ("08:00", "09:00")


def test_sessao_em_andamento_nao_tem_hora_de_desligar(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    ligou, desligou, duracao, como = aba.linhas_da_tabela()[3]
    assert ligou == "12:00"
    assert desligou == "—"
    assert duracao == "3h00"
    assert como == "em andamento"


def test_dia_sem_sessao_diz_desligado_o_dia_todo(aplicacao):
    modelo = ModeloFalso()
    modelo._dias = [um_dia("2026-09-04", 0, None), um_dia("2026-09-05", 1, 1)]
    aba = aba_pronta(modelo)
    aba.fixar_dia(0)
    assert aba.linhas_da_tabela() == []
    assert "desligada o dia todo" in aba.texto_do_painel(0)


# --------------------------------------------------------------- faixa


def test_faixa_pinta_o_uso_em_violeta_no_lugar_certo(aplicacao):
    # So' olhar o pixel prova que a faixa desenha (a armadilha dos medidores
    # sem titulo: texto certo, tela errada).
    faixa = FaixaDoDia()
    faixa.resize(480, 40)
    faixa.mostrar([(12 * HORA, 18 * HORA, "em_uso")], limite_s=24 * HORA)
    imagem = faixa.grab().toImage()
    x_uso = int(faixa.x_da_hora(15))
    x_fora = int(faixa.x_da_hora(3))
    y = int(faixa.y_do_meio_da_barra())
    assert imagem.pixelColor(x_uso, y).name() == QColor(COR_EM_USO).name()
    assert imagem.pixelColor(x_fora, y).name() != QColor(COR_EM_USO).name()


# --------------------------------------------------------------- ⚠ vermelho


def _avisos_sem_a_fonte(html):
    """Quantos ⚠ do html NAO estao dentro de um span com a fonte do aviso."""
    com_fonte = html.count(f"font-family:'{FONTE_DO_AVISO}'\">⚠")
    return html.count("⚠") - com_fonte


def test_todo_aviso_em_html_usa_a_fonte_de_simbolos(aplicacao):
    # Revisao da Task 4: no Windows de verdade (nao offscreen) o ⚠ sai no
    # Segoe UI Emoji, amarelo, e ignora a cor. So' a fonte de simbolos
    # explicita da' o ⚠ vermelho.
    aba = aba_pronta(modelo_com_quedas())
    aba.mover_para_dia(1)
    aba.fixar_dia(1)
    htmls = [r.text() for r in aba._rotulos_da_legenda]
    htmls += [aba._resumo.text(), aba._dica.text(), aba._painel_cabecalho.text()]
    for html in htmls[-4:]:
        assert "⚠" in html, html
    for html in htmls:
        assert _avisos_sem_a_fonte(html) == 0, html
    (aviso,) = aba._avisos
    assert FONTE_DO_AVISO in aviso.textItem.toHtml()


def test_celula_da_queda_usa_a_fonte_de_simbolos(aplicacao):
    aba = aba_pronta(modelo_com_quedas())
    aba.fixar_dia(1)
    fonte = aba._tabela.item(2, 3).font()
    assert FONTE_DO_AVISO in fonte.families()
    assert fonte.bold()


def test_aviso_sai_vermelho_e_nao_amarelo_na_tela(aplicacao):
    # O pixel: o emoji do Windows pinta laranja/amarelo (R alto, G alto,
    # B baixo). Com a fonte de simbolos, so' o vermelho do aviso.
    from PyQt6.QtWidgets import QLabel

    rotulo = QLabel(aviso_html(
        f'<span style="color:{COR_QUEDA}; font-size:28pt">⚠</span>'
    ))
    rotulo.setStyleSheet("background: #1b1e24;")
    rotulo.resize(80, 80)
    imagem = rotulo.grab().toImage()
    amarelos = 0
    vermelhos = 0
    for x in range(imagem.width()):
        for y in range(imagem.height()):
            cor = imagem.pixelColor(x, y)
            if cor.red() > 180 and cor.green() > 140 and cor.blue() < 90:
                amarelos += 1
            if cor.red() > 180 and cor.green() < 140:
                vermelhos += 1
    assert amarelos == 0
    assert vermelhos > 20


# --------------------------------------------------------------- tamanho


def test_janela_do_tamanho_padrao_deixa_o_grafico_legivel(aplicacao):
    # Revisao da Task 4: na janela de 940x640 (o tamanho padrao da Janela),
    # o painel fixo esmagava o grafico em 216 px, e a 800x500 a caixinha era
    # cortada e a linha da queda sumia.
    from PyQt6.QtWidgets import QMainWindow, QTabWidget

    from mypc_monitor.gui import estilo
    from mypc_monitor.gui.sessoes_aba import ALTURA_MINIMA_DO_GRAFICO

    for largura, altura in ((940, 640), (800, 500)):
        janela = QMainWindow()
        estilo.aplicar(janela)
        abas = QTabWidget()
        aba = AbaSessoes(conexao=None, modelo=modelo_com_quedas())
        abas.addTab(aba, "Sessões")
        janela.setCentralWidget(abas)
        janela.resize(largura, altura)
        aba.atualizar()
        janela.show()
        QApplication.processEvents()
        try:
            aba.fixar_dia(1)
            aba.mover_para_dia(1)
            QApplication.processEvents()
            assert aba._plot.height() >= ALTURA_MINIMA_DO_GRAFICO
            area = aba._plot.viewport().rect()
            assert area.contains(aba._dica.geometry()), (largura, altura)
        finally:
            janela.close()


def test_resumo_em_cartoes_com_numero_grande(aplicacao):
    # Maquete Cockpit: Ligado, Em uso e Quedas viram cartoes no topo.
    aba = aba_pronta()
    cartoes = aba.cartoes_resumo()
    assert [c.titulo() for c in cartoes] == ["LIGADO NO PERÍODO", "EM USO", "QUEDAS SEM AVISO"]
    assert cartoes[0].valor() == "10h00"
    assert cartoes[1].valor() == "4h00"
    assert cartoes[1].detalhe() == "40% do tempo ligado"


def test_em_uso_nao_medido_no_cartao(aplicacao):
    modelo = ModeloFalso()
    modelo.dias_com_uso_medido = 0
    aba = aba_pronta(modelo)  # a aba precisa viver enquanto os cartoes sao lidos
    cartoes = aba.cartoes_resumo()
    assert cartoes[1].valor() == "não medido"
    assert cartoes[1].detalhe() == ""
