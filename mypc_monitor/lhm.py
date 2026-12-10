"""Instala e configura o LibreHardwareMonitor (LHM), que entrega temperaturas,
clocks, consumo e ventoinhas pelo servidor web na porta 8085.

Baixa a versao fixa do release oficial no GitHub, confere o SHA256 publicado
no manifesto do winget e extrai em `%LOCALAPPDATA%\\Programs\\LibreHardwareMonitor`
(a primeira pasta onde o `setup` procura). Depois grava a configuracao com o
servidor web ligado e o inicio minimizado. Nao liga o "Run On Windows Startup"
do proprio LHM: quem o abre e' a nossa tarefa agendada (duas tarefas abririam
duas instancias).
"""

import hashlib
import io
import os
import shutil
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

VERSAO = "0.9.6"
URL = ("https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/"
       f"v{VERSAO}/LibreHardwareMonitor.zip")
SHA256 = "086d9f1b5a99e643edc2cfaaac16051685b551e4c5ac0b32a57c58c0e529c001"
EXE = "LibreHardwareMonitor.exe"
CONFIG = "LibreHardwareMonitor.config"
DESTINO_PADRAO = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
                  / "Programs" / "LibreHardwareMonitor")
PORTA = 8085
AJUSTES = {
    "runWebServer": "true",
    "runWebServerMenuItem": "true",
    "listenerPort": str(PORTA),
    "startMinMenuItem": "true",
    "minTrayMenuItem": "true",
    "minCloseMenuItem": "true",
}


class ErroLhm(Exception):
    pass


def _baixar(url):
    with urllib.request.urlopen(url, timeout=120) as resposta:
        return resposta.read()


def _extrair(dados, destino):
    """Extrai numa pasta temporaria ao lado e so' entao troca: nada pela metade."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporaria = Path(tempfile.mkdtemp(prefix="lhm-", dir=destino.parent))
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            for nome in z.namelist():
                alvo = (temporaria / nome).resolve()
                if temporaria.resolve() not in alvo.parents and alvo != temporaria.resolve():
                    raise ErroLhm(f"caminho suspeito dentro do zip: {nome}")
            z.extractall(temporaria)
        achados = list(temporaria.rglob(EXE))
        if not achados:
            raise ErroLhm(f"{EXE} nao veio no zip")
        origem = achados[0].parent
        if destino.exists():
            shutil.rmtree(destino)
        shutil.move(str(origem), str(destino))
    finally:
        shutil.rmtree(temporaria, ignore_errors=True)


def configurar(pasta):
    """Grava os AJUSTES em `LibreHardwareMonitor.config`, preservando o resto.
    Arquivo ausente ou ilegivel vira um novo so' com os ajustes."""
    caminho = Path(pasta) / CONFIG
    try:
        arvore = ET.parse(caminho)
        raiz = arvore.getroot()
    except (OSError, ET.ParseError):
        raiz = ET.Element("configuration")
        arvore = ET.ElementTree(raiz)
    ajustes = raiz.find("appSettings")
    if ajustes is None:
        ajustes = ET.SubElement(raiz, "appSettings")
    existentes = {e.get("key"): e for e in ajustes.findall("add")}
    for chave, valor in AJUSTES.items():
        elemento = existentes.get(chave)
        if elemento is None:
            elemento = ET.SubElement(ajustes, "add", key=chave)
        elemento.set("value", valor)
    arvore.write(caminho, encoding="utf-8", xml_declaration=True)
    return caminho


def instalar(destino=None, baixar=None, sha256=SHA256):
    """Devolve o caminho do .exe. Ja instalado: so' configura."""
    destino = Path(destino) if destino is not None else DESTINO_PADRAO
    exe = destino / EXE
    if not exe.exists():
        dados = (baixar or _baixar)(URL)
        recebido = hashlib.sha256(dados).hexdigest()
        if recebido.lower() != sha256.lower():
            raise ErroLhm(f"SHA256 nao confere (esperado {sha256}, recebido {recebido}); nada instalado")
        _extrair(dados, destino)
    configurar(destino)
    return exe
