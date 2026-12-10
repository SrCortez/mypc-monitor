import pytest

# importorskip TEM de vir antes de qualquer import que puxe PyQt6 --
# mypc_monitor.gui.cartao importa PyQt6 no topo, entao importa-lo primeiro
# faria o arquivo quebrar com ImportError em vez de pular.
pytest.importorskip("PyQt6")

from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import estilo  # noqa: E402
from mypc_monitor.gui.cartao import TRACO, Cartao, formatar_valor  # noqa: E402
from mypc_monitor.gui.medidor import Medidor  # noqa: E402
from mypc_monitor.gui.processos_painel import PainelProcessos  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_formatar_valor_ausente_vira_traco():
    assert formatar_valor(None, "%") == "—"


def test_formatar_percentual_sem_casas():
    assert formatar_valor(64.4, "%") == "64%"


def test_percentual_abaixo_de_um_nao_vira_zero():
    # Regra 1 ao contrario: GPU de processo a 0,4% aparecia como "0%" --
    # medido acima de zero exibido como zero. Abaixo de 1%, uma casa decimal.
    assert formatar_valor(0.4, "%") == "0,4%"
    assert formatar_valor(0.96, "%") == "1,0%"


def test_percentual_minusculo_vira_menor_que_um_decimo():
    # 0,01% e' a menor grandeza que o banco guarda (fator 100). Com uma casa
    # ela arredondaria para "0,0%" -- zero de novo, por outro caminho.
    assert formatar_valor(0.01, "%") == "<0,1%"
    assert formatar_valor(0.049, "%") == "<0,1%"


def test_percentual_zero_exato_continua_zero():
    # Zero e' zero, nunca ausencia -- e tambem nunca "<0,1%".
    assert formatar_valor(0.0, "%") == "0%"


def test_formatar_megabytes_com_separador_decimal_brasileiro():
    assert formatar_valor(4300.0, "MB") == "4,2 GB"


def test_cartao_mostra_o_valor(aplicacao):
    cartao = Cartao()
    cartao.atualizar({
        "chave": "cpu", "titulo": "CPU", "valor": 64.0, "unidade": "%",
        "detalhe": "62 °C", "serie": [60.0, 64.0], "cor": "#4fd1e0",
    })
    assert "64%" in cartao.texto_valor()
    assert cartao.texto_detalhe() == "62 °C"


def test_cartao_com_valor_ausente_nao_quebra(aplicacao):
    cartao = Cartao()
    cartao.atualizar({
        "chave": "gpu", "titulo": "GPU", "valor": None, "unidade": "%",
        "detalhe": "", "serie": [None], "cor": "#f0b429",
    })
    assert cartao.texto_valor() == "—"


def test_formatar_megabytes_pequeno_continua_em_mb():
    # Memoria por processo: 40 MB nao pode virar "0,0 GB".
    assert formatar_valor(40.0, "MB") == "40 MB"


def cartao_falso(valor, cor="#4fd1e0"):
    fracao = None if valor is None else max(0.0, min(1.0, valor / 100.0))
    return {"chave": "cpu", "titulo": "CPU", "valor": valor, "unidade": "%",
            "detalhe": "", "serie": [valor], "cor": cor, "fracao": fracao}


def test_medidor_mostra_o_valor(aplicacao):
    medidor = Medidor()
    medidor.atualizar(cartao_falso(64.0))
    assert medidor.texto_valor() == "64%"


def test_medidor_com_valor_ausente_mostra_traco(aplicacao):
    medidor = Medidor()
    medidor.atualizar(cartao_falso(None))
    assert medidor.texto_valor() == "—"


def test_medidor_sem_nenhum_dado_mostra_traco(aplicacao):
    # Paridade com o Cartao, que ja nasce mostrando "—".
    assert Medidor().texto_valor() == "—"


def cores_desenhadas(pixmap):
    """Cores presentes na imagem, amostradas de 3 em 3 pixels."""
    imagem = pixmap.toImage()
    return {
        imagem.pixel(x, y)
        for y in range(0, imagem.height(), 3)
        for x in range(0, imagem.width(), 3)
    }


