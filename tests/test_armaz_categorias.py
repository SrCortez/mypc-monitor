from mypc_monitor.armazenamento import categorias


def test_extensoes_comuns():
    assert categorias.classificar(r"E:\Renders\video-45\video-45.mp4") == "videos"
    assert categorias.classificar(r"C:\Users\user\Pictures\a.JPG") == "imagens"
    assert categorias.classificar(r"C:\x\Faixa - Tema - P1-1.wav") == "audio"
    assert categorias.classificar(r"C:\x\notas.pdf") == "documentos"
    assert categorias.classificar(r"C:\Users\user\Downloads\pacote.zip") == "compactados"


def test_caminho_vence_extensao():
    # Um .png dentro do Windows e' do sistema, nao "Imagens" do usuario.
    assert categorias.classificar(r"C:\Windows\System32\icone.png") == "sistema"
    assert categorias.classificar(r"c:\windows\explorer.exe") == "sistema"
    assert categorias.classificar(r"C:\Program Files\App\video.mp4") == "programas"
    assert categorias.classificar(r"C:\Program Files (x86)\App\a.dll") == "programas"
    assert categorias.classificar(r"C:\ProgramData\App\cache.bin") == "programas"


def test_arquivos_de_sistema_na_raiz():
    assert categorias.classificar(r"C:\pagefile.sys") == "sistema"
    assert categorias.classificar(r"C:\hiberfil.sys") == "sistema"
    assert categorias.classificar(r"C:\swapfile.sys") == "sistema"


def test_sem_extensao_ou_desconhecida_e_outros():
    assert categorias.classificar(r"D:\x\LEIAME") == "outros"
    assert categorias.classificar(r"D:\x\dados.xyz123") == "outros"


def test_toda_categoria_tem_rotulo():
    assert set(categorias.ROTULOS) == set(categorias.CATEGORIAS)
    assert len(categorias.CATEGORIAS) == 8
