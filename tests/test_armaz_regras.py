import json
import os
from pathlib import Path

import pytest

from mypc_monitor.armazenamento import foto, regras, varredura

DADOS = Path(__file__).parent / "dados"
MB = 1024 * 1024
DIA = 86400
AGORA = 2_000_000_000.0


def escrever(caminho, tamanho, idade_dias):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)
    t = AGORA - idade_dias * DIA
    os.utime(caminho, (t, t))


def montar_foto(tmp_path, raiz):
    """A pasta temporaria mora no C:, entao a foto entra no dicionario pela
    letra REAL do caminho -- e' pela letra que `regras` acha a foto."""
    r = varredura.varrer(str(raiz))
    destino = tmp_path / f"foto-{raiz.name}.db"
    nome_raiz = r.pastas[0]["nome"]
    foto.gravar(r, destino, nome_raiz[:2].upper())
    return foto.abrir(destino), nome_raiz


def fotos_de(con, nome_raiz):
    return {nome_raiz[:2].upper(): con}


def test_carregar_grava_o_padrao_quando_falta(tmp_path):
    caminho = tmp_path / "regras.json"
    config = regras.carregar(caminho)
    assert caminho.exists()
    assert config["limites_livre_gb"] == regras.PADRAO["limites_livre_gb"]
    assert {r["id"] for r in config["regras"]} == {"temporarios", "downloads-antigos", "lixeira"}
    assert config["notificar"]["script"] is None


def test_padrao_e_generico():
    texto = json.dumps(regras.PADRAO)
    for proibido in ("canais", "Y:", "E:", "PARA-EXCLUIR"):
        assert proibido not in texto
    downloads = [r for r in regras.PADRAO["regras"] if r["id"] == "downloads-antigos"][0]
    assert downloads["pastas"][0].endswith("Downloads")


def test_json_invalido_diz_a_linha(tmp_path):
    caminho = tmp_path / "regras.json"
    caminho.write_text('{\n  "limites_livre_gb": {\n  x\n}', encoding="utf-8")
    with pytest.raises(regras.ErroRegras, match="linha 3"):
        regras.carregar(caminho)


def test_conteudo_da_pasta(tmp_path):
    raiz = tmp_path / "Y"
    escrever(raiz / "PARA-EXCLUIR" / "video-32-v1" / "a.mp4", 5 * MB, 20)
    escrever(raiz / "PARA-EXCLUIR" / "solto.txt", 100, 20)
    escrever(raiz / "PARA-EXCLUIR" / "grande.mkv", 2 * MB, 1)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "px", "tipo": "conteudo_da_pasta",
                          "pasta": nome_raiz + "\\PARA-EXCLUIR", "idade_min_dias": 7,
                          "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    assert grupo["erro"] is None
    tipos = sorted((i["tipo"], i["bytes"]) for i in grupo["itens"])
    assert tipos == [("pasta", 5 * MB), ("pequenos", 100)]
    assert grupo["total"] == 5 * MB + 100


def test_regra_arquivos_so_ve_grandes_e_avisa(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "sub" / "upload-cn-01.mp4", 3 * MB, 10)
    escrever(raiz / "sub" / "upload-cn-02.mp4", 3 * MB, 1)
    escrever(raiz / "sub" / "outro.mp4", 3 * MB, 10)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["UPLOAD-*.mp4"],
                          "pastas": [nome_raiz + "\\"], "idade_min_dias": 7,
                          "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    assert [Path(i["caminho"]).name for i in grupo["itens"]] == ["upload-cn-01.mp4"]
    assert "1 MB" in grupo["nota"]






