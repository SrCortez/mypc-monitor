"""CLI do MyPC Monitor.

    python monitor.py coletar      # laco 24/7 (e' o que a tarefa agendada roda)
    python monitor.py interface    # abre a janela
"""

import argparse
import sys

# A tarefa agendada roda `pythonw.exe` (sem console) para nao abrir uma janela
# preta a cada logon. Mas sem console, o Windows nao da a este processo
# handles de stdout/stderr -- `sys.stdout` e `sys.stderr` ficam `None`, e
# `None.reconfigure(...)` derrubava o processo com AttributeError antes de
# qualquer log existir (o coletor "sumia" sem deixar rastro). So' reconfigurar
# quando o stream de fato existe; sem console, seguimos sem eles -- quem
# precisa avisar algo usa `mypc_monitor.log` (arquivo) ou testa
# `sys.stdout is not None` antes de escrever, nunca escreve direto.
if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr is not None:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _notificar_em_segundo_plano(texto, avisar, carregar_regras, avisar_telegram,
                                iniciar=None, ao_terminar=None):
    """Telegram fora da thread de amostragem: o `notificar.py` pode demorar
    ate' 60 s e o coletor nao pode perder ~12 amostras por isso. Devolve a
    thread (daemon) sem esperar; nada aqui lanca. `ao_terminar(falha)` recebe
    None se enviou ou o texto do erro -- sempre uma vez, desta thread: o
    AlertaEspaco so' grava 'avisado' depois do sucesso."""
    import threading

    def trabalho():
        falha = "o envio terminou sem resposta"
        try:
            try:
                script = (carregar_regras().get("notificar") or {}).get("script")
            except Exception as erro:
                falha = f"sem script de notificacao -- {erro}"
                avisar(f"armazenamento: {falha}")
                return
            if not script:
                # Notificacao externa e' opcional e vem desligada: o aviso
                # fica no log e conta como entregue.
                avisar(f"armazenamento: {texto}")
                falha = None
                return
            try:
                falha = avisar_telegram(script, texto)
            except Exception as erro:
                falha = f"{type(erro).__name__}: {erro}"
            if falha is not None:
                avisar(f"armazenamento: aviso no Telegram falhou -- {falha}")
        except Exception:
            pass
        finally:
            if ao_terminar is not None:
                try:
                    ao_terminar(falha)
                except Exception:
                    pass

    fio = (iniciar or threading.Thread)(target=trabalho, daemon=True)
    fio.start()
    return fio


# Banco indisponivel na subida (E: ainda nao montado no logon, `database is
# locked` durante a migracao de outro processo): tentar de novo a cada 10 s
# por ate 10 min antes de desistir. Sem isto, uma unica falha matava o coletor
# ate o PROXIMO LOGON -- dias de buraco, na maquina que fica ligada 24 h.
INTERVALO_BANCO_S = 10
ESPERA_BANCO_S = 600


def _dormir(segundos):
    import time

    time.sleep(segundos)


# Comeco da linha de log de quem desistiu. `cmd_coletar` le a ultima linha do
# log ao subir: se ela e' esta, o processo anterior ja desistiu e avisou.
MARCA_DESISTI = "desisti de abrir o banco"


def _abrir_banco_com_paciencia(abrir, caminho, avisar, ja_desistiu=False):
    """Devolve a conexao, ou `None` depois de `ESPERA_BANCO_S` sem conseguir.

    Avisa UMA vez na primeira falha (regra 3: um aviso a cada 10 s por 10 min
    seriam 60 linhas iguais), uma vez se conseguir depois, e uma ao desistir.

    Erro PERMANENTE (banco corrompido, sem permissao): o gatilho de repeticao
    da tarefa sobe um coletor novo a cada 5 min, e cada um desistiria de novo
    depois de 10 min -- duas linhas por ~15 min, para sempre. Com
    `ja_desistiu` (a ultima linha do log ja e' um "desisti"), o par
    "nao consegui"/"desisti" fica calado e so' o "abri o banco" (a transicao
    de volta) e' avisado. Nada novo e' persistido: o proprio log e' o estado.
    """
    tentativas = ESPERA_BANCO_S // INTERVALO_BANCO_S + 1
    for tentativa in range(1, tentativas + 1):
        try:
            conexao = abrir(caminho)
        except Exception as erro:
            if tentativa == 1 and not ja_desistiu:
                avisar(f"nao consegui abrir o banco -- {erro}; tentando de novo a cada "
                       f"{INTERVALO_BANCO_S} s por ate {ESPERA_BANCO_S // 60} min")
            if tentativa == tentativas:
                if not ja_desistiu:
                    avisar(f"{MARCA_DESISTI} depois de {tentativas} tentativas -- {erro}")
                return None
            _dormir(INTERVALO_BANCO_S)
            continue
        if tentativa > 1 or ja_desistiu:
            avisar(f"abri o banco depois de {tentativa} tentativas")
        return conexao
    return None


