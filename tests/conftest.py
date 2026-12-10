"""Isolamento do `Coletor` nos testes (auditoria 5-instalacao, M3).

Sem isto, todo `Coletor(conexao, ...)` que nao injetava uma das fontes lia a
maquina de verdade: o Event Log (lento, e depende do que a maquina fez), os
contadores PDH, a janela em primeiro plano, o `GetLastInputInfo`, o servidor do
LibreHardwareMonitor. O resultado era teste lento e que dependia de quem
estava na frente da tela. Antes: 79 testes montavam um `Coletor` e 64 deles
deixavam o leitor de foco real, 32 o de processos real, 29 o de ocioso, 27 o
Event Log, 4 os sensores, 3 a maquina.

`coletor_isolado` e' autouse: troca os PADROES do modulo `coletor` por fontes
inertes. Quem passa a fonte explicita (o caso normal destes testes) nao
percebe nada; quem esquece recebe "nada lido" em vez de dado da maquina.
"""

import os

# A paleta e' escolhida no import de `estilo`, pelo tema do Windows. Os testes
# usam sempre a escura, para nao depender de como a maquina esta configurada.
os.environ["MYPC_TEMA"] = "escuro"

import pytest  # noqa: E402

from mypc_monitor import coletor


class MaquinaInerte:
    def ler(self):
        return {}


class ProcessosInertes:
    ultimo_erro = None
    ultima_soma_cpu = None

    def ler(self, n=2):
        return {"cpu": [], "memoria": [], "gpu": []}

    def maiores_instancias(self, n):
        return []

    def fechar(self):
        pass


class FocoInerte:
    def ler(self):
        return None


def _fontes_inertes():
    return {
        "ler_sensores": lambda _url=None: (None, "isolado nos testes"),
        "leitor_maquina": MaquinaInerte(),
        "ler_eventos": lambda desde=None: [],
        "ler_ocioso": lambda: None,
        "leitor_processos": ProcessosInertes(),
        "leitor_foco": FocoInerte(),
    }


@pytest.fixture(autouse=True)
def sem_local_json(monkeypatch, tmp_path_factory):
    """A suite ve o PC principal (tudo ligado) mesmo numa maquina com
    `local.json`: so' os testes que querem o arquivo o escrevem."""
    from mypc_monitor import local

    monkeypatch.setattr(local, "ARQUIVO", tmp_path_factory.getbasetemp() / "sem-local.json")


@pytest.fixture(autouse=True)
def coletor_isolado(monkeypatch):
    """Todo `Coletor` construido num teste recebe fontes inertes no lugar das
    que o teste nao injetou. Troca so' o construtor do `Coletor`: os testes dos
    proprios modulos (`eventos`, `ocioso`, `sensores`...) continuam vendo o
    codigo real."""
    original = coletor.Coletor.__init__

    def init(self, conexao, *posicionais, **nomeados):
        assert not posicionais, "Coletor nos testes: passe as fontes por nome"
        for nome, inerte in _fontes_inertes().items():
            if nomeados.get(nome) is None:
                nomeados[nome] = inerte
        original(self, conexao, **nomeados)

    monkeypatch.setattr(coletor.Coletor, "__init__", init)


# Uma QApplication so' para a sessao inteira. Cada modulo de teste de GUI cria a
# sua num fixture de escopo `module` e larga a unica referencia Python ao fim
# dele; o PyQt entao DESTROI a QApplication, e criar outra depois, no mesmo
# processo, derruba tudo com "access violation" (medido em 23/10/2026: a suite
# inteira num processo so' morria em tests/test_estilo.py:15, dependendo de quais
# modulos eram coletados — nao ha um arquivo culpado). Criada aqui, na importacao
# do conftest, e presa numa global, ela nunca e' destruida; os fixtures dos
# modulos (`QApplication.instance() or QApplication([])`) passam a reaproveita-la.
try:
    from PyQt6.QtWidgets import QApplication

    _APP_DA_SESSAO = QApplication.instance() or QApplication([])
except ImportError:
    _APP_DA_SESSAO = None
