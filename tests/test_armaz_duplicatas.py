import os

from mypc_monitor.armazenamento import duplicatas

MB = 1024 * 1024


def criar(caminho, conteudo, mtime):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    os.utime(caminho, (mtime, mtime))
    return {"caminho": str(caminho), "bytes": len(conteudo), "modificado": mtime}


def test_identicos_viram_grupo_e_a_mais_antiga_fica(tmp_path):
    dados = os.urandom(2 * MB)
    a = criar(tmp_path / "a" / "x.mp4", dados, 2_000)
    b = criar(tmp_path / "b" / "x.mp4", dados, 1_000)
    r = duplicatas.procurar([a, b])
    [g] = r["grupos"]
    assert g["manter"] == b["caminho"]
    assert g["copias"] == [a["caminho"]]
    assert g["recuperavel"] == 2 * MB


def test_mesmo_tamanho_comeco_e_fim_mas_meio_diferente_nao_e_duplicata(tmp_path):
    base = bytearray(os.urandom(3 * MB))
    outro = bytearray(base)
    outro[len(base) // 2] ^= 0xFF
    a = criar(tmp_path / "a.bin", bytes(base), 1)
    b = criar(tmp_path / "b.bin", bytes(outro), 1)
    assert duplicatas.procurar([a, b])["grupos"] == []


def test_tamanho_unico_nem_e_lido(tmp_path, monkeypatch):
    lidos = []
    real = duplicatas._hash_parcial
    monkeypatch.setattr(duplicatas, "_hash_parcial", lambda c, t: lidos.append(c) or real(c, t))
    a = criar(tmp_path / "a.bin", os.urandom(MB), 1)
    b = criar(tmp_path / "b.bin", os.urandom(MB + 1), 1)
    duplicatas.procurar([a, b])
    assert lidos == []


def test_arquivo_que_mudou_ou_sumiu_e_descartado_com_motivo(tmp_path):
    dados = os.urandom(MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    b = criar(tmp_path / "b.bin", dados, 1)
    c = criar(tmp_path / "c.bin", dados, 1)
    (tmp_path / "b.bin").write_bytes(dados + b"x")
    os.remove(tmp_path / "c.bin")
    r = duplicatas.procurar([a, b, c])
    motivos = dict(r["descartados"])
    assert "mudou" in motivos[b["caminho"]]
    assert "sumiu" in motivos[c["caminho"]]
    assert r["grupos"] == []


def test_cancelar_para_e_marca(tmp_path):
    dados = os.urandom(MB)
    arquivos = [criar(tmp_path / f"{i}.bin", dados, 1) for i in range(4)]
    r = duplicatas.procurar(arquivos, cancelado=lambda: True)
    assert r["cancelado"] is True
    assert r["grupos"] == []


def test_progresso_em_bytes_sobre_dois_stages(tmp_path):
    progresso_chamadas = []
    def ao_progredir(feitos, total):
        progresso_chamadas.append((feitos, total))

    dados = os.urandom(3 * MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    b = criar(tmp_path / "b.bin", dados, 2)
    r = duplicatas.procurar([a, b], ao_progredir=ao_progredir)

    assert len(progresso_chamadas) > 0
    assert all(f <= t for f, t in progresso_chamadas), "progresso deve ser não-decrescente"
    assert progresso_chamadas[-1][0] == progresso_chamadas[-1][1], "última chamada deve ter feitos == total"
    assert len(progresso_chamadas) > 2, "deve ter chamadas de progresso durante full-hash além da partial"
    assert any(chamadas[1] > 2 * duplicatas.PEDACO for chamadas in progresso_chamadas), "total deve refletir bytes durante full-hash"
    assert r["grupos"] != [], "os dois arquivos devem ser duplicatas"


def test_progresso_com_arquivo_vanido(tmp_path):
    progresso_chamadas = []
    def ao_progredir(feitos, total):
        progresso_chamadas.append((feitos, total))

    dados = os.urandom(MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    b = criar(tmp_path / "b.bin", dados, 1)
    c = criar(tmp_path / "c.bin", dados, 1)
    os.remove(tmp_path / "b.bin")

    r = duplicatas.procurar([a, b, c], ao_progredir=ao_progredir)

    assert len(progresso_chamadas) > 0, "deve ter chamadas de progresso mesmo com arquivo desaparecido"
    assert progresso_chamadas[-1][0] == progresso_chamadas[-1][1], "última chamada deve ter feitos == total"


def test_cancelar_durante_full_hash(tmp_path):
    contador = [0]
    def cancelado_apos_n():
        contador[0] += 1
        return contador[0] > 8

    dados = os.urandom(4 * MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    b = criar(tmp_path / "b.bin", dados, 2)
    r = duplicatas.procurar([a, b], cancelado=cancelado_apos_n)

    assert r["cancelado"] is True
    assert r["grupos"] == []


def test_hardlinks_nao_sao_duplicatas(tmp_path):
    dados = os.urandom(2 * MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    link_path = tmp_path / "b.bin"
    os.link(a["caminho"], str(link_path))
    b = {"caminho": str(link_path), "bytes": len(dados), "modificado": 1}

    r = duplicatas.procurar([a, b])
    assert r["grupos"] == [], "hardlinks devem ser excluídos de duplicatas"


# ---- auditoria 4: I3, M4, M5, M8 ----

def test_hardlinks_sao_contados_a_parte_e_nao_como_descartados(tmp_path):
    dados = os.urandom(2 * MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    os.link(a["caminho"], str(tmp_path / "b.bin"))
    b = {"caminho": str(tmp_path / "b.bin"), "bytes": len(dados), "modificado": 1}
    r = duplicatas.procurar([a, b])
    assert r["descartados"] == []
    assert len(r["hardlinks"]) == 1


def test_placeholder_de_nuvem_nunca_e_aberto(tmp_path, monkeypatch):
    """Ler um placeholder do OneDrive o baixaria. Vale pela flag da foto e,
    para foto antiga sem a flag, pelo atributo lido sem abrir o arquivo."""
    dados = os.urandom(2 * MB)
    a = criar(tmp_path / "a.bin", dados, 1)
    b = criar(tmp_path / "b.bin", dados, 2)
    c = criar(tmp_path / "c.bin", dados, 3)
    b["nuvem"] = 1
    abertos = []
    real_open = open

    def open_espiao(caminho, *args, **kwargs):
        abertos.append(str(caminho))
        return real_open(caminho, *args, **kwargs)

    monkeypatch.setattr("builtins.open", open_espiao)
    atributos = {a["caminho"]: 0x20, b["caminho"]: 0x20, c["caminho"]: 0x400000 | 0x20}
    r = duplicatas.procurar([a, b, c], atributos=lambda caminho: atributos[caminho])
    assert b["caminho"] not in abertos and c["caminho"] not in abertos
    assert sorted(r["na_nuvem"]) == sorted([b["caminho"], c["caminho"]])
    assert r["grupos"] == []


def test_atributos_padrao_le_o_arquivo_real_sem_erro(tmp_path):
    a = criar(tmp_path / "a.bin", b"x", 1)
    assert duplicatas.atributos_do_arquivo(a["caminho"]) & 0x400000 == 0
    assert duplicatas.atributos_do_arquivo(str(tmp_path / "nao-existe")) is None


def test_cancelar_mantem_os_grupos_ja_provados(tmp_path, monkeypatch):
    d1 = os.urandom(2 * MB)
    d2 = os.urandom(3 * MB)
    a = criar(tmp_path / "a.bin", d1, 1)
    b = criar(tmp_path / "b.bin", d1, 2)
    c = criar(tmp_path / "c.bin", d2, 1)
    d = criar(tmp_path / "d.bin", d2, 2)
    completos = [0]
    real = duplicatas._hash_completo

    def hash_contado(caminho, cancelado_, ao_progredir=None):
        h = real(caminho, cancelado_, ao_progredir)
        if h is not None:
            completos[0] += 1
        return h

    monkeypatch.setattr(duplicatas, "_hash_completo", hash_contado)
    # Cancela assim que o primeiro grupo (2 hashes completos) fica provado.
    r = duplicatas.procurar([a, b, c, d], cancelado=lambda: completos[0] >= 2)
    assert r["cancelado"] is True
    assert len(r["grupos"]) == 1
    assert r["grupos"][0]["bytes"] in (2 * MB, 3 * MB)
    assert len(r["grupos"][0]["copias"]) == 1


def test_sistema_e_programas_ficam_de_fora_por_padrao(tmp_path):
    dados = os.urandom(2 * MB)
    a = criar(tmp_path / "a.dll", dados, 1)
    b = criar(tmp_path / "b.dll", dados, 2)
    c = criar(tmp_path / "c.dll", dados, 3)
    a["categoria"] = "programas"
    b["categoria"] = "sistema"
    c["categoria"] = "outros"
    r = duplicatas.procurar([a, b, c])
    assert r["grupos"] == []
    assert r["excluidos_categoria"] == 2
    r = duplicatas.procurar([a, b, c], excluir_categorias=())
    assert len(r["grupos"]) == 1
