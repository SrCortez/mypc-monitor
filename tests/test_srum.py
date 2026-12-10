import json
from pathlib import Path

import pytest

from mypc_monitor import srum

CAPTURA = Path(__file__).parent / "dados" / "srum-capturado.json"


@pytest.fixture(scope="module")
def cru():
    bruto = json.loads(CAPTURA.read_text(encoding="utf-8"))
    bruto["mapa"] = {idx: texto for idx, texto in bruto["mapa"]}
    return bruto


@pytest.fixture(scope="module")
def convertido(cru):
    return srum.converter(cru)


def test_ole_para_epoch_da_captura_real():
    # 4676585718467718895 e' o primeiro TimeStamp da tabela de uso: 20/07 08:12 local.
    assert srum.ole_para_epoch(4676585718467718895) == pytest.approx(1784545920.0, abs=1)


@pytest.mark.parametrize("texto, nome", [
    (r"\device\harddiskvolume4\program files\google\chrome\application\chrome.exe", "chrome"),
    ("!!paste.exe!2022/11/15:17:18:55!13b3c!", "paste"),
    ("Claude_2.2553.0.0_x64__pzs8sxrjxfjjc!Claude!claude.exe!2026/09/03:23:35:18!eae987b!", "claude"),
    ("Spooler", "Spooler"),
    ("!!soffice.bin!2026/07/23:11:24:43!2a2d79!", "soffice.bin"),
])
def test_normalizar_as_quatro_formas(texto, nome):
    assert srum.normalizar_nome(texto) == nome


def test_cpu_de_uma_linha(convertido):
    horas, _ = convertido
    assert horas[(1789684740.0, "programa-69")]["cpu_ciclos"] == 11296543588743


def test_cpu_soma_as_versoes_do_mesmo_programa(convertido):
    horas, _ = convertido
    assert horas[(1789702740.0, "claude")]["cpu_ciclos"] == 202567777036 + 618691452018


def test_entrada_soma_as_linhas_e_ignora_as_nulas(convertido):
    horas, _ = convertido
    assert horas[(1789706340.0, "claude")]["entrada_s"] == 524
    assert horas[(1789706340.0, "chrome")]["entrada_s"] == 227


def test_rede(convertido):
    horas, _ = convertido
    linha = horas[(1789684740.0, "programa-69")]
    assert (linha["bytes_enviados"], linha["bytes_recebidos"]) == (30604752, 10306947)


def test_hora_antiga_nao_tem_entrada_e_isso_e_none(convertido):
    # A linha do tempo so' guarda 7 dias: em 20/07 nao ha `UserInputS`. Isso
    # e' AUSENCIA, nunca zero (regra 1). A contagem impede o teste de passar
    # vazio.
    horas, _ = convertido
    antigas = [valores for (hora, _nome), valores in horas.items() if hora < 1784560000.0]
    assert len(antigas) > 10
    assert all(valores["entrada_s"] is None for valores in antigas)
    assert sum(1 for valores in antigas if valores["cpu_ciclos"] is not None) > 10


def test_linha_do_tempo_so_com_nulos_deixa_a_entrada_none(convertido):
    # Regra 1: a linha do tempo tem a hora do programa, mas o `UserInputS` de
    # todas as linhas dele e' vazio. Isso e' ausencia, e nao pode virar 0.
    horas, _ = convertido
    assert horas[(1789706340.0, "cowork-svc")]["entrada_s"] is None


def test_nomes_com_caixa_diferente_na_mesma_hora_viram_uma_linha(cru):
    # Montado sobre a captura real: duplica uma linha de uso trocando o texto
    # do mapa para minusculas, num AppId novo.
    linha = next(l for l in cru["uso"] if srum.normalizar_nome(cru["mapa"][l["AppId"]]) == "programa-69")
    copia = dict(cru, mapa=dict(cru["mapa"]), uso=list(cru["uso"]))
    copia["mapa"][999999] = cru["mapa"][linha["AppId"]].lower()
    copia["uso"].append(dict(linha, AppId=999999))
    horas, _ = srum.converter(copia)
    hora = srum.ole_para_epoch(linha["TimeStamp"])
    chaves = [chave for chave in horas if chave[0] == hora and chave[1].casefold() == "programa-69"]
    assert chaves == [(hora, "programa-69")]


def test_estatisticas_contam_linhas_e_resolvidas(cru, convertido):
    # A captura real tem linhas de rede com AppId 1, que o proprio mapa do
    # SRUM desta maquina guarda com IdBlob vazio: ficam de fora da conversao
    # e CONTAM como nao resolvidas -- e' o caminho que a validacao de 90% usa.
    _, estatisticas = convertido
    linhas = cru["uso"] + cru["rede"] + cru["linha_do_tempo"]
    resolvidas = sum(1 for linha in linhas if linha["AppId"] in cru["mapa"])
    assert estatisticas["linhas"] == len(linhas)
    assert estatisticas["resolvidas"] == resolvidas
    assert 0 < len(linhas) - resolvidas


