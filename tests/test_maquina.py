import pytest

from mypc_monitor.maquina import LeitorMaquina


class PsutilFalso:
    """Dublê minimo do psutil, com contadores que o teste controla."""

    def __init__(self):
        self.cpu = 40.0
        self.ram_percent = 50.0
        self.ram_usada = 8 * 1024 * 1024 * 1024
        # Contadores comecam ALTOS de proposito: sao acumulados desde o boot, e
        # so assim o teste de regressao consegue simular um contador caindo.
        # Comecando em zero, "reduzir para zero" nao produz delta negativo e o
        # teste passaria sem exercitar nada.
        self.lidos = 1_000_000_000
        self.escritos = 1_000_000_000
        self.recebidos = 1_000_000_000
        self.enviados = 1_000_000_000

    def cpu_percent(self, interval=None):
        return self.cpu

    def virtual_memory(self):
        class M:
            pass

        m = M()
        m.percent = self.ram_percent
        m.used = self.ram_usada
        return m

    def disk_io_counters(self):
        class D:
            pass

        d = D()
        d.read_bytes = self.lidos
        d.write_bytes = self.escritos
        return d

    def net_io_counters(self):
        class N:
            pass

        n = N()
        n.bytes_recv = self.recebidos
        n.bytes_sent = self.enviados
        return n


class Relogio:
    def __init__(self):
        self.agora = 1000.0

    def __call__(self):
        return self.agora


def test_primeira_leitura_traz_ram():
    leitor = LeitorMaquina(psutil_modulo=PsutilFalso(), relogio=Relogio())
    valores = leitor.ler()
    assert valores["ram_uso"] == pytest.approx(50.0)
    assert valores["ram_mb"] == pytest.approx(8192.0)


def test_primeira_leitura_nao_inventa_taxa_nem_cpu():
    # cpu_percent(interval=None) mede ENTRE duas chamadas: a primeira nao tem
    # significado (o psutil real devolve 0.0). E' o mesmo caso de disco e rede.
    leitor = LeitorMaquina(psutil_modulo=PsutilFalso(), relogio=Relogio())
    valores = leitor.ler()
    assert valores["cpu_uso"] is None
    assert valores["disco_leitura_kbs"] is None
    assert valores["rede_baixada_kbs"] is None


def test_segunda_leitura_traz_cpu():
    leitor = LeitorMaquina(psutil_modulo=PsutilFalso(), relogio=Relogio())
    leitor.ler()
    assert leitor.ler()["cpu_uso"] == pytest.approx(40.0)


def test_segunda_leitura_calcula_taxa_por_segundo():
    falso = PsutilFalso()
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=relogio)
    leitor.ler()

    relogio.agora += 2.0
    falso.lidos += 2048 * 1024      # 2048 KB em 2 s -> 1024 KB/s
    falso.recebidos += 512 * 1024   # 512 KB em 2 s -> 256 KB/s
    valores = leitor.ler()

    assert valores["disco_leitura_kbs"] == pytest.approx(1024.0)
    assert valores["rede_baixada_kbs"] == pytest.approx(256.0)


def test_intervalo_zero_nao_divide_por_zero():
    falso = PsutilFalso()
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=relogio)
    leitor.ler()
    valores = leitor.ler()  # mesmo instante
    assert valores["disco_leitura_kbs"] is None


def test_contador_que_regride_nao_gera_taxa_negativa():
    # Acontece quando um disco e' removido ou o contador reinicia.
    falso = PsutilFalso()
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=relogio)
    leitor.ler()

    relogio.agora += 1.0
    falso.lidos = 0
    falso.escritos = 0
    valores = leitor.ler()
    assert valores["disco_leitura_kbs"] is None


def test_contador_indisponivel_nao_derruba_a_leitura():
    falso = PsutilFalso()
    falso.disk_io_counters = lambda: None
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=Relogio())
    leitor.ler()
    valores = leitor.ler()
    assert valores["ram_uso"] == pytest.approx(50.0)
    assert valores["cpu_uso"] == pytest.approx(40.0)
    assert valores["disco_leitura_kbs"] is None


def test_falha_de_disco_nao_zera_a_taxa_de_rede():
    # As duas fontes sao independentes: disco fora do ar nao pode apagar uma
    # taxa de rede que foi lida com sucesso.
    falso = PsutilFalso()
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=relogio)
    leitor.ler()

    falso.disk_io_counters = lambda: None
    relogio.agora += 2.0
    falso.recebidos += 512 * 1024
    valores = leitor.ler()

    assert valores["disco_leitura_kbs"] is None
    assert valores["rede_baixada_kbs"] == pytest.approx(256.0)


class PsutilContador(PsutilFalso):
    def __init__(self):
        super().__init__()
        self.chamadas_cpu = 0

    def cpu_percent(self, interval=None):
        self.chamadas_cpu += 1
        return super().cpu_percent(interval)


def test_sem_ler_cpu_nunca_chama_cpu_percent_e_mantem_o_resto():
    # psutil guarda o baseline de cpu_percent num global por thread: um
    # segundo leitor no mesmo thread zera o do primeiro.
    falso = PsutilContador()
    relogio = Relogio()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=relogio, ler_cpu=False)
    leitor.ler()
    for _ in range(3):
        relogio.agora += 2.0
        falso.lidos += 2048 * 1024
        valores = leitor.ler()
    assert falso.chamadas_cpu == 0
    assert valores["cpu_uso"] is None
    assert valores["ram_uso"] == pytest.approx(50.0)
    assert valores["disco_leitura_kbs"] == pytest.approx(1024.0)


def test_ler_cpu_padrao_continua_chamando_cpu_percent():
    falso = PsutilContador()
    leitor = LeitorMaquina(psutil_modulo=falso, relogio=Relogio())
    leitor.ler()
    assert leitor.ler()["cpu_uso"] == pytest.approx(40.0)
    assert falso.chamadas_cpu == 2