def _ultimo_aviso_foi_desistir(caminho_log, ultimas_linhas):
    try:
        linhas = ultimas_linhas(caminho_log, n=1)
    except Exception:
        return False
    return bool(linhas) and MARCA_DESISTI in linhas[-1]


def cmd_coletar(args):
    from mypc_monitor import banco, importar_srum, instancia
    from mypc_monitor import log as log_coletor
    from mypc_monitor.coletor import Coletor

    avisar_no_log = log_coletor.configurar(args.log)

    def avisar(mensagem):
        # Sem console (tarefa agendada via pythonw.exe), sys.stderr e' None e
        # print(..., file=None) cai no sys.stdout tambem None -> RuntimeError
        # "lost sys.stdout". O arquivo de log (avisar_no_log) e' o unico
        # aviso garantido nesse cenario; stderr e' so' o extra de quem roda
        # com console na mao.
        if sys.stderr is not None:
            print(f"AVISO: {mensagem}", file=sys.stderr)
        avisar_no_log(mensagem)

    # Instancia unica ANTES de tocar no banco: um segundo coletor gravaria
    # amostras em dobro. Sair com 0 (nao e' falha: o trabalho ja esta sendo
    # feito), para o reinicio por falha da tarefa nao insistir.
    try:
        trava = instancia.tomar()
    except Exception as erro:
        # Falha da trava nunca impede a coleta (regra 2): segue sem ela.
        avisar(f"nao consegui criar a trava de instancia unica -- {erro}")
        trava = True
    if trava is None:
        avisar("outro coletor ja esta rodando nesta sessao -- saindo")
        return 0
    try:
        conexao = _abrir_banco_com_paciencia(
            banco.abrir, args.db, avisar,
            ja_desistiu=_ultimo_aviso_foi_desistir(args.log, log_coletor.ultimas_linhas))
        if conexao is None:
            return 1
        return _coletar(args, conexao, avisar, importar_srum, Coletor)
    finally:
        if trava is not True:
            instancia.soltar(trava)


def _coletar(args, conexao, avisar, importar_srum, Coletor):
    try:
        import time as _time

        from mypc_monitor import local

        if not local.armazenamento_ligado():
            raise RuntimeError("armazenamento desligado no local.json")

        from mypc_monitor.armazenamento import agendador, espaco, executor, regras

        def notificar(texto, ao_terminar):
            _notificar_em_segundo_plano(texto, avisar, regras.carregar, espaco.avisar_telegram,
                                        ao_terminar=ao_terminar)

        armazenamento = agendador.AgendadorArmazenamento(
            conexao,
            lambda pedido: executor.lancar(pedido, args.db),
            espaco.AlertaEspaco(conexao, notificar),
            regras.carregar,
            lambda: {d: espaco.livre(r) for d, r in executor.discos_fixos().items()},
            _time.time(),
            avisar,
        )
    except Exception as erro:
        avisar(f"armazenamento: desligado -- {erro}")
        armazenamento = None
    try:
        Coletor(
            conexao, avisar=avisar,
            lancar_importacao_srum=lambda: importar_srum.lancar(args.db),
            armazenamento=armazenamento,
        ).rodar(intervalo_s=args.intervalo)
    except KeyboardInterrupt:
        return 0
    finally:
        conexao.close()
    return 0


