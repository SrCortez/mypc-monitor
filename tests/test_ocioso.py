import ctypes

import pytest

from mypc_monitor import banco, ocioso
from mypc_monitor.coletor import Coletor, RegistroUso


class User32Falso:
    def __init__(self, tique_da_entrada):
        self.tique = tique_da_entrada
        self.chamou = False

    def GetLastInputInfo(self, ponteiro):
        self.chamou = True
        ponteiro._obj.dwTime = self.tique
        return 1


class Kernel32Falso:
    """GetTickCount64, nao GetTickCount -- e' a API que o codigo de producao
    chama desde a correcao do restype assinado."""

    def __init__(self, tique_agora):
        self.tique = tique_agora

    def GetTickCount64(self):
        return self.tique


def test_calcula_segundos_desde_a_ultima_entrada():
    segundos = ocioso.segundos_desde_ultima_entrada(
        user32=User32Falso(10_000), kernel32=Kernel32Falso(40_000)
    )
    assert segundos == pytest.approx(30.0)


def test_devolve_ausencia_quando_a_api_falha():
    class Quebrado:
        def GetLastInputInfo(self, _ponteiro):
            return 0

    assert ocioso.segundos_desde_ultima_entrada(
        user32=Quebrado(), kernel32=Kernel32Falso(1000)
    ) is None


def test_nao_lanca_quando_a_api_explode():
    class Explode:
        def GetLastInputInfo(self, _ponteiro):
            raise OSError("sem user32")

    assert ocioso.segundos_desde_ultima_entrada(
        user32=Explode(), kernel32=Kernel32Falso(1000)
    ) is None


class _ChamadaComRestype:
    """Simula o contrato de verdade do ctypes: uma funcao recem obtida de uma
    DLL do Windows nao tem `restype` declarado, e o ctypes assume um inteiro
    assinado de 32 bits para qualquer funcao nessas condicoes -- nao importa
    o que a DLL de fato devolva. So depois que algum codigo atribui
    `.restype` explicitamente e' que o valor de 64 bits e' interpretado
    certo. Isto reproduz esse comportamento sem depender de o Windows estar
    ligado ha 24,9 dias de verdade."""

    def __init__(self, bits):
        self._bits = bits
        self.restype = None

    def __call__(self):
        if self.restype is ctypes.c_ulonglong:
            return self._bits
        # restype nao declarado (o padrao do ctypes, equivalente a
        # assinado de 32 bits): trunca e reinterpreta o sinal.
        baixo32 = self._bits & 0xFFFFFFFF
        return baixo32 - 0x100000000 if baixo32 >= 0x80000000 else baixo32


def test_kernel32_do_windows_declara_restype_e_no_gettickcount64_nao_fica_negativo(monkeypatch):
    # O defeito de verdade, nao a renomeacao de GetTickCount para
    # GetTickCount64: um relogio de uptime cujo padrao de bits passou de
    # 2**31 ms (24,9 dias) vira negativo se o `restype` continuar no padrao
    # assinado do ctypes -- com ou sem o nome novo da funcao. So a atribuicao
    # explicita de `restype = c_ulonglong` corrige a interpretacao.
    bits_apos_24_9_dias = 2**31 + 5_000

    kernel32_falso = type("Kernel32Falso64Bits", (), {})()
    kernel32_falso.GetTickCount64 = _ChamadaComRestype(bits_apos_24_9_dias)
    monkeypatch.setattr(ctypes.windll, "kernel32", kernel32_falso)

    kernel32 = ocioso._kernel32_do_windows()
    segundos = kernel32.GetTickCount64() / 1000.0

    assert segundos > 0
    assert segundos == pytest.approx(bits_apos_24_9_dias / 1000.0)


def test_registro_comeca_em_uso_e_nao_fecha_nada():
    registro = RegistroUso()
    assert registro.observar(1000.0, ocioso_s=1.0) is None


def _ate_a_transicao(registro, agora, ultima_entrada, passo=5.0, teto=4000.0):
    """Roda a CADENCIA REAL do coletor -- uma amostra a cada 5 s -- ate que
    uma transicao feche um intervalo. Devolve `(fechado, agora)`.

    Estes testes espacavam as amostras em 100 s e 400 s, o que nao acontece
    num laco de 5 s e, desde `VAO_S`, e' lido (com razao) como coletor parado.
    """
    while agora < teto:
        agora += passo
        fechado = registro.observar(
            agora, ocioso_s=max(1.0, agora - ultima_entrada)
        )
        if fechado is not None:
            return fechado, agora
    raise AssertionError("nenhuma transicao ate o teto")


