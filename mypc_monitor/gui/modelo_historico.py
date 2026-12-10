"""Modelo da aba Historico: le o banco e monta as curvas do periodo.

Sem Qt, para ser testavel sem janela -- mesma separacao da aba Ao vivo.

Ao contrario do modelo Ao vivo, este le do BANCO: o passado so existe la.
"""

import time

from mypc_monitor import banco

PERIODOS = (
    ("6 horas", 6 * 3600),
    ("24 horas", 86400),
    ("7 dias", 7 * 86400),
    ("30 dias", 30 * 86400),
)

LIMITE_BRUTO_S = 6 * 3600

MAXIMO_PONTOS = 2000

TOP_PROCESSOS_HISTORICO = 3

CURVAS = ("cpu_uso", "cpu_temp", "gpu_uso", "gpu_temp")


def escolher_resolucao(duracao_s):
    """Seis horas de amostras de 5 s sao 4.320 pontos -- ainda desenhavel.
    Sete dias seriam 120 mil; a partir dai o resumo por minuto responde."""
    return "5s" if duracao_s <= LIMITE_BRUTO_S else "1min"


def reamostrar(pontos, maximo):
    """Reduz por balde, tomando o PICO de cada um.

    Media esconderia justamente o que interessa num grafico de temperatura e
    uso. Balde sem nenhum valor continua vazio -- nao herda do vizinho, senao
    o grafico inventaria dado que ninguem mediu.
    """
    if len(pontos) <= maximo or maximo <= 0:
        return list(pontos)
    tamanho = len(pontos) / maximo
    reduzidos = []
    for indice in range(maximo):
        # O ultimo balde vai ate o fim da lista, sempre. `int(maximo *
        # tamanho)` NAO e' `len(pontos)`: a multiplicacao em ponto flutuante
        # deixa resto, `int` trunca para baixo, e o ultimo ponto sai do
        # resultado sem virar buraco -- ele simplesmente some. Medido: 3.520
        # combinacoes de (pontos, maximo) ate 3.000 x 50 perdem o ultimo
        # ponto assim, e em producao esse e' a leitura MAIS RECENTE.
        inicio = int(indice * tamanho)
        fim = len(pontos) if indice == maximo - 1 else int((indice + 1) * tamanho)
        fatia = pontos[inicio:fim]
        if not fatia:
            continue
        validos = [valor for _, valor in fatia if valor is not None]
        reduzidos.append((fatia[0][0], max(validos) if validos else None))
    return reduzidos


def marcar_buracos(pontos, passo, folga=2.0):
    """Insere um ponto `None` onde a serie SALTA no tempo.

    Um minuto sem nenhuma amostra nao vira linha zerada em `amostras_1min`:
    ele simplesmente nao existe. A serie chega aqui com dois pontos vizinhos
    separados por horas, e o grafico liga os dois com uma reta -- inventando
    dado que ninguem mediu, que e' exatamente o que a regra 1 do projeto
    proibe. A coluna `NULL` de um minuto que EXISTE ja vira buraco sozinha;
    o minuto ausente e' o caso que passava batido.

    `folga=2.0`: so um salto de mais de dois passos conta como buraco. Um
    passo e meio e' jitter do coletor, nao ausencia.
    """
    if len(pontos) < 2:
        return list(pontos)
    limite = passo * folga
    saida = [pontos[0]]
    for anterior, atual in zip(pontos, pontos[1:]):
        if atual[0] - anterior[0] > limite:
            saida.append((anterior[0] + passo, None))
        saida.append(atual)
    return saida


def trecho_do_ponto(instantes, indice, janela_s, marcadores=frozenset()):
    """O trecho `[desde, ate)` que o ponto `indice` representa.

    Vai ate o PROXIMO ponto REAL desenhado, que e' onde o balde real termina
    -- `janela_s` e' uma media global (`passo * fator`) e pode superestimar
    um balde especifico em ate ~40%. So o ultimo ponto real, que nao tem
    vizinho, usa `janela_s`.

    `marcadores` sao os instantes que `marcar_buracos` inseriu, e eles NAO
    encerram o trecho. `reamostrar` corta baldes por posicao na lista, entao
    um balde pode ter linhas dos dois lados de um desligamento, e o marcador
    (em `primeiro instante do balde + passo * fator`) cai DENTRO dele.
    Parar no marcador deixava de fora justamente as linhas depois do vao --
    em geral o pico do boot, que e' o valor que o grafico desenhou para o
    ponto. Medido no banco real (achado 1 da revisao do ramo, 18/09/2026):
    ponto de 17/09 04:11 na vista de 30 dias, rodape com pico de 86,7%,
    painel cobrindo 04:11-04:18 e o pico de verdade as 06:47, no trecho que
    o cursor atribuia ao marcador.
    """
    desde = instantes[indice]
    for proximo in instantes[indice + 1:]:
        if proximo not in marcadores:
            return desde, proximo
    return desde, desde + janela_s


