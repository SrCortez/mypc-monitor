import json
from pathlib import Path

from mypc_monitor.armazenamento import programas

DADOS = Path(__file__).parent / "dados" / "programas-capturado.json"


def test_captura_real_tem_programas_e_tamanhos():
    entradas = json.loads(DADOS.read_text(encoding="utf-8"))
    lista = programas.interpretar(entradas)
    assert len(lista) > 10
    com_tamanho = [p for p in lista if p["bytes"] is not None]
    assert com_tamanho == sorted(com_tamanho, key=lambda p: p["bytes"], reverse=True)
    assert lista[: len(com_tamanho)] == com_tamanho


def test_regras_de_interpretacao():
    entradas = [
        {"DisplayName": "App", "EstimatedSize": 1024, "SystemComponent": None, "ParentKeyName": None},
        {"DisplayName": "App", "EstimatedSize": 2048, "SystemComponent": None, "ParentKeyName": None},
        {"DisplayName": "Sem tamanho", "EstimatedSize": None, "SystemComponent": None, "ParentKeyName": None},
        {"DisplayName": None, "EstimatedSize": 5, "SystemComponent": None, "ParentKeyName": None},
        {"DisplayName": "Oculto", "EstimatedSize": 5, "SystemComponent": 1, "ParentKeyName": None},
        {"DisplayName": "Update", "EstimatedSize": 5, "SystemComponent": None, "ParentKeyName": "Office"},
    ]
    assert programas.interpretar(entradas) == [
        {"nome": "App", "bytes": 2048 * 1024},
        {"nome": "Sem tamanho", "bytes": None},
    ]


def test_ler_nao_lanca_e_acha_programas_nesta_maquina():
    assert len(programas.ler()) > 10
