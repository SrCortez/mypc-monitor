import pytest

from mypc_monitor import banco
from mypc_monitor.gui.overlay_modelo import (
    IDADE_MAXIMA_S, ModeloOverlay, leitor_com_reabertura,
)


class ConexaoFalsa:
    def __init__(self, amostra=None, explodir=None):
        self.amostra = amostra
        self.explodir = explodir
        self.chamadas = 0

    def ultima_amostra_fake(self):
        self.chamadas += 1
        if self.explodir is not None:
            raise self.explodir
        return self.amostra


def montar(amostra=None, explodir=None, agora=1000.0):
    conexao = ConexaoFalsa(amostra=amostra, explodir=explodir)
    modelo = ModeloOverlay(
        ler_amostra=conexao.ultima_amostra_fake,
        relogio=lambda: agora,
    )
    return modelo, conexao


def test_amostra_fresca_produz_os_cinco_textos():
    amostra = {
        "timestamp": 999.0, "cpu_uso": 72.0, "gpu_uso": 58.0, "ram_uso": 40.0,
        "cpu_temp": 72.0, "gpu_temp": 58.0,
    }
    modelo, _ = montar(amostra=amostra, agora=1000.0)  # 1 s de idade
    modelo.atualizar()
    textos = modelo.textos()
    assert textos["cpu"] == "72%"
    assert textos["gpu"] == "58%"
    assert textos["ram"] == "40%"
    assert textos["cpu_temp"] == "72 °C"
    assert textos["gpu_temp"] == "58 °C"


def test_campo_individual_ausente_vira_traco_sozinho():
    amostra = {
        "timestamp": 999.0, "cpu_uso": 72.0, "gpu_uso": None, "ram_uso": 40.0,
        "cpu_temp": 72.0, "gpu_temp": None,
    }
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    textos = modelo.textos()
    assert textos["cpu"] == "72%"
    assert textos["gpu"] == "—"
    assert textos["gpu_temp"] == "—"
    assert textos["cpu_temp"] == "72 °C"


def test_amostra_mais_velha_que_o_limiar_vira_traco_em_tudo():
    amostra = {
        "timestamp": 1000.0 - IDADE_MAXIMA_S - 1, "cpu_uso": 72.0, "gpu_uso": 58.0,
        "ram_uso": 40.0, "cpu_temp": 72.0, "gpu_temp": 58.0,
    }
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    textos = modelo.textos()
    assert list(textos.values()) == ["—"] * 5


def test_amostra_no_limiar_exato_ainda_conta_como_fresca():
    amostra = {
        "timestamp": 1000.0 - IDADE_MAXIMA_S, "cpu_uso": 72.0, "gpu_uso": 58.0,
        "ram_uso": 40.0, "cpu_temp": 72.0, "gpu_temp": 58.0,
    }
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    assert modelo.textos()["cpu"] == "72%"


def test_sem_amostra_nenhuma_vira_traco_em_tudo():
    modelo, _ = montar(amostra=None)
    modelo.atualizar()
    assert list(modelo.textos().values()) == ["—"] * 5


def test_zero_e_zero_nunca_vira_traco():
    amostra = {
        "timestamp": 999.0, "cpu_uso": 0.0, "gpu_uso": 0.0, "ram_uso": 0.0,
        "cpu_temp": 0.0, "gpu_temp": 0.0,
    }
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    textos = modelo.textos()
    assert textos["cpu"] == "0%"
    assert textos["cpu_temp"] == "0 °C"


def test_banco_que_lanca_excecao_nao_derruba_o_modelo():
    # FALSIFICAR: tirar o try/except de `atualizar` deve deixar este vermelho.
    modelo, _ = montar(explodir=OSError("disco fora do ar"))
    modelo.atualizar()  # nao pode levantar
    assert list(modelo.textos().values()) == ["—"] * 5
    assert "disco fora do ar" in modelo.aviso()


def test_aviso_some_quando_a_leitura_volta():
    amostra = {
        "timestamp": 999.0, "cpu_uso": 72.0, "gpu_uso": 58.0, "ram_uso": 40.0,
        "cpu_temp": 72.0, "gpu_temp": 58.0,
    }
    conexao = ConexaoFalsa(explodir=OSError("boom"))
    modelo = ModeloOverlay(ler_amostra=conexao.ultima_amostra_fake, relogio=lambda: 1000.0)
    modelo.atualizar()
    assert modelo.aviso() != ""
    conexao.explodir = None
    conexao.amostra = amostra
    modelo.atualizar()
    assert modelo.aviso() == ""


def test_textos_antes_da_primeira_atualizacao_sao_tracos():
    modelo, _ = montar(amostra={"timestamp": 999.0, "cpu_uso": 72.0})
    assert list(modelo.textos().values()) == ["—"] * 5


# --- leitor_com_reabertura (F1/F3): o overlay nao pode ficar preso numa
# conexao quebrada -- precisa tentar abrir de novo a cada tique.


def test_leitor_com_reabertura_le_a_amostra_gravada(tmp_path):
    caminho = tmp_path / "overlay.db"
    escrita = banco.abrir(caminho)
    banco.gravar(escrita, 1000.0, {"cpu_uso": 55.0})
    escrita.close()

    ler = leitor_com_reabertura(caminho)
    amostra = ler()
    assert amostra["cpu_uso"] == pytest.approx(55.0)


def test_leitor_com_reabertura_tenta_de_novo_depois_de_falhar(tmp_path):
    # FALSIFICAR: se o leitor guardasse a conexao quebrada da primeira
    # chamada (ou o proprio banco.abrir_leitura nao existisse ainda), a
    # segunda chamada, depois de o arquivo ter sido criado, continuaria
    # falhando -- e' a mesma closure (o mesmo `ler`) que precisa se recuperar
    # sozinha, sem o chamador reconstrui-la.
    caminho = tmp_path / "nao-existe-ainda.db"
    ler = leitor_com_reabertura(caminho)

    with pytest.raises(Exception):
        ler()  # arquivo ainda nao existe -- falha esperada

    escrita = banco.abrir(caminho)  # agora o arquivo passa a existir
    banco.gravar(escrita, 2000.0, {"cpu_uso": 77.0})
    escrita.close()

    amostra = ler()  # mesma closure, sem reconstruir
    assert amostra["cpu_uso"] == pytest.approx(77.0)


# --- Auditoria 3-gui M6 (23/10/2026): o motivo dos tracos -----------------

def test_amostra_velha_diz_ha_quantos_minutos_o_coletor_parou():
    amostra = {"timestamp": 1000.0 - 200, "cpu_uso": 72.0}
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    assert modelo.aviso() == "coletor parado há 3 min"


def test_amostra_logo_acima_do_limiar_diz_menos_de_um_minuto_como_zero():
    # 61 s: ja' e' "parado" pelo limiar, e a conta inteira da' 1 min.
    amostra = {"timestamp": 1000.0 - IDADE_MAXIMA_S - 1, "cpu_uso": 72.0}
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    assert modelo.aviso() == "coletor parado há 1 min"


def test_amostra_fresca_nao_tem_aviso():
    amostra = {"timestamp": 1000.0 - IDADE_MAXIMA_S, "cpu_uso": 72.0}
    modelo, _ = montar(amostra=amostra, agora=1000.0)
    modelo.atualizar()
    assert modelo.aviso() == ""


def test_banco_sem_amostra_nenhuma_diz_isso():
    modelo, _ = montar(amostra=None)
    modelo.atualizar()
    assert modelo.aviso() == "nenhuma amostra no banco"
