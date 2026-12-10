import os
import threading
import time

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import armazenamento_aba  # noqa: E402
from mypc_monitor.gui import estilo  # noqa: E402
from mypc_monitor.gui.armazenamento_aba import AbaArmazenamento  # noqa: E402

GB = 1024 ** 3
MB = 1024 ** 2


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def esperar(aba):
    for _ in range(2):
        for nome in ("_trabalho_limpeza", "_trabalho"):
            t = getattr(aba, nome)
            if t is not None:
                t.wait()
        QApplication.processEvents()


class ModeloFalso:
    def __init__(self):
        self.pedidos = []
        self.fechado = False

    def discos(self):
        return [
            {"disco": "C:", "conectado": True, "total": 500 * GB, "livre": 112 * GB, "usado": 388 * GB,
             "abaixo_limite": False, "foto_em": 2_000_000_000.0, "progresso": None},
            {"disco": "E:", "conectado": True, "total": 238 * GB, "livre": 9 * GB, "usado": 229 * GB,
             "abaixo_limite": True, "foto_em": None, "progresso": None},
            {"disco": "Y:", "conectado": False, "total": None, "livre": None, "usado": None,
             "abaixo_limite": False, "foto_em": 1_999_000_000.0, "progresso": None},
        ]

    def varrendo(self):
        return False

    def ultimo_pedido(self):
        return None

    def varrer_agora(self, disco=None):
        self.pedidos.append(disco)
        return 1

    def resumo(self, disco):
        if disco != "C:":
            return None
        return {"foto_em": 2_000_000_000.0,
                "categorias": [("videos", "Vídeos", 91 * GB), ("outros", "Outros", 0)],
                "crescimento": {1: {"total": 2 * GB, "categorias": {"videos": 2 * GB, "outros": None}},
                                7: {"total": None, "categorias": {"videos": None, "outros": None}},
                                30: {"total": None, "categorias": {"videos": None, "outros": None}}},
                "cresceram": [("C:\\Renders", 2 * GB)], "sem_permissao": 3, "pulados_reparse": 165}

    def pastas(self, disco, pasta_id=0):
        if disco != "C:":
            return None
        return {"trilha": [(0, "C:")], "total_disco": 100 * GB,
                "linhas": [{"tipo": "pasta", "id": 1, "nome": "Users", "bytes": 60 * GB, "fracao": 0.6, "itens": 10},
                           {"tipo": "pequenos", "id": None, "nome": "4 arquivos menores que 1 MB",
                            "bytes": 100, "fracao": 0.0, "itens": 4}]}

    def caminho_da_pasta(self, disco, pasta_id):
        return "C:\\Users"

    def grandes(self, disco, categoria=None):
        return [{"caminho": "C:\\x.mp4", "bytes": 3 * GB, "modificado": 1.0, "categoria": "videos", "pasta": 0}]

    def limpeza(self):
        return {"erro": None, "grupos": [
            {"id": "rp", "motivo": "Vídeo já público", "acao": "mover para Y:", "total": 5 * GB,
             "itens": [{"caminho": "E:\\Renders\\video-1", "bytes": 5 * GB, "modificado": 1.0, "tipo": "pasta"}],
             "erro": None, "nao_identificados": 2, "nota": None},
            {"id": "ruim", "motivo": "m", "acao": "a", "total": 0, "itens": [], "erro": "videos.md sumiu",
             "nao_identificados": 0, "nota": None}]}

    def arquivos_para_duplicatas(self):
        return []

    def programas(self):
        return [{"nome": "Free Fire", "bytes": 5 * GB}, {"nome": "X", "bytes": None}]

    def fechar(self):
        self.fechado = True


def test_textos_puros():
    assert armazenamento_aba.texto_delta(None) == "sem histórico"
    assert armazenamento_aba.texto_delta(2 * GB) == "+2,0 GB"
    assert armazenamento_aba.texto_delta(-512 * MB) == "−512 MB"
    assert "desconectado" in armazenamento_aba.texto_disco(ModeloFalso().discos()[2])
    assert "0 GB" not in armazenamento_aba.texto_disco(ModeloFalso().discos()[2])
    assert armazenamento_aba.texto_foto(None) == "sem foto"