def test_medidor_sem_dados_desenha_o_arco_de_fundo(aplicacao):
    # O bug era sair cedo do paintEvent, deixando o widget em BRANCO enquanto
    # o Cartao ja mostrava "—". Um teste de "grab() nao lancou" NAO pega isso:
    # e' preciso olhar os pixels. Widget em branco tem uma cor so.
    medidor = Medidor()
    medidor.resize(140, 140)
    assert len(cores_desenhadas(medidor.grab())) > 1


def test_medidor_desenha_o_arco_na_cor_do_cartao(aplicacao):
    medidor = Medidor()
    medidor.atualizar(cartao_falso(80.0, cor="#4fd1e0"))
    medidor.resize(140, 140)
    assert QColor("#4fd1e0").rgb() in cores_desenhadas(medidor.grab())


def test_medidor_satura_valor_fora_da_faixa(aplicacao):
    # Um sensor pode reportar acima de 100; o arco satura em vez de estourar.
    medidor = Medidor()
    medidor.atualizar(cartao_falso(140.0))
    medidor.resize(120, 120)
    medidor.grab()
    assert medidor.texto_valor() == "140%"


def test_medidor_desenha_o_titulo(aplicacao):
    # Sem isto, os quatro medidores (CPU/GPU/Memoria/VRAM) ficam identicos na
    # tela -- so' o arco e o numero, sem dizer de qual dado se trata cada um.
    medidor = Medidor()
    medidor.atualizar(cartao_falso(64.0))
    medidor.resize(140, 140)
    assert QColor(estilo.TEXTO_FRACO).rgb() in cores_desenhadas(medidor.grab())


def test_medidor_usa_a_fracao_e_nao_o_valor(aplicacao):
    # O bug: VRAM em MB (957) virava fracao 9,57 e o arco enchia sempre.
    medidor = Medidor()
    medidor.resize(160, 160)
    medidor.atualizar({"chave": "vram", "titulo": "VRAM", "valor": 957.0,
                       "unidade": "MB", "detalhe": "", "serie": [957.0],
                       "cor": "#4ade80", "fracao": 0.12})
    cheio = Medidor()
    cheio.resize(160, 160)
    cheio.atualizar({"chave": "vram", "titulo": "VRAM", "valor": 957.0,
                     "unidade": "MB", "detalhe": "", "serie": [957.0],
                     "cor": "#4ade80", "fracao": 1.0})
    verde = QColor("#4ade80").rgb()
    # Comparacao de area pintada: 12% tem de pintar menos que 100%.
    assert _pixels_da_cor(medidor.grab(), verde) < _pixels_da_cor(cheio.grab(), verde)


def _pixels_da_cor(pixmap, rgb):
    imagem = pixmap.toImage()
    return sum(
        1
        for y in range(imagem.height())
        for x in range(imagem.width())
        if imagem.pixel(x, y) == rgb
    )


def test_painel_de_processos_lista_os_seis(aplicacao):
    painel = PainelProcessos()
    painel.atualizar({
        "cpu": [("ffmpeg.exe", 71.0), ("chrome.exe", 9.0)],
        "memoria": [("chrome.exe", 3100.0), ("Code.exe", 1400.0)],
        "gpu": [("ffmpeg.exe", 86.0), ("dwm.exe", 4.0)],
    })
    assert "ffmpeg.exe" in painel.texto()
    assert "Code.exe" in painel.texto()


def test_painel_com_gpu_vazia_mostra_traco(aplicacao):
    painel = PainelProcessos()
    painel.atualizar({"cpu": [], "memoria": [], "gpu": []})
    assert "—" in painel.texto()


def test_painel_de_processos_nao_estica_na_vertical(aplicacao):
    # Sao sempre seis linhas: o espaco que sobra pertence aos cartoes.
    from PyQt6.QtWidgets import QSizePolicy

    painel = PainelProcessos()
    assert painel.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Maximum


