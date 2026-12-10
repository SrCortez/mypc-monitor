import pytest

from mypc_monitor import banco
from mypc_monitor.armazenamento import agendador, historico
from mypc_monitor.armazenamento.regras import ErroRegras

BASE = 1_000_000_020.0
GB = 1024 ** 3


class AlertaFalso:
    def __init__(self):
        self.chamadas = []

    def verificar(self, livres, limites):
        self.chamadas.append((livres, limites))
        return []


@pytest.fixture
def con(tmp_path):
    c = banco.abrir(tmp_path / "m.db")
    yield c
    c.close()


def montar(con, iniciado_em=BASE, carregar=None, lancar=None, avisos=None):
    lancados = []
    alerta = AlertaFalso()
    avisos = avisos if avisos is not None else []
    ag = agendador.AgendadorArmazenamento(
        con, lancar if lancar is not None else lancados.append, alerta,
        carregar if carregar is not None else (lambda: {"limites_livre_gb": {"E:": 15}}),
        lambda: {"E:": 20 * GB}, iniciado_em, avisos.append,
        # O relogio destes testes e' de 2001: o boot real desta maquina deixaria
        # todo pedido "de antes do boot". Sem boot, vale so' a regra de 1 h.
        boot_em=lambda: None)
    return ag, lancados, alerta, avisos


def test_diaria_espera_o_boot(con):
    ag, lancados, _, _ = montar(con)
    ag.tique(BASE + 60)
    assert lancados == []
    ag.tique(BASE + agendador.ESPERA_BOOT_S + 1)
    assert len(lancados) == 1
    assert historico.ultimo_pedido(con)["origem"] == "diaria"


def test_diaria_uma_vez_por_dia(con):
    ag, lancados, _, _ = montar(con)
    t = BASE + agendador.ESPERA_BOOT_S + 1
    ag.tique(t)
    historico.marcar(con, lancados[0], "concluido", t + 100)
    ag.tique(t + 200)
    assert len(lancados) == 1


def test_pedido_do_botao_dispara_e_marca_rodando_nao_duplica(con):
    ag, lancados, _, _ = montar(con)
    historico.pedir(con, BASE, "diaria")  # finge que a diaria ja houve
    historico.marcar(con, 1, "concluido", BASE)
    pid = historico.pedir(con, BASE + 5, "botao")
    ag.tique(BASE + 10)
    assert lancados == [pid]
    assert historico.ultimo_pedido(con)["estado"] == "rodando"
    outro = historico.pedir(con, BASE + 11, "botao")
    ag.tique(BASE + 12)
    assert lancados == [pid]
    linha = con.execute("SELECT estado FROM armaz_pedidos WHERE id = ?", (outro,)).fetchone()
    assert linha[0] == "ignorado"


def test_espaco_a_cada_60_s(con):
    ag, _, alerta, _ = montar(con)
    ag.tique(BASE + 1)
    ag.tique(BASE + 30)
    ag.tique(BASE + 62)
    assert len(alerta.chamadas) == 2
    assert alerta.chamadas[0] == ({"E:": 20 * GB}, {"E:": 15})


def test_regras_invalidas_avisam_uma_vez_e_nao_derrubam(con):
    def ruim():
        raise ErroRegras("linha 3")

    ag, _, alerta, avisos = montar(con, carregar=ruim)
    ag.tique(BASE + 1)
    ag.tique(BASE + 62)
    assert alerta.chamadas == []
    assert len(avisos) == 1 and "linha 3" in avisos[0]


def test_falha_ao_lancar_nao_derruba(con):
    def explode(_pid):
        raise OSError("sem pythonw")

    avisos = []
    ag, _, _, _ = montar(con, lancar=explode, avisos=avisos)
    ag.tique(BASE + agendador.ESPERA_BOOT_S + 1)
    assert any("sem pythonw" in a for a in avisos)
    assert historico.ultimo_pedido(con)["estado"] == "com_erro"