def test_aba_monta_com_o_modelo_e_mostra_tudo(aplicacao):
    m = ModeloFalso()
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    esperar(aba)
    texto = aba.texto_visivel()
    assert "E:" in texto and "abaixo do limite" in texto
    assert "Vídeos" in texto
    assert "videos.md sumiu" in texto
    assert "não identificados: 2" in texto
    assert "Free Fire" in texto
    aba.fechar()
    assert m.fechado


def test_botao_varrer_agora_pede(aplicacao):
    m = ModeloFalso()
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    aba._botao_varrer.click()
    assert m.pedidos == [None]


def test_duplo_clique_em_pasta_entra(aplicacao):
    m = ModeloFalso()
    chamadas = []
    m.pastas = (lambda original: (lambda d, pid=0: chamadas.append(pid) or original(d, pid)))(m.pastas)
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    aba._entrar_na_linha(0)
    assert chamadas[-1] == 1


def test_abrir_no_explorer_usa_o_callback(aplicacao):
    abertos = []
    aba = AbaArmazenamento(modelo=ModeloFalso(), abrir_no_explorer=abertos.append)
    aba.atualizar()
    aba._abrir_grande(0)
    assert abertos == ["C:\\x.mp4"]


def test_pasta_sem_caminho_nao_abre_nada(aplicacao):
    m = ModeloFalso()
    m.caminho_da_pasta = lambda d, pid: None
    abertos = []
    aba = AbaArmazenamento(modelo=m, abrir_no_explorer=abertos.append)
    aba.atualizar()
    aba._entrar_na_linha(1)
    assert abertos == []


def test_limpeza_e_cacheada_pela_foto(aplicacao):
    m = ModeloFalso()
    chamadas = []
    original = m.limpeza
    m.limpeza = lambda: chamadas.append(1) or original()
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    assert "Avaliando regras" in aba._rotulo_limpeza.text()
    esperar(aba)
    aba.atualizar()
    esperar(aba)
    assert len(chamadas) == 1
    assert "videos.md sumiu" in aba.texto_visivel()
    aba._botao_reavaliar.click()
    esperar(aba)
    assert len(chamadas) == 2


