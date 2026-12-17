"""
10/12/2026 (Fragoso): código do autenticador (TOTP, RFC 6238) gerado no próprio PC para o login do Sankhya Pass.

A chave secreta do autenticador fica só no cofre do Windows (serviço "sankhya_experience_sync", item OM_TOTP_SECRET),
gravada pelo Configurar_Autenticador_OM.bat. Aceita a chave em texto (base32, com ou sem espaços) ou o link
otpauth://totp/... inteiro. Nem a chave nem o código vão para log.
"""
import base64
import hashlib
import hmac
import struct
import time
from urllib.parse import parse_qs, unquote, urlparse

COFRE = "sankhya_experience_sync"
ITEM = "OM_TOTP_SECRET"
ITEM_SUSPENSA = "OM_TOTP_SECRET_SUSPENSA"   # chave que não bateu com o celular: guardada, mas sem uso
ITEM_NOME = "OM_TOTP_DISPOSITIVO"   # nome do autenticador no Sankhya Pass (ex.: "Note Chrome"), não é segredo
_ALGS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}


def interpretar(texto):
    """(chave_bytes, digitos, periodo, algoritmo). Erro ValueError se a chave não for válida."""
    texto = (texto or "").strip()
    digitos, periodo, alg = 6, 30, "SHA1"
    if texto.lower().startswith("otpauth://"):
        q = parse_qs(urlparse(texto).query)
        segredo = unquote((q.get("secret") or [""])[0])
        digitos = int((q.get("digits") or ["6"])[0])
        periodo = int((q.get("period") or ["30"])[0])
        alg = (q.get("algorithm") or ["SHA1"])[0].upper()
    else:
        segredo = texto
    segredo = "".join(segredo.split()).replace("-", "").upper().rstrip("=")
    if not segredo or alg not in _ALGS:
        raise ValueError("chave vazia ou algoritmo desconhecido")
    chave = base64.b32decode(segredo + "=" * (-len(segredo) % 8))
    if len(chave) < 10:
        raise ValueError("chave curta demais")
    return chave, digitos, periodo, alg


def gerar(texto, quando=None):
    chave, digitos, periodo, alg = interpretar(texto)
    contador = int((time.time() if quando is None else quando) // periodo)
    h = hmac.new(chave, struct.pack(">Q", contador), _ALGS[alg]).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digitos)
    return str(n).zfill(digitos)


def segundos_restantes(texto):
    periodo = interpretar(texto)[2]
    return periodo - int(time.time()) % periodo


def chave_do_cofre():
    import keyring
    return keyring.get_password(COFRE, ITEM) or ""


def nome_dispositivo():
    import keyring
    return (keyring.get_password(COFRE, ITEM_NOME) or "").strip()


def configurado():
    try:
        interpretar(chave_do_cofre())
        return True
    except Exception:
        return False


def codigo_atual():
    """Código de agora, ou None sem chave válida. Se faltar pouco para virar, espera o próximo (evita código vencido)."""
    texto = chave_do_cofre()
    try:
        if segundos_restantes(texto) < 4:
            time.sleep(segundos_restantes(texto) + 1)
        return gerar(texto)
    except Exception:
        return None


def _copiado(limpar=False):
    """Texto da área de transferência do Windows (ou limpa). Nunca é mostrado."""
    import subprocess
    cmd = "Set-Clipboard -Value ' '" if limpar else "Get-Clipboard -Raw"
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=20)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _colada():
    """15/12/2026: a colagem no campo oculto pode falhar sem avisar. Só Enter: oferece a chave que estiver copiada."""
    txt = _copiado()
    try:
        gerar(txt)
    except Exception:
        return ""
    tam = len("".join(txt.split()))
    r = input(f"Achei uma chave copiada ({tam} caracteres). Gravar essa? (S/N): ").strip().upper()
    return txt if r in ("S", "SIM") else ""


def _apagar(item):
    import keyring
    try:
        keyring.delete_password(COFRE, item)
        return True
    except Exception:
        return False


