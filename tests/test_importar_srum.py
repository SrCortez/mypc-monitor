import json
import subprocess
from pathlib import Path

import pytest

from mypc_monitor import banco, importar_srum

CAPTURA = Path(__file__).parent / "dados" / "srum-capturado.json"
AGORA = 1789710000.0


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def ler_captura(_caminho):
    bruto = json.loads(CAPTURA.read_text(encoding="utf-8"))
    bruto["mapa"] = {idx: texto for idx, texto in bruto["mapa"]}
    return bruto


def relogio_fixo():
    return AGORA


def importar(conexao, **opcoes):
    padrao = dict(relogio=relogio_fixo, extrair=lambda: Path("copia.dat"),
                  ler=ler_captura, minimo_horas=1)
    padrao.update(opcoes)
    return importar_srum.importar(conexao, **padrao)


def test_importacao_boa_grava_e_registra_ok(conexao):
    resultado = importar(conexao)
    assert resultado["estado"] == "ok"
    ultima = banco.ultima_importacao_srum(conexao)
    assert ultima["estado"] == "ok"
    assert ultima["horas"] == resultado["horas"]
    assert resultado["horas"] > 5
    linhas = banco.ler_srum_horas(conexao, 1789706340.0, 1789706341.0)
    claude = [l for l in linhas if l["nome"] == "claude"]
    assert claude[0]["entrada_s"] == 524


def test_falha_ao_extrair_vai_para_quarentena_com_a_etapa(conexao):
    def extrair():
        raise importar_srum.Quarentena("extrair", "sem privilégio de administrador")

    resultado = importar(conexao, extrair=extrair)
    assert resultado == {"estado": "quarentena", "etapa": "extrair",
                         "motivo": "sem privilégio de administrador"}
    assert banco.ultima_importacao_srum(conexao)["estado"] == "quarentena"
    assert conexao.execute("SELECT COUNT(*) FROM srum_horas").fetchone()[0] == 0


def test_excecao_qualquer_ao_extrair_tambem_e_quarentena_de_extrair(conexao):
    def extrair():
        raise OSError("disco E: fora do ar")

    resultado = importar(conexao, extrair=extrair)
    assert (resultado["etapa"], resultado["motivo"]) == ("extrair", "disco E: fora do ar")


def test_arquivo_ilegivel_e_quarentena_de_converter(conexao):
    def ler(_caminho):
        raise ValueError("pagina ESE corrompida")

    resultado = importar(conexao, ler=ler)
    assert resultado["etapa"] == "converter"


def test_validacao_que_falha_nao_grava_nada(conexao):
    resultado = importar(conexao, minimo_horas=10_000)
    assert resultado["etapa"] == "validar"
    assert "horas" in resultado["motivo"]
    assert conexao.execute("SELECT COUNT(*) FROM srum_horas").fetchone()[0] == 0


def test_falha_ao_gravar_e_quarentena_de_alimentar(conexao, monkeypatch):
    def quebrado(*_args):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(banco, "gravar_srum_horas", quebrado)
    resultado = importar(conexao)
    assert (resultado["etapa"], resultado["motivo"]) == ("alimentar", "disco cheio")


def test_extrair_sem_administrador_nao_roda_o_esentutl(tmp_path):
    chamadas = []
    with pytest.raises(importar_srum.Quarentena) as erro:
        importar_srum.copiar_srum(destino=tmp_path / "c.dat", administrador=lambda: False,
                              rodar=lambda *a, **k: chamadas.append(a))
    assert erro.value.etapa == "extrair"
    assert erro.value.motivo == "sem privilégio de administrador"
    assert chamadas == []


def test_extrair_apaga_a_copia_velha_e_chama_o_esentutl_com_vss(tmp_path):
    destino = tmp_path / "srum" / "SRUDB.dat"
    destino.parent.mkdir()
    destino.write_bytes(b"velha")
    vistos = []

    def rodar(comando, **_opcoes):
        vistos.append((comando, destino.exists()))
        destino.write_bytes(b"nova")
        return subprocess.CompletedProcess(comando, 0, "ok", "")

    assert importar_srum.copiar_srum(destino=destino, administrador=lambda: True, rodar=rodar) == destino
    comando, existia = vistos[0]
    assert existia is False
    assert comando[:2] == ["esentutl.exe", "/y"]
    assert "/vss" in comando and str(destino) in comando


def test_esentutl_que_falha_e_quarentena_com_a_saida(tmp_path):
    def rodar(comando, **_opcoes):
        return subprocess.CompletedProcess(comando, 1, "", "Operation terminated with error -1032")

    with pytest.raises(importar_srum.Quarentena) as erro:
        importar_srum.copiar_srum(destino=tmp_path / "c.dat", administrador=lambda: True, rodar=rodar)
    assert "-1032" in erro.value.motivo


def test_lancar_dispara_o_comando_sem_esperar():
    vistos = []

    class PopenFalso:
        def __init__(self, comando, **opcoes):
            vistos.append((comando, opcoes))

    importar_srum.lancar(caminho_db=r"E:\x.db", popen=PopenFalso)
    comando, opcoes = vistos[0]
    assert comando[-3:] == ["importar-srum", "--db", r"E:\x.db"]
    assert comando[1].endswith("monitor.py")
    assert opcoes["creationflags"] & subprocess.CREATE_NO_WINDOW


def test_horas_contam_so_as_horas_da_tabela_de_uso(conexao):
    # Revisao do ramo, 18/09/2026: as tres tabelas do SRUM carimbam a mesma
    # hora com segundos ou um minuto de diferenca, e contar todo `hora_fim`
    # distinto inflava as horas. Conta so' quem tem `cpu_ciclos` -- a tabela
    # de uso de recursos --, calculado aqui direto das linhas cruas.
    from mypc_monitor import srum

    cru = ler_captura(None)
    esperado = {
        srum.ole_para_epoch(l["TimeStamp"]) for l in cru["uso"]
        if l["AppId"] in cru["mapa"]
        and (l["ForegroundCycleTime"] is not None or l["BackgroundCycleTime"] is not None)
    }
    todas = {hora for hora, _nome in srum.converter(cru)[0]}
    assert 0 < len(esperado) < len(todas)
    resultado = importar(conexao)
    assert resultado["horas"] == len(esperado)
    assert banco.ultima_importacao_srum(conexao)["horas"] == len(esperado)


def epoch_para_ole(epoch):
    import datetime as dt
    import struct

    zero = dt.datetime(1899, 12, 30, tzinfo=dt.timezone.utc).timestamp()
    return struct.unpack("<q", struct.pack("<d", (epoch - zero) / 86400))[0]


def test_uma_linha_fora_da_janela_e_descartada_e_o_resto_entra(conexao):
    # Revisao do ramo, 18/09/2026: uma linha carimbada antes do NTP no boot
    # mandava a importacao inteira para a quarentena, dia apos dia.
    def ler(_caminho):
        cru = ler_captura(None)
        modelo = next(l for l in cru["uso"] if l["AppId"] in cru["mapa"])
        cru["uso"].append(dict(modelo, TimeStamp=epoch_para_ole(946_684_800.0)))  # 01/01/2000
        return cru

    resultado = importar(conexao, ler=ler)
    assert resultado["estado"] == "ok"
    assert banco.ler_srum_horas(conexao, 0.0, 946_684_801.0) == []
    assert conexao.execute("SELECT COUNT(*) FROM srum_horas").fetchone()[0] == 2422
