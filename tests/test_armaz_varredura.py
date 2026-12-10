import os
import subprocess

import pytest

from mypc_monitor.armazenamento import varredura

MB = 1024 * 1024


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


@pytest.fixture
def arvore(tmp_path):
    raiz = tmp_path / "disco"
    escrever(raiz / "a" / "grande.mp4", 3 * MB)
    escrever(raiz / "a" / "pequeno.txt", 100)
    escrever(raiz / "a" / "b" / "foto.jpg", 2 * MB)
    escrever(raiz / "a" / "b" / "nota.md", 50)
    escrever(raiz / "solto.bin", 10)
    os.utime(raiz / "a" / "pequeno.txt", (1_000_000_000, 1_000_000_000))
    os.utime(raiz / "a" / "grande.mp4", (1_500_000_000, 1_500_000_000))
    os.utime(raiz / "a" / "b" / "foto.jpg", (1_200_000_000, 1_200_000_000))
    os.utime(raiz / "a" / "b" / "nota.md", (1_100_000_000, 1_100_000_000))
    return raiz


def por_nome(resultado):
    return {p["nome"]: p for p in resultado.pastas}


def test_tamanhos_recursivos_conferidos_por_fora(arvore):
    r = varredura.varrer(str(arvore))
    esperado = sum(os.path.getsize(os.path.join(d, f))
                   for d, _, fs in os.walk(arvore) for f in fs)
    assert r.pastas[0]["bytes"] == esperado
    assert r.pastas[0]["arquivos"] == 5
    assert r.total_arquivos == 5
    p = por_nome(r)
    assert p["a"]["bytes"] == 3 * MB + 100 + 2 * MB + 50
    assert p["b"]["bytes"] == 2 * MB + 50
    assert p["a"]["pastas_filhas"] == 1


def test_so_arquivos_grandes_individualmente(arvore):
    r = varredura.varrer(str(arvore))
    nomes = sorted(a[1] for a in r.arquivos)
    assert nomes == ["foto.jpg", "grande.mp4"]
    p = por_nome(r)
    assert p["a"]["pequenos_n"] == 1
    assert p["a"]["pequenos_bytes"] == 100
    assert p["a"]["pequenos_modificado"] == pytest.approx(1_000_000_000)


def test_modificado_max_e_recursivo(arvore):
    r = varredura.varrer(str(arvore))
    p = por_nome(r)
    assert p["b"]["modificado_max"] == pytest.approx(1_200_000_000)
    assert p["a"]["modificado_max"] == pytest.approx(1_500_000_000)


def test_pasta_vazia_tem_idade_ausente(tmp_path):
    (tmp_path / "vazia").mkdir()
    r = varredura.varrer(str(tmp_path))
    vazia = por_nome(r)["vazia"]
    assert vazia["modificado_max"] is None
    assert vazia["pequenos_modificado"] is None
    assert vazia["bytes"] == 0


def test_categorias_contam_todos_os_arquivos(arvore):
    r = varredura.varrer(str(arvore))
    assert r.categorias["videos"] == [3 * MB, 1]
    assert r.categorias["imagens"] == [2 * MB, 1]
    assert r.categorias["documentos"] == [150, 2]
    assert r.categorias["outros"] == [10, 1]


def test_filho_tem_id_maior_que_o_pai(arvore):
    r = varredura.varrer(str(arvore))
    for p in r.pastas[1:]:
        assert p["pai"] < p["id"]
    assert [p["id"] for p in r.pastas] == list(range(len(r.pastas)))
    assert r.pastas[0]["pai"] is None


def test_junction_real_nao_e_contada_duas_vezes(arvore):
    alvo = arvore / "a"
    link = arvore / "atalho"
    feito = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(alvo)],
                           capture_output=True)
    assert feito.returncode == 0, feito.stderr
    r = varredura.varrer(str(arvore))
    assert r.pulados_reparse == 1
    assert "atalho" not in por_nome(r)
    assert r.pastas[0]["arquivos"] == 5


def test_pasta_sem_permissao_e_contada_e_a_varredura_segue(arvore):
    bloqueada = arvore / "bloqueada"
    escrever(bloqueada / "x.bin", 10)
    negar = subprocess.run(["icacls", str(bloqueada), "/deny", "*S-1-1-0:(RD)"],
                           capture_output=True)
    assert negar.returncode == 0, negar.stderr
    try:
        r = varredura.varrer(str(arvore))
    finally:
        limpar = subprocess.run(["icacls", str(bloqueada), "/remove:d", "*S-1-1-0"],
                                capture_output=True)
    assert limpar.returncode == 0, limpar.stderr
    assert r.sem_permissao == 1
    assert r.pastas[0]["arquivos"] == 5


def test_progresso_chamado_no_fim(arvore):
    vistos = []
    varredura.varrer(str(arvore), ao_progredir=vistos.append, a_cada=2)
    assert vistos[-1] == 5
    assert vistos[0] == 2


def test_raiz_de_disco_vira_nome_sem_barra(tmp_path):
    r = varredura.varrer(str(tmp_path) + "\\")
    assert not r.pastas[0]["nome"].endswith("\\")


def test_erro_ao_iterar_a_pasta_conta_e_a_varredura_segue(tmp_path, monkeypatch):
    raiz = tmp_path / "disco"
    escrever(raiz / "a" / "x.bin", 2 * MB)
    escrever(raiz / "b" / "y.bin", 3 * MB)
    real = os.scandir

    class EntradaFalsa:
        name = "lido.bin"

        def __init__(self, caminho):
            self.path = os.path.join(caminho, self.name)

        def is_symlink(self):
            return False

        def is_junction(self):
            return False

        def stat(self, follow_symlinks=True):
            return os.stat_result((0o100644, 0, 0, 1, 0, 0, 4 * MB, 0, 1_000_000_000, 0))

    class IteradorQueFalha:
        def __init__(self, caminho):
            self._entrada = EntradaFalsa(caminho)
            self._deu = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __iter__(self):
            return self

        def __next__(self):
            if not self._deu:
                self._deu = True
                return self._entrada
            raise OSError("FindNextFile falhou")

    def scandir_falso(caminho):
        if os.path.basename(str(caminho).rstrip(chr(92) + "/")) == "a":
            return IteradorQueFalha(str(caminho))
        return real(caminho)

    monkeypatch.setattr(varredura.os, "scandir", scandir_falso)
    r = varredura.varrer(str(raiz))
    assert r.sem_permissao == 1
    assert r.total_arquivos == 2
    assert r.pastas[0]["bytes"] == 4 * MB + 3 * MB


# ---- hardlinks, placeholders de nuvem e "sumiu" (auditoria 4, I1, I3, M3) ----

def test_hardlink_real_conta_o_espaco_uma_vez_so(tmp_path):
    """Reproduz o exp1.py da auditoria: 2 MB com 3 nomes + 3 MB = 5 MB fisicos
    (antes: 9 MB, e o Y: somava mais que o proprio disco)."""
    raiz = tmp_path / "disco"
    escrever(raiz / "a" / "f1.bin", 2 * MB)
    (raiz / "a" / "b").mkdir()
    os.link(raiz / "a" / "f1.bin", raiz / "a" / "b" / "f1-link.bin")
    os.link(raiz / "a" / "f1.bin", raiz / "f1-link2.bin")
    escrever(raiz / "c" / "profundo.bin", 3 * MB)
    r = varredura.varrer(str(raiz))
    assert r.pastas[0]["bytes"] == 5 * MB
    assert r.pastas[0]["arquivos"] == 4
    assert r.total_arquivos == 4
    assert r.hardlink_arquivos == 2
    assert r.hardlink_bytes == 4 * MB
    assert r.categorias["outros"] == [5 * MB, 4]
    # Cada nome continua listado com o tamanho do arquivo e o nlink, para a
    # regra de limpeza e as duplicatas saberem que apagar um nao libera nada.
    linhas = {a[1]: a for a in r.arquivos}
    assert sorted(linhas) == ["f1-link.bin", "f1-link2.bin", "f1.bin", "profundo.bin"]
    assert [linhas[n][2] for n in ("f1.bin", "f1-link.bin", "f1-link2.bin")] == [2 * MB] * 3
    assert [linhas[n][5] for n in ("f1.bin", "f1-link.bin", "f1-link2.bin")] == [3, 3, 3]
    assert linhas["profundo.bin"][5] == 1


class _EntradaComAtributos:
    """DirEntry real com `st_file_attributes` trocado: nao da para criar um
    placeholder de verdade do OneDrive num teste."""

    def __init__(self, real, atributos):
        self._real = real
        self._atributos = atributos
        self.name = real.name
        self.path = real.path

    def is_symlink(self):
        return self._real.is_symlink()

    def is_junction(self):
        return self._real.is_junction()

    def stat(self, follow_symlinks=True):
        s = self._real.stat(follow_symlinks=follow_symlinks)

        class Info:
            pass

        info = Info()
        for campo in ("st_mode", "st_size", "st_mtime", "st_dev", "st_ino", "st_nlink"):
            setattr(info, campo, getattr(s, campo))
        info.st_file_attributes = self._atributos
        return info


