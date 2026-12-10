import pytest

from mypc_monitor import banco
from mypc_monitor.coletor import FALHAS_SEGUIDAS_PARA_AVISAR, Coletor


class ParaOLaco(Exception):
    """Interrompe o `while True` de `rodar` sem esperar de verdade."""


class MaquinaFalsa:
    def __init__(self, valores=None):
        self.valores = valores if valores is not None else {"cpu_uso": 40.0}

    def ler(self):
        return dict(self.valores)


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def sensores_ok(_url=None):
    return {"cpu_temp": 62.0, "gpu_uso": 88.0}, ""


def sensores_fora(_url=None):
    return None, "conexao recusada"


def test_grava_amostra_juntando_as_duas_fontes(conexao):
    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0)
    assert coletor.uma_amostra() is True

    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["cpu_temp"] == pytest.approx(62.0)
    assert linha["cpu_uso"] == pytest.approx(40.0)


def test_grava_mesmo_com_o_lhm_fora_do_ar(conexao):
    coletor = Coletor(conexao, ler_sensores=sensores_fora,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0)
    assert coletor.uma_amostra() is True

    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["cpu_uso"] == pytest.approx(40.0)
    assert linha["cpu_temp"] is None


def test_aviso_de_falha_so_na_transicao(conexao):
    # Falha persistente: um aviso, quando o contador CHEGA ao limiar, e
    # nunca de novo enquanto a falha continua alem dele.
    avisos = []
    coletor = Coletor(conexao, ler_sensores=sensores_fora,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)
    for _ in range(FALHAS_SEGUIDAS_PARA_AVISAR * 3):
        coletor.uma_amostra()
    avisos_lhm = [a for a in avisos if "LibreHardwareMonitor" in a]
    assert len(avisos_lhm) == 1
    assert "conexao recusada" in avisos_lhm[0]


def test_avisa_de_novo_quando_a_fonte_volta(conexao):
    avisos = []
    estado = {"fora": True}

    def alternando(_url=None):
        return sensores_fora() if estado["fora"] else sensores_ok()

    coletor = Coletor(conexao, ler_sensores=alternando,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)
    for _ in range(FALHAS_SEGUIDAS_PARA_AVISAR):
        coletor.uma_amostra()
    estado["fora"] = False
    coletor.uma_amostra()
    avisos_lhm = [a for a in avisos if "LibreHardwareMonitor" in a]
    assert len(avisos_lhm) == 2
    assert "voltei" in avisos_lhm[1].lower()


def test_falhas_isoladas_do_lhm_nao_viram_aviso(conexao):
    # Das 623 linhas do coletor.log, 620 eram pares "timed out / voltei" do
    # LHM, quase todos de UMA falha isolada. O dado ja e' honesto sem o
    # aviso (os campos do LHM ficam None naquele instante); o aviso so sai
    # depois de FALHAS_SEGUIDAS_PARA_AVISAR falhas SEGUIDAS, e a volta so e'
    # avisada se a falha tiver sido avisada.
    avisos = []
    sequencia = iter(
        ([sensores_fora] * (FALHAS_SEGUIDAS_PARA_AVISAR - 1) + [sensores_ok]) * 3
    )
    coletor = Coletor(conexao, ler_sensores=lambda: next(sequencia)(),
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)
    for _ in range(FALHAS_SEGUIDAS_PARA_AVISAR * 3):
        coletor.uma_amostra()
    assert [a for a in avisos if "LibreHardwareMonitor" in a] == []
    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["cpu_uso"] == pytest.approx(40.0)


def test_falha_ao_gravar_nao_derruba_o_coletor(conexao):
    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=lambda _: None)
    conexao.close()  # forca erro de gravacao
    assert coletor.uma_amostra() is False


def test_aviso_de_falha_de_gravacao_so_na_transicao(conexao):
    # Mesma disciplina de `_sensores_falhando`: sem isso, o disco E:
    # desmontado por uma noite gera uma linha de aviso a cada amostra (5 s),
    # ~17 mil linhas identicas no log de uma noite inteira.
    #
    # `relogio` fixo evita que `_talvez_podar` tente de novo a cada chamada
    # (so tenta uma vez, na primeira amostra) -- e' um aviso a parte, ja
    # existente, que nao e' o que este teste verifica; por isso o filtro por
    # "gravar" abaixo, em vez de len(avisos) == 1 sobre a lista toda.
    avisos = []
    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)
    conexao.close()  # forca erro de gravacao em toda tentativa seguinte
    for _ in range(5):
        assert coletor.uma_amostra() is False
    avisos_gravacao = [a for a in avisos if "gravar" in a.lower()]
    assert len(avisos_gravacao) == 1