def test_falha_repetida_em_pedidos_avisa_uma_vez_e_avisa_a_volta(con, monkeypatch):
    ag, _, _, avisos = montar(con)
    estado = {"quebrado": True}
    original = historico.varredura_em_curso

    def instavel(*args, **kwargs):
        if estado["quebrado"]:
            raise RuntimeError("database is locked")
        return original(*args, **kwargs)

    monkeypatch.setattr(historico, "varredura_em_curso", instavel)
    for i in range(5):
        ag.tique(BASE + i * 5)
    falhas = [a for a in avisos if "database is locked" in a]
    assert len(falhas) == 1
    estado["quebrado"] = False
    ag.tique(BASE + 30)
    ag.tique(BASE + 35)
    assert len([a for a in avisos if "voltei" in a and "pedidos" in a]) == 1


def test_carregar_regras_com_erro_qualquer_avisa_uma_vez_e_a_volta(con):
    estado = {"n": 0}

    def carregar():
        estado["n"] += 1
        if estado["n"] <= 2:
            raise OSError("E: indisponivel")
        return {"limites_livre_gb": {"E:": 15}}

    ag, _, alerta, avisos = montar(con, carregar=carregar)
    ag.tique(BASE + 1)
    ag.tique(BASE + 62)
    assert len(avisos) == 1 and "E: indisponivel" in avisos[0]
    assert alerta.chamadas == []
    ag.tique(BASE + 123)
    assert len(alerta.chamadas) == 1
    assert len(avisos) == 2 and "voltou" in avisos[1]


def test_json_de_regras_que_nao_e_dicionario_nao_derruba_nem_repete(con):
    ag, _, alerta, avisos = montar(con, carregar=lambda: ["lista"])
    ag.tique(BASE + 1)
    ag.tique(BASE + 62)
    assert alerta.chamadas == []
    assert len(avisos) == 1


def test_varredura_morta_deixa_uma_linha_no_log(con):
    ag, lancados, _, avisos = montar(con)
    t = BASE + agendador.ESPERA_BOOT_S + 1
    ag.tique(t)
    assert len(lancados) == 1
    ag.tique(t + historico.VARREDURA_MORTA_S + 10)
    ag.tique(t + historico.VARREDURA_MORTA_S + 15)
    mortas = [a for a in avisos if "morta" in a]
    assert len(mortas) == 1
    assert f"varredura {lancados[0]}" in mortas[0]


def test_diaria_que_morreu_no_reinicio_e_refeita_no_mesmo_dia(con):
    """exp2.py item 2 da auditoria: diaria rodando 00:00:01, reinicio 20 min
    depois -- antes, nada era lancado ate' o dia seguinte e o progresso ficava
    'rodando' para sempre."""
    pid = historico.pedir(con, BASE, "diaria")
    historico.marcar(con, pid, "rodando", BASE)
    historico.gravar_progresso(con, "C:", "rodando", 120000, BASE + 30)
    boot = BASE + 1200
    lancados = []
    ag = agendador.AgendadorArmazenamento(
        con, lancados.append, AlertaFalso(), lambda: {"limites_livre_gb": {}},
        lambda: {}, boot + 30, [].append, boot_em=lambda: boot)
    ag.tique(boot + 60)
    assert historico.ler_progresso(con)["C:"]["estado"] == "erro"
    assert lancados == []  # ainda na espera do boot
    ag.tique(boot + 30 + agendador.ESPERA_BOOT_S + 1)
    assert len(lancados) == 1
    assert historico.ultimo_pedido(con)["origem"] == "diaria"


def test_lancar_que_falha_nao_vira_laco_de_diarias(con):
    def explode(_pid):
        raise OSError("sem pythonw")

    ag, _, _, _ = montar(con, lancar=explode)
    t = BASE + agendador.ESPERA_BOOT_S + 1
    for i in range(5):
        ag.tique(t + i * 5)
    assert con.execute("SELECT COUNT(*) FROM armaz_pedidos").fetchone()[0] == 1