def test_registro_fecha_o_intervalo_na_transicao_para_ocioso():
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    ultima_entrada = 1100.0
    fechado, agora = _ate_a_transicao(registro, 1000.0, ultima_entrada)
    assert fechado["estado"] == "em_uso"
    assert fechado["inicio"] == 1000.0
    # O ocioso comecou quando a ultima entrada aconteceu, nao agora.
    assert fechado["fim"] == pytest.approx(ultima_entrada)
    assert agora == pytest.approx(ultima_entrada + ocioso.LIMIAR_S)
    assert fechado["origem"] == "coletor"


def test_registro_fecha_o_ocioso_ao_voltar_a_usar():
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    _, agora = _ate_a_transicao(registro, 1000.0, 1100.0)
    fechado = registro.observar(agora + 5.0, ocioso_s=1.0)
    assert fechado["estado"] == "ocioso"


def test_registro_sem_leitura_de_ociosidade_nao_transiciona():
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    assert registro.observar(1005.0, ocioso_s=None) is None


def test_registro_fecha_o_intervalo_aberto_ao_encerrar():
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    fechado = registro.fechar(1200.0)
    assert fechado["estado"] == "em_uso"
    assert fechado["fim"] == 1200.0
    assert registro.fechar(1300.0) is None


def test_em_curso_devolve_o_intervalo_aberto_sem_fecha_lo():
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    aberto = registro.em_curso(1200.0)
    assert aberto["inicio"] == 1000.0
    assert aberto["fim"] == 1200.0
    assert aberto["estado"] == "em_uso"
    assert aberto["origem"] == "coletor"
    # NAO fechou: a proxima leitura ainda enxerga o mesmo intervalo aberto.
    assert registro.em_curso(1300.0)["fim"] == 1300.0


def test_uma_noite_suspensa_nao_vira_uso():
    # O processo SOBREVIVE a suspensao: congela no `sleep` e volta horas
    # depois. A tecla ou o movimento que acorda a maquina atualiza o
    # `GetLastInputInfo`, entao ao acordar `ocioso_s` volta pequeno, o estado
    # continua `em_uso`, e a mesma chave `(inicio, "em_uso")` seria reescrita com `fim` doze horas a frente --
    # doze horas de sono contadas como uso, no numero de manchete da aba.
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    registro.observar(1005.0, ocioso_s=6.0)

    doze_horas = 12 * 3600.0
    fechado = registro.observar(1005.0 + doze_horas, ocioso_s=1.0)
    # O intervalo aberto fecha no ULTIMO INSTANTE VISTO, nao no despertar.
    assert fechado is not None
    assert fechado["estado"] == "em_uso"
    assert fechado["inicio"] == 1000.0
    assert fechado["fim"] == 1005.0

    # E o que recomeca depois do vao comeca no despertar, nao antes dele.
    aberto = registro.em_curso(1005.0 + doze_horas + 5)
    assert aberto["inicio"] == 1005.0 + doze_horas


def test_vao_fecha_mesmo_sem_leitura_de_ociosidade_ao_acordar():
    # O caso real: a maquina suspende, e ao acordar a PRIMEIRA leitura de
    # ociosidade pode falhar (a API do Windows ainda nao respondeu de novo).
    # O vao tem de ser detectado mesmo assim -- e' por isso que
    # `_talvez_fechar_por_vao` roda ANTES do `return` de `ocioso_s is None`
    # dentro de `observar`, e nao depois.
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    registro.observar(1005.0, ocioso_s=1.0)

    doze_horas = 12 * 3600.0
    fechado = registro.observar(1005.0 + doze_horas, ocioso_s=None)
    # O intervalo aberto fecha no ULTIMO INSTANTE VISTO, nao no despertar.
    assert fechado is not None
    assert fechado["estado"] == "em_uso"
    assert fechado["inicio"] == 1000.0
    assert fechado["fim"] == 1005.0


def test_intervalo_curto_entre_amostras_nao_conta_como_vao():
    # O laco normal amostra a cada 5 s; so um vao de verdade fecha.
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    assert registro.observar(1005.0, ocioso_s=1.0) is None
    assert registro.em_curso(1005.0)["inicio"] == 1000.0


