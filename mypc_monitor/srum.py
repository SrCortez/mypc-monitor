"""Leitura e conversao do SRUM (spec 2026-09-18, tempo por programa; sondagem
no spec principal, secao 9.1).

`ler_ese` e' a camada fina que abre o arquivo ESE e entrega as linhas cruas;
todo o resto e' funcao pura, testada sobre `tests/dados/srum-capturado.json`.
"""

import datetime as dt
import struct

from mypc_monitor.foco import nome_do_caminho

TABELA_MAPA = "SruDbIdMapTable"
TABELA_USO = "{D10CA2FE-6FCF-4F6D-848E-B2E99266FA89}"
TABELA_REDE = "{973F5D5C-1D90-4944-BE8E-24B94231A174}"
TABELA_LINHA_DO_TEMPO = "{5C8CF1C7-7257-4F13-B223-970EF5939312}"

# IdType 0, 1 e 2 sao programas e servicos; 3 e' SID de usuario (binario).
TIPOS_DE_PROGRAMA = (0, 1, 2)

COLUNAS = {
    "uso": (TABELA_USO, ("TimeStamp", "AppId", "ForegroundCycleTime", "BackgroundCycleTime")),
    "rede": (TABELA_REDE, ("TimeStamp", "AppId", "BytesSent", "BytesRecvd")),
    "linha_do_tempo": (TABELA_LINHA_DO_TEMPO, ("TimeStamp", "AppId", "UserInputS")),
}

_ZERO_OLE = dt.datetime(1899, 12, 30, tzinfo=dt.timezone.utc)


def ole_para_epoch(bruto):
    """`TimeStamp` do SRUM: data OLE -- um `double` de dias desde 30/12/1899,
    UTC -- guardada bit a bit num `int64`. Medido na sondagem: lido como
    inteiro, da' valores como 4676585718467718895."""
    dias = struct.unpack("<d", struct.pack("<q", bruto))[0]
    return (_ZERO_OLE + dt.timedelta(days=dias)).timestamp()


def ler_ese(caminho):
    """Abre a COPIA do SRUM e devolve as linhas cruas das tres tabelas mais o
    mapa de ids. A copia com o Windows em execucao abre sem recuperacao de log
    (medido em 18/09/2026)."""
    from dissect.esedb import EseDB

    with open(caminho, "rb") as arquivo:
        banco_ese = EseDB(arquivo)
        mapa = {}
        for registro in banco_ese.table(TABELA_MAPA).records():
            bruto = registro.get("IdBlob")
            if registro.get("IdType") in TIPOS_DE_PROGRAMA and bruto is not None:
                mapa[registro.get("IdIndex")] = bruto.decode("utf-16-le", "replace").rstrip("\x00")
        cru = {"mapa": mapa}
        for chave, (tabela, colunas) in COLUNAS.items():
            cru[chave] = [
                {coluna: registro.get(coluna) for coluna in colunas}
                for registro in banco_ese.table(tabela).records()
            ]
    return cru


MINIMO_HORAS = 24
MINIMO_RESOLVIDAS = 0.90
# Acima disto, o descarte de horas fora da janela deixa de ser uma linha de
# boot antes do NTP e passa a ser relogio ou arquivo errado: quarentena.
MAXIMO_DESCARTADAS = 0.01
JANELA_S = 65 * 86400
FOLGA_FUTURO_S = 3600
SEGUNDOS_POR_HORA = 3600

COLUNAS_HORA = ("cpu_ciclos", "bytes_enviados", "bytes_recebidos", "entrada_s")


def normalizar_nome(texto):
    """As cinco formas de identidade do SRUM (sondagem de 18/09/2026 e do
    fix round 1) para o nome do executavel sem `.exe`, o formato de
    `processos_nomes`:

    - caminho `\\device\\harddiskvolume4\\...\\chrome.exe` -> `chrome`;
    - `!!paste.exe!data!hash!` -> `paste`;
    - `pacote!app!claude.exe!data!hash!` -> `claude` (o executavel que rodou);
    - `!!soffice.bin!data!hash!` (forma `!!`, sem `.exe` em parte nenhuma)
      -> `soffice.bin`, tirado de `partes[2]` (o nome do binario);
    - servico (`Spooler`) e qualquer outra forma sem `.exe` -> o texto
      inteiro.
    """
    if "!" in texto:
        partes = texto.split("!")
        for parte in partes:
            if parte.lower().endswith(".exe"):
                return nome_do_caminho(parte)
        if texto.startswith("!!"):
            return nome_do_caminho(partes[2])
        return texto
    return nome_do_caminho(texto)


def _somar(atual, valor):
    """Soma respeitando a regra 1: `None` e' ausencia e nunca vira zero."""
    if valor is None:
        return atual
    if atual is None:
        return valor
    return atual + valor


