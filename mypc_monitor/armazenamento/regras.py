"""Regras de limpeza (spec 2026-09-30, secao 7). So' SUGERE: nenhuma funcao
deste modulo toca em arquivo do usuario. Cada regra devolve itens OU um erro
proprio; erro nunca vira "nada a limpar"."""

import copy
import os
import fnmatch
import json
import re
from pathlib import Path

from mypc_monitor import local
from mypc_monitor.armazenamento import foto

CAMINHO_PADRAO = local.pasta_dados() / "regras.json"
DIA_S = 86400
HARDLINK = "hardlink (não libera espaço)"
NUVEM = "só na nuvem (não libera espaço local)"
SUMIU = "sumiu do disco desde a foto"
# Disco da foto fora agora: nada foi conferido, e o item continua somando
# (a foto e' a melhor informacao que ha'); so' nao se afirma que sumiu.
DESCONECTADO = "disco desconectado (não conferido)"
NAO_LIBERA = (HARDLINK, NUVEM, SUMIU)

def _pasta_do_usuario():
    return os.environ.get("USERPROFILE") or str(Path.home())


def _temp_do_usuario():
    return os.environ.get("TEMP") or str(Path(_pasta_do_usuario()) / "AppData" / "Local" / "Temp")


def _padrao():
    """Regras genericas, montadas a partir da pasta do usuario desta maquina.
    Nenhum disco alem do do sistema e' assumido; o aviso por script externo
    (`notificar`) vem desligado -- sem ele, o alerta de espaco vai para o log."""
    usuario = _pasta_do_usuario()
    sistema = (os.environ.get("SystemDrive") or "C:").upper()
    return {
        "limites_livre_gb": {sistema: 10},
        "notificar": {"script": None},
        "regras": [
            {"id": "temporarios", "tipo": "conteudo_da_pasta", "pasta": _temp_do_usuario(),
             "idade_min_dias": 7, "acao": "apagar", "motivo": "Arquivo temporário"},
            {"id": "downloads-antigos", "tipo": "arquivos",
             "nomes": ["*.zip", "*.rar", "*.7z", "*.exe", "*.msi", "*.iso"],
             "pastas": [str(Path(usuario) / "Downloads")], "idade_min_dias": 30, "acao": "apagar",
             "motivo": "Download antigo (instalador, compactado ou imagem de disco)"},
            {"id": "lixeira", "tipo": "conteudo_da_pasta", "pasta": sistema + "\\$Recycle.Bin",
             "idade_min_dias": 0, "acao": "esvaziar a lixeira", "motivo": "Itens na lixeira"},
        ],
    }


PADRAO = _padrao()


_OBRIGATORIOS = {
    "conteudo_da_pasta": ("pasta", "idade_min_dias"),
    "arquivos": ("nomes", "pastas", "idade_min_dias"),
}


class ErroRegras(Exception):
    pass