def test_avisa_de_novo_quando_a_gravacao_volta(tmp_path):
    avisos = []
    caminho = tmp_path / "teste-volta.db"
    conexao = banco.abrir(caminho)
    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)

    conexao.close()  # simula o banco fora do ar
    assert coletor.uma_amostra() is False
    avisos_gravacao = [a for a in avisos if "gravar" in a.lower() or "voltei" in a.lower()]
    assert len(avisos_gravacao) == 1

    coletor._conexao = banco.abrir(caminho)  # banco "volta"
    assert coletor.uma_amostra() is True
    avisos_gravacao = [a for a in avisos if "gravar" in a.lower() or "voltei" in a.lower()]
    assert len(avisos_gravacao) == 2
    assert "voltei" in avisos_gravacao[1].lower()
    coletor._conexao.close()


def test_leitor_de_maquina_que_lanca_nao_derruba_a_amostra(conexao):
    # Os leitores prometem nao lancar, mas o coletor nao pode DEPENDER disso:
    # e' um processo que precisa durar meses sem supervisao.
    class MaquinaQuebrada:
        def ler(self):
            raise RuntimeError("psutil explodiu")

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaQuebrada(), relogio=lambda: 1000.0,
                      avisar=lambda _: None)
    assert coletor.uma_amostra() is True

    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["cpu_temp"] == pytest.approx(62.0)  # o LHM ainda entrou
    assert linha["cpu_uso"] is None


def test_leitor_de_sensores_que_lanca_nao_derruba_a_amostra(conexao):
    def sensores_explosivos():
        raise RuntimeError("urllib explodiu")

    coletor = Coletor(conexao, ler_sensores=sensores_explosivos,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=lambda _: None)
    assert coletor.uma_amostra() is True
    assert banco.ler_intervalo(conexao, 0, 2000)[0]["cpu_uso"] == pytest.approx(40.0)


def test_avisar_que_lanca_nao_derruba_o_coletor(conexao):
    # Seria ironico morrer por causa do proprio mecanismo de aviso.
    def avisar_quebrado(_mensagem):
        raise RuntimeError("telegram fora do ar")

    coletor = Coletor(conexao, ler_sensores=sensores_fora,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisar_quebrado)
    assert coletor.uma_amostra() is True


def test_rodar_espera_o_intervalo_pedido(conexao):
    instante = {"agora": 1000.0}
    esperas = []

    def dormir(segundos):
        esperas.append(segundos)
        instante["agora"] += segundos
        if len(esperas) == 3:
            raise ParaOLaco()

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(),
                      relogio=lambda: instante["agora"],
                      monotonico=lambda: instante["agora"])
    with pytest.raises(ParaOLaco):
        coletor.rodar(intervalo_s=5.0, dormir=dormir)
    assert esperas == [5.0, 5.0, 5.0]


def test_rodar_desconta_o_tempo_gasto_na_amostra(conexao):
    # Sem descontar, o periodo derivaria: o trabalho se soma a espera.
    instante = {"agora": 1000.0}
    esperas = []

    class MaquinaLenta:
        def ler(self):
            instante["agora"] += 2.0
            return {"cpu_uso": 40.0}

    def dormir(segundos):
        esperas.append(segundos)
        raise ParaOLaco()

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaLenta(),
                      relogio=lambda: 1000.0,
                      monotonico=lambda: instante["agora"])
    with pytest.raises(ParaOLaco):
        coletor.rodar(intervalo_s=5.0, dormir=dormir)
    assert esperas == [3.0]


def test_rodar_nao_dorme_o_salto_do_relogio_de_parede(conexao):
    # Auditoria 1-coletor-banco, M1: com o tempo gasto medido no relogio de
    # parede, um relogio que VOLTA 1 h durante a amostra fazia o laco pedir
    # sleep(3605) -- uma hora de buraco sem aviso. Sem `monotonico`
    # injetado: o padrao de producao tem de ser imune ao salto.
    parede = {"agora": 1_000_000_020.0}
    esperas = []

    class MaquinaQueVeORelogioVoltar:
        def ler(self):
            parede["agora"] -= 3600.0
            return {"cpu_uso": 40.0}

    def dormir(segundos):
        esperas.append(segundos)
        raise ParaOLaco()

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaQueVeORelogioVoltar(),
                      relogio=lambda: parede["agora"])
    with pytest.raises(ParaOLaco):
        coletor.rodar(intervalo_s=5.0, dormir=dormir)
    assert len(esperas) == 1
    assert 0.0 <= esperas[0] <= 5.0


