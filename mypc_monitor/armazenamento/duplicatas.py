"""Duplicatas por conteudo (spec 2026-09-30, secao 6.6), do mais barato ao
mais caro: tamanho -> primeiros e ultimos 64 KB -> hash completo. So' LE.

procurar() reporta progresso em BYTES durante ambos os stages (partial e full-hash):
- total_bytes = sum(min(file.bytes, 2*PEDACO)) para cada candidato + bytes dos arquivos
  que passaram partial-hash
- feitos aumenta com cada arquivo processado (partial) e cada bloco de 1 MiB lido (full-hash)
- ultima chamada tem feitos == total_bytes exatamente

Fica de fora, sem ser aberto:
- placeholder "so' na nuvem" do OneDrive (`nuvem` da foto, ou o atributo lido
  agora com GetFileAttributesW, que nao abre o arquivo): ler o baixaria;
- categorias `sistema` e `programas` por padrao: uma DLL identica em duas
  pastas de programa nao e' copia que se apague.
Hardlink de um arquivo ja' visto vai para `hardlinks` (nao e' "mudou/sumiu").
Cancelar devolve os grupos ja' provados por hash completo, com `cancelado=True`.
"""

import ctypes
import hashlib
import os

from mypc_monitor.armazenamento import varredura

PEDACO = 64 * 1024
BLOCO = 1024 * 1024
EXCLUIR_CATEGORIAS = ("sistema", "programas")
_INVALIDO = 0xFFFFFFFF


def atributos_do_arquivo(caminho):
    """Atributos sem abrir o arquivo (abrir um placeholder pode baixa-lo).
    None se nao deu para ler."""
    try:
        funcao = ctypes.windll.kernel32.GetFileAttributesW
        funcao.argtypes = [ctypes.c_wchar_p]
        funcao.restype = ctypes.c_uint32
        valor = funcao(caminho)
    except Exception:
        return None
    return None if valor == _INVALIDO else valor


def _hash_parcial(caminho, tamanho):
    h = hashlib.blake2b()
    with open(caminho, "rb") as f:
        h.update(f.read(PEDACO))
        if tamanho > PEDACO:
            f.seek(max(PEDACO, tamanho - PEDACO))
            h.update(f.read(PEDACO))
    return h.hexdigest()


def _hash_completo(caminho, cancelado, ao_progredir_full_hash=None):
    h = hashlib.blake2b()
    bytes_lidos = 0
    with open(caminho, "rb") as f:
        while True:
            if cancelado():
                return None
            bloco = f.read(BLOCO)
            if not bloco:
                return h.hexdigest()
            h.update(bloco)
            bytes_lidos += len(bloco)
            if ao_progredir_full_hash is not None:
                ao_progredir_full_hash(bytes_lidos)


def _agrupar(itens, chave):
    grupos = {}
    for item in itens:
        grupos.setdefault(chave(item), []).append(item)
    return [g for g in grupos.values() if len(g) > 1]