def carregar(caminho=None):
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    if not caminho.exists():
        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text(json.dumps(PADRAO, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as erro:
            raise ErroRegras(f"não consegui criar {caminho} -- {erro}") from erro
        return copy.deepcopy(PADRAO)
    try:
        # utf-8-sig: aceita com e sem BOM (Notepad antigo, Set-Content do PowerShell 5.1).
        config = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as erro:
        raise ErroRegras(f"{caminho}: JSON inválido na linha {erro.lineno}, coluna {erro.colno} -- {erro.msg}") from erro
    except OSError as erro:
        raise ErroRegras(f"não consegui ler {caminho} -- {erro}") from erro
    if not isinstance(config, dict):
        raise ErroRegras(f"{caminho}: o conteúdo precisa ser um objeto JSON")
    return config


def _disco(caminho):
    return caminho[:2].upper()


def _velho(modificado, agora, idade_min_dias):
    return modificado is not None and agora - modificado >= idade_min_dias * DIA_S


def _observacao_do_arquivo(arquivo):
    """Apagar um nome de arquivo com outros hardlinks, ou um placeholder so'
    na nuvem, nao libera espaco do disco. `nlink`/`nuvem` None = foto antiga.

    Se a regra sugerir TODOS os nomes de um mesmo hardlink, cada um sai
    marcado e o total fica abaixo do que apagar todos liberaria -- erro para
    o lado seguro (nunca promete espaco que nao volta)."""
    if arquivo.get("nuvem") == 1:
        return NUVEM
    nlink = arquivo.get("nlink")
    if nlink is not None and nlink > 1:
        return HARDLINK
    return None


def _conexao(fotos, caminho):
    disco = _disco(caminho)
    con = fotos.get(disco)
    if con is None:
        raise ErroRegras(f"disco {disco} sem foto -- varra os discos primeiro")
    return con


def _conteudo_da_pasta(regra, fotos, agora):
    con = _conexao(fotos, regra["pasta"])
    pasta_id = foto.id_da_pasta(con, regra["pasta"])
    if pasta_id is None:
        return [], 0, f"pasta {regra['pasta']} não existe na foto"
    base = foto.caminhos(con)[pasta_id]
    idade = regra["idade_min_dias"]
    itens = []
    for filha in foto.filhas(con, pasta_id):
        if _velho(filha["modificado_max"], agora, idade):
            itens.append({"caminho": base.rstrip("\\") + "\\" + filha["nome"], "bytes": filha["bytes"],
                          "modificado": filha["modificado_max"], "tipo": "pasta", "observacao": None})
    for arquivo in foto.arquivos_da_pasta(con, pasta_id):
        if _velho(arquivo["modificado"], agora, idade):
            itens.append({"caminho": base.rstrip("\\") + "\\" + arquivo["nome"], "bytes": arquivo["bytes"],
                          "modificado": arquivo["modificado"], "tipo": "arquivo",
                          "observacao": _observacao_do_arquivo(arquivo)})
    propria = foto.pasta(con, pasta_id)
    if propria["pequenos_n"] and _velho(propria["pequenos_modificado"], agora, idade):
        itens.append({"caminho": f"{base} ({propria['pequenos_n']} arquivos menores que 1 MB)",
                      "bytes": propria["pequenos_bytes"], "modificado": propria["pequenos_modificado"],
                      "tipo": "pequenos", "observacao": None})
    return itens, 0, None


def _arquivos(regra, fotos, agora):
    padroes = [n.lower() for n in regra["nomes"]]
    bases = [p.rstrip("\\").lower() + "\\" for p in regra["pastas"]]
    itens = []
    discos = sorted({_disco(p) for p in regra["pastas"]})
    sem_foto = [d for d in discos if fotos.get(d) is None]
    if len(sem_foto) == len(discos):
        raise ErroRegras(f"discos sem foto: {', '.join(sem_foto)} -- varra os discos primeiro")
    for disco in discos:
        con = fotos.get(disco)
        if con is None:
            continue
        for arquivo in foto.grandes(con):
            minusculo = arquivo["caminho"].lower()
            nome = minusculo.rsplit("\\", 1)[1]
            if (any(minusculo.startswith(b) for b in bases)
                    and any(fnmatch.fnmatchcase(nome, p) for p in padroes)
                    and _velho(arquivo["modificado"], agora, regra["idade_min_dias"])):
                itens.append({"caminho": arquivo["caminho"], "bytes": arquivo["bytes"],
                              "modificado": arquivo["modificado"], "tipo": "arquivo",
                              "observacao": _observacao_do_arquivo(arquivo)})
    nota = "Só arquivos de 1 MB ou mais são vistos por esta regra."
    if sem_foto:
        nota += f" discos sem foto, não avaliados: {', '.join(sem_foto)}"
    return itens, 0, nota


def avaliar(config, fotos, agora, ler_texto=None, existe=None):
    """`existe(caminho)`, se dado, confere cada item contra o disco de agora
    (a foto pode ter um dia): o que sumiu fica na lista marcado e sai do total.
    So' consulta; nada e' tocado. Itens com `observacao` nao somam no total."""
    grupos = []
    for regra in config.get("regras", []):
        grupo = {"id": regra.get("id", "?"), "motivo": regra.get("motivo", ""),
                 "acao": regra.get("acao", ""), "itens": [], "total": 0, "erro": None,
                 "nao_identificados": 0, "nota": None}
        try:
            tipo = regra.get("tipo")
            for campo in _OBRIGATORIOS.get(tipo, ()):
                if campo not in regra:
                    raise ErroRegras(f"campo ausente na regra: {campo!r}")
            if tipo == "conteudo_da_pasta":
                itens, nao_id, nota = _conteudo_da_pasta(regra, fotos, agora)
            elif tipo == "arquivos":
                itens, nao_id, nota = _arquivos(regra, fotos, agora)
            else:
                raise ErroRegras(f"tipo de regra desconhecido: {tipo!r}")
            if existe is not None:
                raizes = {}
                for item in itens:
                    if item["tipo"] == "pequenos":
                        continue
                    raiz = item["caminho"][:3]
                    if raiz not in raizes:
                        raizes[raiz] = existe(raiz)
                    if not raizes[raiz]:
                        if item["observacao"] is None:
                            item["observacao"] = DESCONECTADO
                    elif not existe(item["caminho"]):
                        item["observacao"] = SUMIU
            itens.sort(key=lambda i: i["bytes"], reverse=True)
            grupo.update(itens=itens,
                         total=sum(i["bytes"] for i in itens if i["observacao"] not in NAO_LIBERA),
                         nao_identificados=nao_id, nota=nota)
        except ErroRegras as erro:
            grupo["erro"] = str(erro)
        except Exception as erro:
            grupo["erro"] = f"{type(erro).__name__}: {erro}"
        grupos.append(grupo)
    return grupos
