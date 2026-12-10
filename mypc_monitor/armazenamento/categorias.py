"""Categoria de um arquivo (spec 2026-09-30, secao 6.1): primeiro pelo
caminho (sistema, programas), depois pela extensao."""

import os

CATEGORIAS = ("videos", "imagens", "audio", "documentos", "compactados",
              "programas", "sistema", "outros")

ROTULOS = {
    "videos": "Vídeos", "imagens": "Imagens", "audio": "Áudio",
    "documentos": "Documentos", "compactados": "Compactados",
    "programas": "Programas", "sistema": "Sistema", "outros": "Outros",
}

_POR_EXTENSAO = {}
for _categoria, _extensoes in (
    ("videos", "mp4 mkv mov avi webm m4v wmv flv ts mts"),
    ("imagens", "jpg jpeg png gif webp bmp tif tiff heic raw psd svg ico"),
    ("audio", "wav mp3 flac m4a aac ogg opus wma aiff"),
    ("documentos", "pdf doc docx xls xlsx ppt pptx txt md csv json odt ods epub rtf"),
    ("compactados", "zip rar 7z tar gz bz2 xz iso pkg apk msi exe cab"),
):
    for _extensao in _extensoes.split():
        _POR_EXTENSAO["." + _extensao] = _categoria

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
