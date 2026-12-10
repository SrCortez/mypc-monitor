"""Percorre um disco com os.scandir (spec 2026-09-30, secoes 4-6.1).

Medido em 30/09/2026 sem admin: C: 1,3 milhao de arquivos em 112 s. Guarda
todas as pastas, mas so' os arquivos >= 1 MiB um a um; os menores viram
agregado por pasta (`pequenos_*`). Junctions e symlinks sao pulados e
contados -- o C: desta maquina tem 165, e segui-los contaria o E: dentro do C:.

Hardlinks (auditoria 4, I1): um video com dois nomes (hardlink) e' o mesmo
arquivo, e somar cada nome fazia um disco ocupar mais do que a propria
capacidade. Arquivo com `st_nlink > 1` soma uma vez so' por `(st_dev, st_ino)`; os
nomes seguintes contam como arquivo, com 0 bytes nas pastas e categorias.
O `DirEntry.stat()` do Windows devolve `st_ino`/`st_nlink` ZERADOS (medido em
23/10/2026; a auditoria supunha o contrario), entao o nlink exige um `os.stat`
por arquivo, que abre o arquivo: ~45-160 us cada. Feito so' nos arquivos >= 1 MiB
(C: ~27 mil, ~3 s); os 1,4 milhao de pequenos do C: custariam minutos. LIMITE
CONHECIDO: hardlink de arquivo pequeno (WinSxS) continua contado uma vez por nome.

Placeholders de nuvem (I3): arquivo do OneDrive "so' na nuvem" tem
RECALL_ON_DATA_ACCESS/RECALL_ON_OPEN/OFFLINE e um `st_size` logico que nao ocupa
o disco. Soma 0 nos bytes locais e vai para `nuvem_bytes`; nao e' aberto (nem
para o `os.stat`), porque abrir pode baixa-lo.
"""

import os
import stat
import time

from mypc_monitor.armazenamento import categorias as mod_categorias
from mypc_monitor.armazenamento import tipos as mod_tipos

LIMIAR_GRANDE = 1024 * 1024
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
ATRIBUTOS_NUVEM = (FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS | FILE_ATTRIBUTE_RECALL_ON_OPEN
                   | FILE_ATTRIBUTE_OFFLINE)


def _stat_completo(caminho):
    return os.stat(caminho, follow_symlinks=False)


def so_na_nuvem(info):
    atributos = getattr(info, "st_file_attributes", None)
    return atributos is not None and bool(atributos & ATRIBUTOS_NUVEM)


class Resultado:
    def __init__(self, raiz):
        self.raiz = raiz
        self.inicio = None
        self.fim = None
        self.pastas = []
        self.arquivos = []
        self.categorias = {c: [0, 0] for c in mod_categorias.CATEGORIAS}
        self.tipos = {t: [0, 0] for t in mod_tipos.TIPOS}
        self.extensoes = {}
        self.total_arquivos = 0
        self.pulados_reparse = 0
        self.sem_permissao = 0
        self.sumiram = 0
        self.hardlink_bytes = 0
        self.hardlink_arquivos = 0
        self.nuvem_bytes = 0
        self.nuvem_arquivos = 0


def _nova_pasta(id_, pai, nome):
    return {"id": id_, "pai": pai, "nome": nome, "bytes": 0, "arquivos": 0,
            "pastas_filhas": 0, "pequenos_n": 0, "pequenos_bytes": 0,
            "pequenos_modificado": None, "modificado_max": None}