def converter(cru):
    """Linhas cruas -> `{(hora_fim, nome): {coluna: int ou None}}`.

    Soma por programa SEM diferenciar maiusculas -- o mesmo executavel
    aparece em varias linhas por hora (versoes, caminhos, e o SRUM grava
    alguns em minusculas); o nome guardado e' a grafia vista primeiro.
    Linhas cujo `AppId` nao esta no mapa ficam de fora, mas CONTAM nas
    estatisticas: sao elas que a validacao usa para pegar um mapa quebrado.
    """
    mapa = cru["mapa"]
    grafias = {}
    horas = {}
    estatisticas = {"linhas": 0, "resolvidas": 0}

    def acumular(linha, parcelas):
        """`parcelas`: `[(coluna, valor)]` que esta linha crua acrescenta."""
        estatisticas["linhas"] += 1
        texto = mapa.get(linha["AppId"])
        if texto is None:
            return
        estatisticas["resolvidas"] += 1
        nome = normalizar_nome(texto)
        nome = grafias.setdefault(nome.casefold(), nome)
        chave = (ole_para_epoch(linha["TimeStamp"]), nome)
        valores = horas.setdefault(chave, {coluna: None for coluna in COLUNAS_HORA})
        for coluna, valor in parcelas:
            valores[coluna] = _somar(valores[coluna], valor)

    for linha in cru["uso"]:
        partes = [v for v in (linha["ForegroundCycleTime"], linha["BackgroundCycleTime"]) if v is not None]
        acumular(linha, [("cpu_ciclos", sum(partes) if partes else None)])
    for linha in cru["rede"]:
        acumular(linha, [("bytes_enviados", linha["BytesSent"]),
                         ("bytes_recebidos", linha["BytesRecvd"])])
    for linha in cru["linha_do_tempo"]:
        acumular(linha, [("entrada_s", linha["UserInputS"])])
    return horas, estatisticas


def descartar_fora_da_janela(horas, agora):
    """`(horas_dentro, descartadas)`: tira as chaves com `hora_fim` fora de
    `[agora - JANELA_S, agora + FOLGA_FUTURO_S]`.

    Revisao do ramo, 18/09/2026: antes, UMA chave fora da janela mandava a
    importacao inteira para a quarentena. Uma linha carimbada no boot antes
    de o relogio sincronizar com o NTP (a mesma armadilha paga na leitura do
    Event Log) reprovaria toda importacao ate rolar para fora do SRUM -- e a
    linha do tempo, que so guarda 7 dias, expiraria no meio. Quem decide se
    o descarte e' grande demais para confiar no lote e' `validar`."""
    inicio, fim = agora - JANELA_S, agora + FOLGA_FUTURO_S
    dentro = {chave: valores for chave, valores in horas.items() if inicio <= chave[0] <= fim}
    return dentro, len(horas) - len(dentro)


def _data_local(instante):
    return dt.datetime.fromtimestamp(instante).strftime("%d/%m/%Y %H:%M")


def validar(horas, estatisticas, agora, minimo_horas=MINIMO_HORAS, descartadas=0):
    """`None` se o resultado e' plausivel; senao, o motivo da quarentena.

    `descartadas` e' quantas chaves `descartar_fora_da_janela` tirou antes;
    `horas` ja chega sem elas."""
    if estatisticas["linhas"] == 0:
        return "o SRUM nao tem linha nenhuma nas tres tabelas"
    resolvidas = estatisticas["resolvidas"] / estatisticas["linhas"]
    if resolvidas < MINIMO_RESOLVIDAS:
        return f"so {resolvidas:.0%} dos AppId resolvidos pelo mapa (minimo {MINIMO_RESOLVIDAS:.0%})"
    total = len(horas) + descartadas
    if descartadas > 0 and descartadas / total > MAXIMO_DESCARTADAS:
        inicio = _data_local(agora - JANELA_S)
        fim = _data_local(agora + FOLGA_FUTURO_S)
        return (f"{descartadas} de {total} chaves (hora, programa) fora da janela esperada "
                f"({inicio} a {fim}; maximo {MAXIMO_DESCARTADAS:.0%})")
    distintas = {hora for hora, _nome in horas}
    if len(distintas) < minimo_horas:
        return f"so {len(distintas)} horas distintas (minimo {minimo_horas})"
    for (hora, nome), valores in horas.items():
        for coluna in ("cpu_ciclos", "bytes_enviados", "bytes_recebidos"):
            if valores[coluna] is not None and valores[coluna] < 0:
                return f"valor negativo em {coluna}: {valores[coluna]} ({nome})"
        entrada = valores["entrada_s"]
        if entrada is not None and not 0 <= entrada <= SEGUNDOS_POR_HORA:
            return f"entrada_s fora de 0..3600: {entrada} ({nome})"
    return None
