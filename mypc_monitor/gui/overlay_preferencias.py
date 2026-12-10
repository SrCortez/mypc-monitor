"""Posicao salva do overlay e se ele esta ligado, em JSON proprio.

DELIBERADAMENTE um arquivo separado de `preferencias.py`: `preferencias.
salvar` substitui o dict INTEIRO, e se a posicao do overlay morasse la',
salvar o layout da aba Ao vivo apagaria a posicao do overlay (dois
processos diferentes escrevendo por cima um do outro), e vice-versa.

Este arquivo tambem tem dois escritores: o overlay grava a posicao ao travar
e a janela principal grava o "ligado" pela chave Overlay. Por isso `salvar`
MESCLA no que ja esta' no disco, em vez de substituir -- travar a posicao nao
pode desligar o overlay, nem a chave apagar a posicao.

Arquivo ausente, ilegivel ou com chave desconhecida nunca impede a janela
de abrir: cai no padrao em silencio, mesmo espirito de `preferencias.py`.
Sem escolha salva, o overlay fica DESLIGADO (02/11/2026: o dono reclamou que
ele abria sozinho em todo logon).
"""

import json
from pathlib import Path
from mypc_monitor import local

CAMINHO_PADRAO = local.pasta_dados() / "overlay.json"

_PADRAO = {"x": None, "y": None}  # None = ainda nao movido, usa o canto padrao


def _caminho(caminho):
    return Path(caminho) if caminho is not None else CAMINHO_PADRAO


def _ler(caminho):
    """O dict cru do arquivo, ou {} se ausente, ilegivel ou nao-dict."""
    try:
        lidos = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return lidos if isinstance(lidos, dict) else {}


def carregar(caminho=None):
    lidos = _ler(_caminho(caminho))
    dados = dict(_PADRAO)
    for chave in _PADRAO:
        if chave in lidos:
            dados[chave] = lidos[chave]
    return dados


def salvar(dados, caminho=None):
    caminho = _caminho(caminho)
    try:
        mesclado = _ler(caminho)
        mesclado.update(dados)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(
            json.dumps(mesclado, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass


def ligado(caminho=None):
    """True so' com `"ligado": true` gravado; qualquer outra coisa e' desligado."""
    return _ler(_caminho(caminho)).get("ligado") is True


def definir_ligado(valor, caminho=None):
    salvar({"ligado": bool(valor)}, caminho)