def suspender():
    """Tira a chave de uso sem perdê-la: a Central só digita código de chave que bate com o celular."""
    import keyring
    k = chave_do_cofre()
    if k:
        keyring.set_password(COFRE, ITEM_SUSPENSA, k)
        _apagar(ITEM)
    return bool(k)


def configurar():
    """Chamado pelo Configurar_Autenticador_OM.bat: pede a chave sem mostrar na tela e grava no cofre.
    15/12/2026: só fica em uso depois que o Sankhya Pass aceitou o código no cadastro, ou se ele é igual ao do celular."""
    import getpass
    import keyring
    k = getpass.getpass("Copie a chave e tecle só Enter (ou cole aqui; não aparece na tela): ").strip()
    if k.upper() == "APAGAR":
        achou = [_apagar(i) for i in (ITEM, ITEM_SUSPENSA, ITEM_NOME)]
        print("Chave apagada do cofre." if achou[0] or achou[1] else "Não havia chave gravada.")
        return
    veio_da_copia = False
    if not k:
        k = _colada()
        veio_da_copia = bool(k)
    if not k:
        k = chave_do_cofre() or keyring.get_password(COFRE, ITEM_SUSPENSA) or ""
        if k:
            print("Usando a chave que já estava no cofre.")
    if not k:
        print("Nada gravado: não chegou nenhuma chave, e a que está copiada não é uma chave válida.")
        print("Copie a chave (Ctrl+C) na tela do Sankhya Pass, rode de novo e tecle só Enter.")
        return
    try:
        gerar(k)
    except Exception:
        print("Essa chave não é válida. Nada gravado.")
        return
    if not k.lower().startswith("otpauth"):
        print(f"A chave começa com {''.join(k.split()).upper()[:4]}. Confira se é a mesma que está na tela do Sankhya Pass.")
    print("Cadastro novo: digite o código abaixo na tela do Sankhya Pass, com um nome (ex.: PC Central), e conclua lá.")
    print("Chave que também está no celular: basta comparar os códigos.")
    while True:
        if segundos_restantes(k) < 10:
            print("Esperando o próximo código...")
            time.sleep(segundos_restantes(k) + 1)
        print(f"Código de agora: {gerar(k)} (vale mais {segundos_restantes(k)}s)")
        r = input("O Sankhya Pass aceitou, ou é igual ao do celular? S = sim, N = não, Enter = mostrar o próximo código: ").strip().upper()
        if r in ("S", "SIM", "N", "NAO", "NÃO"):
            break
    if r not in ("S", "SIM"):
        keyring.set_password(COFRE, ITEM_SUSPENSA, k)
        _apagar(ITEM)
        print("A chave ficou SEM USO: a Central não vai digitar código com ela, para não bloquear a sua conta.")
        print("Não repita códigos no Sankhya Pass: vários errados seguidos bloqueiam a conta.")
        return
    keyring.set_password(COFRE, ITEM, k)
    _apagar(ITEM_SUSPENSA)
    print("Chave gravada no cofre e em uso.")
    if veio_da_copia:
        _copiado(limpar=True)
        print("Limpei a chave da área de transferência.")
    nome = input("Nome que você deu a este autenticador no Sankhya Pass (ex.: Note Chrome). Enter deixa como está: ").strip()
    if nome:
        keyring.set_password(COFRE, ITEM_NOME, nome)
    print(f"Autenticador: {nome_dispositivo() or '(sem nome)'}")


if __name__ == "__main__":
    import sys
    if "--configurar" in sys.argv:
        configurar()
        sys.exit()
    # Teste da RFC 6238 (SHA1, chave "12345678901234567890").
    k = base64.b32encode(b"12345678901234567890").decode()
    assert gerar(f"otpauth://totp/x?secret={k}&digits=8", 59) == "94287082"
    assert gerar(f"otpauth://totp/x?secret={k}&digits=8", 1111111109) == "07081804"
    print("ok")
