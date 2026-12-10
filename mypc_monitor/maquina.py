"""Uso de CPU, memoria, disco e rede via psutil.

Disco e rede sao contadores acumulados desde o boot; taxa por segundo exige
lembrar a leitura anterior. A primeira chamada devolve None nesses campos --
"ainda nao sei" nao e' "nao houve trafego", e o grafico precisa distinguir.
"""

import time

import psutil as _psutil_padrao


_TAXAS = (
    "disco_leitura_kbs",
    "disco_escrita_kbs",
    "rede_baixada_kbs",
    "rede_enviada_kbs",
)


class LeitorMaquina:
    def __init__(self, psutil_modulo=None, relogio=None, ler_cpu=True):
        self._psutil = psutil_modulo if psutil_modulo is not None else _psutil_padrao
        self._relogio = relogio if relogio is not None else time.monotonic
        self._anterior = None
        self._primeira_cpu = True
        self._ler_cpu = ler_cpu

    def reiniciar(self):
        """Volta ao estado de recem-criado: a proxima leitura nao tem CPU nem
        taxa, como a primeira. Para quem para de ler por um tempo (a aba Ao
        vivo escondida) e nao quer um valor medido sobre esse intervalo."""
        self._anterior = None
        self._primeira_cpu = True

    def ler(self):
        agora = self._relogio()
        memoria = self._seguro(self._psutil.virtual_memory)
        valores = {
            "cpu_uso": self._cpu(),
            "ram_uso": None if memoria is None else memoria.percent,
            "ram_mb": None if memoria is None else memoria.used / (1024 * 1024),
        }
        contadores = self._contadores()
        valores.update(self._taxas(contadores, agora))
        self._anterior = (contadores, agora)
        return valores

    def _cpu(self):
        """A primeira chamada de cpu_percent(interval=None) nao tem
        significado -- ele mede ENTRE duas chamadas, e o psutil real devolve
        0.0. Semeamos e devolvemos ausencia, mesma regra de disco e rede."""
        if not self._ler_cpu:
            # cpu_percent guarda o baseline num global por thread; um segundo
            # leitor no mesmo thread zeraria o do primeiro.
            return None
        valor = self._seguro(lambda: self._psutil.cpu_percent(interval=None))
        if self._primeira_cpu:
            self._primeira_cpu = False
            return None
        return valor

    def _contadores(self):
        """Disco e rede sao lidos em SEPARADO: uma fonte fora do ar nao pode
        apagar a leitura boa da outra. Chave ausente do dict devolvido
        significa "nao consegui ler esta fonte agora"."""
        valores = {}
        disco = self._seguro(self._psutil.disk_io_counters)
        if disco is not None:
            valores["disco_leitura_kbs"] = disco.read_bytes
            valores["disco_escrita_kbs"] = disco.write_bytes
        rede = self._seguro(self._psutil.net_io_counters)
        if rede is not None:
            valores["rede_baixada_kbs"] = rede.bytes_recv
            valores["rede_enviada_kbs"] = rede.bytes_sent
        return valores

    def _taxas(self, contadores, agora):
        taxas = {nome: None for nome in _TAXAS}
        if self._anterior is None:
            return taxas
        antes, instante = self._anterior
        intervalo = agora - instante
        if intervalo <= 0:
            return taxas
        for nome, valor in contadores.items():
            if nome not in antes:
                # Fonte que acabou de voltar nao tem base de comparacao: uma
                # amostra de ausencia, e na seguinte ja produz taxa.
                continue
            delta = valor - antes[nome]
            # Contador que regride (disco removido, reinicio de contador) nao
            # vira taxa negativa -- vira ausencia de leitura.
            taxas[nome] = None if delta < 0 else (delta / 1024) / intervalo
        return taxas

    @staticmethod
    def _seguro(funcao):
        """Contador indisponivel nunca derruba a leitura inteira."""
        try:
            valor = funcao()
        except Exception:
            return None
        return valor