def _identificar_na_barra_de_tarefas():
    """Sem isto o Windows agrupa a janela sob o `pythonw.exe` e a barra de
    tarefas mostra o icone do PYTHON, por mais que `setWindowIcon` esteja
    certo -- o agrupamento e' por AppUserModelID, nao pelo icone da janela.

    Precisa rodar ANTES de a QApplication existir. Nunca derruba a abertura
    da janela: fora do Windows a funcao nem existe.
    """
    try:
        import ctypes

        from mypc_monitor.atalhos import APP_ID  # o mesmo gravado nos atalhos

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def cmd_interface(_args, pedir=None, construir_janela=None, criar_aplicacao=None,
                  criar_servidor=None):
    """Abrir de novo traz a janela que ja esta aberta (spec 2026-10-23 §6): se
    uma dona respondeu, este processo sai com 0 sem criar `QApplication` nem
    janela, e sem escrever nada (sob `pythonw.exe`, `sys.stdout` e' None).

    Se ninguem respondeu no prazo, abre normalmente e tambem escuta. Com uma
    dona TRAVADA viva, isso nao a substitui: medido na revisao (8 de 8), todo
    pedido seguinte continua caindo na travada, entao cada nova abertura
    espera o prazo (3 s) e abre MAIS uma janela, e nenhuma delas e' trazida para a
    frente ate' a travada morrer. Aceito pelo spec ("se travar, uma nova
    abre"); o que se garante e' que o segundo processo nunca pendura.

    O servidor escuta ANTES de a `Janela` ser montada (ela leva segundos):
    uma segunda abertura nesse intervalo espera no pipe ate' o `exec()`, em
    vez de nao achar dona e abrir outra janela."""
    from mypc_monitor.gui import janela_unica

    _identificar_na_barra_de_tarefas()  # antes de qualquer QApplication
    if pedir is None:
        pedir = janela_unica.pedir_para_a_existente
    if pedir():
        return 0

    from PyQt6.QtWidgets import QApplication

    if construir_janela is None:
        from mypc_monitor.gui.janela import Janela as construir_janela
    if criar_aplicacao is None:
        def criar_aplicacao():
            return QApplication(sys.argv)
    if criar_servidor is None:
        criar_servidor = janela_unica.ServidorDaJanela

    aplicacao = criar_aplicacao()
    servidor = criar_servidor()  # escuta ja', sem janela ainda
    janela = construir_janela()
    servidor.janela = janela
    janela.show()
    codigo = aplicacao.exec()
    servidor.fechar()
    return codigo


def cmd_overlay(_args):
    """O overlay so' abre se a ultima escolha do dono foi "ligado" (chave
    Overlay da janela principal): a tarefa agendada continua disparando no
    logon, e e' aqui que ela vira nada quando o overlay esta desligado.
    Tambem nunca abre um segundo: o mutex do overlay barra."""
    from mypc_monitor import instancia
    from mypc_monitor.gui import overlay_controle, overlay_janela, overlay_preferencias

    if not overlay_preferencias.ligado():
        if sys.stdout is not None:
            print("overlay desligado -- ligue pela chave Overlay da janela principal")
        return 0
    try:
        trava = instancia.tomar(overlay_controle.NOME_MUTEX)
    except OSError:
        trava = True  # sem como saber: abre mesmo assim (regra 2)
    if trava is None:
        return 0  # outro overlay ja esta aberto

    from PyQt6.QtWidgets import QApplication

    from mypc_monitor.gui.overlay_modelo import ModeloOverlay, leitor_com_reabertura

    _identificar_na_barra_de_tarefas()
    aplicacao = QApplication.instance() or QApplication(sys.argv)
    aplicacao.setQuitOnLastWindowClosed(False)  # a bandeja e' o unico jeito de sair
    # Sem `banco.abrir()` aqui de proposito (F1/F3): o overlay e' um leitor
    # de verdade, nunca migra coluna nem cria arquivo -- `leitor_com_reabertura`
    # usa `banco.abrir_leitura` sob demanda e tenta de novo a cada tique se a
    # ultima tentativa falhou (E: nao pronto ainda, ou banco ainda nao criado
    # no primeiro logon).
    modelo = ModeloOverlay(ler_amostra=leitor_com_reabertura())
    janela = overlay_janela.JanelaOverlay(modelo=modelo)
    # A chave da janela principal desliga pedindo por este canal.
    servidor = overlay_controle.ServidorDoOverlay(janela.sair)
    janela.show()
    codigo = aplicacao.exec()
    servidor.fechar()
    if trava is not True:
        instancia.soltar(trava)
    return codigo


