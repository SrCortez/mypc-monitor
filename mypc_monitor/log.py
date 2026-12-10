"""Log em arquivo do coletor, com rotacao.

A tarefa agendada roda sem console (ver instalacao.py): tudo que
`monitor.py coletar` manda para stderr some no vazio em producao, e toda a
disciplina de aviso construida no coletor (transicao de estado, `_aviso`
blindado) nao chega a ninguem. Este modulo grava os mesmos avisos num
arquivo ao lado do banco, com rotacao -- o processo roda por meses, um
arquivo sem teto cresceria sem parar.

Falha ao abrir ou escrever o arquivo de log NUNCA derruba o coletor -- mesma
regra central do projeto (falha de coleta/aviso nunca derruba o trabalho).
"""

import logging
import logging.handlers
from pathlib import Path
from mypc_monitor import local

CAMINHO_PADRAO = local.pasta_dados() / "coletor.log"

TAMANHO_MAXIMO_BYTES = 1_000_000
BACKUPS = 2

NOME_LOGGER = "mypc_monitor.coletor"


def configurar(caminho=None):
    """Prepara o logger de arquivo e devolve uma funcao `avisar(mensagem)`.

    Se o arquivo nao puder ser aberto (pasta sem permissao, disco fora do
    ar), `avisar` tenta abri-lo DE NOVO a cada aviso, ate conseguir. O
    coletor sobe no logon, e o E: pode ainda nao estar pronto nesse instante:
    sem a nova tentativa, a falha da subida virava silencio pelo processo
    inteiro -- meses --, e o aviso "abri o banco depois de N tentativas" do
    `cmd_coletar` nunca chegaria ao arquivo. Avisos sao raros (so' na
    transicao de estado), entao tentar a cada um custa nada.

    Quem chama (`cmd_coletar`) continua avisando por stderr
    independentemente, entao a perda e' so a copia em arquivo, nunca o aviso.
    """
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    logger = logging.getLogger(NOME_LOGGER)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    estado = {"aberto": _abrir_arquivo(logger, caminho)}

    def avisar(mensagem):
        try:
            if not estado["aberto"]:
                estado["aberto"] = _abrir_arquivo(logger, caminho)
                if not estado["aberto"]:
                    return
            logger.info(mensagem)
        except Exception:
            pass

    return avisar


def _abrir_arquivo(logger, caminho):
    """Poe o handler de arquivo no logger. Devolve False, sem levantar, se nao
    conseguir."""
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            caminho, maxBytes=TAMANHO_MAXIMO_BYTES, backupCount=BACKUPS,
            encoding="utf-8",
        )
    except Exception:
        return False

    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    # Evita empilhar um handler novo por chamada -- `configurar` pode ser
    # chamado mais de uma vez no mesmo processo (ex.: testes).
    for antigo in logger.handlers:
        if isinstance(antigo, logging.handlers.RotatingFileHandler):
            try:
                antigo.close()
            except Exception:
                pass
    logger.handlers = [
        h for h in logger.handlers
        if not isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    logger.addHandler(handler)
    return True


def ultimas_linhas(caminho=None, n=3):
    """Devolve as ultimas `n` linhas do log, ou `None` se o arquivo nao
    existe (ou nao pode ser lido) -- `diagnostico` distingue "nunca rodou"
    de "rodou e nao tem aviso nenhum"."""
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    try:
        if not caminho.is_file():
            return None
        linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return None
    return linhas[-n:] if n else linhas
