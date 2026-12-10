"""Preferencias da interface em JSON.

Arquivo ausente, ilegivel ou com valor desconhecido nunca impede a janela de
abrir: cai no padrao em silencio. Preferencia e' conveniencia, nao dado.
"""

import json
from pathlib import Path
from mypc_monitor import local

CAMINHO_PADRAO = local.pasta_dados() / "preferencias.json"

LAYOUTS = ("cartoes", "medidores", "graficos")
LAYOUT_PADRAO = "cartoes"

_PADRAO = {"layout": LAYOUT_PADRAO, "menu_fixo": False}


def carregar(caminho=None):
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    dados = dict(_PADRAO)
    try:
        lidos = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return dados
    if not isinstance(lidos, dict):
        return dados
    if lidos.get("layout") in LAYOUTS:
        dados["layout"] = lidos["layout"]
    if isinstance(lidos.get("menu_fixo"), bool):
        dados["menu_fixo"] = lidos["menu_fixo"]
    return dados


def salvar(dados, caminho=None):
    """MESCLA no que ja' esta' no disco: o layout da aba Ao vivo e o alfinete
    do menu lateral sao gravados por pecas diferentes, e substituir o dict
    inteiro faria um apagar o outro."""
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    try:
        try:
            mesclado = json.loads(caminho.read_text(encoding="utf-8"))
        except Exception:
            mesclado = {}
        if not isinstance(mesclado, dict):
            mesclado = {}
        mesclado.update(dados)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(
            json.dumps(mesclado, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass
