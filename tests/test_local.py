from pathlib import Path

from mypc_monitor import local


def test_sem_arquivo_vale_a_pasta_padrao(tmp_path):
    arquivo = tmp_path / "local.json"
    assert local.pasta_dados(arquivo) == local.PASTA_PADRAO
    assert local.armazenamento_ligado(arquivo) is True


def test_pasta_e_armazenamento_do_arquivo(tmp_path):
    arquivo = tmp_path / "local.json"
    arquivo.write_text('{"pasta_dados": "D:\\\\MyPC-Monitor", "armazenamento": false}',
                       encoding="utf-8")
    assert local.pasta_dados(arquivo) == Path(r"D:\MyPC-Monitor")
    assert local.armazenamento_ligado(arquivo) is False


def test_arquivo_invalido_vale_como_ausente(tmp_path):
    arquivo = tmp_path / "local.json"
    arquivo.write_text("{nao e' json", encoding="utf-8")
    assert local.pasta_dados(arquivo) == local.PASTA_PADRAO
    assert local.armazenamento_ligado(arquivo) is True


def test_so_false_desliga_o_armazenamento(tmp_path):
    arquivo = tmp_path / "local.json"
    arquivo.write_text('{"armazenamento": 0, "pasta_dados": "  "}', encoding="utf-8")
    assert local.armazenamento_ligado(arquivo) is True
    assert local.pasta_dados(arquivo) == local.PASTA_PADRAO


def test_campos_sem_sensor(tmp_path):
    arquivo = tmp_path / "local.json"
    assert local.campos_sem_sensor(arquivo) == frozenset()
    arquivo.write_text('{"campos_sem_sensor": ["gpu_temp", 3]}', encoding="utf-8")
    assert local.campos_sem_sensor(arquivo) == frozenset({"gpu_temp"})
    arquivo.write_text('{"campos_sem_sensor": "gpu_temp"}', encoding="utf-8")
    assert local.campos_sem_sensor(arquivo) == frozenset()


def test_pasta_padrao_fica_no_localappdata():
    assert local.PASTA_PADRAO.name == "mypc-monitor"
    assert local.PASTA_PADRAO.parent.name.lower() == "local"
