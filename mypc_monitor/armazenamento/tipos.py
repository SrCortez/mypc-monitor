"""Espaco por TIPO de arquivo: quanto do disco e' video, musica, imagem de
disco (ISO/VHD), instalador, compactado, documento etc.

Diferente de `categorias` (que separa sistema e programas pelo caminho), aqui
so' a extensao conta: um .iso dentro de Program Files continua sendo imagem de
disco. A soma vem da varredura e inclui todos os arquivos, nao so' os >= 1 MiB.
Hardlinks repetidos e placeholders so' na nuvem somam 0 (os mesmos bytes locais
das pastas).
"""

import datetime
import html
import os
from pathlib import Path

from mypc_monitor.armazenamento import foto

TIPOS = ("videos", "musicas", "imagens", "imagens_de_disco", "programas",
         "instaladores", "compactados", "documentos", "outros")

ROTULOS = {
    "videos": "Vídeos", "musicas": "Músicas e áudio", "imagens": "Imagens",
    "imagens_de_disco": "Imagens de disco (ISO, VHD)",
    "programas": "Programas e bibliotecas (EXE, DLL)", "instaladores": "Instaladores",
    "compactados": "Compactados", "documentos": "Documentos", "outros": "Outros",
}

# Paleta categorica distinguivel no tema claro e no escuro.
CORES = {
    "videos": "#4e79a7", "musicas": "#f28e2b", "imagens": "#59a14f",
    "imagens_de_disco": "#e15759", "programas": "#ff9da7", "instaladores": "#b07aa1",
    "compactados": "#edc948", "documentos": "#76b7b2", "outros": "#9c9c9c",
}

# Mapa UNICO de extensoes do projeto: `categorias` deriva o seu daqui
# (CATEGORIA_DO_TIPO) e `extensoes.descrever` cai aqui quando nao tem texto
# proprio. Antes eram dois mapas diferentes, e um .dll ou .vhdx fora de
# Program Files caia em "Outros" com a descricao dizendo outra coisa.
_POR_EXTENSAO = {}
for _tipo, _extensoes in (
    ("videos", "mp4 mkv mov avi webm m4v wmv flv ts mts m2ts mpg mpeg 3gp vob"),
    ("musicas", "mp3 flac wav m4a aac ogg opus wma aiff aif alac mid midi"),
    ("imagens", "jpg jpeg png gif webp bmp tif tiff heic heif raw cr2 nef arw dng psd svg ico avif"),
    ("imagens_de_disco", "iso img vhd vhdx vmdk vdi qcow2 dmg cue nrg avhdx"),
    ("programas", "exe dll sys ocx drv cpl scr com so dylib pyd node jar"),
    ("instaladores", "msi msix msixbundle appx appxbundle apk pkg"),
    ("compactados", "zip rar 7z tar gz tgz bz2 xz zst cab"),
    ("documentos", "pdf doc docx xls xlsx ppt pptx odt ods odp txt md rtf csv epub json"),
):
    for _extensao in _extensoes.split():
        _POR_EXTENSAO["." + _extensao] = _tipo


def classificar(nome):
    return _POR_EXTENSAO.get(os.path.splitext(nome.lower())[1], "outros")


def vazio():
    return {t: (0, 0) for t in TIPOS}


def relatorio(diretorio=None):
    """Le as fotos de todos os discos: {"discos": {"C:": {tipo: (bytes, n)}},
    "total": {tipo: (bytes, n)}}. Foto sem a tabela de tipos (gravada antes
    deste recurso) fica de fora ate' a proxima varredura."""
    diretorio = Path(diretorio) if diretorio is not None else foto.DIRETORIO_PADRAO
    discos = {}
    total = {t: [0, 0] for t in TIPOS}
    if diretorio.is_dir():
        for caminho in sorted(diretorio.glob("foto-*.db")):
            disco = caminho.stem[len("foto-"):] + ":"
            try:
                con = foto.abrir(caminho)
            except Exception:
                continue
            if con is None:
                continue
            try:
                lidos = foto.ler_tipos(con)
            except Exception:
                lidos = {}
            finally:
                con.close()
            if not lidos:
                continue
            por_tipo = vazio()
            for tipo, (b, n) in lidos.items():
                if tipo in por_tipo:
                    por_tipo[tipo] = (b or 0, n or 0)
                    total[tipo][0] += b or 0
                    total[tipo][1] += n or 0
            discos[disco] = por_tipo
    return {"discos": discos, "total": {t: tuple(v) for t, v in total.items()}}