def procurar(arquivos, ao_progredir=None, cancelado=None, atributos=atributos_do_arquivo,
             excluir_categorias=EXCLUIR_CATEGORIAS):
    cancelado = cancelado if cancelado is not None else (lambda: False)
    resultado = {"grupos": [], "descartados": [], "nao_comparados": [], "cancelado": False,
                 "hardlinks": [], "na_nuvem": [], "excluidos_categoria": 0}
    escolhidos = []
    for arquivo in arquivos:
        if arquivo.get("categoria") in excluir_categorias:
            resultado["excluidos_categoria"] += 1
        else:
            escolhidos.append(arquivo)
    por_tamanho = _agrupar(escolhidos, lambda a: a["bytes"])
    candidatos = []
    for arquivo in (a for g in por_tamanho for a in g):
        if arquivo.get("nuvem") == 1:
            resultado["na_nuvem"].append(arquivo["caminho"])
            continue
        lidos = atributos(arquivo["caminho"])
        if lidos is not None and lidos & varredura.ATRIBUTOS_NUVEM:
            resultado["na_nuvem"].append(arquivo["caminho"])
            continue
        candidatos.append(arquivo)
    # Sobrou um so' de um tamanho depois de tirar os da nuvem: nao ha' com quem comparar.
    candidatos = [a for g in _agrupar(candidatos, lambda a: a["bytes"]) for a in g]

    vistos_hardlinks = set()
    candidatos_unicos = []
    for arquivo in candidatos:
        try:
            stat = os.stat(arquivo["caminho"])
            chave_ino = (stat.st_dev, stat.st_ino)
            if chave_ino in vistos_hardlinks:
                resultado["hardlinks"].append(arquivo["caminho"])
                continue
            vistos_hardlinks.add(chave_ino)
            candidatos_unicos.append(arquivo)
        except (FileNotFoundError, OSError):
            candidatos_unicos.append(arquivo)

    candidatos = candidatos_unicos

    bytes_partial = sum(min(a["bytes"], 2 * PEDACO) for a in candidatos)
    bytes_completo_total = [0]

    total_bytes = bytes_partial
    feitos_bytes = [0]
    parciais = []

    for arquivo in candidatos:
        if cancelado():
            resultado["cancelado"] = True
            return resultado
        try:
            atual = os.stat(arquivo["caminho"]).st_size
        except FileNotFoundError:
            resultado["descartados"].append((arquivo["caminho"], "sumiu desde a foto"))
            feitos_bytes[0] += min(arquivo["bytes"], 2 * PEDACO)
            if ao_progredir is not None:
                ao_progredir(feitos_bytes[0], total_bytes)
            continue
        except OSError as erro:
            resultado["nao_comparados"].append((arquivo["caminho"], str(erro)))
            feitos_bytes[0] += min(arquivo["bytes"], 2 * PEDACO)
            if ao_progredir is not None:
                ao_progredir(feitos_bytes[0], total_bytes)
            continue
        if atual != arquivo["bytes"]:
            resultado["descartados"].append((arquivo["caminho"], "mudou de tamanho desde a foto"))
            feitos_bytes[0] += min(arquivo["bytes"], 2 * PEDACO)
            if ao_progredir is not None:
                ao_progredir(feitos_bytes[0], total_bytes)
            continue
        try:
            parciais.append((arquivo, _hash_parcial(arquivo["caminho"], arquivo["bytes"])))
        except OSError as erro:
            resultado["nao_comparados"].append((arquivo["caminho"], str(erro)))
        feitos_bytes[0] += min(arquivo["bytes"], 2 * PEDACO)
        if ao_progredir is not None:
            ao_progredir(feitos_bytes[0], total_bytes)

    bytes_completo_total[0] = sum(a["bytes"] for a, _ in parciais)
    total_bytes_final = feitos_bytes[0] + bytes_completo_total[0]

    for grupo in _agrupar(parciais, lambda p: (p[0]["bytes"], p[1])):
        completos = []
        for arquivo, _ in grupo:
            def ao_progredir_full_hash(bytes_deste_arquivo):
                if ao_progredir is not None:
                    ao_progredir(feitos_bytes[0] + bytes_deste_arquivo, total_bytes_final)
            try:
                h = _hash_completo(arquivo["caminho"], cancelado, ao_progredir_full_hash)
            except OSError as erro:
                resultado["nao_comparados"].append((arquivo["caminho"], str(erro)))
                feitos_bytes[0] += arquivo["bytes"]
                if ao_progredir is not None:
                    ao_progredir(feitos_bytes[0], total_bytes_final)
                continue
            if h is None:
                # Os grupos ja' fechados foram provados por hash completo e valem;
                # o grupo em curso fica de fora (pode faltar copia nele).
                resultado["cancelado"] = True
                resultado["grupos"].sort(key=lambda g: g["recuperavel"], reverse=True)
                return resultado
            completos.append((arquivo, h))
            feitos_bytes[0] += arquivo["bytes"]

        for iguais in _agrupar(completos, lambda p: p[1]):
            ordem = sorted((a for a, _ in iguais), key=lambda a: (a["modificado"], len(a["caminho"])))
            resultado["grupos"].append({
                "bytes": ordem[0]["bytes"], "manter": ordem[0]["caminho"],
                "copias": [a["caminho"] for a in ordem[1:]],
                "recuperavel": ordem[0]["bytes"] * (len(ordem) - 1)})

    if ao_progredir is not None:
        ao_progredir(total_bytes_final, total_bytes_final)

    resultado["grupos"].sort(key=lambda g: g["recuperavel"], reverse=True)
    return resultado
