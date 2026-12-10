"""Instalacao e configuracao automaticas do LibreHardwareMonitor."""

import hashlib
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from mypc_monitor import lhm


def _zip(arquivos):
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as z:
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo)
    return memoria.getvalue()


def _baixador(dados, chamadas=None):
    def baixar(url):
        if chamadas is not None:
            chamadas.append(url)
        return dados
    return baixar


def _valores(config):
    raiz = ET.parse(config).getroot()
    return {e.get("key"): e.get("value") for e in raiz.iter("add")}


def test_baixa_confere_o_hash_extrai_e_configura(tmp_path):
    dados = _zip({"LibreHardwareMonitor.exe": b"exe", "LibreHardwareMonitorLib.dll": b"dll"})
    destino = tmp_path / "LibreHardwareMonitor"
    chamadas = []
    exe = lhm.instalar(destino, baixar=_baixador(dados, chamadas), sha256=hashlib.sha256(dados).hexdigest())
    assert exe == destino / "LibreHardwareMonitor.exe"
    assert exe.read_bytes() == b"exe"
    assert chamadas == [lhm.URL]
    valores = _valores(destino / "LibreHardwareMonitor.config")
    assert valores["runWebServer"] == "true"
    assert valores["listenerPort"] == "8085"
    assert valores["startMinMenuItem"] == "true"


def test_zip_com_pasta_interna_tambem_serve(tmp_path):
    dados = _zip({"LHM/LibreHardwareMonitor.exe": b"exe"})
    destino = tmp_path / "LibreHardwareMonitor"
    exe = lhm.instalar(destino, baixar=_baixador(dados), sha256=hashlib.sha256(dados).hexdigest())
    assert exe.read_bytes() == b"exe"


def test_hash_errado_nao_instala_nada(tmp_path):
    dados = _zip({"LibreHardwareMonitor.exe": b"adulterado"})
    destino = tmp_path / "LibreHardwareMonitor"
    with pytest.raises(lhm.ErroLhm, match="SHA256"):
        lhm.instalar(destino, baixar=_baixador(dados), sha256="0" * 64)
    assert not destino.exists()


def test_ja_instalado_nao_baixa_e_so_configura(tmp_path):
    destino = tmp_path / "LibreHardwareMonitor"
    destino.mkdir()
    (destino / "LibreHardwareMonitor.exe").write_bytes(b"exe")
    chamadas = []
    lhm.instalar(destino, baixar=_baixador(b"", chamadas))
    assert chamadas == []
    assert _valores(destino / "LibreHardwareMonitor.config")["runWebServer"] == "true"


def test_configurar_preserva_o_resto_da_configuracao(tmp_path):
    config = tmp_path / "LibreHardwareMonitor.config"
    config.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<configuration><appSettings>'
        '<add key="runWebServer" value="false" /><add key="cpuMenuItem" value="true" />'
        '</appSettings></configuration>', encoding="utf-8")
    lhm.configurar(tmp_path)
    valores = _valores(config)
    assert valores["runWebServer"] == "true"
    assert valores["cpuMenuItem"] == "true"
    assert list(valores).count("runWebServer") == 1


def test_configuracao_ilegivel_e_refeita(tmp_path):
    (tmp_path / "LibreHardwareMonitor.config").write_text("<<lixo", encoding="utf-8")
    lhm.configurar(tmp_path)
    assert _valores(tmp_path / "LibreHardwareMonitor.config")["listenerPort"] == "8085"


def test_destino_padrao_e_onde_o_setup_procura():
    from mypc_monitor import instalacao
    assert lhm.DESTINO_PADRAO.parent in instalacao._PASTAS_PADRAO


def test_cli_instalar_lhm(monkeypatch, capsys, tmp_path):
    import monitor
    monkeypatch.setattr(lhm, "instalar", lambda: tmp_path / "LibreHardwareMonitor.exe")
    assert monitor.main(["instalar-lhm"]) == 0
    assert "8085" in capsys.readouterr().out


def test_cli_instalar_lhm_falha_sai_com_1(monkeypatch, capsys):
    import monitor

    def falhar():
        raise lhm.ErroLhm("SHA256 nao confere")
    monkeypatch.setattr(lhm, "instalar", falhar)
    assert monitor.main(["instalar-lhm"]) == 1
    assert "SHA256" in capsys.readouterr().out
