import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import overlay_janela, overlay_preferencias  # noqa: E402
from mypc_monitor.gui.overlay_janela import (  # noqa: E402
    INTERVALO_MS, JanelaOverlay, _FUNDO_TRAVADO,
)


class ModeloFalso:
    def __init__(self):
        self.atualizacoes = 0
        self.textos_atuais = {
            "cpu": "50%", "gpu": "30%", "ram": "40%", "cpu_temp": "60 °C", "gpu_temp": "50 °C",
        }
        self.texto_aviso = ""

    def atualizar(self):
        self.atualizacoes += 1

    def textos(self):
        return dict(self.textos_atuais)

    def aviso(self):
        return self.texto_aviso


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_o_timer_e_de_um_segundo(aplicacao, tmp_path):
    assert INTERVALO_MS == 1000
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert janela._timer.interval() == 1000


def test_comeca_travada(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert janela.travada() is True


def test_atualizar_desenha_os_textos_do_modelo(aplicacao, tmp_path):
    modelo = ModeloFalso()
    janela = JanelaOverlay(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    janela.atualizar()
    assert modelo.atualizacoes == 1
    assert janela.textos_desenhados() == modelo.textos_atuais


def test_destravar_e_travar_alterna_o_estado(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    janela.destravar()
    assert janela.travada() is False
    janela.travar()
    assert janela.travada() is True


def test_travar_salva_a_posicao_e_a_proxima_janela_a_recupera(aplicacao, tmp_path):
    caminho = tmp_path / "p.json"
    primeira = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    primeira.destravar()
    primeira.mover_para(321, 654)
    primeira.travar()

    segunda = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    assert segunda.posicao() == (321, 654)


def test_mover_travada_nao_muda_a_posicao(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    antes = janela.posicao()
    janela.mover_para(999, 999)  # travada: nao deve mover
    assert janela.posicao() == antes


def test_aviso_do_modelo_fica_acessivel(aplicacao, tmp_path):
    modelo = ModeloFalso()
    janela = JanelaOverlay(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    modelo.texto_aviso = "falha ao ler o banco -- boom"
    janela.atualizar()
    assert "boom" in janela.aviso()


def test_celula_vazia_da_grade_nao_tem_rotulo(aplicacao, tmp_path):
    # A RAM nao tem temperatura: a terceira linha so' tem titulo e uso.
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert janela.layout().itemAtPosition(2, 2) is None


def _texto_na_grade(janela, linha, coluna):
    item = janela.layout().itemAtPosition(linha, coluna)
    return item.widget().text() if item is not None else None


def test_cada_linha_diz_de_qual_peca_e(aplicacao, tmp_path):
    # Achado pelo dono em 08/12/2026: "20% 9% 47% / 64 °C 33 °C" solto, sem
    # dizer de quem era cada numero ("% de que? °C de que?"). Hoje uma linha
    # por peca: titulo, uso e temperatura.
    modelo = ModeloFalso()
    janela = JanelaOverlay(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    janela.atualizar()
    grade = [
        [_texto_na_grade(janela, linha, coluna) for coluna in range(3)]
        for linha in range(3)
    ]
    assert grade == [
        ["CPU", "50%", "60 °C"],
        ["GPU", "30%", "50 °C"],
        ["RAM", "40%", None],
    ]


def test_titulos_tem_cor_diferente_dos_numeros(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    titulo = janela.layout().itemAtPosition(0, 0).widget()
    numero = janela.layout().itemAtPosition(0, 1).widget()
    assert titulo.styleSheet() != numero.styleSheet()


def test_numeros_alinhados_a_direita(aplicacao, tmp_path):
    # "9%" embaixo de "20%" alinha pelo sinal de porcentagem, nao pelo
    # primeiro digito.
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    for chave in ("cpu", "gpu", "ram", "cpu_temp", "gpu_temp"):
        assert janela._rotulos[chave].alignment() & Qt.AlignmentFlag.AlignRight


def test_atributo_de_fundo_estilizado_continua_ligado(aplicacao, tmp_path):
    # Historico/defensivo, NAO o mecanismo real de pintura: depois da rodada
    # 2 (ver CLAUDE.md, tabela de armadilhas), quem pinta o fundo de verdade
    # e' o `paintEvent` a mao -- `test_paintevent_pinta_o_fundo_de_verdade`,
    # logo abaixo, e' quem cobre esse caminho. Este teste so' confere que o
    # atributo continua ligado (era o que a Task 4 tinha esquecido, antes de
    # se descobrir que sozinho ele nao bastava nesta janela).
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert janela.testAttribute(Qt.WidgetAttribute.WA_StyledBackground) is True


def test_paintevent_pinta_o_fundo_de_verdade(aplicacao, tmp_path):
    # O teste acima so' cobre o atributo -- e a investigacao da rodada 1
    # provou que o atributo sozinho NAO basta nesta janela (Tool +
    # FramelessWindowHint + WindowStaysOnTopHint + WA_TranslucentBackground):
    # ele ficava True com a caixa continuando invisivel, porque quem pinta de
    # verdade e' o `paintEvent` a mao, nao a folha de estilo. Este teste
    # amostra um pixel de verdade do widget renderizado -- o mesmo que
    # `grab()` usa nas capturas de prova visual -- e ficaria vermelho se
    # `paintEvent` fosse removido ou esvaziado amanha.
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    janela.resize(120, 60)  # centro estavel, longe do arredondamento do canto
    imagem = janela.grab().toImage()
    cor_central = imagem.pixelColor(imagem.width() // 2, imagem.height() // 2)
    # Tolerancia de poucos niveis por canal: o compositing de um widget
    # translucido arredonda o RGB (medido: (21, 22, 26) por (20, 22, 26)),
    # mesmo bem longe do arredondamento antialiased do canto. O alfa e' exato
    # -- e' o que distingue "pintou" de "ficou transparente".
    esperado = _FUNDO_TRAVADO.getRgb()
    obtido = cor_central.getRgb()
    assert obtido[3] == esperado[3]
    assert all(abs(o - e) <= 2 for o, e in zip(obtido[:3], esperado[:3]))


class _TelaFalsa:
    """Geometria FIXA, independente do monitor real da maquina que roda o
    teste -- sem isto, o teste depende de quantos pixels de largura o
    monitor de quem roda a suite tem, e passa ou falha por acidente."""

    def __init__(self, geometria):
        self._geometria = geometria

    def availableGeometry(self):
        return self._geometria


def test_canto_padrao_nao_deixa_a_borda_direita_fora_da_tela(aplicacao, tmp_path, monkeypatch):
    # F2: `_ir_para_canto_padrao` media a largura com os rotulos ainda no
    # placeholder ("—", curto) e ancorava a borda direita nessa largura
    # estreita. O primeiro `atualizar()` de verdade alarga os rotulos (ex.
    # "83%", "78 °C") e a janela cresce para a DIREITA a partir da mesma
    # borda -- medido num monitor de 1920 px, a borda direita passava a tela
    # em 69 a 96 px, deixando a coluna da RAM invisivel.
    from PyQt6.QtCore import QRect

    geometria = QRect(0, 0, 1920, 1032)
    monkeypatch.setattr(JanelaOverlay, "screen", lambda self: _TelaFalsa(geometria))

    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")

    # Simula o que um tique de verdade produziria: rotulos com o pior caso
    # de largura de texto ("100%"/"100 °C"), sem passar por `atualizar()`.
    for chave in ("cpu", "gpu", "ram"):
        janela._rotulos[chave].setText("100%")
    for chave in ("cpu_temp", "gpu_temp"):
        janela._rotulos[chave].setText("100 °C")
    janela.adjustSize()

    assert janela.x() + janela.width() <= geometria.right() + 1  # +1: arredondamento


def test_preferencia_de_posicao_fora_da_tela_e_grudada_de_volta(aplicacao, tmp_path, monkeypatch):
    # F2: uma posicao salva num monitor que nao existe mais (troca de
    # resolucao ou de monitor) nao pode deixar a janela permanentemente fora
    # de alcance -- nem do mouse (destravada) nem da visao (travada).
    from PyQt6.QtCore import QRect

    geometria = QRect(0, 0, 1920, 1032)
    # Nenhuma tela contem (100000, 100000): `screenAt` devolve None e vale a
    # primaria.
    monkeypatch.setattr(overlay_janela, "_tela_em", lambda x, y: None)
    monkeypatch.setattr(
        JanelaOverlay, "_tela_primaria", staticmethod(lambda: _TelaFalsa(geometria))
    )

    caminho = tmp_path / "p.json"
    overlay_preferencias.salvar({"x": 100000, "y": 100000}, caminho)

    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    assert geometria.left() <= janela.x() <= geometria.right()
    assert geometria.top() <= janela.y() <= geometria.bottom()
    # CORRECAO DE TESTE (auditoria 3-gui I6, 23/10/2026): so' o canto de
    # cima era conferido, e o teste passava com a janela em (1919, 1031) --
    # 1 de 3190 pixels na tela. A janela INTEIRA tem de caber, com a largura
    # do pior caso de texto.
    for chave in ("cpu", "gpu", "ram"):
        janela._rotulos[chave].setText("100%")
    for chave in ("cpu_temp", "gpu_temp"):
        janela._rotulos[chave].setText("100 °C")
    janela.adjustSize()
    assert janela.x() + janela.width() <= geometria.right() + 1
    assert janela.y() + janela.height() <= geometria.bottom() + 1


def test_posicao_5000_5000_fica_inteira_na_tela(aplicacao, tmp_path, monkeypatch):
    # O caso medido na auditoria: overlay.json {"x": 5000, "y": 5000}.
    from PyQt6.QtCore import QRect

    geometria = QRect(0, 0, 1920, 1080)
    monkeypatch.setattr(overlay_janela, "_tela_em", lambda x, y: None)
    monkeypatch.setattr(
        JanelaOverlay, "_tela_primaria", staticmethod(lambda: _TelaFalsa(geometria))
    )
    caminho = tmp_path / "p.json"
    overlay_preferencias.salvar({"x": 5000, "y": 5000}, caminho)
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    assert janela.x() + janela.width() <= geometria.right() + 1
    assert janela.y() + janela.height() <= geometria.bottom() + 1
    assert janela.x() >= geometria.left() and janela.y() >= geometria.top()


def test_posicao_salva_num_segundo_monitor_fica_nele(aplicacao, tmp_path, monkeypatch):
    # I6: `self.screen()` antes do `move` e' a primaria, e uma posicao do
    # monitor da DIREITA era puxada para dentro da primaria. A tela certa e'
    # a que contem o ponto salvo.
    from PyQt6.QtCore import QRect

    primaria = QRect(0, 0, 1920, 1080)
    segunda = QRect(1920, 0, 1920, 1080)

    def tela_em(x, y):
        for geometria in (primaria, segunda):
            if geometria.contains(x, y):
                return _TelaFalsa(geometria)
        return None

    monkeypatch.setattr(overlay_janela, "_tela_em", tela_em)
    monkeypatch.setattr(
        JanelaOverlay, "_tela_primaria", staticmethod(lambda: _TelaFalsa(primaria))
    )
    caminho = tmp_path / "p.json"
    overlay_preferencias.salvar({"x": 2500, "y": 300}, caminho)
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    assert janela.posicao() == (2500, 300)


def test_tela_em_usa_o_screen_at_do_qt(aplicacao):
    # A costura `_tela_em` e' o `QGuiApplication.screenAt` de verdade: no
    # centro da tela primaria ela a devolve, e longe de toda tela, None.
    from PyQt6.QtGui import QGuiApplication

    primaria = QGuiApplication.primaryScreen()
    centro = primaria.geometry().center()
    assert overlay_janela._tela_em(centro.x(), centro.y()) is primaria
    assert overlay_janela._tela_em(10 ** 6, 10 ** 6) is None


def test_dica_da_bandeja_mostra_o_aviso_do_modelo(aplicacao, tmp_path):
    # M6: cinco tracos sem explicacao. O motivo vai para a dica da bandeja.
    modelo = ModeloFalso()
    janela = JanelaOverlay(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    modelo.texto_aviso = "coletor parado há 7 min"
    janela.atualizar()
    assert "coletor parado há 7 min" in janela._icone_bandeja.toolTip()
    assert janela._icone_bandeja.toolTip().startswith("MyPC Monitor")


def test_dica_da_bandeja_volta_ao_normal_sem_aviso(aplicacao, tmp_path):
    modelo = ModeloFalso()
    janela = JanelaOverlay(modelo=modelo, caminho_preferencias=tmp_path / "p.json")
    modelo.texto_aviso = "falha ao ler o banco -- boom"
    janela.atualizar()
    modelo.texto_aviso = ""
    janela.atualizar()
    assert janela._icone_bandeja.toolTip() == "MyPC Monitor -- overlay"


def test_menu_da_bandeja_tem_desligar_overlay(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    textos = [acao.text() for acao in janela._icone_bandeja.contextMenu().actions()]
    assert "Desligar overlay" in textos
    assert "Sair" not in textos


def test_sair_grava_desligado_e_encerra(aplicacao, tmp_path, monkeypatch):
    # "Sair" pela bandeja conta como desligar: a chave da janela principal
    # nunca pode mostrar "ligado" com o overlay fechado, nem ele voltar no
    # proximo logon.
    caminho = tmp_path / "p.json"
    overlay_preferencias.definir_ligado(True, caminho)
    encerrados = []
    monkeypatch.setattr(overlay_janela, "_encerrar", lambda: encerrados.append(1))
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    janela.sair()
    assert overlay_preferencias.ligado(caminho) is False
    assert encerrados == [1]


def test_sair_nao_apaga_a_posicao_salva(aplicacao, tmp_path, monkeypatch):
    caminho = tmp_path / "p.json"
    overlay_preferencias.salvar({"x": 30, "y": 40}, caminho)
    monkeypatch.setattr(overlay_janela, "_encerrar", lambda: None)
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=caminho)
    janela.sair()
    assert overlay_preferencias.carregar(caminho) == {"x": 30, "y": 40}


# --- cmd_overlay -------------------------------------------------------------


def test_cmd_overlay_desligado_sai_sem_abrir_janela(monkeypatch):
    import monitor

    monkeypatch.setattr(overlay_preferencias, "ligado", lambda caminho=None: False)

    def nao_construir(*_a, **_k):
        raise AssertionError("abriu o overlay desligado")

    monkeypatch.setattr(overlay_janela, "JanelaOverlay", nao_construir)
    assert monitor.cmd_overlay(None) == 0


def test_cmd_overlay_com_outro_aberto_sai_sem_abrir_janela(monkeypatch):
    import monitor
    from mypc_monitor import instancia

    monkeypatch.setattr(overlay_preferencias, "ligado", lambda caminho=None: True)
    monkeypatch.setattr(instancia, "tomar", lambda nome=None: None)

    def nao_construir(*_a, **_k):
        raise AssertionError("abriu um segundo overlay")

    monkeypatch.setattr(overlay_janela, "JanelaOverlay", nao_construir)
    assert monitor.cmd_overlay(None) == 0


def test_cmd_overlay_toma_o_mutex_do_overlay(monkeypatch):
    import monitor
    from mypc_monitor import instancia
    from mypc_monitor.gui import overlay_controle

    nomes = []
    monkeypatch.setattr(overlay_preferencias, "ligado", lambda caminho=None: True)
    # Devolve None (outro ja aberto) para o teste nao chegar ao `exec()`.
    monkeypatch.setattr(instancia, "tomar", lambda nome=None: nomes.append(nome))
    monitor.cmd_overlay(None)
    assert nomes == [overlay_controle.NOME_MUTEX]


def test_travada_aplica_transparencia_a_clique_e_destravada_remove(aplicacao, tmp_path):
    janela = JanelaOverlay(modelo=ModeloFalso(), caminho_preferencias=tmp_path / "p.json")
    assert janela.travada() is True
    assert bool(janela.windowFlags() & Qt.WindowType.WindowTransparentForInput) is True

    janela.destravar()
    assert bool(janela.windowFlags() & Qt.WindowType.WindowTransparentForInput) is False

    janela.travar()
    assert bool(janela.windowFlags() & Qt.WindowType.WindowTransparentForInput) is True