def test_rodar_sobrevive_a_erro_inesperado_na_amostra(conexao):
    avisos = []
    chamadas = {"n": 0}

    def amostra_explosiva():
        chamadas["n"] += 1
        raise RuntimeError("algo imprevisto")

    def dormir(_segundos):
        if chamadas["n"] >= 3:
            raise ParaOLaco()

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(), relogio=lambda: 1000.0,
                      avisar=avisos.append)
    coletor.uma_amostra = amostra_explosiva

    with pytest.raises(ParaOLaco):
        coletor.rodar(intervalo_s=5.0, dormir=dormir)
    assert chamadas["n"] == 3
    assert any("imprevisto" in aviso for aviso in avisos)


def test_poda_so_de_hora_em_hora(conexao):
    podas = []
    instante = {"agora": 1_000_000.0}

    coletor = Coletor(conexao, ler_sensores=sensores_ok,
                      leitor_maquina=MaquinaFalsa(),
                      relogio=lambda: instante["agora"])
    coletor._podar = lambda agora: podas.append(agora)

    coletor.uma_amostra()
    instante["agora"] += 60
    coletor.uma_amostra()
    assert len(podas) == 1

    instante["agora"] += 3601
    coletor.uma_amostra()
    assert len(podas) == 2


class ProcessosNada:
    ultimo_erro = None

    def ler(self, n=2):
        return {"cpu": None, "memoria": None, "gpu": None}


class FocoNada:
    def ler(self):
        return None


def test_coletor_chama_o_armazenamento_e_sobrevive_se_ele_lancar(conexao):
    class Explode:
        def __init__(self):
            self.tiques = 0

        def tique(self, agora):
            self.tiques += 1
            raise RuntimeError("bug no agendador")

    arm = Explode()
    avisos = []
    coletor = Coletor(conexao, ler_sensores=sensores_ok, leitor_maquina=MaquinaFalsa(),
                      relogio=lambda: 1_000_000_020.0, avisar=avisos.append,
                      ler_eventos=lambda desde=None: [], ler_ocioso=lambda: 1.0,
                      leitor_processos=ProcessosNada(), leitor_foco=FocoNada(),
                      armazenamento=arm)
    assert coletor.uma_amostra() is True
    assert arm.tiques == 1
    assert any("bug no agendador" in a for a in avisos)


# --- instrumentacao da amostra lenta (1-coletor-banco, M3) ---
#
# 1.997 passos de 14 a 60 s no banco real, parte sem nada no log. Uma linha
# por amostra lenta, SEM histerese: o objetivo e' diagnosticar cada uma.

def _coletor_com_lhm_lento(conexao, avisos, demora_s):
    tempo = {"m": 500.0}

    def sensores_lentos():
        tempo["m"] += demora_s
        return {"cpu_temp": 62.0}, ""

    return Coletor(conexao, ler_sensores=sensores_lentos,
                   leitor_maquina=MaquinaFalsa(), relogio=lambda: 1_000_000_020.0,
                   monotonico=lambda: tempo["m"], avisar=avisos.append,
                   ler_eventos=lambda desde=None: [], ler_ocioso=lambda: 1.0,
                   leitor_processos=ProcessosNada(), leitor_foco=FocoNada())


def test_amostra_lenta_vira_uma_linha_com_a_duracao_de_cada_etapa(conexao):
    avisos = []
    coletor = _coletor_com_lhm_lento(conexao, avisos, 16.0)
    assert coletor.uma_amostra() is True
    lentas = [a for a in avisos if "amostra lenta" in a]
    assert len(lentas) == 1
    linha = lentas[0]
    assert "amostra lenta: 16,0 s" in linha
    assert "lhm 16,0" in linha
    for etapa in ("sessoes", "poda", "agregacao", "srum", "armazenamento",
                  "maquina", "gravar", "uso", "processos", "pico", "foco"):
        assert f"{etapa} 0,0" in linha, etapa


def test_cada_amostra_lenta_tem_a_sua_linha(conexao):
    avisos = []
    coletor = _coletor_com_lhm_lento(conexao, avisos, 20.0)
    for _ in range(3):
        coletor.uma_amostra()
    assert len([a for a in avisos if "amostra lenta" in a]) == 3


def test_amostra_de_ate_15_s_nao_escreve_nada(conexao):
    avisos = []
    coletor = _coletor_com_lhm_lento(conexao, avisos, 15.0)
    coletor.uma_amostra()
    assert [a for a in avisos if "amostra lenta" in a] == []


def test_amostra_lenta_que_falha_ao_gravar_tambem_e_medida(conexao):
    avisos = []
    coletor = _coletor_com_lhm_lento(conexao, avisos, 16.0)
    conexao.close()
    assert coletor.uma_amostra() is False
    lentas = [a for a in avisos if "amostra lenta" in a]
    assert len(lentas) == 1
    assert "lhm 16,0" in lentas[0]
