"""O que costuma ser cada extensao, em poucas palavras, para a tela dizer o que
ha' dentro de "Outros" e "Programas" em vez de so' um total. So' informa: nao
afirma que um arquivo e' seguro de apagar."""

import os

DESCRICOES = {
    # programas e sistema
    ".dll": "biblioteca de programa", ".exe": "programa", ".sys": "driver do Windows",
    ".mui": "tradução de interface do Windows", ".cat": "catálogo de assinatura do Windows",
    ".manifest": "descrição de componente do Windows", ".mum": "pacote de atualização do Windows",
    ".msp": "atualização de instalador", ".msu": "atualização do Windows",
    ".esd": "imagem de instalação do Windows", ".wim": "imagem de instalação do Windows",
    ".etl": "registro de rastreamento do Windows", ".evtx": "log de eventos do Windows",
    ".edb": "banco de dados do Windows", ".regtrans-ms": "transação do registro do Windows",
    ".blf": "log do sistema de arquivos", ".pf": "pré-carregamento do Windows",
    ".ttf": "fonte", ".otf": "fonte", ".ttc": "fonte", ".fon": "fonte",
    # jogos
    ".pak": "pacote de dados de jogo", ".vpk": "pacote de dados de jogo (Valve)",
    ".bundle": "pacote de dados de jogo (Unity)", ".assets": "dados de jogo (Unity)",
    ".resource": "dados de jogo (Unity)", ".ucas": "dados de jogo (Unreal)",
    ".utoc": "índice de dados de jogo (Unreal)", ".sb": "dados de jogo (Frostbite)",
    ".cas": "dados de jogo", ".big": "pacote de dados de jogo", ".arc": "pacote de dados de jogo",
    ".rpf": "pacote de dados de jogo (Rockstar)", ".forge": "pacote de dados de jogo (Ubisoft)",
    ".wem": "áudio de jogo", ".bnk": "banco de sons de jogo", ".bk2": "vídeo de jogo (Bink)",
    ".bik": "vídeo de jogo (Bink)", ".usm": "vídeo de jogo",
    # dados genericos
    ".bin": "dados binários", ".dat": "dados de programa", ".db": "banco de dados",
    ".sqlite": "banco de dados", ".sqlite3": "banco de dados", ".mdb": "banco de dados (Access)",
    ".ldb": "banco de dados", ".log": "registro de atividade (log)", ".tmp": "arquivo temporário",
    ".temp": "arquivo temporário", ".cache": "cache", ".bak": "cópia de segurança",
    ".old": "versão antiga", ".dmp": "despejo de memória (crash)", ".mdmp": "despejo de memória (crash)",
    ".hdmp": "despejo de memória (crash)", ".crdownload": "download incompleto (Chrome)",
    ".part": "download incompleto", ".partial": "download incompleto",
    ".pst": "caixa de e-mail (Outlook)", ".ost": "caixa de e-mail (Outlook, cópia local)",
    ".blob": "dados de programa", ".idx": "índice", ".pack": "pacote do git",
    ".lock": "trava de programa", ".json": "configuração/dados (JSON)",
    ".jsonl": "dados em linhas JSON (logs, conversas)", ".ndjson": "dados em linhas JSON", ".xml": "dados (XML)",
    ".ini": "configuração", ".cfg": "configuração", ".dat_old": "dados antigos",
    # desenvolvimento
    ".pdb": "símbolos de depuração", ".lib": "biblioteca de compilação", ".obj": "arquivo de compilação",
    ".o": "arquivo de compilação", ".a": "biblioteca de compilação", ".so": "biblioteca (Linux)",
    ".pyc": "Python compilado", ".pyd": "módulo Python", ".whl": "pacote Python",
    ".jar": "programa Java", ".class": "Java compilado", ".node": "módulo Node.js",
    ".asar": "pacote de aplicativo Electron", ".js": "código JavaScript", ".map": "mapa de código",
    ".nupkg": "pacote .NET", ".vsix": "extensão do Visual Studio",
    # midia de trabalho e modelos
    ".safetensors": "modelo de IA", ".gguf": "modelo de IA", ".ckpt": "modelo de IA",
    ".pt": "modelo de IA (PyTorch)", ".pth": "modelo de IA (PyTorch)", ".onnx": "modelo de IA",
    ".blend": "projeto do Blender", ".c4d": "projeto do Cinema 4D", ".prproj": "projeto do Premiere",
    ".aep": "projeto do After Effects", ".kra": "desenho do Krita", ".xcf": "imagem do GIMP",
    ".max": "projeto do 3ds Max", ".fbx": "modelo 3D", ".obj3d": "modelo 3D", ".exr": "imagem HDR",
}


def extensao(nome):
    return os.path.splitext(nome)[1].lower()


def descrever(ext):
    ext = ext.lower()
    if ext == "":
        return "sem extensão"
    if ext in DESCRICOES:
        return DESCRICOES[ext]
    # Extensoes que o "Por tipo" ja' conhece (video, ISO, zip...) usam o mesmo nome de la'.
    from mypc_monitor.armazenamento import tipos
    tipo = tipos.classificar("x" + ext)
    return "" if tipo == "outros" else tipos.ROTULOS[tipo].lower()


def rotulo(ext):
    return ext if ext else "(sem extensão)"
