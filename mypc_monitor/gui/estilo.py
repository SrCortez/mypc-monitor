"""Paleta e folha de estilo da janela.

O visual foi desenhado em tema ESCURO e aprovado em mockup antes da
implementacao. Sem aplicar a folha, o Qt usa o tema claro do Windows e as
duas coisas se misturam: grafico de fundo preto num painel branco, numero
central claro ilegivel sobre branco, arco escuro pesado sobre fundo claro.
"""

import pyqtgraph as pg

import os

# Visual Cockpit, escolhido pelo dono em 09/12/2026 a partir de maquetes
# com dados reais (docs/redesenho/maquetes/). Dois temas, os mesmos da
# maquete; vale o do Windows ("Modo de aplicativo" claro ou escuro).
TEMAS = {
    "escuro": {
        "FUNDO": "#16181d", "FUNDO_MENU": "#1d2027", "FUNDO_CARTAO": "#22262e",
        "BORDA": "#2f3540", "TEXTO": "#e8eaee", "TEXTO_FRACO": "#9aa3ae",
        "AVISO": "#f0b429", "ACENTO": "#4cc2ff",
        # Paleta unica: a mesma cor por peca em todo grafico, cartao e legenda.
        # "ligado" das Sessoes: o azul da CPU a 35% sobre o cartao, opaco.
        "SERIES": {"cpu": "#3b8eea", "gpu": "#e5a50a", "memoria": "#9a6cf0",
                   "vram": "#2fb67c", "alerta": "#e5534b", "neutro": "#7b8794",
                   "ligado": "#2b4a70"},
    },
    "claro": {
        "FUNDO": "#f3f3f3", "FUNDO_MENU": "#ebedf0", "FUNDO_CARTAO": "#ffffff",
        "BORDA": "#e1e3e6", "TEXTO": "#1b1d21", "TEXTO_FRACO": "#5d6570",
        "AVISO": "#b77d00", "ACENTO": "#0067c0",
        "SERIES": {"cpu": "#1f6fd1", "gpu": "#b77d00", "memoria": "#7a4bd6",
                   "vram": "#178a5b", "alerta": "#c83a33", "neutro": "#7b8794",
                   "ligado": "#b1cdef"},
    },
}


def tema_do_sistema(ler_registro=None):
    """'claro' ou 'escuro'. MYPC_TEMA manda (testes e provas); depois o
    AppsUseLightTheme do Windows. Sem leitura, escuro (o visual de antes)."""
    pedido = os.environ.get("MYPC_TEMA")
    if pedido in TEMAS:
        return pedido
    try:
        if ler_registro is None:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as chave:
                valor = winreg.QueryValueEx(chave, "AppsUseLightTheme")[0]
        else:
            valor = ler_registro()
    except Exception:
        return "escuro"
    return "claro" if valor == 1 else "escuro"


TEMA = tema_do_sistema()
_P = TEMAS[TEMA]
FUNDO = _P["FUNDO"]
FUNDO_MENU = _P["FUNDO_MENU"]
FUNDO_CARTAO = _P["FUNDO_CARTAO"]
BORDA = _P["BORDA"]
TEXTO = _P["TEXTO"]
TEXTO_FRACO = _P["TEXTO_FRACO"]
AVISO = _P["AVISO"]
ACENTO = _P["ACENTO"]
SERIES = dict(_P["SERIES"])

FONTE = '"Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"'
# Numeros na Segoe UI Variable Display, como na maquete.
FONTE_NUMEROS = '"Segoe UI Variable Display", "Segoe UI Variable", "Segoe UI"'