def cmd_setup(_args):
    from mypc_monitor import congelado, instalacao, local

    resultados = instalacao.registrar()
    linhas = [f"[{'ok' if ok else 'FALHOU'}] {nome} -- {detalhe}"
              for nome, ok, detalhe in resultados]
    for linha in linhas:
        print(linha)
    if not congelado.ativo():
        return 0
    # Chamado pelo instalador, sem console: o resultado fica num arquivo e o
    # codigo de saida diz se as tres tarefas foram criadas.
    try:
        pasta = local.pasta_dados()
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "setup.log").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    except Exception:
        pass
    criadas = {nome for nome, ok, _d in resultados if ok}
    return 0 if set(instalacao.NOMES_TAREFAS) <= criadas else 1


def cmd_instalar_lhm(_args):
    from mypc_monitor import lhm

    try:
        exe = lhm.instalar()
    except Exception as erro:
        print(f"[FALHOU] LibreHardwareMonitor -- {erro}")
        return 1
    print(f"[ok] LibreHardwareMonitor {lhm.VERSAO} em {exe} (servidor web na porta {lhm.PORTA})")
    return 0


def cmd_desinstalar(_args):
    from mypc_monitor import instalacao, local

    for nome, ok, detalhe in instalacao.desinstalar(
            parar=lambda n: instalacao._executar(["schtasks", "/End", "/TN", n])):
        print(f"[{'ok' if ok else 'FALHOU'}] {nome} -- {detalhe}")
    print(f"Os dados continuam em {local.pasta_dados()} -- apague a pasta se nao quiser mais.")
    return 0


def cmd_diagnostico(args):
    from mypc_monitor import instalacao

    itens = instalacao.diagnosticar(caminho_db=args.db, caminho_log=args.log)
    if sys.stdout is not None:
        for item, ok, detalhe in itens:
            print(f"[{'ok' if ok else 'FALHOU'}] {item} -- {detalhe}")
    # Codigo de saida != 0 com qualquer item falho: permite checar de fora
    # (um agendamento, um script) sem ler o texto.
    return 0 if all(ok for _item, ok, _detalhe in itens) else 1


def cmd_importar_srum(args):
    from mypc_monitor import banco, importar_srum

    conexao = banco.abrir(args.db)
    try:
        resultado = importar_srum.importar(conexao)
    finally:
        conexao.close()
    # Disparado pelo coletor via pythonw: sem console, `sys.stdout` e' None.
    if sys.stdout is not None:
        print(resultado)
    return 0 if resultado["estado"] == "ok" else 1


def cmd_varrer_discos(args):
    import time

    from mypc_monitor import banco
    from mypc_monitor.armazenamento import executor, historico

    try:
        resultado = executor.executar(args.pedido, caminho_db=args.db)
    except Exception as e:
        # Uma queda antes de o executor marcar o pedido deixaria o botao bloqueado
        # por 1 h (VARREDURA_MORTA_S): registra o erro para liberar a fila.
        try:
            conexao = banco.abrir(args.db)
            try:
                historico.marcar(conexao, args.pedido, "com_erro", time.time(),
                                 erro=f"{type(e).__name__}: {e}")
            finally:
                conexao.close()
        except Exception:
            pass
        if sys.stdout is not None:
            print(f"varrer-discos falhou: {type(e).__name__}: {e}")
        return 1
    if sys.stdout is not None:
        for disco, estado in resultado.items():
            print(f"{disco} {estado}")
    return 0 if all(e == "ok" for e in resultado.values()) else 1


def cmd_tipos(args):
    """Espaco por tipo de arquivo, a partir das fotos da ultima varredura."""
    from mypc_monitor.armazenamento import tipos

    dados = tipos.relatorio(args.fotos)
    if not dados["discos"]:
        print("nenhuma foto com tipos -- rode uma varredura (aba Armazenamento > Varrer agora)")
        return 1
    for nome, por_tipo in [("Todos os discos", dados["total"])] + sorted(dados["discos"].items()):
        print(nome)
        for t, b, n, f in tipos.linhas(por_tipo):
            if n:
                print(f"  {tipos.ROTULOS[t]:<30} {tipos.texto_bytes(b):>10}  {f * 100:5.1f}%  {n} arquivos")
    if args.html:
        print(f"HTML: {tipos.exportar_html(dados, args.html)}")
    return 0