class ModeloHistorico:
    def __init__(self, conexao, relogio=None):
        self._conexao = conexao
        self._relogio = relogio if relogio is not None else time.time
        self._series = {curva: [] for curva in CURVAS}
        self.resolucao_atual = "5s"
        self.pontos = 0
        # Quanto tempo cada ponto DESENHADO cobre -- o passo da resolucao
        # multiplicado pelo fator de reducao que `carregar` calcula. Emenda
        # de 12/09/2026 (spec 6.5): o cursor usa isto para saber se o
        # instante que ele mostra e' exato ou um intervalo reduzido.
        self.janela_s = 5.0
        # Os instantes desenhados que sao marcadores de buraco, e nao pontos
        # reais -- `trecho_do_ponto` os pula, e a aba nao consulta processos
        # sobre eles (achado 1 da revisao do ramo, 18/09/2026).
        self.marcadores = set()

    def carregar(self, duracao_s):
        agora = self._relogio()
        desde = agora - duracao_s
        self.resolucao_atual = escolher_resolucao(duracao_s)
        if self.resolucao_atual == "5s":
            brutas = banco.ler_intervalo(self._conexao, desde, agora)
            cruas = {
                curva: [(linha["timestamp"], linha.get(curva)) for linha in brutas]
                for curva in CURVAS
            }
        else:
            # So' as quatro colunas de pico: ler e desescalar as 36 era 85%
            # do tempo de 30 dias (auditoria 3-gui I4).
            minutos = banco.ler_minutos_picos(self._conexao, desde, agora)
            # O grafico mostra o PICO do minuto: e' o que revela throttling.
            cruas = {
                curva: [
                    (linha["minuto"], linha.get(f"{curva}_pico"))
                    for linha in minutos
                ]
                for curva in CURVAS
            }
        passo = 5.0 if self.resolucao_atual == "5s" else 60.0
        # `marcar_buracos` vem DEPOIS do `reamostrar`, nunca antes. Antes, o
        # unico `None` do vao cai num balde junto com vizinhos validos e o
        # `max(validos)` o engole -- o buraco some justamente quando a serie
        # passa de MAXIMO_PONTOS, que e' o caso de 7 e 30 dias. Depois, o vao
        # aparece como salto entre dois representantes de balde, que nenhuma
        # reducao consegue esconder.
        #
        # O passo tambem cresce com a reducao: cada balde cobre `fator`
        # pontos, entao a distancia esperada entre representantes e'
        # `passo * fator`. Comparar contra o passo cru marcaria todo balde
        # como buraco.
        bruto = max((len(p) for p in cruas.values()), default=0)
        fator = max(1.0, bruto / MAXIMO_PONTOS)
        self.janela_s = passo * fator
        reduzidas = {
            curva: reamostrar(pontos, MAXIMO_PONTOS)
            for curva, pontos in cruas.items()
        }
        self._series = {
            curva: marcar_buracos(pontos, passo * fator)
            for curva, pontos in reduzidas.items()
        }
        # Marcador e' o instante que `marcar_buracos` acrescentou ao que o
        # `reamostrar` devolveu. Basta uma curva: as quatro saem das MESMAS
        # linhas do banco (`brutas` ou `minutos`), com os mesmos instantes e o
        # mesmo tamanho, e nem `reamostrar` (que corta por posicao) nem
        # `marcar_buracos` (que compara instantes) olham para o valor -- a
        # linha do tempo e os marcadores sao identicos nas quatro.
        curva = CURVAS[0]
        self.marcadores = (
            {instante for instante, _ in self._series[curva]}
            - {instante for instante, _ in reduzidas[curva]}
        )
        self.pontos = max((len(s) for s in self._series.values()), default=0)

    def series(self):
        return {curva: list(pontos) for curva, pontos in self._series.items()}

    def processos_entre(self, desde, ate, n=TOP_PROCESSOS_HISTORICO):
        return banco.resumir_processos(self._conexao, desde, ate, n)