FOLHA = f"""
QWidget {{ background: {FUNDO}; color: {TEXTO}; font-family: {FONTE}; }}
QFrame#menu {{ background: {FUNDO_MENU}; border-right: 1px solid {BORDA}; }}
QFrame#menu QWidget {{ background: transparent; }}
QLabel#marca {{ font-weight: 600; font-size: 13px; }}
QPushButton#itemMenu {{ text-align: left; padding: 9px 10px; border: none; border-radius: 6px;
                        color: {TEXTO_FRACO}; background: transparent; font-size: 13px; }}
QPushButton#itemMenu:hover {{ background: {FUNDO_CARTAO}; }}
QPushButton#itemMenu:checked {{ background: {FUNDO_CARTAO}; color: {TEXTO};
                                border-left: 3px solid {ACENTO}; }}
QPushButton#pilula {{ background: transparent; color: {TEXTO_FRACO}; border: 1px solid {BORDA};
                      border-radius: 12px; padding: 4px 14px; }}
QPushButton#pilula:hover {{ color: {TEXTO}; }}
QPushButton#pilula:checked {{ background: {ACENTO}; color: {FUNDO}; border-color: {ACENTO}; }}
QLabel#secao {{ color: {TEXTO}; font-size: 12px; font-weight: 600; letter-spacing: 1px; }}
QLabel#tituloPagina {{ font-size: 17px; font-weight: 600; letter-spacing: 2px; }}
QLabel#subtituloPagina {{ color: {TEXTO_FRACO}; font-size: 12px; }}
QPushButton#alfinete {{ border: none; border-radius: 4px; background: transparent; }}
QPushButton#alfinete:hover {{ background: {FUNDO_CARTAO}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {TEXTO_FRACO}; padding: 5px 14px;
                margin-right: 6px; border: 1px solid {BORDA}; border-radius: 12px; }}
QTabBar::tab:hover {{ color: {TEXTO}; }}
QTabBar::tab:selected {{ background: {ACENTO}; color: {FUNDO}; border-color: {ACENTO}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0; }}
QScrollBar::handle {{ background: {BORDA}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {TEXTO_FRACO}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QPushButton {{ background: {FUNDO_CARTAO}; border: 1px solid {BORDA}; border-radius: 4px;
               padding: 5px 12px; }}
QPushButton:hover {{ border-color: {TEXTO_FRACO}; }}
QComboBox {{ background: {FUNDO_CARTAO}; border: 1px solid {BORDA};
             border-radius: 6px; padding: 4px 10px; }}
QComboBox QAbstractItemView {{ background: {FUNDO_CARTAO};
                               selection-background-color: {BORDA}; }}
QTableView {{ background: {FUNDO}; alternate-background-color: {FUNDO_CARTAO};
              border: none; selection-background-color: {BORDA}; selection-color: {TEXTO}; }}
QTableView::item {{ border-bottom: 1px solid {BORDA}; padding: 2px 4px; }}
QHeaderView::section {{ background: {FUNDO_CARTAO}; color: {TEXTO_FRACO};
                        border: none; border-bottom: 1px solid {BORDA}; padding: 4px 8px; }}
QWidget#cartao {{ background: {FUNDO_CARTAO}; border-radius: 4px; }}
QWidget#coluna {{ background: {FUNDO_CARTAO}; border-radius: 4px; }}
QLabel {{ background: transparent; }}
QLabel#titulo {{ color: {TEXTO_FRACO}; font-size: 10px; font-weight: 600; letter-spacing: 1px; }}
QLabel#valor {{ font-family: {FONTE_NUMEROS}; font-size: 30px; font-weight: 600; }}
QLabel#valorMedio {{ font-family: {FONTE_NUMEROS}; font-size: 22px; font-weight: 600; }}
QLabel#dica {{ background: {FUNDO_CARTAO}; color: {TEXTO}; border: 1px solid {BORDA};
              border-radius: 6px; padding: 6px 9px; font-size: 12px; }}
QLabel#detalhe {{ color: {TEXTO_FRACO}; font-size: 11px; }}
QLabel#cabecalho {{ color: {TEXTO_FRACO}; font-size: 9px; font-weight: 600; letter-spacing: 1px; }}
QLabel#aviso {{ color: {AVISO}; font-size: 11px; }}
QLabel#faixa {{ color: {TEXTO_FRACO}; font-size: 13px; }}
"""


def aplicar(janela):
    """Aplica a folha e configura o pyqtgraph.

    A configuracao do pyqtgraph e' GLOBAL e lida na CONSTRUCAO de cada
    PlotWidget -- por isso `aplicar` roda antes de a janela montar os
    widgets filhos, senao os graficos ja nascem com o fundo preto padrao.
    """
    pg.setConfigOption("background", FUNDO_CARTAO)
    pg.setConfigOption("foreground", TEXTO_FRACO)
    pg.setConfigOptions(antialias=True)
    janela.setStyleSheet(FOLHA)
