import logging.handlers

from mypc_monitor import log as log_coletor


def test_configurar_grava_avisos_no_arquivo(tmp_path):
    caminho = tmp_path / "coletor.log"
    avisar = log_coletor.configurar(caminho)
    avisar("nao consegui ler o LibreHardwareMonitor -- recusada")
    conteudo = caminho.read_text(encoding="utf-8")
    assert "nao consegui ler o LibreHardwareMonitor" in conteudo


def test_configurar_cria_a_pasta_se_precisar(tmp_path):
    caminho = tmp_path / "sub" / "pasta" / "coletor.log"
    avisar = log_coletor.configurar(caminho)
    avisar("oi")
    assert caminho.exists()


def test_configurar_usa_rotacao_com_tamanho_e_backups_do_projeto(tmp_path):
    caminho = tmp_path / "coletor.log"
    log_coletor.configurar(caminho)
    logger = logging.getLogger(log_coletor.NOME_LOGGER)
    handlers = [
        h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    assert handlers
    handler = handlers[-1]
    assert handler.maxBytes == log_coletor.TAMANHO_MAXIMO_BYTES
    assert handler.backupCount == log_coletor.BACKUPS


def test_configurar_nao_derruba_quando_nao_consegue_abrir(tmp_path, monkeypatch):
    # Mesma regra central do projeto: falha de log nunca derruba o coletor.
    def mkdir_quebrado(*_args, **_kwargs):
        raise OSError("disco fora do ar")

    monkeypatch.setattr("pathlib.Path.mkdir", mkdir_quebrado)
    avisar = log_coletor.configurar(tmp_path / "sub" / "coletor.log")
    avisar("nao deveria lancar")  # nao pode levantar excecao


def test_ultimas_linhas_arquivo_inexistente_devolve_none(tmp_path):
    assert log_coletor.ultimas_linhas(tmp_path / "nao-existe.log") is None


def test_ultimas_linhas_devolve_so_as_3_ultimas(tmp_path):
    caminho = tmp_path / "coletor.log"
    caminho.write_text("um\ndois\ntres\nquatro\ncinco\n", encoding="utf-8")
    assert log_coletor.ultimas_linhas(caminho, n=3) == ["tres", "quatro", "cinco"]


def test_ultimas_linhas_arquivo_com_menos_linhas_que_n(tmp_path):
    caminho = tmp_path / "coletor.log"
    caminho.write_text("so uma linha\n", encoding="utf-8")
    assert log_coletor.ultimas_linhas(caminho, n=3) == ["so uma linha"]


def test_configurar_que_falhou_tenta_abrir_de_novo_no_aviso(tmp_path, monkeypatch):
    # E: ainda nao pronto no logon: o primeiro `configurar` falha. Sem nova
    # tentativa, nenhum aviso do processo inteiro (meses) chegaria ao arquivo.
    import pathlib

    mkdir_original = pathlib.Path.mkdir
    estado = {"quebrado": True}

    def mkdir_as_vezes(self, *args, **kwargs):
        if estado["quebrado"]:
            raise OSError("disco fora do ar")
        return mkdir_original(self, *args, **kwargs)

    monkeypatch.setattr("pathlib.Path.mkdir", mkdir_as_vezes)
    caminho = tmp_path / "sub" / "coletor.log"
    avisar = log_coletor.configurar(caminho)
    avisar("primeiro, perdido")
    assert not caminho.exists()

    estado["quebrado"] = False
    avisar("segundo, com o disco de volta")
    assert "segundo, com o disco de volta" in caminho.read_text(encoding="utf-8")
