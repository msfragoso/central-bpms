# -*- coding: utf-8 -*-
"""
Tela Credenciais (05/11/2026, pedido do Fragoso).

16/12/2026 (Fragoso): o Experience passou para o Sankhya Pass e o login pelo Sankhya ID (senha + código por
e-mail, de 08/12) foi EXCLUÍDO. A sessão do Experience agora vem da janela do Chrome que a Central mantém
logada no Sankhya Pass para o OM (om_sessao.OM.sessao_experience), com o mesmo autenticador do OM
(SK-Pass-Auto, gerado no PC). Backup da versão anterior: app_credenciais.py.bak_20261216.

O usuário e a senha guardados no cofre continuam valendo para o Sankhya Pass (OM e Experience). A senha nunca
vai para log, arquivo ou resposta. Esta rota só atende a página servida pelo próprio serviço (ver servidor.py).
"""
import sys
import threading
import time

import experience_api as _exp
from experience_api import auth as _auth
from nucleo import ErroUsuario, exigir_confirmacao, gravar_json_dados, ler_json_dados, marcar_uso, rota

SERVICO = "sankhya_experience_sync"
_trava = threading.Lock()
ARQ_AVISO = "credenciais_aviso.json"   # última falha do login do Experience pelo Pass (sem segredo)
_login_original = _exp.login


def _sessao_pelo_pass():
    from om_sessao import OM
    return OM.sessao_experience()


_auth.PROVEDOR = _sessao_pelo_pass


def _login_com_aviso(usuario=None, senha=None, *args, **kwargs):
    """Todos os motores entram por aqui (exp.login). Guarda/limpa o aviso da faixa vermelha das telas."""
    token = _login_original(usuario, senha, *args, **kwargs)
    if token:
        if ler_json_dados(ARQ_AVISO):
            gravar_json_dados(ARQ_AVISO, {})
        return token
    motivo = _auth.ULTIMA_RECUSA.get("mensagem")
    if motivo:
        gravar_json_dados(ARQ_AVISO, {"motivo": motivo, "pass": True, "quando": time.strftime("%d/%m/%Y %H:%M")})
    return token


_exp.login = _login_com_aviso


def _limpar_aviso_antigo():
    """Avisos gravados pelo login antigo (Sankhya ID: senha/código) não valem mais."""
    a = ler_json_dados(ARQ_AVISO) or {}
    if a and not a.get("pass"):
        gravar_json_dados(ARQ_AVISO, {})


_limpar_aviso_antigo()


def _estado_experience():
    return {"sessao": _auth.sessao(), "aviso": ler_json_dados(ARQ_AVISO) or None}


def _atualizar_em_memoria(usuario, senha):
    """Os motores guardam a senha ao importar. Atualiza quem já carregou, sem precisar reiniciar."""
    for modulo in list(sys.modules.values()):
        try:
            if hasattr(modulo, "EXPERIENCE_PASS"):
                modulo.EXPERIENCE_PASS = senha
                modulo.EXPERIENCE_USER = usuario
        except Exception:
            pass


@rota("GET", "/api/credenciais/experience")
def ver(req):
    import keyring
    return 200, {"usuario": keyring.get_password(SERVICO, "EXPERIENCE_USER") or "", **_estado_experience()}


@rota("POST", "/api/credenciais/experience/conectar")
def conectar(req):
    """Busca agora uma sessão nova do Experience pelo Sankhya Pass (botão da tela)."""
    exigir_confirmacao(req)
    if not _trava.acquire(blocking=False):
        raise ErroUsuario("Já há um login do Experience em andamento.")
    try:
        token = _login_com_aviso(interativo=True, forcar=bool(req.corpo.get("nova")))
    finally:
        _trava.release()
    if not token:
        raise ErroUsuario(_auth.ULTIMA_RECUSA.get("mensagem") or "O login do Experience pelo Sankhya Pass não terminou.")
    marcar_uso("credenciais")
    return 200, {"ok": True, "mensagem": "Experience conectado pelo Sankhya Pass.", **_estado_experience()}


@rota("POST", "/api/credenciais/experience/desconectar")
def desconectar(req):
    """Esquece a sessão guardada (não sai do Experience no navegador). O próximo processo busca outra."""
    exigir_confirmacao(req)
    _auth.invalidar_token()
    return 200, {"ok": True, **_estado_experience()}