def _mais_recente(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return a if a >= b else b


def varrer(raiz, ao_progredir=None, a_cada=5000, relogio=time.time):
    resultado = Resultado(raiz)
    resultado.inicio = relogio()
    nome_raiz = raiz.rstrip(chr(92) + "/") or raiz
    pastas = resultado.pastas
    pastas.append(_nova_pasta(0, None, nome_raiz))
    pilha = [(0, raiz if raiz.endswith(("\\", "/")) else raiz + "\\")]
    vistos = 0
    vistos_links = set()
    while pilha:
        id_pasta, caminho = pilha.pop()
        try:
            entradas = os.scandir(caminho)
        except (FileNotFoundError, NotADirectoryError):
            resultado.sumiram += 1
            continue
        except OSError:
            resultado.sem_permissao += 1
            continue
        with entradas:
            try:
                for entrada in entradas:
                    try:
                        if entrada.is_symlink() or entrada.is_junction():
                            resultado.pulados_reparse += 1
                            continue
                        info = entrada.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        # Apagado entre a listagem e o stat (Temp, npm): nao e' permissao.
                        resultado.sumiram += 1
                        continue
                    except OSError:
                        resultado.sem_permissao += 1
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        novo = len(pastas)
                        pastas.append(_nova_pasta(novo, id_pasta, entrada.name))
                        pastas[id_pasta]["pastas_filhas"] += 1
                        pilha.append((novo, entrada.path))
                        continue
                    tamanho = info.st_size
                    modificado = info.st_mtime
                    categoria = mod_categorias.classificar(entrada.path)
                    nuvem = so_na_nuvem(info)
                    nlink = None
                    local = tamanho
                    if nuvem:
                        local = 0
                        resultado.nuvem_bytes += tamanho
                        resultado.nuvem_arquivos += 1
                    elif tamanho >= LIMIAR_GRANDE:
                        try:
                            completo = _stat_completo(entrada.path)
                            nlink = completo.st_nlink
                        except OSError:
                            completo = None  # nlink desconhecido: conta como arquivo comum
                        if nlink is not None and nlink > 1:
                            chave = (completo.st_dev, completo.st_ino)
                            if chave in vistos_links:
                                local = 0
                                resultado.hardlink_bytes += tamanho
                                resultado.hardlink_arquivos += 1
                            else:
                                vistos_links.add(chave)
                    pasta = pastas[id_pasta]
                    pasta["bytes"] += local
                    pasta["arquivos"] += 1
                    pasta["modificado_max"] = _mais_recente(pasta["modificado_max"], modificado)
                    soma = resultado.categorias[categoria]
                    soma[0] += local
                    soma[1] += 1
                    chave_ext = (categoria, os.path.splitext(entrada.name)[1].lower())
                    soma_ext = resultado.extensoes.get(chave_ext)
                    if soma_ext is None:
                        soma_ext = resultado.extensoes[chave_ext] = [0, 0]
                    soma_ext[0] += local
                    soma_ext[1] += 1
                    soma_tipo = resultado.tipos[mod_tipos.classificar(entrada.name)]
                    soma_tipo[0] += local
                    soma_tipo[1] += 1
                    if tamanho >= LIMIAR_GRANDE:
                        resultado.arquivos.append(
                            (id_pasta, entrada.name, tamanho, modificado, categoria,
                             nlink, 1 if nuvem else 0))
                    else:
                        pasta["pequenos_n"] += 1
                        pasta["pequenos_bytes"] += local
                        pasta["pequenos_modificado"] = _mais_recente(
                            pasta["pequenos_modificado"], modificado)
                    vistos += 1
                    if ao_progredir is not None and vistos % a_cada == 0:
                        ao_progredir(vistos)
            except OSError:
                # FindNextFile falhou no meio da pasta: o que ja foi lido fica contado.
                resultado.sem_permissao += 1

    # Filho tem sempre id maior que o pai (ids dados na descoberta), entao
    # somar de tras para frente fecha os totais recursivos numa passada.
    for pasta in reversed(pastas[1:]):
        pai = pastas[pasta["pai"]]
        pai["bytes"] += pasta["bytes"]
        pai["arquivos"] += pasta["arquivos"]
        pai["modificado_max"] = _mais_recente(pai["modificado_max"], pasta["modificado_max"])
    resultado.total_arquivos = vistos
    resultado.fim = relogio()
    if ao_progredir is not None:
        ao_progredir(vistos)
    return resultado