def test_captura_real_passa_na_validacao_fora_o_minimo_de_horas(convertido):
    horas, estatisticas = convertido
    assert srum.validar(horas, estatisticas, 1789710000.0, minimo_horas=1) is None


def linha(hora, cpu=1, entrada=None):
    return {(hora, "a"): {"cpu_ciclos": cpu, "bytes_enviados": None,
                          "bytes_recebidos": None, "entrada_s": entrada}}


AGORA = 2_000_000_000.0


def horas_validas(n=24):
    horas = {}
    for i in range(n):
        horas.update(linha(AGORA - 3600 * (i + 1)))
    return horas


def test_valida_o_que_esta_certo():
    assert srum.validar(horas_validas(), {"linhas": 100, "resolvidas": 100}, AGORA) is None


def test_poucas_horas_vao_para_quarentena():
    assert "horas" in srum.validar(horas_validas(23), {"linhas": 100, "resolvidas": 100}, AGORA)


def test_poucos_nomes_resolvidos_vao_para_quarentena():
    assert "resolvid" in srum.validar(horas_validas(), {"linhas": 100, "resolvidas": 89}, AGORA)


def fora_da_janela(n):
    """`n` chaves com hora de antes da janela -- um relogio que ainda nao
    sincronizou com o NTP no boot -- e uma depois da folga do futuro."""
    horas = {}
    for i in range(n):
        hora = AGORA + 7200 if i == 0 else AGORA - srum.JANELA_S - 3600 * i
        horas[(hora, f"fora{i}")] = linha(hora)[(hora, "a")]
    return horas


def test_hora_fora_da_janela_vai_para_quarentena():
    # Regra nova da revisao do ramo (18/09/2026): uma chave fora da janela
    # nao reprova mais o lote sozinha -- e' descartada. A quarentena vem
    # quando o descartado passa de 1% das chaves: 1 de 25 aqui.
    horas = horas_validas()
    horas.update(fora_da_janela(1))
    dentro, descartadas = srum.descartar_fora_da_janela(horas, AGORA)
    motivo = srum.validar(dentro, {"linhas": 100, "resolvidas": 100}, AGORA, descartadas=descartadas)
    assert "janela" in motivo


def test_descartar_tira_so_o_que_esta_fora_da_janela():
    horas = horas_validas(99)
    horas.update(fora_da_janela(1))
    dentro, descartadas = srum.descartar_fora_da_janela(horas, AGORA)
    assert descartadas == 1
    assert dentro == horas_validas(99)


def test_bordas_da_janela_ficam_dentro():
    horas = {}
    horas.update(linha(AGORA - srum.JANELA_S))
    horas.update(linha(AGORA + srum.FOLGA_FUTURO_S))
    assert srum.descartar_fora_da_janela(horas, AGORA) == (horas, 0)


def test_uma_hora_fora_da_janela_em_cem_nao_reprova_o_lote():
    # Uma linha carimbada antes de o relogio sincronizar no boot (armadilha
    # paga do Event Log) reprovava TODA importacao ate rolar para fora do
    # SRUM -- e a linha do tempo de 7 dias expirava no meio.
    horas = horas_validas(99)
    horas.update(fora_da_janela(1))
    dentro, descartadas = srum.descartar_fora_da_janela(horas, AGORA)
    assert srum.validar(dentro, {"linhas": 100, "resolvidas": 100}, AGORA, descartadas=descartadas) is None


def test_duas_horas_fora_da_janela_em_cem_vao_para_quarentena_com_a_contagem():
    horas = horas_validas(98)
    horas.update(fora_da_janela(2))
    dentro, descartadas = srum.descartar_fora_da_janela(horas, AGORA)
    motivo = srum.validar(dentro, {"linhas": 100, "resolvidas": 100}, AGORA, descartadas=descartadas)
    assert motivo is not None
    assert "2 de 100" in motivo
    assert "janela" in motivo


def test_valor_negativo_vai_para_quarentena():
    horas = horas_validas()
    horas.update(linha(AGORA - 60, cpu=-1))
    assert "negativ" in srum.validar(horas, {"linhas": 100, "resolvidas": 100}, AGORA)


def test_entrada_acima_de_uma_hora_vai_para_quarentena():
    horas = horas_validas()
    horas.update(linha(AGORA - 60, entrada=3601))
    assert "entrada" in srum.validar(horas, {"linhas": 100, "resolvidas": 100}, AGORA)


def test_srum_vazio_vai_para_quarentena():
    assert srum.validar({}, {"linhas": 0, "resolvidas": 0}, AGORA) is not None
