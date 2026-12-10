from mypc_monitor.gui import overlay_preferencias


def test_arquivo_ausente_cai_no_padrao(tmp_path):
    dados = overlay_preferencias.carregar(tmp_path / "nao-existe.json")
    assert dados == {"x": None, "y": None}


def test_salva_e_carrega_de_volta(tmp_path):
    caminho = tmp_path / "overlay.json"
    overlay_preferencias.salvar({"x": 100, "y": 200}, caminho)
    dados = overlay_preferencias.carregar(caminho)
    assert dados == {"x": 100, "y": 200}


def test_arquivo_corrompido_cai_no_padrao(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text("{nao e json valido", encoding="utf-8")
    dados = overlay_preferencias.carregar(caminho)
    assert dados == {"x": None, "y": None}


def test_arquivo_que_nao_e_um_dict_cai_no_padrao(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text("[1, 2, 3]", encoding="utf-8")
    dados = overlay_preferencias.carregar(caminho)
    assert dados == {"x": None, "y": None}


def test_chave_desconhecida_e_ignorada(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text('{"x": 5, "y": 6, "lixo": "sim"}', encoding="utf-8")
    dados = overlay_preferencias.carregar(caminho)
    assert dados == {"x": 5, "y": 6}


def test_salvar_cria_a_pasta_se_precisar(tmp_path):
    caminho = tmp_path / "sub" / "pasta" / "overlay.json"
    overlay_preferencias.salvar({"x": 1, "y": 2}, caminho)
    assert caminho.exists()


# --- ligado / desligado (botao da janela principal) ---


def test_sem_escolha_salva_o_overlay_fica_desligado(tmp_path):
    assert overlay_preferencias.ligado(tmp_path / "nao-existe.json") is False


def test_arquivo_antigo_so_com_posicao_conta_como_desligado(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text('{"x": 5, "y": 6}', encoding="utf-8")
    assert overlay_preferencias.ligado(caminho) is False


def test_definir_ligado_e_ler_de_volta(tmp_path):
    caminho = tmp_path / "overlay.json"
    overlay_preferencias.definir_ligado(True, caminho)
    assert overlay_preferencias.ligado(caminho) is True
    overlay_preferencias.definir_ligado(False, caminho)
    assert overlay_preferencias.ligado(caminho) is False


def test_ligado_so_vale_com_true_de_verdade(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text('{"ligado": "sim"}', encoding="utf-8")
    assert overlay_preferencias.ligado(caminho) is False


def test_ligado_com_arquivo_corrompido_e_desligado(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text("{nao e json valido", encoding="utf-8")
    assert overlay_preferencias.ligado(caminho) is False


def test_definir_ligado_nao_apaga_a_posicao(tmp_path):
    caminho = tmp_path / "overlay.json"
    overlay_preferencias.salvar({"x": 100, "y": 200}, caminho)
    overlay_preferencias.definir_ligado(True, caminho)
    assert overlay_preferencias.carregar(caminho) == {"x": 100, "y": 200}


def test_salvar_a_posicao_nao_apaga_o_ligado(tmp_path):
    # O overlay grava a posicao ao travar; a janela principal grava o
    # "ligado". Sao dois processos no mesmo arquivo: um nao pode apagar o
    # que o outro escreveu.
    caminho = tmp_path / "overlay.json"
    overlay_preferencias.definir_ligado(True, caminho)
    overlay_preferencias.salvar({"x": 1, "y": 2}, caminho)
    assert overlay_preferencias.ligado(caminho) is True
    assert overlay_preferencias.carregar(caminho) == {"x": 1, "y": 2}


def test_salvar_sobre_arquivo_corrompido_regrava_do_zero(tmp_path):
    caminho = tmp_path / "overlay.json"
    caminho.write_text("{nao e json valido", encoding="utf-8")
    overlay_preferencias.definir_ligado(True, caminho)
    assert overlay_preferencias.ligado(caminho) is True
