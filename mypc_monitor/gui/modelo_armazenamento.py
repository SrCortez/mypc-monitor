"""Modelo da aba Armazenamento (spec 2026-09-30, secao 8). Sem Qt."""

import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from mypc_monitor.armazenamento import categorias, espaco, executor, foto, historico, programas, regras

DIA_S = 86400


class _Trilhas:
    """Caminho de uma pasta da foto subindo pelos pais (`foto.pasta`), com
    memoria -- o MESMO texto que `foto.caminhos()[pasta_id]`, sem montar os
    250 mil caminhos do C: para usar um (auditoria 3-gui M5: ~0,3-0,4 s por
    duplo clique, e o mesmo em `grandes` a cada troca de categoria). Serve de
    `lista_caminhos` para `foto.maiores`, que so' indexa por id de pasta."""

    def __init__(self, conexao):
        self._conexao = conexao
        self._memoria = {}

    def __getitem__(self, pasta_id):
        caminho = self.get(pasta_id)
        if caminho is None:
            raise IndexError(pasta_id)
        return caminho

    def get(self, pasta_id):
        if pasta_id is None or pasta_id < 0:
            return None
        subida = []
        atual = pasta_id
        while atual not in self._memoria:
            linha = foto.pasta(self._conexao, atual)
            if linha is None:
                return None
            subida.append((atual, linha["nome"], linha["pai"]))
            if linha["pai"] is None:
                break
            atual = linha["pai"]
        # Desce de volta montando como `foto.caminhos`: a raiz leva a barra,
        # e o filho de um caminho que ja' termina em barra nao ganha outra.
        for pasta, nome, pai in reversed(subida):
            if pai is None:
                self._memoria[pasta] = nome + "\\"
            else:
                acima = self._memoria[pai]
                self._memoria[pasta] = acima + nome if acima.endswith("\\") else acima + "\\" + nome
        return self._memoria[pasta_id]