def linhas(por_tipo):
    """[(tipo, bytes, arquivos, fracao)] do maior para o menor; fracao 0 com total 0."""
    soma = sum(b for b, _ in por_tipo.values())
    saida = [(t, b, n, (b / soma) if soma else 0.0) for t, (b, n) in por_tipo.items()]
    saida.sort(key=lambda l: (-l[1], TIPOS.index(l[0])))
    return saida


def texto_bytes(n):
    for unidade, fator in (("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= fator:
            return f"{n / fator:.1f} {unidade}".replace(".", ",")
    return f"{n} B"


def _svg_barras(por_tipo, largura=640):
    itens = [l for l in linhas(por_tipo) if l[1] > 0]
    altura_linha = 26
    altura = max(1, len(itens)) * altura_linha + 8
    maior = itens[0][1] if itens else 1
    rotulo_w, valor_w = 210, 90
    barra_max = largura - rotulo_w - valor_w
    partes = [f'<svg viewBox="0 0 {largura} {altura}" width="100%" role="img" '
              f'xmlns="http://www.w3.org/2000/svg">']
    if not itens:
        partes.append(f'<text x="0" y="18" fill="currentColor">Nada medido</text>')
    for i, (tipo, b, _n, fracao) in enumerate(itens):
        y = 4 + i * altura_linha
        w = max(2, round(barra_max * b / maior))
        partes.append(
            f'<text x="{rotulo_w - 8}" y="{y + 17}" text-anchor="end" fill="currentColor">'
            f'{html.escape(ROTULOS[tipo])}</text>'
            f'<rect x="{rotulo_w}" y="{y + 4}" width="{w}" height="18" rx="3" fill="{CORES[tipo]}">'
            f'<title>{html.escape(ROTULOS[tipo])}: {texto_bytes(b)}</title></rect>'
            f'<text x="{rotulo_w + w + 6}" y="{y + 17}" fill="currentColor">'
            f'{texto_bytes(b)} ({fracao * 100:.0f}%)</text>')
    partes.append("</svg>")
    return "".join(partes)


def _tabela(por_tipo):
    corpo = "".join(
        f'<tr><td><span class="sw" style="background:{CORES[t]}"></span>{html.escape(ROTULOS[t])}</td>'
        f'<td class="n">{texto_bytes(b)}</td><td class="n">{f"{n:,}".replace(",", ".")}</td>'
        f'<td class="n">{f * 100:.1f}%</td></tr>'
        for t, b, n, f in linhas(por_tipo))
    return ('<table><thead><tr><th>Tipo</th><th>Espaço</th><th>Arquivos</th><th>%</th></tr></thead>'
            f'<tbody>{corpo}</tbody></table>')


def exportar_html(dados, destino, agora=None):
    """Grava um HTML autocontido (sem script nem recurso externo)."""
    quando = datetime.datetime.fromtimestamp(
        agora if agora is not None else datetime.datetime.now().timestamp())
    secoes = [f"<section><h2>Todos os discos</h2>{_svg_barras(dados['total'])}"
              f"{_tabela(dados['total'])}</section>"]
    for disco in sorted(dados["discos"]):
        por_tipo = dados["discos"][disco]
        secoes.append(f"<section><h2>Disco {html.escape(disco)}</h2>{_svg_barras(por_tipo)}"
                      f"{_tabela(por_tipo)}</section>")
    documento = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<title>Espaço por tipo de arquivo</title>
<style>
:root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
body {{ max-width: 760px; margin: 2rem auto; padding: 0 1rem; }}
table {{ border-collapse: collapse; width: 100%; margin: .5rem 0 2rem; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #8884; text-align: left; }}
td.n, th:not(:first-child) {{ text-align: right; font-variant-numeric: tabular-nums; }}
.sw {{ display: inline-block; width: .8em; height: .8em; border-radius: 2px; margin-right: .4em; }}
svg text {{ font-size: 13px; }}
</style></head><body>
<h1>Espaço por tipo de arquivo</h1>
<p>Gerado em {quando:%d/%m/%Y %H:%M} a partir da última varredura de cada disco. Só a
extensão decide o tipo; arquivos só na nuvem e nomes repetidos de hardlink não somam.</p>
{''.join(secoes)}
</body></html>
"""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(documento, encoding="utf-8")
    return destino
