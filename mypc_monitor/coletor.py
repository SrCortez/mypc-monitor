"""Laco de coleta: le as duas fontes, junta numa amostra e grava.

Regra central, do projeto: falha de coleta
nunca derruba o trabalho. Fonte fora do ar vira campo vazio; erro de gravacao
vira aviso e nova tentativa na proxima amostra.

Aviso de falha so sai NA TRANSICAO de estado. Um coletor rodando por horas com
o LHM desligado imprimiria a mesma linha a cada 5 segundos para sempre. Fontes
que piscam (a leitura de processos, o LHM) so avisam depois de
`FALHAS_SEGUIDAS_PARA_AVISAR` falhas seguidas.
"""

import time

from mypc_monitor import (
    agregacao, banco, eventos, importar_srum, ocioso, picos, sensores, sessoes,
)
from mypc_monitor.foco import LeitorFoco
from mypc_monitor.maquina import LeitorMaquina
from mypc_monitor.processos import LeitorProcessos

INTERVALO_PADRAO_S = 5.0
PODA_A_CADA_S = 3600.0
AGREGA_A_CADA_S = 3600.0
IMPORTA_SESSOES_A_CADA_S = 3600.0

# SRUM (spec 2026-09-18, secao 5): uma importacao por dia, num processo
# separado. O banco e' consultado de hora em hora, nunca a cada 5 s. Uma
# linha `rodando` com mais de 1 h e' de um processo que morreu.
IMPORTA_SRUM_A_CADA_S = 86400.0
VERIFICA_SRUM_A_CADA_S = 3600.0
# O diagnostico (instalacao.py) e o coletor precisam concordar sobre quando
# uma importacao 'rodando' esta morta -- por isso este nome vem de
# importar_srum, e nao e' redefinido aqui.
IMPORTACAO_SRUM_MORTA_S = importar_srum.IMPORTACAO_MORTA_S


def deve_importar_srum(ultima, agora):
    """A cada 24 h contadas do INICIO da ultima tentativa, qualquer que tenha
    sido o resultado -- uma quarentena por falta de administrador nao pode
    virar uma tentativa por hora. `rodando` recente bloqueia; `rodando` velho
    e' processo morto e libera."""
    if ultima is None:
        return True
    idade = agora - ultima["inicio"]
    if ultima["estado"] == "rodando":
        return idade >= IMPORTACAO_SRUM_MORTA_S
    return idade >= IMPORTA_SRUM_A_CADA_S

# Um dia de minutos por execucao: le no maximo ~17 mil amostras de 5 s por
# vez. Um atraso de uma semana se dissolve em algumas horas de execucao, sem
# nenhuma chamada longa dentro do laco de coleta.
MAXIMO_MINUTOS_POR_VEZ = 1440

# Doze amostras do laco de 5 s. Acima disso o coletor esteve PARADO -- a
# maquina suspendeu, o processo congelou -- e o intervalo de uso aberto nao
# pode ser esticado por cima do buraco.
VAO_S = 60.0

# Cinco por metrica: numa janela de 5 s desta maquina, so ~38 processos tem CPU
# acima de zero, e o consumo cai rapido depois dos primeiros.
TOP_PROCESSOS = 5

# Emenda de 16/09/2026: a matriz de CPU devolve PDH_INVALID_DATA de vez em
# quando (1 em 600 leituras medido nesta maquina). Avisar na transicao pura,
# como as outras fontes, transformaria cada falha ISOLADA num par
# aviso/recuperacao no log. O aviso de LEITURA de processos so sai depois de
# 12 falhas SEGUIDAS -- um minuto do laco de 5 s. Falha de GRAVACAO continua
# avisando na primeira: e' outro subsistema (o disco), nao o PDH intermitente.
FALHAS_SEGUIDAS_PARA_AVISAR = 12
# A mesma histerese vale para o LHM (23/10/2026, auditoria 1-coletor-banco):
# das 623 linhas do coletor.log de 05/09 a 22/10, 620 eram pares "timed out /
# voltei" do LHM, quase todos de UMA falha isolada. Os campos do LHM ja ficam
# `None` naquele instante (o dado e' honesto sem o aviso); o aviso so serve
# para o LHM fora do ar de verdade, e um minuto seguido de falhas ja e' isso.