def test_pasta_de_disco_sem_foto_e_erro_visivel(tmp_path):
    config = {"regras": [{"id": "px", "tipo": "conteudo_da_pasta", "pasta": "Q:\\X",
                          "idade_min_dias": 0, "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, {"Q:": None}, AGORA)
    assert "sem foto" in grupo["erro"]


def test_uma_regra_com_erro_nao_impede_as_outras(tmp_path):
    config = {"regras": [
        {"id": "ruim", "tipo": "desconhecido", "acao": "a", "motivo": "m"},
        {"id": "px", "tipo": "conteudo_da_pasta", "pasta": "Q:\\X", "idade_min_dias": 0,
         "acao": "apagar", "motivo": "m"}]}
    grupos = regras.avaliar(config, {}, AGORA)
    assert [g["id"] for g in grupos] == ["ruim", "px"]
    assert "tipo" in grupos[0]["erro"]


def regra_canais(raiz, canais, idade=0):
    return {"id": "rp", "tipo": "canais", "idade_min_dias": idade, "acao": "a", "motivo": "m",
            "raizes": [raiz], "canais": canais}


def canal_cfg(nome, md, padrao="^video-(\\d+)$"):
    return {"nome": nome, "videos_md": str(md), "pasta": padrao, "coluna_chave": "#",
            "chave": "{n:d}", "coluna_estado": "Estado", "publicos": ["Público"]}


def test_arquivos_com_todos_os_discos_sem_foto_e_erro(tmp_path):
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["*.mp4"],
                          "pastas": ["Q:\\", "R:\\"], "idade_min_dias": 0,
                          "acao": "a", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, {}, AGORA)
    assert "discos sem foto: Q:, R:" in grupo["erro"]


def test_arquivos_com_disco_faltando_avisa_na_nota(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "sub" / "upload-a.mp4", 3 * MB, 10)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"],
                          "pastas": [nome_raiz + "\\", "Q:\\"], "idade_min_dias": 0,
                          "acao": "a", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    assert grupo["erro"] is None
    assert len(grupo["itens"]) == 1
    assert "1 MB" in grupo["nota"]
    assert "discos sem foto, não avaliados: Q:" in grupo["nota"]




def test_regex_sem_grupo_e_idade_em_texto_nao_abortam(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "Renders" / "video-1" / "v.mp4", 4 * MB, 30)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    md = tmp_path / "v.md"
    md.write_text("| # | Estado |\n|---|---|\n| 1 | Público |\n", encoding="utf-8")
    config = {"regras": [
        regra_canais(nome_raiz + "\\Renders", [canal_cfg("SemGrupo", md, "^video-1$")]),
        {"id": "px", "tipo": "conteudo_da_pasta", "pasta": nome_raiz + "\\Renders",
         "idade_min_dias": "7", "acao": "a", "motivo": "m"},
        {"id": "sem-campo", "tipo": "conteudo_da_pasta", "acao": "a", "motivo": "m"}]}
    grupos = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    assert all(g["erro"] for g in grupos)
    assert "campo ausente na regra" in grupos[2]["erro"]


def test_pasta_inexistente_na_foto_avisa_na_nota(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "a" / "x.mp4", 2 * MB, 10)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "px", "tipo": "conteudo_da_pasta",
                          "pasta": nome_raiz + "\\NAO-EXISTE", "idade_min_dias": 0,
                          "acao": "a", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    assert grupo["erro"] is None and grupo["itens"] == []
    assert "não existe na foto" in grupo["nota"]






def test_carregar_sem_conseguir_criar_o_arquivo_padrao_vira_erro_regras(tmp_path):
    arquivo = tmp_path / "arquivo.txt"
    arquivo.write_text("x", encoding="utf-8")
    with pytest.raises(regras.ErroRegras, match="não consegui criar"):
        regras.carregar(arquivo / "regras.json")


def test_carregar_json_que_nao_e_objeto_vira_erro_regras(tmp_path):
    caminho = tmp_path / "regras.json"
    caminho.write_text("[]", encoding="utf-8")
    with pytest.raises(regras.ErroRegras, match="objeto JSON"):
        regras.carregar(caminho)


# ---- auditoria 4: I2, M2, M6, M9 ----

def test_regras_json_com_bom_e_lido(tmp_path):
    """Notepad antigo e `Set-Content -Encoding UTF8` do PowerShell 5.1 gravam BOM."""
    caminho = tmp_path / "regras.json"
    caminho.write_bytes(b"\xef\xbb\xbf" + '{"limites_livre_gb": {"E:": 15}}'.encode("utf-8"))
    assert regras.carregar(caminho)["limites_livre_gb"] == {"E:": 15}


def test_hardlink_e_marcado_e_sai_do_total(tmp_path):
    raiz = tmp_path / "Y"
    escrever(raiz / "Renders" / "cidade" / "cidade.mp4", 4 * MB, 20)
    (raiz / "Renders" / "_upload").mkdir(parents=True)
    os.link(raiz / "Renders" / "cidade" / "cidade.mp4", raiz / "Renders" / "_upload" / "upload-cidade.mp4")
    escrever(raiz / "Renders" / "_upload" / "upload-outra.mp4", 3 * MB, 20)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"],
                          "pastas": [nome_raiz + "\\"], "idade_min_dias": 7,
                          "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    por_nome = {Path(i["caminho"]).name: i for i in grupo["itens"]}
    assert por_nome["upload-cidade.mp4"]["observacao"] == "hardlink (não libera espaço)"
    assert por_nome["upload-outra.mp4"]["observacao"] is None
    assert grupo["total"] == 3 * MB


def test_conteudo_da_pasta_marca_hardlink(tmp_path):
    raiz = tmp_path / "Y"
    escrever(raiz / "guardado" / "a.mp4", 2 * MB, 20)
    (raiz / "PARA-EXCLUIR").mkdir()
    os.link(raiz / "guardado" / "a.mp4", raiz / "PARA-EXCLUIR" / "a.mp4")
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "px", "tipo": "conteudo_da_pasta", "pasta": nome_raiz + "\\PARA-EXCLUIR",
                          "idade_min_dias": 0, "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA)
    [item] = grupo["itens"]
    assert item["observacao"] == "hardlink (não libera espaço)"
    assert grupo["total"] == 0


def test_item_que_sumiu_do_disco_e_marcado_e_sai_do_total(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "sub" / "upload-a.mp4", 3 * MB, 10)
    escrever(raiz / "sub" / "upload-b.mp4", 2 * MB, 10)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"],
                          "pastas": [nome_raiz + "\\"], "idade_min_dias": 7,
                          "acao": "apagar", "motivo": "m"}]}
    # So' o stat e' consultado; nada e' apagado de verdade.
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA,
                             existe=lambda c: not c.endswith("upload-a.mp4"))
    por_nome = {Path(i["caminho"]).name: i for i in grupo["itens"]}
    assert por_nome["upload-a.mp4"]["observacao"] == "sumiu do disco desde a foto"
    assert por_nome["upload-b.mp4"]["observacao"] is None
    assert grupo["total"] == 2 * MB










def test_regras_disco_desconectado_conta_no_total(tmp_path):
    raiz = tmp_path / "E"
    escrever(raiz / "sub" / "upload-a.mp4", 3 * MB, 10)
    con, nome_raiz = montar_foto(tmp_path, raiz)
    config = {"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"],
                          "pastas": [nome_raiz + chr(92)], "idade_min_dias": 7,
                          "acao": "apagar", "motivo": "m"}]}
    [grupo] = regras.avaliar(config, fotos_de(con, nome_raiz), AGORA, existe=lambda c: False)
    [item] = grupo["itens"]
    assert item["observacao"] == "disco desconectado (não conferido)"
    assert grupo["total"] == 3 * MB


