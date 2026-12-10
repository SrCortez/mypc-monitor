"""O que o coletor faz pela aba Armazenamento a cada tique (spec 2026-09-30,
secoes 6.4-6.5). `tique` nunca lanca: o coletor roda meses sem supervisao."""

from mypc_monitor.armazenamento import historico

ESPERA_BOOT_S = 600.0
VERIFICA_ESPACO_A_CADA_S = 60.0


class AgendadorArmazenamento:
    def __init__(self, conexao, lancar, alerta, carregar_regras, livres, iniciado_em, avisar,
                 boot_em=historico.boot_em):
        self._conexao = conexao
        self._lancar = lancar
        self._alerta = alerta
        self._carregar_regras = carregar_regras
        self._livres = livres
        self._iniciado_em = iniciado_em
        self._avisar = avisar
        self._boot_em = boot_em
        self._ultima_verificacao_espaco = None
        self._regras_falhando = False
        self._pedidos_falhando = False
        self._espaco_falhando = False
        self._lancado_id = None

    def _aviso(self, mensagem):
        try:
            self._avisar(mensagem)
        except Exception:
            pass

    def tique(self, agora):
        self._passo("_pedidos_falhando", "pedidos", self._pedidos, agora)
        self._passo("_espaco_falhando", "espaco livre", self._espaco, agora)

    def _passo(self, flag, nome, funcao, agora):
        """Aviso so' na transicao: sem isso um erro intermitente (banco
        travado a cada 5 s, regras.json num disco ausente a cada 60 s)
        enche o coletor.log para sempre."""
        try:
            funcao(agora)
        except Exception as erro:
            if not getattr(self, flag):
                self._aviso(f"armazenamento: falha ao tratar {nome} -- {erro}")
                setattr(self, flag, True)
            return
        if getattr(self, flag):
            self._aviso(f"armazenamento: voltei a tratar {nome}")
            setattr(self, flag, False)

    def _pedidos(self, agora):
        try:
            boot = self._boot_em()
        except Exception:
            boot = None  # sem o boot, sobra a regra de 1 h
        em_curso = historico.varredura_em_curso(self._conexao, agora, boot_em=boot)
        self._conferir_morta()
        if (agora - self._iniciado_em >= ESPERA_BOOT_S
                and not historico.houve_diaria(self._conexao, historico.dia_de(agora))):
            historico.pedir(self._conexao, agora, "diaria")
        pendente = historico.proximo_pendente(self._conexao)
        while pendente is not None:
            if em_curso is not None:
                historico.marcar(self._conexao, pendente["id"], "ignorado", agora,
                                 erro=f"varredura {em_curso['id']} já em andamento")
            else:
                historico.marcar(self._conexao, pendente["id"], "rodando", agora)
                try:
                    self._lancar(pendente["id"])
                    self._lancado_id = pendente["id"]
                    em_curso = pendente
                except Exception as erro:
                    historico.marcar(self._conexao, pendente["id"], "com_erro", agora,
                                     erro=f"não consegui disparar: {erro}")
                    self._aviso(f"armazenamento: não consegui disparar a varredura -- {erro}")
            pendente = historico.proximo_pendente(self._conexao)

    def _conferir_morta(self):
        if self._lancado_id is None:
            return
        linha = self._conexao.execute(
            "SELECT estado, erro FROM armaz_pedidos WHERE id = ?", (self._lancado_id,)).fetchone()
        if linha is None or linha[0] == "rodando":
            return
        if linha[0] == "morto":
            self._aviso(f"armazenamento: varredura {self._lancado_id} marcada como morta -- {linha[1]}")
        self._lancado_id = None

    def _espaco(self, agora):
        if (self._ultima_verificacao_espaco is not None
                and agora - self._ultima_verificacao_espaco < VERIFICA_ESPACO_A_CADA_S):
            return
        self._ultima_verificacao_espaco = agora
        try:
            limites = self._carregar_regras().get("limites_livre_gb", {})
        except Exception as erro:
            if not self._regras_falhando:
                self._aviso(f"armazenamento: regras.json inválido, alerta de espaço desligado -- {erro}")
                self._regras_falhando = True
            return
        if self._regras_falhando:
            self._aviso("armazenamento: regras.json voltou a ser lido")
            self._regras_falhando = False
        self._alerta.verificar(self._livres(), limites)
