"""Programas instalados e o tamanho que o instalador declarou
(`EstimatedSize`, em KB). O numero costuma ser impreciso e programas da
Microsoft Store nao aparecem -- a aba diz as duas coisas."""

import winreg

_CHAVES = (
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)
_CAMPOS = ("DisplayName", "EstimatedSize", "SystemComponent", "ParentKeyName")


def _valor(chave, nome):
    try:
        return winreg.QueryValueEx(chave, nome)[0]
    except OSError:
        return None


def ler_registro():
    entradas = []
    for raiz, caminho in _CHAVES:
        try:
            pai = winreg.OpenKey(raiz, caminho)
        except OSError:
            continue
        with pai:
            indice = 0
            while True:
                try:
                    nome = winreg.EnumKey(pai, indice)
                except OSError:
                    break
                indice += 1
                try:
                    with winreg.OpenKey(pai, nome) as chave:
                        entradas.append({c: _valor(chave, c) for c in _CAMPOS})
                except OSError:
                    continue
    return entradas


def interpretar(entradas):
    por_nome = {}
    for e in entradas:
        nome = e.get("DisplayName")
        if not isinstance(nome, str) or nome.strip() == "":
            continue
        if e.get("SystemComponent") == 1 or e.get("ParentKeyName") is not None:
            continue
        kb = e.get("EstimatedSize")
        tamanho = kb * 1024 if isinstance(kb, int) else None
        nome = nome.strip()
        # Mesmo nome -> o maior tamanho; None so' se nenhuma entrada tiver.
        if nome not in por_nome:
            por_nome[nome] = tamanho
        elif tamanho is not None and (por_nome[nome] is None or tamanho > por_nome[nome]):
            por_nome[nome] = tamanho
    lista = [{"nome": n, "bytes": b} for n, b in por_nome.items()]
    lista.sort(key=lambda p: (p["bytes"] is None, -(p["bytes"] or 0), p["nome"].lower()))
    return lista


def ler():
    try:
        return interpretar(ler_registro())
    except Exception:
        return []
