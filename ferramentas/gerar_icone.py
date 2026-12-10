"""Gera o icone do MyPC Monitor: `mypc_monitor/gui/icone.ico`.

Roda a mao, so quando o desenho mudar -- o `.ico` fica versionado no
repositorio, entao a aplicacao nunca depende do Pillow em tempo de execucao.

    python ferramentas/gerar_icone.py

**16 px e' o tamanho que manda**, porque e' o da barra de tarefas e o da aba
do explorador. Linha de grafico vira borrao ali; barra, nao. Por isso o
desenho e' um grafico de BARRAS, que tambem e' a cara da aba Sessoes.

Cada tamanho e' desenhado no seu proprio tamanho, com as barras alinhadas em
pixel inteiro. Desenhar grande e reduzir borraria justamente o 16 px, que e'
o unico que precisa estar nitido.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

if sys.stdout:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "mypc_monitor" / "gui" / "icone.ico"
PREVIA = RAIZ / "capturas" / "icone-previa.png"

# As cores sao as da propria aplicacao, de `mypc_monitor/gui/estilo.py` e do
# dicionario CORES de `gui/historico.py`.
FUNDO = (27, 30, 36, 255)        # FUNDO_CARTAO #1b1e24
CIANO = (79, 209, 224, 255)      # cpu_uso #4fd1e0
AMBAR = (240, 180, 41, 255)      # gpu_uso / AVISO #f0b429

TAMANHOS = (16, 20, 24, 32, 48, 64, 128, 256)

# Altura de cada barra, em fracao da area util. A quarta e' a mais alta e e' a
# ambar: da assimetria ao desenho, para o icone nao virar um bloco cinza no
# canto da barra de tarefas.
ALTURAS = (0.45, 0.70, 0.35, 1.00, 0.60)
INDICE_AMBAR = 3


def _desenhar(tamanho):
    imagem = Image.new("RGBA", (tamanho, tamanho), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)

    # Fundo arredondado. O raio cresce com o tamanho, mas em 16 px fica em 2:
    # mais que isso come' os cantos e a silhueta some.
    raio = max(2, round(tamanho * 0.18))
    desenho.rounded_rectangle([0, 0, tamanho - 1, tamanho - 1], radius=raio,
                              fill=FUNDO)

    # Area util: margem proporcional, mas nunca menor que 2 px.
    margem = max(2, round(tamanho * 0.16))
    esquerda = margem
    direita = tamanho - margem
    base = tamanho - margem
    topo_util = margem
    altura_util = base - topo_util
    largura_util = direita - esquerda

    quantas = len(ALTURAS)
    # Vao entre barras: 1 px em 16, proporcional acima. Sem o minimo de 1 as
    # barras se encostam e o icone vira um bloco solido.
    vao = max(1, round(tamanho * 0.045))
    largura_barra = max(1, (largura_util - vao * (quantas - 1)) // quantas)
    # Recentraliza o que sobrou da divisao inteira, para o desenho nao ficar
    # encostado na esquerda.
    usado = largura_barra * quantas + vao * (quantas - 1)
    x = esquerda + (largura_util - usado) // 2

    for indice, fracao in enumerate(ALTURAS):
        altura = max(1, round(altura_util * fracao))
        cor = AMBAR if indice == INDICE_AMBAR else CIANO
        desenho.rectangle(
            [x, base - altura, x + largura_barra - 1, base - 1], fill=cor
        )
        x += largura_barra + vao

    return imagem


def main():
    imagens = [_desenhar(tamanho) for tamanho in TAMANHOS]
    maior = imagens[-1]
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    maior.save(DESTINO, format="ICO",
               sizes=[(t, t) for t in TAMANHOS])
    print(f"gravado: {DESTINO}  ({', '.join(str(t) for t in TAMANHOS)} px)")

    # Previa lado a lado, para conferir na tela como cada tamanho REALMENTE
    # fica -- inclusive o 16 px ampliado, que e' o unico que decide.
    PREVIA.parent.mkdir(parents=True, exist_ok=True)
    ampliados = [
        (tamanho, imagem.resize((128, 128), Image.NEAREST))
        for tamanho, imagem in zip(TAMANHOS, imagens)
    ]
    largura = 128 * len(ampliados) + 12 * (len(ampliados) + 1)
    tira = Image.new("RGBA", (largura, 152), (20, 22, 26, 255))
    desenho = ImageDraw.Draw(tira)
    x = 12
    for tamanho, ampliado in ampliados:
        tira.paste(ampliado, (x, 12), ampliado)
        desenho.text((x, 140), f"{tamanho}px", fill=(230, 232, 235, 255))
        x += 128 + 12
    tira.save(PREVIA)
    print(f"previa:  {PREVIA}  (cada tamanho ampliado com vizinho mais proximo)")


if __name__ == "__main__":
    main()