def test_painel_de_processos_mostra_traco_na_metrica_nao_medida(aplicacao):
    # `None` e' "nao medido"; `[]` e' "medido e ninguem acima de zero". Na
    # tela os dois continuam virando traco -- o que muda e' que o painel passa a
    # distinguir os dois sem teste de falsy.
    painel = PainelProcessos()
    painel.atualizar({"cpu": None, "memoria": [("claude", 2820.6)], "gpu": []})
    partes = painel.texto().split(" | ")
    assert partes[0] == TRACO and partes[1] == TRACO
    assert partes[2].startswith("claude")
    assert partes[3] == TRACO
    assert partes[4] == TRACO and partes[5] == TRACO


def test_painel_com_tres_linhas(aplicacao):
    painel = PainelProcessos(linhas=3)
    painel.atualizar({
        "cpu": [("a", 3.0), ("b", 2.0), ("c", 1.0)],
        "memoria": [], "gpu": [],
    })
    partes = painel.texto().split(" | ")
    assert len(partes) == 9
    assert partes[2].startswith("c")


def test_painel_padrao_continua_com_duas_linhas(aplicacao):
    # A aba Ao vivo nao pode mudar.
    painel = PainelProcessos()
    painel.atualizar({"cpu": [], "memoria": [], "gpu": []})
    assert len(painel.texto().split(" | ")) == 6


def test_painel_mostra_e_esconde_o_cabecalho(aplicacao):
    painel = PainelProcessos()
    assert painel.cabecalho_visivel() is False
    painel.atualizar({"cpu": [], "memoria": [], "gpu": []}, cabecalho="processos · média")
    assert painel.cabecalho_visivel() is True
    assert painel.texto_cabecalho() == "processos · média"
    painel.atualizar({"cpu": [], "memoria": [], "gpu": []})
    assert painel.cabecalho_visivel() is False


def test_painel_limpo_nao_mostra_traco(aplicacao):
    # Fora do grafico nao ha medida nenhuma: um traco diria "medido e ninguem
    # acima de zero", o que e' falso.
    painel = PainelProcessos(linhas=3)
    painel.atualizar({"cpu": [("a", 1.0)], "memoria": [], "gpu": []})
    painel.limpar("passe o mouse")
    assert painel.texto_cabecalho() == "passe o mouse"
    assert painel.cabecalho_visivel() is True
    assert set(painel.texto().split(" | ")) == {""}
    assert len(painel.texto().split(" | ")) == 9


def test_painel_rotula_metrica_nao_medida(aplicacao):
    painel = PainelProcessos(linhas=3, rotular_nao_medido=True)
    painel.atualizar({"cpu": None, "memoria": [], "gpu": [("a", 1.0)]})
    partes = painel.texto().split(" | ")
    assert partes[0:3] == ["— não medido", "", ""]
    assert partes[3:6] == [TRACO, TRACO, TRACO]
    assert partes[6].startswith("a")


def test_taxa_abaixo_de_1024_fica_em_kb_por_segundo():
    assert formatar_valor(500.0, "KB/s") == "500 KB/s"


def test_taxa_a_partir_de_1024_vira_mb_por_segundo_com_uma_casa():
    assert formatar_valor(1024.0, "KB/s") == "1,0 MB/s"
    assert formatar_valor(2560.0, "KB/s") == "2,5 MB/s"


def test_taxa_logo_abaixo_da_fronteira_nao_vira_mb():
    assert formatar_valor(1023.0, "KB/s") == "1023 KB/s"


def test_taxa_medida_abaixo_de_1_kb_nao_vira_zero():
    # Regra 1 ao contrario: 0,4 KB/s foi medido e e' maior que zero.
    assert formatar_valor(0.4, "KB/s") == "<1 KB/s"


def test_taxa_zero_exata_continua_zero():
    assert formatar_valor(0.0, "KB/s") == "0 KB/s"


def test_taxa_ausente_vira_traco():
    assert formatar_valor(None, "KB/s") == TRACO


def test_watts_e_rpm_usam_o_formato_generico_e_zero_e_zero():
    # Ja passam antes desta tarefa (caem no formato generico): documentam o
    # contrato, nao sao um vermelho. Ventoinha parada e' um fato medido.
    assert formatar_valor(45.3, "W") == "45 W"
    assert formatar_valor(1200.0, "RPM") == "1200 RPM"
    assert formatar_valor(0.0, "RPM") == "0 RPM"
    assert formatar_valor(None, "RPM") == TRACO
