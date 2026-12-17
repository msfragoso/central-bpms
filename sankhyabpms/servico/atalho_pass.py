"""
17/12/2026 (Fragoso): Ctrl+Alt+P digita o código do autenticador do PC no campo onde está o cursor. Serve para o
Navegador Sankhya, que não aceita a extensão do Chrome. Só digita se a janela da frente for de um programa da lista,
não tecla Enter, e o código nunca vai para log.
"""
import ctypes
import os
import threading
import time
from ctypes import wintypes

import totp

PROGRAMAS = {"navegadorsankhya.exe", "chrome.exe", "brave.exe"}
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312
VK_MODIFICADORES = (0x10, 0x11, 0x12, 0x5B, 0x5C)   # Shift, Ctrl, Alt, Windows
TECLA = 0x50   # P

_u = ctypes.WinDLL("user32", use_last_error=True)
_k = ctypes.WinDLL("kernel32", use_last_error=True)
_u.GetForegroundWindow.restype = wintypes.HWND
_u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u.GetAsyncKeyState.argtypes = [ctypes.c_int]
_u.GetAsyncKeyState.restype = ctypes.c_short
_u.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
_k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k.OpenProcess.restype = wintypes.HANDLE
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                          ctypes.POINTER(wintypes.DWORD)]


class _Tecla(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _Mouse(ctypes.Structure):   # só para a união ter o tamanho que o Windows espera
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _Uniao(ctypes.Union):
    _fields_ = [("ki", _Tecla), ("mi", _Mouse)]


class _Entrada(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Uniao)]


_u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Entrada), ctypes.c_int]
_u.SendInput.restype = wintypes.UINT


def _programa(hwnd):
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _k.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        nome, tam = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = _k.QueryFullProcessImageNameW(h, 0, nome, ctypes.byref(tam))
        return os.path.basename(nome.value).lower() if ok else ""
    finally:
        _k.CloseHandle(h)


def _teclar(digitos):
    entradas = []
    for d in digitos:
        vk = ord(d)
        for solta in (0, 2):   # KEYEVENTF_KEYUP
            entradas.append(_Entrada(1, _Uniao(ki=_Tecla(vk, _u.MapVirtualKeyW(vk, 0), solta, 0, 0))))
    lote = (_Entrada * len(entradas))(*entradas)
    return _u.SendInput(len(lote), lote, ctypes.sizeof(_Entrada)) == len(lote)


def digitar():
    """Devolve o resultado em texto (para o log), sem o código."""
    janela = _u.GetForegroundWindow()
    programa = _programa(janela) if janela else ""
    if programa not in PROGRAMAS:
        return "ignorado: a janela da frente não é o Navegador Sankhya, o Chrome nem o Brave"
    codigo = totp.codigo_atual()
    if not codigo or not codigo.isdigit():
        return "sem chave válida do autenticador no cofre"
    limite = time.time() + 3   # com Ctrl/Alt ainda apertados, os números virariam atalhos
    while any(_u.GetAsyncKeyState(v) & 0x8000 for v in VK_MODIFICADORES):
        if time.time() > limite:
            return "ignorado: Ctrl ou Alt continuou apertado"
        time.sleep(0.02)
    if _u.GetForegroundWindow() != janela:
        return "ignorado: a janela da frente mudou"
    return f"código digitado em {programa}" if _teclar(codigo) else "o Windows recusou a digitação nessa janela"


def _laco(log):
    if not _u.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, TECLA):
        log(f"Atalho Ctrl+Alt+P: não registrado, outro programa já usa (erro {ctypes.get_last_error()})")
        return
    log("Atalho Ctrl+Alt+P: pronto")
    msg = wintypes.MSG()
    while _u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message != WM_HOTKEY:
            continue
        try:
            r = digitar()
        except Exception as e:  # noqa: BLE001
            r = f"erro {e.__class__.__name__}"
        log(f"Atalho Ctrl+Alt+P: {r}")
        if not r.startswith("código digitado"):
            _u.MessageBeep(0x30)


def iniciar(log):
    t = threading.Thread(target=_laco, args=(log,), daemon=True, name="atalho-pass")
    t.start()
    return t