def test_trabalhos_soltos_so_depois_de_terminar(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    sentinela = object()
    aba._trabalho = sentinela
    aba._duplicatas_prontas({"grupos": [], "cancelado": False, "nao_comparados": [], "descartados": []})
    assert aba._trabalho is sentinela
    aba._trabalho = None
    aba.atualizar()
    esperar(aba)
    assert aba._trabalho_limpeza is None


def test_fechar_espera_thread_viva(aplicacao, monkeypatch):
    m = ModeloFalso()
    m.arquivos_para_duplicatas = lambda: ["x"]

    def lenta(arquivos, ao_progredir=None, cancelado=None):
        while not cancelado():
            time.sleep(0.01)
        return {"grupos": [], "cancelado": True, "nao_comparados": [], "descartados": []}

    monkeypatch.setattr(armazenamento_aba.duplicatas, "procurar", lenta)
    aba = AbaArmazenamento(modelo=m)
    aba._procurar_duplicatas()
    t = aba._trabalho
    assert t.isRunning()
    aba.fechar()
    assert not t.isRunning()


def test_erro_na_thread_de_duplicatas_libera_os_botoes(aplicacao, monkeypatch):
    m = ModeloFalso()
    m.arquivos_para_duplicatas = lambda: ["x"]

    def explode(arquivos, ao_progredir=None, cancelado=None):
        raise OSError("disco sumiu")

    monkeypatch.setattr(armazenamento_aba.duplicatas, "procurar", explode)
    aba = AbaArmazenamento(modelo=m)
    aba._procurar_duplicatas()
    esperar(aba)
    assert aba._botao_duplicatas.isEnabled()
    assert not aba._botao_cancelar.isEnabled()
    assert "erro: OSError: disco sumiu" in aba.texto_visivel()


def test_excecao_do_modelo_vira_texto_e_o_resto_carrega(aplicacao):
    m = ModeloFalso()

    def quebra(disco):
        raise RuntimeError("foto corrompida")

    m.resumo = quebra
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    esperar(aba)
    texto = aba.texto_visivel()
    assert "erro: RuntimeError: foto corrompida" in texto
    assert "Free Fire" in texto
    assert "Users" in texto


def test_disco_abaixo_do_limite_fica_vermelho(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    por_texto = {c.disco: c.rotulo for c in aba._cartoes_discos}
    from mypc_monitor.gui import estilo
    assert estilo.SERIES["alerta"] in por_texto["E:"].styleSheet().lower()
    assert por_texto["C:"].styleSheet() == ""


def test_desconectado_sem_foto_nao_diz_desde_nunca():
    d = dict(ModeloFalso().discos()[2], foto_em=None)
    texto = armazenamento_aba.texto_disco(d)
    assert "nunca" not in texto
    assert texto == "Y: desconectado · sem foto"


def test_explorer_padrao_abre_o_pai_existente(tmp_path, monkeypatch):
    chamadas = []
    monkeypatch.setattr(armazenamento_aba.subprocess, "Popen", lambda args: chamadas.append(args))
    armazenamento_aba._abrir_no_explorer_padrao(str(tmp_path / "sumiu" / "x.mp4"))
    assert chamadas == [["explorer", str(tmp_path)]]
    arq = tmp_path / "a.txt"
    arq.write_text("x")
    armazenamento_aba._abrir_no_explorer_padrao(str(arq))
    assert chamadas[-1] == f'explorer /select,"{arq}"'


def test_explorer_padrao_nunca_levanta(tmp_path, monkeypatch):
    def explode(args):
        raise OSError("sem explorer")

    monkeypatch.setattr(armazenamento_aba.subprocess, "Popen", explode)
    armazenamento_aba._abrir_no_explorer_padrao(str(tmp_path))


def test_explorer_select_com_espaco_e_virgula_passa_string_pronta(tmp_path, monkeypatch):
    chamadas = []
    monkeypatch.setattr(armazenamento_aba.subprocess, "Popen", lambda args: chamadas.append(args))
    pasta = tmp_path / "Pasta com espacos"
    pasta.mkdir()
    arq = pasta / "x, y.mp4"
    arq.write_text("x")
    armazenamento_aba._abrir_no_explorer_padrao(str(arq))
    assert chamadas == ['explorer /select,"' + str(arq) + '"']
    assert isinstance(chamadas[0], str)


def _duplicatas_lentas(monkeypatch):
    def lenta(arquivos, ao_progredir=None, cancelado=None):
        while not cancelado():
            time.sleep(0.01)
        return {"grupos": [], "cancelado": True, "nao_comparados": [], "descartados": []}

    monkeypatch.setattr(armazenamento_aba.duplicatas, "procurar", lenta)


def test_botao_de_duplicatas_so_volta_depois_do_finished(aplicacao, monkeypatch):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba._botao_duplicatas.setEnabled(False)
    aba._trabalho = object()
    aba._duplicatas_prontas({"grupos": [], "cancelado": False, "nao_comparados": [], "descartados": []})
    assert not aba._botao_duplicatas.isEnabled()
    aba._trabalho = None
    m = ModeloFalso()
    m.arquivos_para_duplicatas = lambda: ["x"]
    _duplicatas_lentas(monkeypatch)
    aba = AbaArmazenamento(modelo=m)
    aba._procurar_duplicatas()
    t = aba._trabalho
    aba._procurar_duplicatas()
    assert aba._trabalho is t
    aba._cancelar_duplicatas()
    esperar(aba)
    assert aba._trabalho is None
    assert aba._botao_duplicatas.isEnabled()


def test_chave_pendente_e_usada_na_reavaliacao(aplicacao):
    m = ModeloFalso()
    liberar = threading.Event()
    chamadas = []
    original = m.limpeza

    def limpeza():
        chamadas.append(1)
        liberar.wait(5)
        return original()

    m.limpeza = limpeza
    foto = [2_000_000_000.0]
    discos_originais = m.discos
    m.discos = lambda: [dict(d, foto_em=foto[0]) if d["disco"] == "C:" else d for d in discos_originais()]
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    foto[0] = 2_000_000_500.0
    aba.atualizar()
    liberar.set()
    esperar(aba)
    esperar(aba)
    assert len(chamadas) == 2
    assert ("C:", 2_000_000_500.0) in aba._chave_limpeza


def test_excecao_na_limpeza_nao_culpa_o_regras_json(aplicacao):
    m = ModeloFalso()

    def quebra():
        raise OSError("foto travada")

    m.limpeza = quebra
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    esperar(aba)
    texto = aba._rotulo_limpeza.text()
    assert texto.startswith("erro ao avaliar as regras:") and "foto travada" in texto
    assert "regras.json" not in texto


TABELAS_COM_BARRA = ("_tabela_categorias", "_tabela_cresceram", "_tabela_programas",
                     "_tabela_pastas", "_tabela_grandes")


def test_coluna_de_caminho_e_interativa_o_fim_estica_e_tem_dica(aplicacao):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QHeaderView
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    for t in (aba._tabela_grandes, aba._tabela_limpeza, aba._tabela_cresceram,
              aba._tabela_programas, aba._tabela_pastas, aba._tabela_categorias):
        cab = t.horizontalHeader()
        assert cab.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
        assert cab.stretchLastSection()
        for j in range(1, t.columnCount() - 1):
            assert cab.sectionResizeMode(j) == QHeaderView.ResizeMode.ResizeToContents
        assert t.textElideMode() == Qt.TextElideMode.ElideMiddle
        assert t.alternatingRowColors()
    assert aba._tabela_grandes.item(0, 0).toolTip() == "C:\\x.mp4"
    assert aba._tabela_cresceram.item(0, 0).toolTip() == "C:\\Renders"


def test_coluna_0_ocupa_cerca_de_45_por_cento_ao_mostrar(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.resize(1800, 800)
    aba.show()
    aba.atualizar()
    esperar(aba)
    aba._sub.setCurrentIndex(1)
    QApplication.processEvents()
    t = aba._tabela_pastas
    ref = t.viewport().width()
    assert 0.35 * ref <= t.columnWidth(0) <= 0.55 * ref
    aba.fechar()


def _fracoes(tabela):
    return [tabela.item(i, 0).data(armazenamento_aba.PAPEL_FRACAO) for i in range(tabela.rowCount())]


def test_pastas_guardam_a_fracao_relativa_ao_maior(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    f = _fracoes(aba._tabela_pastas)
    assert f[0] == 1.0
    assert f[1] == pytest.approx(100 / (60 * GB))


def test_outras_tabelas_com_tamanho_guardam_fracao(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    assert _fracoes(aba._tabela_grandes) == [1.0]
    assert _fracoes(aba._tabela_categorias) == [1.0, 0.0]
    assert _fracoes(aba._tabela_programas) == [1.0, None]
    assert _fracoes(aba._tabela_cresceram) == [1.0]


def test_fracoes_nunca_dividem_por_zero():
    assert armazenamento_aba.fracoes([0, 0, None]) == [0.0, 0.0, None]
    assert armazenamento_aba.fracoes([]) == []
    assert armazenamento_aba.fracoes([5, -5, None, 10]) == [0.5, 0.5, None, 1.0]


def test_delegado_so_nas_tabelas_com_tamanho(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    for nome in TABELAS_COM_BARRA:
        d = getattr(aba, nome).itemDelegateForColumn(0)
        assert isinstance(d, armazenamento_aba.DelegadoBarra), nome
        assert getattr(aba, nome).itemDelegateForColumn(1) is not d
    for nome in ("_tabela_limpeza", "_tabela_duplicatas"):
        d = getattr(aba, nome).itemDelegateForColumn(0)
        assert not isinstance(d, armazenamento_aba.DelegadoBarra), nome


def test_limpeza_nao_guarda_fracao(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    assert all(f is None for f in _fracoes(aba._tabela_limpeza))


def test_delegado_pinta_barra_proporcional(aplicacao):
    from PyQt6.QtGui import QColor, QImage
    from PyQt6.QtWidgets import QStyleOptionViewItem
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    t = aba._tabela_programas
    t.setColumnWidth(0, 400)
    d = t.itemDelegateForColumn(0)
    for linha, esperado in ((0, True), (1, False)):
        img = QImage(400, 30, QImage.Format.Format_ARGB32)
        img.fill(QColor("#000000"))
        from PyQt6.QtGui import QPainter
        p = QPainter(img)
        opt = QStyleOptionViewItem()
        opt.rect = img.rect()
        opt.widget = t
        d.paint(p, opt, t.model().index(linha, 0))
        p.end()
        pintou = img.pixelColor(380, 15) != QColor("#000000")  # barra fina, no meio da altura
        assert pintou == esperado


def test_cabecalho_das_pastas_diz_varrido(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    cab = aba._tabela_pastas.horizontalHeaderItem(2).text()
    assert cab == "% do varrido"


def test_duplo_clique_em_arquivo_seleciona_o_proprio_arquivo(aplicacao):
    m = ModeloFalso()
    m.pastas = lambda d, pid=0: {
        "trilha": [(0, "C:")], "total_disco": 100 * GB,
        "linhas": [{"tipo": "arquivo", "id": None, "nome": "grande.mp4", "bytes": 3 * GB,
                    "fracao": 0.03, "itens": None},
                   {"tipo": "pequenos", "id": None, "nome": "4 arquivos menores que 1 MB",
                    "bytes": 100, "fracao": 0.0, "itens": 4}]}
    abertos = []
    aba = AbaArmazenamento(modelo=m, abrir_no_explorer=abertos.append)
    aba.atualizar()
    aba._entrar_na_linha(0)
    assert abertos == ["C:\\Users\\grande.mp4"]
    aba._entrar_na_linha(1)
    assert abertos[-1] == "C:\\Users"


def test_status_mostra_o_erro_do_ultimo_pedido_relevante(aplicacao):
    m = ModeloFalso()
    m.ultimo_pedido = lambda: {"estado": "com_erro", "erro": "boom"}
    aba = AbaArmazenamento(modelo=m)
    aba.atualizar()
    assert "Última varredura com erro: boom" in aba._estado_varredura.text()


# ---- auditoria 4: o que o dono passa a ver (hardlinks, nuvem, sumiu, duplicatas) ----

class ModeloComExtras(ModeloFalso):
    def __init__(self, nuvem_bytes=4 * GB, hardlink_bytes=193 * GB, sumiram=7):
        super().__init__()
        self._extras = {"nuvem_bytes": nuvem_bytes, "nuvem_arquivos": 661 if nuvem_bytes else 0,
                        "hardlink_bytes": hardlink_bytes, "hardlink_arquivos": 220 if hardlink_bytes else 0,
                        "sumiram": sumiram}

    def resumo(self, disco):
        res = super().resumo(disco)
        if res is not None:
            res.update(self._extras)
        return res

    def grandes(self, disco, categoria=None):
        return [{"caminho": "C:\\Renders\\_upload\\upload-x.mp4", "bytes": 3 * GB, "modificado": 1.0,
                 "categoria": "videos", "pasta": 0, "nlink": 2, "nuvem": 0},
                {"caminho": "C:\\OneDrive\\y.mp4", "bytes": 2 * GB, "modificado": 1.0,
                 "categoria": "videos", "pasta": 0, "nlink": None, "nuvem": 1}]

    def limpeza(self):
        return {"erro": None, "grupos": [
            {"id": "up", "motivo": "Cópia para upload", "acao": "apagar", "total": 1 * GB,
             "itens": [{"caminho": "Y:\\_upload\\upload-a.mp4", "bytes": 5 * GB, "modificado": 1.0,
                        "tipo": "arquivo", "observacao": "hardlink (não libera espaço)"},
                       {"caminho": "Y:\\_upload\\upload-b.mp4", "bytes": 2 * GB, "modificado": 1.0,
                        "tipo": "arquivo", "observacao": "sumiu do disco desde a foto"},
                       {"caminho": "Y:\\_upload\\upload-c.mp4", "bytes": 1 * GB, "modificado": 1.0,
                        "tipo": "arquivo", "observacao": None}],
             "erro": None, "nao_identificados": 0, "nota": None}]}


def test_resumo_mostra_nuvem_hardlinks_e_sumidos(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComExtras())
    aba.atualizar()
    esperar(aba)
    texto = aba.texto_visivel()
    assert "4,0 GB só na nuvem (não ocupam o disco)" in texto
    assert "193,0 GB em hardlinks (contados uma vez)" in texto
    assert "sumiram durante a varredura: 7" in texto
    aba.fechar()


def test_resumo_de_foto_antiga_diz_nao_medido_e_nao_zero(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComExtras(nuvem_bytes=None, hardlink_bytes=None, sumiram=None))
    aba.atualizar()
    esperar(aba)
    texto = aba._rotulo_resumo.text()
    assert "hardlinks e arquivos só na nuvem: não medidos nesta foto" in texto
    assert "GB só na nuvem" not in texto
    aba.fechar()


def test_resumo_sem_nada_na_nuvem_nao_poluem_o_rotulo(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComExtras(nuvem_bytes=0, hardlink_bytes=0, sumiram=0))
    aba.atualizar()
    esperar(aba)
    texto = aba._rotulo_resumo.text()
    assert "só na nuvem" not in texto and "hardlinks" not in texto and "sumiram" not in texto
    assert "não medidos" not in texto
    aba.fechar()


def test_grandes_marcam_hardlink_e_nuvem(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComExtras())
    aba.atualizar()
    esperar(aba)
    linhas = [aba._tabela_grandes.item(i, 0).text() for i in range(aba._tabela_grandes.rowCount())]
    assert "hardlink" in linhas[0]
    assert "só na nuvem" in linhas[1]
    aba.fechar()


def test_limpeza_mostra_a_observacao_e_o_total_sem_ela(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComExtras())
    aba.atualizar()
    esperar(aba)
    texto = aba.texto_visivel()
    assert "hardlink (não libera espaço)" in texto
    assert "sumiu do disco desde a foto" in texto
    assert "Sugestões somam 1,0 GB" in texto
    aba.fechar()


def _texto_duplicatas(aba):
    t = aba._tabela_duplicatas
    return "\n".join(t.item(i, j).text() for i in range(t.rowCount()) for j in range(t.columnCount())
                     if t.item(i, j) is not None)


def test_duplicatas_contam_hardlinks_e_nuvem_a_parte(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba._duplicatas_prontas({"grupos": [], "cancelado": False, "nao_comparados": [],
                             "descartados": [("C:\\a", "sumiu desde a foto")],
                             "hardlinks": ["Y:\\b", "Y:\\c"], "na_nuvem": ["C:\\d"],
                             "excluidos_categoria": 5})
    texto = _texto_duplicatas(aba)
    assert "mudaram ou sumiram desde a foto: 1" in texto
    assert "hardlinks (o mesmo arquivo com outro nome, não são cópias): 2" in texto
    assert "só na nuvem, não lidos: 1" in texto
    assert "sistema e programas fora da busca: 5" in texto
    aba.fechar()


def test_duplicatas_canceladas_mostram_os_grupos_ja_provados(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba._duplicatas_prontas({"grupos": [{"bytes": 2 * MB, "manter": "C:\\a", "copias": ["C:\\b"],
                                         "recuperavel": 2 * MB}],
                             "cancelado": True, "nao_comparados": [], "descartados": []})
    texto = _texto_duplicatas(aba)
    assert "cancelado" in texto and "já confirmados" in texto
    assert "C:\\a" in texto
    assert "descartado" not in texto
    aba.fechar()


class ModeloComTipos(ModeloFalso):
    def tipos(self):
        from mypc_monitor.armazenamento import tipos
        por_c = tipos.vazio()
        por_c.update(videos=(40 * GB, 120), imagens_de_disco=(12 * GB, 3), musicas=(5 * GB, 900))
        return {"discos": {"C:": por_c}, "total": dict(por_c)}


def test_sub_aba_por_tipo_mostra_tabela_e_grafico(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComTipos(), abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    titulos = [aba._sub.tabText(i) for i in range(aba._sub.count())]
    assert "Por tipo" in titulos
    t = aba._tabela_tipos
    assert t.item(0, 0).text() == "Vídeos"
    assert t.item(0, 1).text() == "40,0 GB"
    assert t.item(1, 0).text() == "Imagens de disco (ISO, VHD)"
    assert aba._grafico_tipos.fatias()[0][0] == "videos"
    aba.fechar()


def test_por_tipo_escolhe_todos_os_discos(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComTipos(), abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    aba._escopo_tipos.setCurrentText("Todos os discos")
    assert aba._tabela_tipos.item(0, 1).text() == "40,0 GB"
    aba.fechar()


def test_exportar_html_por_tipo(aplicacao, tmp_path):
    destino = tmp_path / "tipos.html"
    aba = AbaArmazenamento(modelo=ModeloComTipos(), abrir_no_explorer=lambda c: None)
    aba._pedir_destino = lambda sugestao: str(destino)
    aba.atualizar()
    esperar(aba)
    aba._exportar_tipos()
    assert "Vídeos" in destino.read_text(encoding="utf-8")
    aba.fechar()


def test_modelo_sem_tipos_nao_derruba_a_aba(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso(), abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    assert aba._tabela_tipos.rowCount() == 0
    aba.fechar()


def test_cada_disco_vira_um_cartao_com_barra_de_uso(aplicacao):
    # Visual Cockpit: discos lado a lado, cada um num cartao com a barra do
    # espaco usado (vermelha abaixo do limite); desconectado nao tem barra.
    from mypc_monitor.gui import estilo
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    cartoes = {c.disco: c for c in aba._cartoes_discos}
    discos = {d["disco"]: d for d in ModeloFalso().discos()}
    for nome, cartao in cartoes.items():
        d = discos[nome]
        assert cartao.objectName() == "cartao"
        if d["conectado"] and d["total"]:
            assert cartao.barra.fracao == pytest.approx(1 - d["livre"] / d["total"])
        else:
            assert cartao.barra.fracao is None
    assert cartoes["E:"].barra.cor == estilo.SERIES["alerta"]
    assert cartoes["C:"].barra.cor == estilo.SERIES["cpu"]


def test_cartao_de_disco_mostra_o_espaco_livre_em_numero_grande(aplicacao):
    from mypc_monitor.gui.programas_aba import formatar_bytes
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    cartoes = {c.disco: c for c in aba._cartoes_discos}
    assert cartoes["C:"].titulo.text() == "DISCO C · LIVRE"
    assert cartoes["C:"].numero.text() == formatar_bytes(112 * GB)
    assert cartoes["Y:"].numero.text() == "—"  # desconectado: sem numero inventado


def test_barra_fica_a_direita_do_nome_como_coluna_propria(aplicacao):
    # Maquete: nome | barra fina | numero. A barra fica na parte direita da
    # celula do nome, com trilho, sem passar por baixo do texto.
    from PyQt6.QtGui import QColor, QStandardItem, QStandardItemModel
    from PyQt6.QtWidgets import QTableView
    modelo = QStandardItemModel(1, 1)
    item = QStandardItem("")
    item.setData(1.0, armazenamento_aba.PAPEL_FRACAO)
    modelo.setItem(0, 0, item)
    vista = QTableView()
    vista.setModel(modelo)
    vista.setItemDelegateForColumn(0, armazenamento_aba.DelegadoBarra(vista, cor="#ff0000"))
    vista.horizontalHeader().hide()
    vista.verticalHeader().hide()
    vista.setColumnWidth(0, 300)
    vista.setRowHeight(0, 30)
    vista.resize(320, 60)
    vista.show()
    QApplication.processEvents()
    imagem = vista.viewport().grab().toImage()
    vermelho = [x for x in range(300) if QColor(imagem.pixel(x, 15)).red() > 200
                and QColor(imagem.pixel(x, 15)).green() < 80]
    vista.hide()
    assert vermelho and min(vermelho) > 120  # so' na parte direita


def test_por_tipo_desenha_anel_com_a_paleta_e_o_total_no_meio(aplicacao):
    # Maquete Cockpit: anel com as cores da paleta unica (as seis primeiras
    # fatias; o resto em neutro), total no centro, tabela ao lado.
    from PyQt6.QtGui import QColor
    aba = AbaArmazenamento(modelo=ModeloComTipos(), abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    g = aba._grafico_tipos
    cores = g.cores()
    assert cores[0] == estilo.SERIES["cpu"]
    assert len(cores) == len(g.fatias())
    assert g.texto_total().endswith("GB") or g.texto_total().endswith("TB")
    g.resize(220, 220)
    imagem = g.grab().toImage()
    # A primeira fatia comeca no topo do anel e anda no sentido horario.
    assert QColor(imagem.pixel(g.width() // 2 + 6, g.height() // 2 - 70)).name() == estilo.SERIES["cpu"]
    t = aba._tabela_tipos
    assert t.item(0, 0).data(armazenamento_aba.PAPEL_COR) == estilo.SERIES["cpu"]
    aba.fechar()


def test_por_tipo_vem_depois_de_pastas(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    titulos = [aba._sub.tabText(i) for i in range(aba._sub.count())]
    assert titulos.index("Por tipo") == titulos.index("Pastas") + 1


class ModeloComExtensoes(ModeloComTipos):
    def __init__(self):
        super().__init__()
        self.pedidos_ext = []

    def extensoes(self, disco, categoria=None, tipo=None):
        self.pedidos_ext.append((disco, categoria, tipo))
        return [{"extensao": ".pak", "rotulo": ".pak", "descricao": "pacote de dados de jogo",
                 "bytes": 30 * GB, "arquivos": 12},
                {"extensao": "", "rotulo": "(sem extensão)", "descricao": "sem extensão",
                 "bytes": 1 * GB, "arquivos": 900}]

    def grandes(self, disco, categoria=None, extensao=None):
        self.ultimo_grandes = (disco, categoria, extensao)
        return []


def _aba_com_extensoes():
    modelo = ModeloComExtensoes()
    aba = AbaArmazenamento(modelo=modelo, abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    return aba, modelo


def test_resumo_diz_onde_achar_os_arquivos(aplicacao):
    aba, _m = _aba_com_extensoes()
    assert "Pastas" in aba._dica_resumo.text() and "Arquivos grandes" in aba._dica_resumo.text()
    aba.fechar()


def test_clicar_numa_categoria_mostra_as_extensoes(aplicacao):
    aba, modelo = _aba_com_extensoes()
    aba._tabela_categorias.setCurrentCell(0, 0)
    esperar(aba)
    t = aba._tabela_detalhe
    assert t.item(0, 0).text() == ".pak"
    assert t.item(0, 3).text() == "pacote de dados de jogo"
    assert t.item(1, 0).text() == "(sem extensão)"
    assert modelo.pedidos_ext[-1][0] == "C:" and modelo.pedidos_ext[-1][1] is not None
    assert "O que há em" in aba._titulo_detalhe.text()
    aba.fechar()


def test_ver_maiores_da_categoria_vai_para_arquivos_grandes(aplicacao):
    aba, modelo = _aba_com_extensoes()
    aba._tabela_categorias.setCurrentCell(0, 0)
    aba._ver_maiores_do_detalhe()
    assert aba._sub.tabText(aba._sub.currentIndex()) == "Arquivos grandes"
    assert modelo.ultimo_grandes[1] == aba._detalhe["categoria"]
    aba.fechar()


def test_duplo_clique_numa_extensao_filtra_arquivos_grandes(aplicacao):
    aba, modelo = _aba_com_extensoes()
    aba._tabela_categorias.setCurrentCell(0, 0)
    aba._abrir_extensao(0)
    assert aba._sub.tabText(aba._sub.currentIndex()) == "Arquivos grandes"
    assert modelo.ultimo_grandes[2] == ".pak"
    assert ".pak" in aba._rotulo_grandes.text()
    aba.fechar()


def test_ir_para_pastas(aplicacao):
    aba, _m = _aba_com_extensoes()
    aba._ir_para_pastas()
    assert aba._sub.tabText(aba._sub.currentIndex()) == "Pastas"
    aba.fechar()


def test_por_tipo_clicar_mostra_extensoes_do_tipo(aplicacao):
    aba, modelo = _aba_com_extensoes()
    aba._tabela_tipos.setCurrentCell(0, 0)
    assert modelo.pedidos_ext[-1][2] == "videos"
    assert aba._tabela_detalhe_tipos.item(0, 0).text() == ".pak"
    aba.fechar()


def test_modelo_sem_extensoes_nao_derruba(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloComTipos(), abrir_no_explorer=lambda c: None)
    aba.atualizar()
    esperar(aba)
    aba._tabela_categorias.setCurrentCell(0, 0)
    assert aba._tabela_detalhe.rowCount() == 0
    aba.fechar()


def test_cartao_de_disco_nao_repete_o_espaco_livre(aplicacao):
    aba = AbaArmazenamento(modelo=ModeloFalso())
    aba.atualizar()
    esperar(aba)
    cartoes = {c.disco: c for c in aba._cartoes_discos}
    assert "livres" not in cartoes["C:"].rotulo.text()
    assert cartoes["C:"].rotulo.text().startswith("de ")
    assert "desconectado" in cartoes["Y:"].rotulo.text()