def test_observar_nunca_retrocede_o_inicio_do_estado_novo():
    # `fechado` ja usava `max(self._inicio, fim)`, mas o estado NOVO recebia o
    # `fim` cru: com `ocioso_s` maior que o intervalo aberto, o `ocioso`
    # comecava ANTES do `em_uso` que ele sucede. Confirmado no banco de
    # producao -- duas linhas `em_uso` de exatamente 0,0 s, e um `ocioso`
    # comecando 1 s antes.
    registro = RegistroUso()
    registro.observar(1000.0, ocioso_s=1.0)
    fechado = registro.observar(1001.0, ocioso_s=ocioso.LIMIAR_S + 1)
    assert fechado["fim"] == 1000.0
    assert registro.em_curso(1002.0)["inicio"] == 1000.0


def test_em_curso_e_none_antes_da_primeira_leitura():
    assert RegistroUso().em_curso(1000.0) is None


# --- Integracao: o coletor de verdade grava o que RegistroUso devolve ---
#
# O brief so testa RegistroUso isolado. Isso prova a metade errada: nada
# garante que o coletor CHAMA o registro com os parametros certos, nem que o
# intervalo fechado CHEGA na tabela `sessoes`. `ler_ocioso` e' injetavel no
# mesmo molde de `ler_sensores`/`leitor_maquina`/`ler_eventos`/
# `derivar_sessoes` -- sem isso, o unico jeito de testar seria monkeypatchar
# `ocioso.segundos_desde_ultima_entrada` direto no modulo, o que a Tarefa 6 ja
# mostrou que deixa passar defeito sem teste possivel.
class MaquinaFalsa:
    def ler(self):
        return {"cpu_uso": 40.0}


def sensores_ok(_url=None):
    return {"cpu_temp": 62.0}, ""


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_coletor_grava_intervalo_de_uso_na_transicao_para_ocioso(conexao):
    # Cadencia real do laco: 5 s. A ultima entrada acontece em 1100, e o
    # limiar so e' cruzado 300 s depois -- espacar as amostras em 400 s, como
    # este teste fazia, e' um coletor parado, nao um coletor rodando.
    ultima_entrada = 1100.0
    fim_esperado = ultima_entrada + ocioso.LIMIAR_S
    instantes = [1000.0 + 5.0 * passo for passo in range(0, 81)]
    assert instantes[-1] == fim_esperado
    relogios = iter(instantes)
    agora = [None]

    def relogio():
        agora[0] = next(relogios)
        return agora[0]

    coletor = Coletor(
        conexao,
        ler_sensores=sensores_ok,
        leitor_maquina=MaquinaFalsa(),
        relogio=relogio,
        ler_ocioso=lambda: max(1.0, agora[0] - ultima_entrada),
    )

    for _ in instantes:
        coletor.uma_amostra()

    sessoes_gravadas = banco.ler_sessoes(conexao, 0, 2000)
    de_coletor = [s for s in sessoes_gravadas if s["origem"] == "coletor"]
    # Duas linhas agora, nao uma: o em_uso FECHADO pela transicao, e o
    # ocioso em curso, reescrito a cada amostra desde a correcao de
    # 06/09/2026 (ver o defeito de plano no brief da Tarefa 7).
    assert len(de_coletor) == 2
    fechada = next(s for s in de_coletor if s["estado"] == "em_uso")
    aberta = next(s for s in de_coletor if s["estado"] == "ocioso")
    assert fechada["inicio"] == 1000.0
    assert fechada["fim"] == pytest.approx(ultima_entrada)
    assert aberta["inicio"] == pytest.approx(ultima_entrada)
    assert aberta["fim"] == fim_esperado


def test_ociosidade_certa_depois_de_49_7_dias_de_uptime():
    # `dwTime` e' um DWORD do GetTickCount de 32 bits: da a volta em 2**32 ms
    # (49,7 dias). O GetTickCount64 nao da. Subtrair um do outro direto dava,
    # com 50 dias de uptime e a ultima entrada ha 5 s, ~4,29 milhoes de
    # segundos -- a maquina constaria "ociosa" para sempre, sem erro.
    agora_64 = 2**32 + 10_000
    entrada_32 = 5_000  # o mesmo instante menos 5 s, ja virado em 32 bits
    segundos = ocioso.segundos_desde_ultima_entrada(
        user32=User32Falso(entrada_32), kernel32=Kernel32Falso(agora_64)
    )
    assert segundos == pytest.approx(5.0)


def test_ociosidade_certa_quando_a_entrada_foi_antes_da_volta_dos_32_bits():
    agora_64 = 2**32 + 2_000
    entrada_32 = 2**32 - 3_000  # 5 s antes, ainda do lado de la da volta
    segundos = ocioso.segundos_desde_ultima_entrada(
        user32=User32Falso(entrada_32), kernel32=Kernel32Falso(agora_64)
    )
    assert segundos == pytest.approx(5.0)