def _scandir_com_nuvem(nomes_nuvem, atributo):
    real = os.scandir

    class Iterador:
        def __init__(self, caminho):
            self._it = real(caminho)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._it.close()
            return False

        def __iter__(self):
            for e in self._it:
                yield _EntradaComAtributos(e, atributo if e.name in nomes_nuvem else 0x20)

    return Iterador


@pytest.mark.parametrize("atributo", [0x400000, 0x40000, 0x1000, 0x400000 | 0x20])
def test_placeholder_de_nuvem_nao_soma_no_disco(tmp_path, monkeypatch, atributo):
    raiz = tmp_path / "disco"
    escrever(raiz / "OneDrive" / "video.mp4", 5 * MB)
    escrever(raiz / "OneDrive" / "nota.txt", 300)
    escrever(raiz / "local.mp4", 2 * MB)
    monkeypatch.setattr(varredura.os, "scandir", _scandir_com_nuvem({"video.mp4", "nota.txt"}, atributo))
    r = varredura.varrer(str(raiz))
    assert r.pastas[0]["bytes"] == 2 * MB
    assert por_nome(r)["OneDrive"]["bytes"] == 0
    assert por_nome(r)["OneDrive"]["pequenos_bytes"] == 0
    assert r.nuvem_bytes == 5 * MB + 300
    assert r.nuvem_arquivos == 2
    assert r.categorias["videos"] == [2 * MB, 2]
    linhas = {a[1]: a for a in r.arquivos}
    assert linhas["video.mp4"][2] == 5 * MB
    assert linhas["video.mp4"][6] == 1
    assert linhas["local.mp4"][6] == 0


def test_placeholder_de_nuvem_nao_e_aberto_para_ler_o_nlink(tmp_path, monkeypatch):
    """os.stat abre o arquivo; num placeholder isso nao deve acontecer."""
    raiz = tmp_path / "disco"
    escrever(raiz / "video.mp4", 5 * MB)
    monkeypatch.setattr(varredura.os, "scandir", _scandir_com_nuvem({"video.mp4"}, 0x400000))
    abertos = []
    real_stat = os.stat

    def stat_espiao(caminho, *a, **k):
        abertos.append(str(caminho))
        return real_stat(caminho, *a, **k)

    monkeypatch.setattr(varredura, "_stat_completo", stat_espiao)
    r = varredura.varrer(str(raiz))
    assert not any(c.endswith("video.mp4") for c in abertos)
    assert r.arquivos[0][5] is None


def test_arquivo_que_sumiu_nao_e_contado_como_sem_permissao(tmp_path, monkeypatch):
    raiz = tmp_path / "disco"
    escrever(raiz / "fica.bin", 2 * MB)
    escrever(raiz / "some.tmp", 10)
    real = os.scandir

    class Some:
        name = "some.tmp"

        def __init__(self, caminho):
            self.path = os.path.join(caminho, self.name)

        def is_symlink(self):
            return False

        def is_junction(self):
            return False

        def stat(self, follow_symlinks=True):
            raise FileNotFoundError(2, "sumiu", self.path)

    class Pasta:
        name = "pasta-que-sumiu"

        def __init__(self, caminho):
            self.path = os.path.join(caminho, self.name)

        def is_symlink(self):
            return False

        def is_junction(self):
            return False

        def stat(self, follow_symlinks=True):
            return os.stat_result((0o040777, 0, 0, 1, 0, 0, 0, 0, 1_000_000_000, 0))

    class Iterador:
        def __init__(self, caminho):
            self._caminho = caminho
            self._it = real(caminho)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._it.close()
            return False

        def __iter__(self):
            for e in self._it:
                if e.name == "some.tmp":
                    yield Some(self._caminho)
                else:
                    yield e
            yield Pasta(self._caminho)

    def scandir_falso(caminho):
        if "pasta-que-sumiu" in str(caminho):
            raise FileNotFoundError(3, "caminho nao encontrado", str(caminho))
        return Iterador(caminho)

    monkeypatch.setattr(varredura.os, "scandir", scandir_falso)
    r = varredura.varrer(str(raiz))
    assert r.sem_permissao == 0
    assert r.sumiram == 2
    assert r.total_arquivos == 1
