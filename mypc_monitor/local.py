"""Configuracao desta maquina: `local.json` na raiz do repositorio (fora do git).

Sem o arquivo, os dados ficam em `%LOCALAPPDATA%\\mypc-monitor` e tudo fica
ligado. Para outra pasta (de preferencia fora do disco do sistema), crie o
`local.json`:

    {"pasta_dados": "D:\\\\mypc-monitor", "armazenamento": false}

- `pasta_dados`: onde ficam banco, log, preferencias, SRUM e fotos. Regra 4
  continua: nunca em pasta sincronizada com nuvem, e de preferencia fora do C:.
- `armazenamento`: `false` desliga a aba Armazenamento e o agendador do
  coletor (varredura diaria, alerta de espaco) -- as regras padrao
  sao genericas (Temp, Downloads, lixeira).
- `campos_sem_sensor`: lista de campos de `amostras_5s` que a maquina nao
  tem (GPU dedicada, ventoinhas); o `diagnostico` os mostra a parte, sem
  falhar, e as telas e o overlay os escondem. Qualquer outro campo vazio continua sendo FALHOU.

Arquivo ilegivel ou invalido vale como ausente (regra 2: nunca derruba nada).
"""

import json
import os
from pathlib import Path

from mypc_monitor import congelado

PASTA_PADRAO = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "mypc-monitor"


def arquivo_padrao():
    """Do fonte, ao lado do `monitor.py`. Empacotado, na pasta de dados: a do
    programa fica em Program Files, onde o usuario nao grava."""
    if congelado.ativo():
        return PASTA_PADRAO / "local.json"
    return Path(__file__).resolve().parent.parent / "local.json"


ARQUIVO = arquivo_padrao()


def carregar(arquivo=None):
    try:
        dados = json.loads(Path(arquivo or ARQUIVO).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return dados if isinstance(dados, dict) else {}


def pasta_dados(arquivo=None):
    pasta = carregar(arquivo).get("pasta_dados")
    if isinstance(pasta, str) and pasta.strip():
        return Path(pasta)
    return PASTA_PADRAO


def armazenamento_ligado(arquivo=None):
    return carregar(arquivo).get("armazenamento", True) is not False


def campos_sem_sensor(arquivo=None):
    """Campos que esta maquina nao tem (ex.: GPU e ventoinhas num mini PC com
    grafico integrado). O `diagnostico` os mostra a parte em vez de falhar."""
    lista = carregar(arquivo).get("campos_sem_sensor")
    if not isinstance(lista, list):
        return frozenset()
    return frozenset(c for c in lista if isinstance(c, str))
