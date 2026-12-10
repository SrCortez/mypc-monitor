"""Atalhos (.lnk) da area de trabalho e do menu Iniciar, com o mesmo
AppUserModelID do processo.

Por que o AppUserModelID no atalho (02/11/2026): a janela chama
`SetCurrentProcessExplicitAppUserModelID(APP_ID)` para nao ser agrupada sob o
`pythonw.exe` -- mas com uma identidade propria e nenhum atalho com essa
identidade, a barra de tarefas mostrava o icone GENERICO de app, mesmo com a
janela entregando o icone certo (medido: WM_GETICON devolve os dois tamanhos).
Com a propriedade `System.AppUserModel.ID` no atalho, o shell liga o grupo da
barra ao atalho e usa o icone dele -- e fixar na barra tambem passa a fixar o
atalho certo, nao o Python.

Os atalhos foram criados a mao ate' aqui; `ferramentas/criar_atalhos.py`
recria os dois com este modulo.
"""

APP_ID = "SrCortez.MyPCMonitor"


def criar(caminho, alvo, argumentos, pasta, icone, app_id=APP_ID, descricao=""):
    """Cria (ou recria por cima) o atalho em `caminho`. `app_id=None` deixa o
    atalho sem AppUserModelID."""
    from win32com.client import Dispatch

    shell = Dispatch("WScript.Shell")
    atalho = shell.CreateShortcut(str(caminho))
    atalho.TargetPath = alvo
    atalho.Arguments = argumentos
    atalho.WorkingDirectory = pasta
    if icone:
        atalho.IconLocation = f"{icone},0"
    if descricao:
        atalho.Description = descricao
    atalho.Save()
    gravar_app_id(caminho, app_id)


def gravar_app_id(caminho, app_id=APP_ID):
    """Grava so' o AppUserModelID num atalho que ja existe; `None` o remove.
    Serve ao atalho fixado na barra, que e' uma copia feita pelo Windows."""
    import pythoncom
    from win32com.propsys import propsys, pscon

    loja = propsys.SHGetPropertyStoreFromParsingName(
        str(caminho), None, 2, propsys.IID_IPropertyStore  # 2 = GPS_READWRITE
    )
    if app_id is None:
        valor = propsys.PROPVARIANTType(None, pythoncom.VT_EMPTY)
    else:
        valor = propsys.PROPVARIANTType(app_id, pythoncom.VT_LPWSTR)
    loja.SetValue(pscon.PKEY_AppUserModel_ID, valor)
    loja.Commit()


def ler(caminho):
    """Alvo, argumentos, pasta, icone e AppUserModelID (None se nao houver)."""
    from win32com.client import Dispatch
    from win32com.propsys import propsys, pscon

    atalho = Dispatch("WScript.Shell").CreateShortcut(str(caminho))
    loja = propsys.SHGetPropertyStoreFromParsingName(
        str(caminho), None, 0, propsys.IID_IPropertyStore  # 0 = GPS_DEFAULT
    )
    app_id = loja.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()
    return {
        "alvo": atalho.TargetPath,
        "argumentos": atalho.Arguments,
        "pasta": atalho.WorkingDirectory,
        "icone": atalho.IconLocation,
        "app_id": app_id or None,
    }
