import pytest

from mypc_monitor import banco
from mypc_monitor.armazenamento import executor, foto, historico

MB = 1024 * 1024
BASE = 1_000_000_020.0


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


class Uso:
    def __init__(self, total, used, free):
        self.total, self.used, self.free = total, used, free


@pytest.fixture
def ambiente(tmp_path):
    disco = tmp_path / "disco"
    escrever(disco / "grande" / "a.mp4", 150 * MB)
    escrever(disco / "b.txt", 10)
    db = tmp_path / "m.db"
    fotos = tmp_path / "fotos"
    con = banco.abrir(db)
    pid = historico.pedir(con, BASE, "botao")
    return {"disco": disco, "db": db, "fotos": fotos, "con": con, "pid": pid}


def rodar(amb, discos, varrer=None):
    kwargs = {}
    if varrer is not None:
        kwargs["varrer"] = varrer
    return executor.executar(amb["pid"], caminho_db=amb["db"], diretorio_fotos=amb["fotos"],
                             discos=discos, uso=lambda _r: Uso(1000 * MB, 600 * MB, 400 * MB),
                             relogio=lambda: BASE + 10, **kwargs)


def test_varre_grava_foto_e_historico(ambiente):
    r = rodar(ambiente, {"T:": str(ambiente["disco"])})
    assert r == {"T:": "ok"}
    con = foto.abrir(foto.caminho_foto("T:", ambiente["fotos"]))
    assert foto.ler_meta(con)["total_arquivos"] == 2
    dia = historico.ler_dia(ambiente["con"], "T:", historico.dia_de(BASE + 10))
    assert dia["livre"] == 400 * MB
    assert dia["categorias"]["videos"] == 150 * MB
    assert any(c.endswith("\\grande") for c in dia["pastas"])
    assert historico.ultimo_pedido(ambiente["con"])["estado"] == "concluido"
    assert historico.ler_progresso(ambiente["con"])["T:"]["estado"] == "concluido"


def test_um_disco_que_falha_nao_impede_os_outros(ambiente):
    def varrer(raiz, **kwargs):
        if raiz.startswith("Z"):
            raise OSError("disco sumiu")
        from mypc_monitor.armazenamento import varredura
        return varredura.varrer(raiz, **kwargs)

    r = rodar(ambiente, {"T:": str(ambiente["disco"]), "Z:": "Z:\\"}, varrer=varrer)
    assert r["T:"] == "ok"
    assert "disco sumiu" in r["Z:"]
    pedido = historico.ultimo_pedido(ambiente["con"])
    assert pedido["estado"] == "com_erro"
    assert "Z:" in pedido["erro"]
    assert historico.ler_progresso(ambiente["con"])["Z:"]["estado"] == "erro"


def test_pedido_de_um_disco_so(ambiente):
    con = ambiente["con"]
    pid = historico.pedir(con, BASE, "botao", disco="T:")
    r = executor.executar(pid, caminho_db=ambiente["db"], diretorio_fotos=ambiente["fotos"],
                          discos={"T:": str(ambiente["disco"]), "Z:": "Z:\\"},
                          uso=lambda _r: Uso(1, 1, 0), relogio=lambda: BASE)
    assert list(r) == ["T:"]


def test_discos_fixos_desta_maquina_inclui_o_c():
    assert executor.discos_fixos()["C:"] == "C:\\"


def test_lancar_monta_o_comando_sem_janela():
    chamadas = []
    executor.lancar(7, caminho_db="X:\\m.db", popen=lambda cmd, **k: chamadas.append((cmd, k)))
    comando, kwargs = chamadas[0]
    assert comando[-5:] == ["varrer-discos", "--pedido", "7", "--db", "X:\\m.db"]
    assert kwargs["stdout"] is not None


def test_pedido_de_disco_ausente_vira_com_erro(ambiente):
    """Antes: zero tarefas, zero erros, e o pedido saia 'concluido'."""
    con = ambiente["con"]
    pid = historico.pedir(con, BASE, "botao", disco="Z:")
    resultado = executor.executar(pid, caminho_db=ambiente["db"], diretorio_fotos=ambiente["fotos"],
                                  discos={"T:": str(ambiente["disco"])},
                                  uso=lambda _r: Uso(1000 * MB, 600 * MB, 400 * MB),
                                  relogio=lambda: BASE + 10)
    assert resultado == {}
    pedido = historico.ultimo_pedido(con)
    assert pedido["estado"] == "com_erro"
    assert "Z:" in pedido["erro"] and "não encontrado" in pedido["erro"]