def cmd_picos(args):
    import time

    from mypc_monitor import banco, picos

    try:
        conexao = banco.abrir_leitura(args.db)
    except Exception as erro:
        if sys.stderr is not None:
            print(f"nao consegui abrir o banco -- {erro}", file=sys.stderr)
        return 1
    try:
        agora = time.time()
        lista = banco.ler_picos(conexao, agora - args.horas * 3600, agora)
    except Exception as erro:
        if sys.stderr is not None:
            print(f"nao consegui ler os picos -- {erro}", file=sys.stderr)
        return 1
    finally:
        conexao.close()
    if sys.stdout is not None:
        print(picos.formatar(lista, args.horas))
    return 0


def main(argv=None):
    from mypc_monitor import congelado
    from mypc_monitor.versao import VERSAO

    if argv is None:
        argv = sys.argv[1:]
    if not argv and congelado.ativo():
        argv = ["interface"]  # duplo clique no `.exe` abre a janela
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"MyPC Monitor {VERSAO}")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_coletar = sub.add_parser("coletar", help="laco de coleta 24/7")
    p_coletar.add_argument("--intervalo", type=float, default=5.0)
    p_coletar.add_argument("--db", default=None)
    p_coletar.add_argument("--log", default=None)
    p_coletar.set_defaults(func=cmd_coletar)

    p_interface = sub.add_parser("interface", help="abre a janela")
    p_interface.set_defaults(func=cmd_interface)

    p_overlay = sub.add_parser("overlay", help="abre so' o overlay de hardware")
    p_overlay.set_defaults(func=cmd_overlay)

    p_setup = sub.add_parser("setup", help="registra as tarefas agendadas")
    p_setup.set_defaults(func=cmd_setup)

    p_diagnostico = sub.add_parser("diagnostico", help="por que nao tem dado?")
    p_diagnostico.add_argument("--db", default=None)
    p_diagnostico.add_argument("--log", default=None)
    p_diagnostico.set_defaults(func=cmd_diagnostico)

    p_srum = sub.add_parser("importar-srum", help="importa o SRUM (exige admin)")
    p_srum.add_argument("--db", default=None)
    p_srum.set_defaults(func=cmd_importar_srum)

    p_varrer = sub.add_parser("varrer-discos", help="varre os discos de um pedido da aba Armazenamento")
    p_varrer.add_argument("--pedido", type=int, required=True)
    p_varrer.add_argument("--db", default=None)
    p_varrer.set_defaults(func=cmd_varrer_discos)

    p_lhm = sub.add_parser("instalar-lhm", help="baixa e configura o LibreHardwareMonitor (sensores)")
    p_lhm.set_defaults(func=cmd_instalar_lhm)

    p_desinstalar = sub.add_parser("desinstalar", help="remove as tarefas agendadas (exige admin; mantem os dados)")
    p_desinstalar.set_defaults(func=cmd_desinstalar)

    p_tipos = sub.add_parser("tipos", help="espaco por tipo de arquivo (videos, musicas, ISO...)")
    p_tipos.add_argument("--html", default=None, help="exporta tambem para este arquivo HTML")
    p_tipos.add_argument("--fotos", default=None, help="pasta das fotos (padrao: a da pasta de dados)")
    p_tipos.set_defaults(func=cmd_tipos)

    p_picos = sub.add_parser("picos", help="lista as fotos de pico de CPU e temperatura")
    p_picos.add_argument("--horas", type=float, default=24)
    p_picos.add_argument("--db", default=None)
    p_picos.set_defaults(func=cmd_picos)

    args = parser.parse_args(argv)
    return args.func(args)


def _console_de_quem_chamou():
    """O `.exe` e' sem console. Chamado de um terminal com `diagnostico` e
    afins, escreve no console de quem chamou; saida redirecionada ja funciona."""
    if not getattr(sys, "frozen", False) or sys.stdout is not None:
        return
    if len(sys.argv) < 2 or sys.argv[1] in ("interface", "overlay", "coletar"):
        return
    try:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            sys.stderr = sys.stdout
    except Exception:
        pass


if __name__ == "__main__":
    _console_de_quem_chamou()
    sys.exit(main())