@rota("GET", "/api/credenciais/om")
def ver_om(req):
    import keyring
    from om_sessao import ARQ_LOGIN_PARADO
    return 200, {"usuario": keyring.get_password(SERVICO, "OM_USER") or keyring.get_password(SERVICO, "EXPERIENCE_USER") or "", "senha_propria": bool(keyring.get_password(SERVICO, "OM_PASS")),
                 "parado": ler_json_dados(ARQ_LOGIN_PARADO) or None}


@rota("POST", "/api/credenciais/om")
def gravar_om(req):
    """Guarda o login do OM. Em branco, usa a senha do Experience. O teste é o próprio Conectar ao OM."""
    exigir_confirmacao(req)
    import keyring
    from om_sessao import ARQ_LOGIN_PARADO
    usuario = (req.corpo.get("usuario") or "").strip()
    senha = (req.corpo.get("senha") or "").strip()
    if not usuario:
        raise ErroUsuario("Digite o usuário do Sankhya-OM.")
    keyring.set_password(SERVICO, "OM_USER", usuario)
    if senha:
        keyring.set_password(SERVICO, "OM_PASS", senha)
    gravar_json_dados(ARQ_LOGIN_PARADO, {})   # credencial nova: pode tentar de novo
    return 200, {"ok": True, "usuario": usuario, "quando": time.strftime("%d/%m/%Y %H:%M")}


@rota("GET", "/api/credenciais/aviso")
def aviso(req):
    """Faixa das telas. "mfa" mantém o nome antigo que o comum.js já mostra."""
    a = ler_json_dados(ARQ_AVISO) or None
    return 200, {"aviso": None, "mfa": {"situacao": "pass", "mensagem": a["motivo"]} if a else None}


@rota("POST", "/api/credenciais/experience")
def gravar(req):
    """Senha do Sankhya Pass no cofre (vale para OM e Experience). Sem teste: o teste é o próximo login pelo Pass."""
    exigir_confirmacao(req)
    import keyring
    senha = req.corpo.get("senha")
    if not isinstance(senha, str) or not senha.strip():
        raise ErroUsuario("Digite a senha nova.")
    senha = senha.strip()
    usuario = keyring.get_password(SERVICO, "EXPERIENCE_USER") or ""
    if "@" not in usuario:
        raise ErroUsuario("Usuário do Experience não encontrado no cofre.")
    keyring.set_password(SERVICO, "EXPERIENCE_PASS", senha)
    if keyring.get_password(SERVICO, "OM_PASS"):
        keyring.set_password(SERVICO, "OM_PASS", senha)
    gravar_json_dados("om_login_parado.json", {})
    _atualizar_em_memoria(usuario, senha)
    marcar_uso("credenciais")
    return 200, {"ok": True, "usuario": usuario, "quando": time.strftime("%d/%m/%Y %H:%M")}


@rota("GET", "/api/credenciais/mfa-email")
def ver_ler_email(req):
    from om_sessao import ler_email_ligado, lixeira_ligada
    return 200, {"ler_email": ler_email_ligado(), "lixeira": lixeira_ligada()}


@rota("POST", "/api/credenciais/mfa-email")
def gravar_ler_email(req):
    """Reserva do Sankhya Pass quando o autenticador do PC não está configurado: ler o código no Gmail."""
    exigir_confirmacao(req)
    from om_sessao import ARQ_MFA_CONFIG
    from om_sessao import lixeira_ligada, ler_email_ligado
    ligado = bool(req.corpo["ler_email"]) if "ler_email" in req.corpo else ler_email_ligado()
    lixeira = bool(req.corpo["lixeira"]) if "lixeira" in req.corpo else lixeira_ligada()
    gravar_json_dados(ARQ_MFA_CONFIG, {"ler_email": ligado, "lixeira": lixeira, "quando": time.strftime("%d/%m/%Y %H:%M")})
    return 200, {"ler_email": ligado, "lixeira": lixeira}


@rota("GET", "/api/credenciais/mfa-email/teste")
def testar_ler_email(req):
    """Só leitura: confere se o Gmail abre pela janela do OM e se os e-mails da Sankhya têm código (mascarado)."""
    from om_sessao import OM
    return 200, OM.diag_email()
