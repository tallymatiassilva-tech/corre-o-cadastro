"""Lista janelas abertas no Windows. Rode com o app da empresa aberto."""
import sys

import win32api
import win32con
import win32gui
import win32process


def nome_processo(pid):
    try:
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                                 False, pid)
        caminho = win32process.GetModuleFileNameEx(h, 0)
        return caminho.split("\\")[-1]
    except Exception:
        return "?"


def topo():
    linhas = []

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        titulo = win32gui.GetWindowText(hwnd)
        if not titulo.strip():
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        linhas.append((hwnd, win32gui.GetClassName(hwnd), titulo, nome_processo(pid)))

    win32gui.EnumWindows(callback, None)
    return linhas


def filhos(hwnd_pai):
    linhas = []

    def callback(hwnd, _):
        titulo = win32gui.GetWindowText(hwnd)
        classe = win32gui.GetClassName(hwnd)
        if titulo.strip() or classe in ("Edit", "TEdit", "TButton", "TComboBox"):
            linhas.append((hwnd, classe, titulo))

    try:
        win32gui.EnumChildWindows(hwnd_pai, callback, None)
    except Exception as exc:
        print("erro ao listar filhos: %s" % exc)
    return linhas


def main():
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        hwnd = int(sys.argv[1])
        print("filhos da janela %s (%s):" % (hwnd, win32gui.GetWindowText(hwnd)))
        for h, classe, titulo in filhos(hwnd):
            print("  hwnd=%-10s classe=%-22s titulo=%s" % (h, classe[:22], titulo[:60]))
        return

    print("%-10s %-26s %-22s %s" % ("HWND", "TITULO", "CLASSE", "PROCESSO"))
    print("-" * 110)
    for hwnd, classe, titulo, processo in topo():
        print("%-10s %-26s %-22s %s" % (hwnd, titulo[:26], classe[:22], processo))

    print("\nSe o titulo aparecer truncado, anote o HWND e rode:")
    print("  python listar_janelas.py <HWND>")


if __name__ == "__main__":
    main()