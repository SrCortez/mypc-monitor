from mypc_monitor import preferencias


def test_arquivo_ausente_devolve_o_padrao(tmp_path):
    dados = preferencias.carregar(tmp_path / "nao-existe.json")
    assert dados["layout"] == preferencias.LAYOUT_PADRAO


def test_salva_e_carrega(tmp_path):
    caminho = tmp_path / "p.json"
    preferencias.salvar({"layout": "medidores"}, caminho)
    assert preferencias.carregar(caminho)["layout"] == "medidores"


def test_json_corrompido_nao_derruba_a_interface(tmp_path):
    caminho = tmp_path / "p.json"
    caminho.write_text("{isto nao e json", encoding="utf-8")
    assert preferencias.carregar(caminho)["layout"] == preferencias.LAYOUT_PADRAO


def test_layout_desconhecido_volta_ao_padrao(tmp_path):
    caminho = tmp_path / "p.json"
    caminho.write_text('{"layout": "holograma"}', encoding="utf-8")
    assert preferencias.carregar(caminho)["layout"] == preferencias.LAYOUT_PADRAO


def test_salvar_cria_a_pasta(tmp_path):
    caminho = tmp_path / "sub" / "p.json"
    preferencias.salvar({"layout": "graficos"}, caminho)
    assert caminho.exists()


def test_menu_fixo_padrao_e_falso(tmp_path):
    assert preferencias.carregar(tmp_path / "nao-existe.json")["menu_fixo"] is False


def test_menu_fixo_so_aceita_booleano(tmp_path):
    arquivo = tmp_path / "p.json"
    arquivo.write_text('{"menu_fixo": "sim"}', encoding="utf-8")
    assert preferencias.carregar(arquivo)["menu_fixo"] is False
    arquivo.write_text('{"menu_fixo": true}', encoding="utf-8")
    assert preferencias.carregar(arquivo)["menu_fixo"] is True


def test_salvar_mescla_e_nao_apaga_a_outra_preferencia(tmp_path):
    # O layout da aba Ao vivo e o alfinete do menu sao gravados por pecas
    # diferentes da janela: salvar um nao pode apagar o outro.
    arquivo = tmp_path / "p.json"
    preferencias.salvar({"menu_fixo": True}, arquivo)
    preferencias.salvar({"layout": "medidores"}, arquivo)
    dados = preferencias.carregar(arquivo)
    assert dados == {"layout": "medidores", "menu_fixo": True}