# Uma amostra que leva mais que isto vira UMA linha no log com a duracao de
# cada etapa -- sem histerese, porque o objetivo e' diagnosticar cada uma.
# Medido no banco real em 22/10/2026: 1.997 passos de 14 a 60 s entre
# amostras (contra 5 s nominais), parte sem nada no log que os explique.
AMOSTRA_LENTA_S = 15.0


class Coletor:
    def __init__(self, conexao, ler_sensores=None, leitor_maquina=None,
                 relogio=None, avisar=None, ler_eventos=None,
                 derivar_sessoes=None, ler_ocioso=None, leitor_processos=None,
                 leitor_foco=None, lancar_importacao_srum=None,
                 armazenamento=None, gatilho_de_pico=None,
                 descrever_processo=None, monotonico=None):
        self._conexao = conexao
        # `relogio` carimba as amostras (relogio de parede, `time.time`);
        # `monotonico` so MEDE duracoes. Medir duracao no relogio de parede
        # fazia um relogio que volta 1 h virar `sleep(3605)` (auditoria
        # 1-coletor-banco, M1).
        self._monotonico = monotonico if monotonico is not None else time.monotonic
        self._gatilho_de_pico = (
            gatilho_de_pico if gatilho_de_pico is not None
            else picos.GatilhoDePico()
        )
        self._descrever_processo = (
            descrever_processo if descrever_processo is not None
            else picos.descrever_processo
        )
        self._foto_pico_falhando = False
        self._teto_pico_avisado = False
        self._ler_sensores = ler_sensores if ler_sensores is not None else sensores.ler
        self._maquina = leitor_maquina if leitor_maquina is not None else LeitorMaquina()
        self._relogio = relogio if relogio is not None else time.time
        self._avisar = avisar if avisar is not None else (lambda _: None)
        self._ler_eventos = ler_eventos if ler_eventos is not None else eventos.ler
        self._derivar_sessoes = (
            derivar_sessoes if derivar_sessoes is not None else sessoes.derivar
        )
        self._ler_ocioso = (
            ler_ocioso if ler_ocioso is not None
            else ocioso.segundos_desde_ultima_entrada
        )
        self._uso = RegistroUso()
        self._sensores_falhando = False
        self._falhas_sensores_seguidas = 0
        self._banco_falhando = False
        self._uso_falhando = False
        self._processos = (
            leitor_processos if leitor_processos is not None else LeitorProcessos()
        )
        self._processos_falhando = False
        self._falhas_leitura_processos_seguidas = 0
        self._gravacao_processos_falhando = False
        self._foco = leitor_foco if leitor_foco is not None else LeitorFoco()
        self._foco_falhando = False
        self._gravacao_foco_falhando = False
        self._ultima_poda = None
        self._ultima_agregacao = None
        self._ultima_importacao = None
        # `None` DESLIGA o disparo: so' o `cmd_coletar` liga. Com um padrao
        # ligado, todo teste que monta um Coletor dispararia um processo real
        # contra o banco de producao.
        self._lancar_srum = lancar_importacao_srum
        self._ultima_verificacao_srum = None
        self._disparo_srum_falhando = False
        # `None` DESLIGA, pela mesma razao do SRUM: so' o `cmd_coletar` liga.
        self._armazenamento = armazenamento
        # (etapa, segundos) da amostra em curso -- ver `_medir`.
        self._duracoes = []

    def _aviso(self, mensagem):
        """Ate o aviso e' blindado. O callback pode ser uma notificacao de
        rede, e morrer por causa do proprio mecanismo de aviso seria o oposto
        da regra do projeto (falha de notificacao nunca derruba o trabalho)."""
        try:
            self._avisar(mensagem)
        except Exception:
            pass

    def montar_amostra(self):
        """Nunca lanca. Os dois leitores PROMETEM nao lancar, mas o coletor e'
        a ultima linha de defesa de um processo que precisa durar meses: nao
        depende da promessa de outro modulo, que uma mudanca futura pode
        quebrar sem ninguem notar."""
        amostra = {}
        try:
            amostra.update(self._medir("maquina", self._maquina.ler))
        except Exception as erro:
            self._aviso(f"nao consegui ler a maquina -- {erro}")

        try:
            valores, motivo = self._medir("lhm", self._ler_sensores)
        except Exception as erro:
            valores, motivo = None, str(erro)

        if valores is None:
            # Histerese (ver `FALHAS_SEGUIDAS_PARA_AVISAR`): avisa uma vez,
            # quando o contador CHEGA ao limiar, com o motivo da falha que o
            # fez chegar. A volta so e' avisada se a falha tiver sido.
            self._falhas_sensores_seguidas += 1
            if self._falhas_sensores_seguidas == FALHAS_SEGUIDAS_PARA_AVISAR:
                self._aviso(
                    f"nao consegui ler o LibreHardwareMonitor -- {motivo}"
                )
                self._sensores_falhando = True
        else:
            self._falhas_sensores_seguidas = 0
            if self._sensores_falhando:
                self._aviso("voltei a conseguir ler o LibreHardwareMonitor")
                self._sensores_falhando = False
            amostra.update(valores)
        return amostra

    def _medir(self, etapa, funcao, *args):
        """Roda `funcao` e anota quanto ela levou no relogio monotonico,
        mesmo que lance -- a excecao segue para quem chamou, intacta."""
        inicio = self._monotonico()
        try:
            return funcao(*args)
        finally:
            self._duracoes.append((etapa, self._monotonico() - inicio))

    def _talvez_avisar_amostra_lenta(self, total_s):
        """Uma linha por amostra acima de `AMOSTRA_LENTA_S`, com cada etapa
        na ordem em que rodou. Etapas que nao rodaram (gravacao falhou)
        ficam de fora da linha. Blindado: formatar nunca derruba a amostra."""
        try:
            if total_s <= AMOSTRA_LENTA_S:
                return
            etapas = ", ".join(
                f"{etapa} {_segundos(gasto)} s" for etapa, gasto in self._duracoes
            )
            self._aviso(f"amostra lenta: {_segundos(total_s)} s -- {etapas}")
        except Exception:
            pass

    def uma_amostra(self):
        """Uma amostra completa. Cada etapa e' cronometrada (`_medir`) e,
        se o total passar de `AMOSTRA_LENTA_S`, sai uma linha no log com a
        duracao de cada uma -- inclusive quando a gravacao falha."""
        self._duracoes = []
        inicio = self._monotonico()
        try:
            return self._uma_amostra()
        finally:
            self._talvez_avisar_amostra_lenta(self._monotonico() - inicio)

    def _uma_amostra(self):
        agora = self._relogio()
        self._medir("sessoes", self._talvez_importar_sessoes, agora)
        self._medir("poda", self._talvez_podar, agora)
        self._medir("agregacao", self._talvez_agregar, agora)
        self._medir("srum", self._talvez_importar_srum, agora)
        self._medir("armazenamento", self._talvez_armazenamento, agora)
        amostra = self.montar_amostra()
        try:
            self._medir("gravar", banco.gravar, self._conexao, agora, amostra)
        except Exception as erro:
            if not self._banco_falhando:
                self._aviso(f"nao consegui gravar a amostra -- {erro}")
                self._banco_falhando = True
            return False
        if self._banco_falhando:
            self._aviso("voltei a conseguir gravar no banco")
            self._banco_falhando = False
        self._medir("uso", self._registrar_uso, agora)
        cpu_sem_dono = self._medir(
            "processos", self._registrar_processos, agora, amostra
        )
        self._medir("pico", self._registrar_pico, agora, amostra, cpu_sem_dono)
        self._medir("foco", self._registrar_foco, agora)
        return True

    def _cpu_sem_dono(self, amostra):
        """CPU da maquina que nenhum processo do top explica, em percentual.

        So existe quando as DUAS metades foram medidas: `cpu_uso` da amostra
        e a soma da CPU por processo da mesma leitura. Faltando qualquer uma,
        e' `None` (regra 1) -- nunca zero. O `getattr` tolera leitores que
        nao tem a soma (dubles antigos). Soma maior que o uso (os dois
        contadores nao sao lidos no mesmo instante exato) vira 0, nao negativo.
        """
        cpu_uso = amostra.get("cpu_uso")
        soma = getattr(self._processos, "ultima_soma_cpu", None)
        if cpu_uso is None or soma is None:
            return None
        return max(0.0, cpu_uso - soma)

    def _registrar_pico(self, agora, amostra, cpu_sem_dono):
        """Foto de pico: quem estava usando a CPU quando ela passou do limite
        de uso ou de temperatura (spec 2026-10-16).

        `decidir` vem PRIMEIRO: fora de pico a foto nao custa nada -- nem a
        lista de instancias, nem uma chamada ao psutil por PID.

        Tudo num `try` proprio, com flag propria: descrever um processo,
        montar a foto e grava-la podem falhar, e nada disso pode derrubar a
        amostra de sensores, a leitura de processos ou o foco do mesmo
        instante. O aviso de falha sai na transicao; o de volta, so depois de
        uma foto GRAVADA -- uma amostra fora de pico nao prova que a foto voltou
        a funcionar, e contar isso como volta geraria um par aviso/volta a
        cada pico enquanto o defeito persistisse.

        O teto diario e' de NIVEL no gatilho (fica ligado em toda chamada
        barrada ate o dia seguinte): o aviso sai uma vez, na subida, e rearma
        quando o gatilho volta a desligar.
        """
        try:
            motivo = self._gatilho_de_pico.decidir(
                agora, amostra.get("cpu_uso"), amostra.get("cpu_temp")
            )
            teto = self._gatilho_de_pico.teto_atingido
            if teto and not self._teto_pico_avisado:
                self._aviso(
                    "teto diario de fotos de pico atingido -- "
                    "sem novas fotos ate amanha"
                )
                self._teto_pico_avisado = True
            elif not teto:
                self._teto_pico_avisado = False
            if motivo == 0:
                return
            maiores_instancias = getattr(self._processos, "maiores_instancias", None)
            maiores = None
            if maiores_instancias is not None:
                maiores = maiores_instancias(picos.PROCESSOS_POR_FOTO)
            processos = []
            for nome, pid, cpu in (maiores if maiores is not None else []):
                pai, alvo = self._descrever_processo(pid)
                processos.append(
                    {"nome": nome, "pid": pid, "pai": pai, "cpu": cpu, "alvo": alvo}
                )
            banco.gravar_pico(self._conexao, agora, {
                "motivo": motivo,
                "cpu_uso": amostra.get("cpu_uso"),
                "cpu_temp": amostra.get("cpu_temp"),
                "cpu_sem_dono": cpu_sem_dono,
                "processos": processos,
            })
        except Exception as erro:
            if not self._foto_pico_falhando:
                self._aviso(f"nao consegui fotografar o pico -- {erro}")
                self._foto_pico_falhando = True
            return
        if self._foto_pico_falhando:
            self._aviso("voltei a conseguir fotografar o pico")
            self._foto_pico_falhando = False

    def _registrar_processos(self, agora, amostra=None):
        """Quem estava consumindo, no MESMO instante da amostra de sensores --
        as tabelas se juntam pelo horario.

        Leitura e gravacao sao dois `try` SEPARADOS, cada um com sua flag de
        transicao: uma excecao de `banco.gravar_processos` com um leitor
        perfeitamente saudavel nao pode virar "nao consegui LER os processos"
        -- quem le o log meses depois iria investigar o PDH, que esta bem, em
        vez do disco, que e' o problema de verdade. Sem gravacao bem-sucedida,
        nada e' escrito e o instante fica ausente de `processos_leituras`, que
        e' exatamente o que a tabela promete para "nao foi lido".

        Aviso de LEITURA so depois de `FALHAS_SEGUIDAS_PARA_AVISAR` falhas
        SEGUIDAS (emenda de 16/09/2026): a matriz de CPU devolve
        PDH_INVALID_DATA isolado de vez em quando (1 em 600 medido), e avisar
        na transicao pura transformaria cada falha isolada num par
        aviso/recuperacao no log, sem que o dado deixasse de ser honesto (ele
        ja vira `None` naquele instante, com ou sem aviso). Semear (a primeira
        leitura, com as tres metricas `None` e sem erro) nao e' falha, conta
        como leitura LIMPA, e zera o contador.

        `ler` LANCAR e' diferente de `ler` devolver `ultimo_erro` preenchido:
        no primeiro caso nao ha leitura nenhuma para gravar. No segundo, a
        leitura e' PARCIAL -- por exemplo, so a GPU falhou -- e o leitor ja
        modela isso: a metrica que falhou vem `None`, as outras vem com lista.
        Descartar a leitura inteira jogaria fora cpu e memoria, que foram
        medidas de verdade, so porque a gpu nao foi -- a regra numero um
        (ausencia e' `None`, nunca zero, e nunca contamina o que foi medido)
        na sua forma mais forte. `ultimo_erro` decide so a CONTAGEM de falhas
        de leitura; a gravacao acontece sempre que `ler` nao lancou.

        Devolve a CPU sem dono desta leitura (ou `None`), para a foto de pico
        do mesmo instante -- mesmo que a gravacao tenha falhado: a medida
        existe, e a foto e' outra tabela, com o seu proprio `try`.
        """
        try:
            leitura = self._processos.ler(n=TOP_PROCESSOS)
        except Exception as excecao:
            self._falha_de_leitura_processos(f"nao consegui ler os processos -- {excecao}")
            return None

        erro_leitura = self._processos.ultimo_erro
        if erro_leitura is not None:
            self._falha_de_leitura_processos(f"nao consegui ler os processos -- {erro_leitura}")
        else:
            self._leitura_de_processos_limpa()

        cpu_sem_dono = None
        try:
            cpu_sem_dono = self._cpu_sem_dono(amostra if amostra is not None else {})
            banco.gravar_processos(self._conexao, agora, leitura,
                                   cpu_sem_dono=cpu_sem_dono)
        except Exception as excecao:
            if not self._gravacao_processos_falhando:
                self._aviso(f"nao consegui gravar os processos -- {excecao}")
                self._gravacao_processos_falhando = True
            return cpu_sem_dono
        if self._gravacao_processos_falhando:
            self._aviso("voltei a conseguir gravar os processos")
            self._gravacao_processos_falhando = False
        return cpu_sem_dono

    def _falha_de_leitura_processos(self, mensagem):
        """Conta mais uma falha SEGUIDA e avisa uma unica vez, exatamente
        quando o contador CHEGA no limiar -- nunca de novo enquanto as falhas
        continuam alem dele."""
        self._falhas_leitura_processos_seguidas += 1
        if self._falhas_leitura_processos_seguidas == FALHAS_SEGUIDAS_PARA_AVISAR:
            self._aviso(mensagem)
            self._processos_falhando = True

    def _leitura_de_processos_limpa(self):
        self._falhas_leitura_processos_seguidas = 0
        if self._processos_falhando:
            self._aviso("voltei a conseguir ler os processos")
            self._processos_falhando = False

    def _registrar_foco(self, agora):
        """Qual programa estava na frente, no MESMO instante da amostra.

        Leitura e gravacao em `try` separados, cada um com sua flag de
        transicao: um disco fora do ar nao pode aparecer no log como "nao
        consegui ler o programa". `ler` que LANCA nao grava nada -- linha
        ausente e' "nao lido"; `None` devolvido e' "lido, nada na frente" e
        grava `NULL` (regra 1).
        """
        try:
            nome = self._foco.ler()
        except Exception as erro:
            if not self._foco_falhando:
                self._aviso(f"nao consegui ler o programa em primeiro plano -- {erro}")
                self._foco_falhando = True
            return
        if self._foco_falhando:
            self._aviso("voltei a conseguir ler o programa em primeiro plano")
            self._foco_falhando = False
        try:
            banco.gravar_foco(self._conexao, agora, nome)
        except Exception as erro:
            if not self._gravacao_foco_falhando:
                self._aviso(f"nao consegui gravar o programa em primeiro plano -- {erro}")
                self._gravacao_foco_falhando = True
            return
        if self._gravacao_foco_falhando:
            self._aviso("voltei a conseguir gravar o programa em primeiro plano")
            self._gravacao_foco_falhando = False

    def _registrar_uso(self, agora):
        try:
            fechado = self._uso.observar(agora, self._ler_ocioso())
            # O fechado PRIMEIRO: ele e' o que acabou de sair, e o em curso
            # e' a linha nova. Inverter a ordem nao corrompe nada (as chaves
            # `(inicio, estado)` sao diferentes), mas esta ordem e' a que se
            # le como a historia aconteceu.
            if fechado is not None:
                banco.gravar_intervalo(self._conexao, fechado)
            # Reescrito a cada amostra: e' o que sobrevive ao coletor morrer
            # sem aviso. Idempotente pela chave `(inicio, estado)`.
            aberto = self._uso.em_curso(agora)
            if aberto is not None:
                banco.gravar_intervalo(self._conexao, aberto)
        except Exception as erro:
            # So na TRANSICAO, como `_sensores_falhando` e `_banco_falhando`.
            # Sem a flag sao 17.280 linhas identicas por dia (~1,4 MB) contra
            # um anel de log de 1 MB x 3: em dois dias a propria mensagem
            # repetida despeja todo o diagnostico anterior.
            if not self._uso_falhando:
                self._aviso(f"nao consegui registrar o uso -- {erro}")
                self._uso_falhando = True
            return
        if self._uso_falhando:
            self._aviso("voltei a conseguir registrar o uso")
            self._uso_falhando = False

    def _talvez_importar_sessoes(self, agora):
        """De hora em hora, e na primeira amostra. Nao basta uma vez por
        execucao: esta maquina fica dias ligada, e o `fim` da sessao em curso
        ficaria congelado no instante em que o coletor subiu.

        Como o coletor tambem reinicia a cada logon, isto recupera o que
        aconteceu com ele parado.
        """
        # Marcado ANTES de tentar, como na poda e na agregacao: uma
        # importacao que falha espera a proxima hora, nao tenta a cada 5 s.
        if (
            self._ultima_importacao is not None
            and agora - self._ultima_importacao < IMPORTA_SESSOES_A_CADA_S
        ):
            return
        self._ultima_importacao = agora
        try:
            self.importar_sessoes(agora)
        except Exception as erro:
            self._aviso(f"nao consegui importar as sessoes -- {erro}")

    def importar_sessoes(self, agora):
        # A ancora e' o `inicio` da sessao aberta, nao `MAX(fim)`. Ver o
        # docstring de `banco.inicio_sessao_aberta`: o `fim` da sessao em
        # curso e' provisorio e anda junto com o coletor, e numa sessao de
        # mais de um dia a janela cairia depois do boot -- a sessao nunca
        # mais seria corrigida e o desligamento seguinte viraria orfao.
        desde = banco.inicio_sessao_aberta(self._conexao)
        if desde is None:
            ultimo = banco.ultimo_evento_importado(self._conexao)
            desde = None if ultimo is None else ultimo - 86400
        lidos = self._ler_eventos(desde=desde)
        # A sessao que caiu termina no ultimo sinal de vida antes do boot
        # (spec 2026-10-23, §3a.1). Estavel entre importacoes: o que esta
        # antes do boot nao muda mais, e a chave (inicio, estado) faz a
        # linha aberta da queda ser SUBSTITUIDA, nao duplicada.
        conexao = self._conexao
        intervalos = self._derivar_sessoes(
            lidos, agora,
            ultimo_sinal=lambda a, b: banco.ultimo_sinal_de_vida(conexao, a, b),
        )
        for intervalo in intervalos:
            banco.gravar_intervalo(self._conexao, intervalo)

    def _talvez_podar(self, agora):
        # `_ultima_poda` e' marcado ANTES de tentar: uma poda que falha espera
        # a proxima hora em vez de tentar de novo a cada 5 s.
        if self._ultima_poda is not None and agora - self._ultima_poda < PODA_A_CADA_S:
            return
        self._ultima_poda = agora
        try:
            self._podar(agora)
        except Exception as erro:
            self._aviso(f"nao consegui podar amostras antigas -- {erro}")

    def _podar(self, agora):
        banco.podar(self._conexao, agora)

    def _talvez_agregar(self, agora):
        if (
            self._ultima_agregacao is not None
            and agora - self._ultima_agregacao < AGREGA_A_CADA_S
        ):
            return
        self._ultima_agregacao = agora
        try:
            self._agregar(agora)
        except Exception as erro:
            self._aviso(f"nao consegui agregar os minutos -- {erro}")

    def _agregar(self, agora):
        """Resume do primeiro minuto ainda nao resumido ate o ULTIMO MINUTO
        FECHADO. O minuto em curso fica de fora: ele ainda esta recebendo
        amostras, e uma media parcial gravada agora nunca seria corrigida.

        A ancora e' o PRIMEIRO INSTANTE BRUTO ainda nao resumido, nunca
        `ultimo_minuto_resumido + 60`. Com aquela ancora, um vao maior que o
        teto do lote fazia a janela cair inteira dentro do vao: nada era lido,
        o ultimo minuto nao avancava, e a hora seguinte repetia a mesma janela
        -- para sempre, sem console para reclamar. Ancorando no bruto, a
        janela pula o vao e o teto vale SEMPRE, inclusive na primeira passada
        com `amostras_1min` vazia (que antes lia a tabela bruta inteira).

        O lote e' LIMITADO a `MAXIMO_MINUTOS_POR_VEZ`. Se a agregacao falhar
        por dias enquanto a coleta continua (banco cheio, disco fora), a
        primeira execucao bem-sucedida puxaria centenas de milhares de linhas
        numa consulta so, DENTRO do laco que amostra a cada 5 s. Com o lote
        limitado o atraso se dissolve ao longo de algumas execucoes e o laco
        nunca trava.

        A poda nao ameaca este atraso: ela guarda 365 dias e a agregacao roda
        de hora em hora -- a margem entre as duas e' de quatro ordens de
        grandeza. Se algum dia `RETENCAO_5S_S` encolher para perto de
        `AGREGA_A_CADA_S`, a poda passa a poder apagar amostra ainda nao
        resumida -- com a ancora no bruto, isto nao trava mais: `MIN(timestamp)`
        so pula para o bruto sobrevivente e a agregacao segue dali, EM
        SILENCIO, sem avisar que um trecho ficou sem resumo. A poda precisa
        respeitar `ultimo_minuto_resumido` para que isto nao aconteca.
        """
        ultimo = banco.ultimo_minuto_resumido(self._conexao)
        piso = None if ultimo is None else ultimo + agregacao.SEGUNDOS_POR_MINUTO
        primeiro = banco.primeiro_instante_bruto(self._conexao, piso)
        if primeiro is None:
            return
        desde = agregacao.minuto_de(primeiro)
        limite = min(
            agregacao.minuto_de(agora),
            desde + MAXIMO_MINUTOS_POR_VEZ * agregacao.SEGUNDOS_POR_MINUTO,
        )
        if desde >= limite:
            return
        # Semiaberto: `timestamp` e' REAL, e a amostra do segundo 59,x do
        # ultimo minuto do lote pertence a ele (ver o docstring da funcao).
        linhas = banco.ler_intervalo_semiaberto(self._conexao, desde, limite)
        for minuto, do_minuto in sorted(agregacao.agrupar_por_minuto(linhas).items()):
            banco.gravar_minuto(self._conexao, minuto, agregacao.resumir(do_minuto))

    def _talvez_importar_srum(self, agora):
        if self._lancar_srum is None:
            return
        # Marcado ANTES de tentar, como a poda e a agregacao.
        if (
            self._ultima_verificacao_srum is not None
            and agora - self._ultima_verificacao_srum < VERIFICA_SRUM_A_CADA_S
        ):
            return
        self._ultima_verificacao_srum = agora
        try:
            if not deve_importar_srum(banco.ultima_importacao_srum(self._conexao), agora):
                return
            self._lancar_srum()
        except Exception as erro:
            if not self._disparo_srum_falhando:
                self._aviso(f"nao consegui disparar a importacao do SRUM -- {erro}")
                self._disparo_srum_falhando = True
            return
        if self._disparo_srum_falhando:
            self._aviso("voltei a conseguir disparar a importacao do SRUM")
            self._disparo_srum_falhando = False

    def _talvez_armazenamento(self, agora):
        if self._armazenamento is None:
            return
        try:
            self._armazenamento.tique(agora)
        except Exception as erro:
            self._aviso(f"armazenamento: tique falhou -- {erro}")

    def rodar(self, intervalo_s=INTERVALO_PADRAO_S, dormir=None):
        """Rede de seguranca final: NADA que aconteca numa amostra encerra o
        laco. Um coletor morto nao produz erro visivel em lugar nenhum -- so
        um buraco no historico, e buraco de sensor e' o unico dado que nada
        neste projeto consegue recuperar depois.

        A espera desconta o tempo gasto na amostra. Com `sleep` fixo o periodo
        derivaria: uma leitura de sensor pendurada pode custar ate o timeout
        de 5 s, e o intervalo real viraria 10.

        A duracao e' medida no relogio MONOTONICO, nunca no de parede: com
        `time.time`, um relogio que voltasse 1 h durante a amostra daria
        `gasto` = -3600 e um `sleep(3605)` -- uma hora de buraco sem aviso
        (reproduzido em 22/10/2026, auditoria 1-coletor-banco, M1).
        """
        dormir = dormir if dormir is not None else time.sleep
        while True:
            inicio = self._monotonico()
            try:
                self.uma_amostra()
            except Exception as erro:
                self._aviso(f"erro inesperado na amostra -- {erro}")
            gasto = self._monotonico() - inicio
            dormir(max(0.0, intervalo_s - gasto))


