import subprocess

import pytest

from mypc_monitor import banco
from mypc_monitor.armazenamento import espaco, historico

GB = espaco.GB
BASE = 1_000_000_020.0


@pytest.fixture
def con(tmp_path):
    c = banco.abrir(tmp_path / "m.db")
    yield c
    c.close()


def test_acima_abaixo_abaixo_acima_abaixo_da_dois_avisos(con):
    n = Notificador(imediato=lambda i: None)
    enviados = n.textos
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    limites = {"E:": 15}
    # 17, nao 16: rearmar exige subir mais que limite + max(1 GB, 5%).
    for livre_gb in (20, 10, 9, 17, 12):
        alerta.verificar({"E:": livre_gb * GB}, limites)
    assert len(enviados) == 2
    assert "E:" in enviados[0] and "15" in enviados[0]


def test_reinicio_do_coletor_nao_reenvia(con):
    n = Notificador(imediato=lambda i: None)
    espaco.AlertaEspaco(con, n, relogio=lambda: BASE).verificar({"E:": 10 * GB}, {"E:": 15})
    espaco.AlertaEspaco(con, n, relogio=lambda: BASE + 60).verificar({"E:": 9 * GB}, {"E:": 15})
    assert len(n.textos) == 1


def test_leitura_ausente_nao_muda_o_estado(con):
    n = Notificador(imediato=lambda i: None)
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    alerta.verificar({"E:": None}, {"E:": 15})
    alerta.verificar({"E:": 9 * GB}, {"E:": 15})
    assert len(n.textos) == 1


def test_disco_sem_limite_nunca_avisa(con):
    n = Notificador(imediato=lambda i: None)
    espaco.AlertaEspaco(con, n).verificar({"C:": 1 * GB}, {"E:": 15})
    assert n.textos == []


def test_falha_do_notificar_nao_derruba(con):
    def explode(_texto, _ao_terminar):
        raise RuntimeError("sem rede")

    alerta = espaco.AlertaEspaco(con, explode, relogio=lambda: BASE)
    assert alerta.verificar({"E:": 1 * GB}, {"E:": 15}) == ["E:"]
    # A excecao conta como envio que falhou: estado gravado, aviso nao.
    assert historico.ler_alerta(con, "E:")["avisado"] is False


def test_livre_do_c_e_positivo_e_disco_inexistente_e_none():
    assert espaco.livre("C:\\") > 0
    assert espaco.livre("Q:\\") is None


def test_python_com_console():
    assert espaco.python_com_console(r"C:\Program Files\Python312\pythonw.exe") == \
        r"C:\Program Files\Python312\python.exe"
    assert espaco.python_com_console(r"C:\x\python.exe") == r"C:\x\python.exe"


def test_avisar_telegram_monta_comando_e_devolve_erro(tmp_path):
    script = tmp_path / "notificar.py"
    script.write_text("")
    chamadas = []

    def rodar(cmd, **k):
        chamadas.append((cmd, k))
        return subprocess.CompletedProcess(cmd, 3, stdout="", stderr="falhou")

    erro = espaco.avisar_telegram(str(script), "E: com 9 GB", rodar=rodar)
    cmd, k = chamadas[0]
    assert cmd[1:] == [str(script), "aviso", "--canal", "MyPC Monitor", "--texto", "E: com 9 GB"]
    assert k["cwd"] == str(tmp_path)
    assert "3" in erro


def test_avisar_telegram_script_ausente(tmp_path):
    erro = espaco.avisar_telegram(str(tmp_path / "nao.py"), "x", rodar=lambda *a, **k: None)
    assert "não existe" in erro


# ---- auditoria 4: I4 (aviso perdido) e M7 (histerese) ----

class Notificador:
    """Imita o envio em segundo plano: guarda o texto e o retorno, e so'
    responde quando o teste manda (`responder`) -- ou na hora, com `imediato`."""

    def __init__(self, imediato=None):
        self.textos = []
        self._pendentes = []
        self._imediato = imediato

    def __call__(self, texto, ao_terminar):
        self.textos.append(texto)
        if self._imediato is not None:
            ao_terminar(self._imediato(len(self.textos)))
        else:
            self._pendentes.append(ao_terminar)

    def responder(self, falha=None):
        for ao_terminar in self._pendentes:
            ao_terminar(falha)
        self._pendentes = []


def test_avisar_telegram_com_aviso_no_stderr_e_codigo_zero_e_falha(tmp_path):
    """O notificar.py de exemplo sai SEMPRE com 0 no `aviso`, por contrato."""
    script = tmp_path / "notificar.py"
    script.write_text("")

    def rodar(cmd, **k):
        return subprocess.CompletedProcess(cmd, 0, stdout="",
                                           stderr="AVISO: nao consegui notificar -- sem rede\n")

    erro = espaco.avisar_telegram(str(script), "E: com 9 GB", rodar=rodar)
    assert erro is not None and "sem rede" in erro


def test_avisar_telegram_com_aviso_no_stdout_e_falha(tmp_path):
    script = tmp_path / "notificar.py"
    script.write_text("")

    def rodar(cmd, **k):
        return subprocess.CompletedProcess(cmd, 0, stdout="AVISO: token invalido\n", stderr="")

    assert "token invalido" in espaco.avisar_telegram(str(script), "x", rodar=rodar)


def test_avisar_telegram_ok_devolve_none(tmp_path):
    script = tmp_path / "notificar.py"
    script.write_text("")
    rodar = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="enviado\n", stderr="")
    assert espaco.avisar_telegram(str(script), "x", rodar=rodar) is None