class ModeloArmazenamento:
    """Nunca segura uma foto aberta entre chamadas: no Windows, `os.replace`
    NAO troca um arquivo com handle aberto, e a janela fica aberta por dias --
    a varredura seguinte falharia em todo disco que a aba tivesse lido."""

    def __init__(self, conexao, diretorio_fotos=None, caminho_regras=None, relogio=time.time,
                 discos=None, livre=espaco.livre, uso=shutil.disk_usage, ler_programas=programas.ler,
                 boot_em=historico.boot_em, existe=os.path.exists):
        self._conexao = conexao
        self._diretorio = Path(diretorio_fotos) if diretorio_fotos is not None else foto.DIRETORIO_PADRAO
        self._caminho_regras = caminho_regras
        self._relogio = relogio
        self._discos = discos
        self._livre = livre
        self._uso = uso
        self._ler_programas = ler_programas
        self._programas = None
        self._boot_em = boot_em
        self._existe = existe

    def fechar(self):
        """Nada a fechar -- as fotos sao abertas e fechadas a cada consulta.
        Existe para a aba chamar no fechamento sem saber disso."""

    @contextmanager
    def _foto(self, disco):
        con = foto.abrir(foto.caminho_foto(disco, self._diretorio))
        try:
            yield con
        finally:
            if con is not None:
                con.close()

    def _discos_com_foto(self):
        return {p.stem.replace("foto-", "") + ":" for p in self._diretorio.glob("foto-*.db")}

    def _discos_atuais(self):
        return self._discos if self._discos is not None else executor.discos_fixos()

    def _limites(self):
        try:
            return regras.carregar(self._caminho_regras).get("limites_livre_gb", {})
        except regras.ErroRegras:
            return {}

    def discos(self):
        atuais = self._discos_atuais()
        limites = self._limites()
        progresso = historico.ler_progresso(self._conexao)
        linhas = []
        for disco in sorted(set(atuais) | self._discos_com_foto()):
            raiz = atuais.get(disco)
            livre = self._livre(raiz) if raiz is not None else None
            total = usado = None
            if livre is not None:
                try:
                    medida = self._uso(raiz)
                    total, usado = medida.total, medida.used
                except OSError:
                    pass
            with self._foto(disco) as con:
                foto_em = foto.ler_meta(con)["fim"] if con is not None else None
            limite = limites.get(disco)
            linhas.append({
                "disco": disco, "conectado": livre is not None, "total": total, "livre": livre,
                "usado": usado, "foto_em": foto_em, "progresso": progresso.get(disco),
                "abaixo_limite": livre is not None and limite is not None and livre < limite * espaco.GB,
            })
        return linhas

    def varrendo(self):
        try:
            boot = self._boot_em()
        except Exception:
            boot = None
        return (historico.varredura_em_curso(self._conexao, self._relogio(), boot_em=boot) is not None
                or historico.proximo_pendente(self._conexao) is not None)

    def ultimo_pedido(self):
        return historico.ultimo_pedido_relevante(self._conexao)

    def varrer_agora(self, disco=None):
        return historico.pedir(self._conexao, self._relogio(), "botao", disco=disco)

    def _crescimento(self, disco, agora):
        hoje = historico.ler_dia(self._conexao, disco, historico.dia_de(agora))
        crescimento = {}
        for n in (1, 7, 30):
            antes = historico.ler_dia(self._conexao, disco, historico.dia_de(agora - n * DIA_S))
            if hoje is None or antes is None:
                crescimento[n] = {"total": None, "categorias": {c: None for c in categorias.CATEGORIAS}}
                continue
            crescimento[n] = {
                "total": hoje["usado"] - antes["usado"],
                "categorias": {c: (hoje["categorias"][c] - antes["categorias"][c])
                               if c in hoje["categorias"] and c in antes["categorias"] else None
                               for c in categorias.CATEGORIAS},
            }
        cresceram = []
        referencia = historico.ler_dia(self._conexao, disco, historico.dia_de(agora - 7 * DIA_S))
        if referencia is None:
            referencia = historico.ler_dia(self._conexao, disco, historico.dia_de(agora - DIA_S))
        if hoje is not None and referencia is not None:
            for caminho, b in hoje["pastas"].items():
                if caminho in referencia["pastas"]:
                    delta = b - referencia["pastas"][caminho]
                    if delta > 0:
                        cresceram.append((caminho, delta))
            cresceram.sort(key=lambda x: x[1], reverse=True)
        return crescimento, cresceram[:10]

    def resumo(self, disco):
        with self._foto(disco) as con:
            if con is None:
                return None
            meta = foto.ler_meta(con)
            cats = foto.ler_categorias(con)
        crescimento, cresceram = self._crescimento(disco, self._relogio())
        return {
            "foto_em": meta["fim"],
            "categorias": sorted(((c, categorias.ROTULOS[c], cats.get(c, (0, 0))[0])
                                  for c in categorias.CATEGORIAS), key=lambda x: x[2], reverse=True),
            "crescimento": crescimento, "cresceram": cresceram,
            "sem_permissao": meta["sem_permissao"], "pulados_reparse": meta["pulados_reparse"],
            # Foto de antes de 23/10/2026 nao tem estas chaves: None = nao medido.
            "sumiram": meta.get("sumiram"),
            "hardlink_bytes": meta.get("hardlink_bytes"),
            "hardlink_arquivos": meta.get("hardlink_arquivos"),
            "nuvem_bytes": meta.get("nuvem_bytes"),
            "nuvem_arquivos": meta.get("nuvem_arquivos"),
        }

    def pastas(self, disco, pasta_id=0):
        with self._foto(disco) as con:
            if con is None:
                return None
            propria = foto.pasta(con, pasta_id)
            if propria is None:
                return None
            total_disco = foto.pasta(con, 0)["bytes"]
            trilha = []
            atual = propria
            while atual is not None:
                trilha.append((atual["id"], atual["nome"]))
                atual = foto.pasta(con, atual["pai"]) if atual["pai"] is not None else None
            trilha.reverse()
            filhas = foto.filhas(con, pasta_id)
            arquivos = foto.arquivos_da_pasta(con, pasta_id)

        def fracao(b):
            return b / total_disco if total_disco else None

        linhas = [{"tipo": "pasta", "id": p["id"], "nome": p["nome"], "bytes": p["bytes"],
                   "fracao": fracao(p["bytes"]), "itens": p["arquivos"]} for p in filhas]
        linhas += [{"tipo": "arquivo", "id": None, "nome": a["nome"], "bytes": a["bytes"],
                    "fracao": fracao(a["bytes"]), "itens": None,
                    "nlink": a["nlink"], "nuvem": a["nuvem"]} for a in arquivos]
        linhas.sort(key=lambda l: l["bytes"], reverse=True)
        # A linha dos pequenos vai sempre por ultimo: ela e' um agregado, nao
        # um item que se possa abrir, e no meio da lista pareceria um arquivo.
        if propria["pequenos_n"]:
            linhas.append({"tipo": "pequenos", "id": None,
                           "nome": f"{propria['pequenos_n']} arquivos menores que 1 MB",
                           "bytes": propria["pequenos_bytes"], "fracao": fracao(propria["pequenos_bytes"]),
                           "itens": propria["pequenos_n"]})
        return {"trilha": trilha, "linhas": linhas, "total_disco": total_disco}

    def caminho_da_pasta(self, disco, pasta_id):
        with self._foto(disco) as con:
            if con is None:
                return None
            return _Trilhas(con).get(pasta_id)

    def grandes(self, disco, categoria=None, extensao=None):
        with self._foto(disco) as con:
            if con is None:
                return []
            return foto.maiores(con, 200, categoria, lista_caminhos=_Trilhas(con), extensao=extensao)

    def extensoes(self, disco, categoria=None, tipo=None):
        """O que ha' dentro de uma categoria (de um disco) ou de um tipo (de um
        disco, ou de todos com `disco=None`): espaco por extensao, com descricao.
        None se nenhuma foto tem a tabela (varredura anterior ao recurso)."""
        from mypc_monitor.armazenamento import extensoes as mod_ext
        from mypc_monitor.armazenamento import tipos as mod_tipos
        aceitar = None if tipo is None else (lambda ext: mod_tipos.classificar("x" + ext) == tipo)
        discos = [disco] if disco is not None else sorted(self._discos_com_foto())
        somas = {}
        medido = False
        for d in discos:
            with self._foto(d) as con:
                if con is None:
                    continue
                linhas = foto.ler_extensoes(con, categoria=categoria, aceitar=aceitar)
            if linhas is None:
                continue
            medido = True
            for l in linhas:
                soma = somas.setdefault(l["extensao"], [0, 0])
                soma[0] += l["bytes"]
                soma[1] += l["arquivos"]
        if not medido:
            return None
        saida = [{"extensao": e, "rotulo": mod_ext.rotulo(e), "descricao": mod_ext.descrever(e),
                  "bytes": b, "arquivos": n} for e, (b, n) in somas.items() if n]
        saida.sort(key=lambda l: (-l["bytes"], l["extensao"]))
        return saida

    def limpeza(self):
        try:
            config = regras.carregar(self._caminho_regras)
        except regras.ErroRegras as erro:
            return {"erro": str(erro), "grupos": []}
        discos = set(self._discos_atuais()) | self._discos_com_foto()
        fotos = {}
        try:
            for d in discos:
                fotos[d] = foto.abrir(foto.caminho_foto(d, self._diretorio))
            # `os.path.exists` por item (sao dezenas): a foto pode ter um dia, e um
            # item que ja' sumiu nao pode somar no total sugerido.
            return {"erro": None, "grupos": regras.avaliar(config, fotos, self._relogio(),
                                                          existe=self._existe)}
        finally:
            for con in fotos.values():
                if con is not None:
                    con.close()

    def arquivos_para_duplicatas(self):
        arquivos = []
        for d in sorted(self._discos_com_foto()):
            with self._foto(d) as con:
                if con is not None:
                    arquivos += foto.grandes(con)
        return arquivos

    def programas(self):
        if self._programas is None:
            self._programas = self._ler_programas()
        return self._programas

    def tipos(self):
        """Espaco por tipo de arquivo de cada disco com foto, e o total."""
        from mypc_monitor.armazenamento import tipos
        return tipos.relatorio(self._diretorio)