def _segundos(valor):
    """1 casa decimal com virgula, como o resto do log em portugues."""
    return f"{valor:.1f}".replace(".", ",")


class RegistroUso:
    """Acompanha a transicao entre usar e nao usar a maquina.

    Devolve um intervalo FECHADO quando o estado muda, e None enquanto ele se
    mantem. O fim de um `em_uso` nao e' o instante em que percebemos a
    ociosidade -- e' o instante da ultima entrada, `LIMIAR_S` atras.
    """

    def __init__(self):
        self._estado = None
        self._inicio = None
        self._ultimo_agora = None

    def observar(self, agora, ocioso_s):
        fechado_por_vao = self._talvez_fechar_por_vao(agora)
        self._ultimo_agora = agora
        if ocioso_s is None:
            return fechado_por_vao
        estado = "ocioso" if ocioso_s >= ocioso.LIMIAR_S else "em_uso"
        if self._estado is None:
            self._estado, self._inicio = estado, agora
            return fechado_por_vao
        if estado == self._estado:
            return fechado_por_vao
        # `max(self._inicio, fim)` UMA VEZ SO, e o estado novo recebe o mesmo
        # valor. Calculando so para o fechado, o estado novo recebia o `fim`
        # cru e RETROCEDIA: com `ocioso_s` maior que o intervalo aberto, o
        # `ocioso` comecava antes do `em_uso` que ele sucede. Confirmado no
        # banco de producao -- duas linhas `em_uso` de 0,0 s e um `ocioso`
        # comecando 1 s antes.
        fim = agora - ocioso_s if estado == "ocioso" else agora
        fim = max(self._inicio, fim)
        fechado = self._fechar_em(fim)
        self._estado, self._inicio = estado, fim
        return fechado

    def _talvez_fechar_por_vao(self, agora):
        """Fecha o intervalo aberto NO ULTIMO INSTANTE VISTO se houve um vao.

        O processo sobrevive a suspensao: congela no `sleep` e volta horas
        depois. A tecla ou o movimento que acorda a maquina atualiza o
        `GetLastInputInfo`, entao ao acordar `ocioso_s` volta pequeno, o estado
        continua `em_uso`, e a mesma chave `(inicio, "em_uso")` seria reescrita com `fim` doze horas a frente --
        uma noite de sono contada como uso, no numero de manchete da aba.
        """
        if self._ultimo_agora is None or self._estado is None:
            return None
        if agora - self._ultimo_agora <= VAO_S:
            return None
        return self._fechar_em(max(self._inicio, self._ultimo_agora))

    def fechar(self, agora):
        return self._fechar_em(agora)

    def em_curso(self, agora):
        """O intervalo aberto, com `fim` provisorio -- gravado a cada amostra
        para nao se perder quando o coletor morrer. Nao altera o estado: o
        `fim` de verdade so e' decidido na transicao."""
        if self._estado is None:
            return None
        return {
            "inicio": self._inicio, "fim": max(self._inicio, agora),
            "estado": self._estado, "origem": sessoes.ORIGEM_COLETOR,
            "motivo_fim": None,
        }

    def _fechar_em(self, fim):
        if self._estado is None:
            return None
        intervalo = {
            "inicio": self._inicio, "fim": fim, "estado": self._estado,
            "origem": sessoes.ORIGEM_COLETOR, "motivo_fim": None,
        }
        self._estado = self._inicio = None
        return intervalo