def test_aviso_que_falhou_e_tentado_de_novo_ate_dar_certo(con):
    n = Notificador(imediato=lambda i: "sem rede" if i < 3 else None)
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    for _ in range(6):
        alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 3
    estado = historico.ler_alerta(con, "E:")
    assert estado["abaixo"] is True and estado["avisado"] is True


def test_no_maximo_dez_tentativas_por_cruzamento(con):
    n = Notificador(imediato=lambda i: "sem rede")
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    for _ in range(25):
        alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == espaco.TENTATIVAS_MAX == 10
    assert historico.ler_alerta(con, "E:")["avisado"] is False


def test_avisado_so_e_gravado_depois_do_sucesso_e_reinicio_retenta(con):
    """Coletor reiniciado com o envio ainda sem resposta: tenta de novo."""
    n = Notificador()
    espaco.AlertaEspaco(con, n, relogio=lambda: BASE).verificar({"E:": 10 * GB}, {"E:": 15})
    assert historico.ler_alerta(con, "E:")["avisado"] is False
    n2 = Notificador(imediato=lambda i: None)
    espaco.AlertaEspaco(con, n2, relogio=lambda: BASE + 60).verificar({"E:": 9 * GB}, {"E:": 15})
    assert len(n2.textos) == 1
    assert historico.ler_alerta(con, "E:")["avisado"] is True


def test_envio_em_andamento_nao_e_repetido(con):
    n = Notificador()
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 1
    n.responder(None)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 1
    assert historico.ler_alerta(con, "E:")["avisado"] is True


def test_resposta_de_outra_thread_e_gravada_pela_thread_do_coletor(con):
    """O sqlite3 nao aceita a conexao do coletor em outra thread: a resposta
    so' entra na fila; quem grava e' o proximo `verificar`."""
    import threading
    n = Notificador()
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    fio = threading.Thread(target=n.responder)
    fio.start()
    fio.join(5)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert historico.ler_alerta(con, "E:")["avisado"] is True
    assert len(n.textos) == 1


def test_oscilar_em_volta_do_limite_avisa_uma_vez(con):
    """exp2.py item 4 da auditoria: 14,9/15,1/... davam 4 mensagens."""
    n = Notificador(imediato=lambda i: None)
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    for livre_gb in (14.9, 15.1, 14.9, 15.1, 14.9, 15.1, 14.9, 15.9):
        alerta.verificar({"E:": livre_gb * GB}, {"E:": 15})
    assert len(n.textos) == 1


def test_rearma_so_acima_do_limite_mais_a_margem(con):
    n = Notificador(imediato=lambda i: None)
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    alerta.verificar({"E:": 16 * GB}, {"E:": 15})  # 15 + 1 GB: ainda nao rearma
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 1
    alerta.verificar({"E:": 16.1 * GB}, {"E:": 15})
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 2


def test_margem_e_cinco_por_cento_em_limite_grande(con):
    n = Notificador(imediato=lambda i: None)
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 50 * GB}, {"E:": 100})
    alerta.verificar({"E:": 104.9 * GB}, {"E:": 100})
    alerta.verificar({"E:": 50 * GB}, {"E:": 100})
    assert len(n.textos) == 1
    alerta.verificar({"E:": 105.1 * GB}, {"E:": 100})
    alerta.verificar({"E:": 50 * GB}, {"E:": 100})
    assert len(n.textos) == 2


def test_linha_antiga_sem_avisado_nao_reenvia(con):
    """Linha gravada antes da coluna `avisado`: o aviso daquela vez ja' saiu
    (ou se perdeu sem rastro); nao reenviar na atualizacao."""
    with con:
        con.execute("INSERT OR REPLACE INTO armaz_alertas (disco, abaixo, desde) VALUES ('E:', 1, ?)", (BASE,))
    n = Notificador(imediato=lambda i: None)
    espaco.AlertaEspaco(con, n, relogio=lambda: BASE + 60).verificar({"E:": 9 * GB}, {"E:": 15})
    assert n.textos == []


def test_na_faixa_da_histerese_nao_reenvia_dizendo_abaixo_do_limite(con):
    """Marcado abaixo, envio falhou, e o disco subiu para entre o limite e
    limite + margem: dizer "abaixo do limite" seria falso. Espera."""
    n = Notificador(imediato=lambda i: "sem rede")
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: BASE)
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert len(n.textos) == 1
    alerta.verificar({"E:": 15.5 * GB}, {"E:": 15})
    alerta.verificar({"E:": 15.5 * GB}, {"E:": 15})
    assert len(n.textos) == 1
    alerta.verificar({"E:": 14 * GB}, {"E:": 15})
    assert len(n.textos) == 2


def test_resposta_atrasada_de_um_cruzamento_antigo_nao_marca_o_novo(con):
    n = Notificador()
    relogio = [BASE]
    alerta = espaco.AlertaEspaco(con, n, relogio=lambda: relogio[0])
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})  # 1o cruzamento, sem resposta ainda
    antigo = n._pendentes.pop()
    relogio[0] = BASE + 60
    alerta.verificar({"E:": 20 * GB}, {"E:": 15})  # rearma
    relogio[0] = BASE + 120
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})  # 2o cruzamento, envio em voo
    antigo(None)  # chega o sucesso do 1o
    alerta.verificar({"E:": 10 * GB}, {"E:": 15})
    assert historico.ler_alerta(con, "E:")["avisado"] is False
