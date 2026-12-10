"""Categoria de um arquivo (spec 2026-09-30, secao 6.1): primeiro pelo
caminho (sistema, programas), depois pela extensao -- pelo mapa unico de
`tipos`, traduzido por CATEGORIA_DO_TIPO."""

import os

from mypc_monitor.armazenamento import tipos as _tipos

CATEGORIAS = ("videos", "imagens", "audio", "documentos", "compactados",
              "imagens_de_disco", "programas", "sistema", "outros")

ROTULOS = {
    "videos": "Vídeos", "imagens": "Imagens", "audio": "Áudio",
    "documentos": "Documentos", "compactados": "Compactados",
    "imagens_de_disco": "Imagens de disco",
    "programas": "Programas", "sistema": "Sistema", "outros": "Outros",
}

CATEGORIA_DO_TIPO = {
    "videos": "videos", "musicas": "audio", "imagens": "imagens",
    "imagens_de_disco": "imagens_de_disco", "programas": "programas",
    "instaladores": "compactados", "compactados": "compactados",
    "documentos": "documentos", "outros": "outros",
}
_POR_EXTENSAO = {e: CATEGORIA_DO_TIPO[t] for e, t in _tipos._POR_EXTENSAO.items()}

_PREFIXOS = (
    ("c:\\windows\\", "sistema"),
    ("c:\\program files\\", "programas"),
    ("c:\\program files (x86)\\", "programas"),
    ("c:\\programdata\\", "programas"),
)
_SISTEMA_NA_RAIZ = {"c:\\pagefile.sys", "c:\\hiberfil.sys", "c:\\swapfile.sys"}


def classificar(caminho):
    minusculo = caminho.lower()
    if minusculo in _SISTEMA_NA_RAIZ:
        return "sistema"
    for prefixo, categoria in _PREFIXOS:
        if minusculo.startswith(prefixo):
            return categoria
    return _POR_EXTENSAO.get(os.path.splitext(minusculo)[1], "outros")
