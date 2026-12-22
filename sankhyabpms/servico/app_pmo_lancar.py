# -*- coding: utf-8 -*-
"""
Agrupado p/Lançar pelo PMO (22/12/2026, pedido do Fragoso): a view "Agrupado p/Lançar" do ClickUp
recriada na Central, lendo SÓ o que está lançado no PMO (pmo.sktecnologia.com.br) pelo MCP do PMO.
22/12/2026 (Fragoso): edição direto na tabela, gravando no PMO pelo salvar_tarefas (prévia + confirmação
feitas pelo serviço: o clique do usuário em "Gravar" na célula é o OK). Antes de gravar relê a tarefa
(versão e "atualizado em"); se mudou desde a carga, avisa e não grava. Depois relê e confere campo a campo.
Cada alteração vai para dados/pmo_lancar_log.jsonl.

Como lê:
- consultar_agenda (período) traz as tarefas de agenda; ver_tarefa traz Experience, Etapa,
  Apontamento e Agendamento de cada uma (a agenda não traz esses campos).
- O MCP aceita 60 chamadas por minuto. Os campos de ver_tarefa ficam guardados em
  dados/pmo_lancar_cache.json. "Atualizar" relê só as tarefas novas e as que não estão "Lançado";
  "Recarregar tudo" relê todas.
- Token do MCP no cofre do Windows (serviço sankhya_experience_sync, chave PMO_MCP_TOKEN),
  gravado pela própria tela. Nunca em arquivo.
"""
import json
import threading
import time
from datetime import datetime, timedelta

from nucleo import ErroUsuario, exigir_confirmacao, gravar_json_dados, ler_json_dados, marcar_uso, rota

URL_MCP = "https://fardeeusrntcvqojzgia.supabase.co/functions/v1/mcp"
SERVICO_COFRE = "sankhya_experience_sync"
CHAVE_TOKEN = "PMO_MCP_TOKEN"
ARQ_CACHE = "pmo_lancar_cache.json"
MAX_DIAS = 93          # limite do consultar_agenda
PAUSA = 1.05           # ~57 chamadas por minuto (limite do MCP = 60)
CAMPOS_DETALHE = ("experience", "etapa", "apontamento", "agendamento", "modulo_id", "clickup_id", "detalhamento",
                  "atualizado_em", "criado_por", "usuario_cliente", "tem_os")

_trava = threading.Lock()
_estado = {"rodando": False, "fase": "", "feitas": 0, "total": 0, "erro": "", "tarefas": [], "periodo": None,
           "atualizado": "", "eu": None, "lidas_agora": 0}
_ultima_chamada = [0.0]
_equipe = {"lista": None}
ARQ_LOG = "pmo_lancar_log.jsonl"
CAMPOS_EDITAVEIS = ("nome", "responsavel_id", "data", "periodo", "hora_ini", "hora_fim", "experience", "etapa",
                    "apontamento", "agendamento", "modalidade")
# Regra (Fragoso, 22/12/2026): Lançado + mudou Responsável, Data ou Período -> Experience = Alterar
CAMPOS_ALTERAR = ("responsavel_id", "data", "periodo", "hora_ini", "hora_fim")


# ------------------------------------------------------------------ MCP
def _token():
    import keyring
    t = keyring.get_password(SERVICO_COFRE, CHAVE_TOKEN)
    if not t:
        raise ErroUsuario("Token do PMO não cadastrado. Informe o token no quadro \"Conexão com o PMO\".")
    return t


def _chamar(ferramenta, argumentos, token=None):
    import requests
    token = token or _token()
    for tentativa in range(30):
        espera = PAUSA - (time.time() - _ultima_chamada[0])
        if espera > 0:
            time.sleep(espera)
        _ultima_chamada[0] = time.time()
        r = requests.post(URL_MCP, timeout=90, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                  "params": {"name": ferramenta, "arguments": argumentos}})
        if r.status_code in (401, 403):
            raise ErroUsuario("O PMO recusou o token (acesso negado). Confira o token no quadro \"Conexão com o PMO\".")
        r.raise_for_status()
        d = r.json()
        if d.get("error"):
            raise ErroUsuario(f"PMO: {d['error'].get('message') or d['error']}")
        texto = "".join(c.get("text", "") for c in (d.get("result") or {}).get("content") or [])
        if texto.startswith("LIMITE"):          # 60 chamadas por minuto: espera e tenta de novo
            time.sleep(5)
            continue
        if texto.startswith("GRANDE"):
            raise ErroUsuario("GRANDE")
        try:
            corpo = json.loads(texto)
        except ValueError:
            raise ErroUsuario(f"PMO respondeu fora do padrão: {texto[:200]}")
        if not corpo.get("ok", True):
            raise ErroUsuario(f"PMO: {corpo.get('erro') or corpo.get('mensagem') or texto[:200]}")
        return corpo.get("resultado")
    raise ErroUsuario("O PMO recusou por limite de chamadas várias vezes seguidas. Tente de novo em alguns minutos.")


def _agenda(de, ate, token):
    """consultar_agenda em blocos (resultado grande é recusado pelo MCP)."""
    saida, d = [], de
    passo = 7
    while d <= ate:
        fim = min(d + timedelta(days=passo - 1), ate)
        try:
            saida += _chamar("consultar_agenda", {"de": d.isoformat(), "ate": fim.isoformat()}, token) or []
        except ErroUsuario as e:
            if str(e) == "GRANDE" and passo > 1:
                passo = max(1, passo // 2)
                continue
            raise
        d = fim + timedelta(days=1)
    return saida


# ------------------------------------------------------------------ carga em segundo plano
def _carregar(de, ate, tudo):
    try:
        token = _token()
        _estado.update(fase="Lendo a agenda do PMO…", feitas=0, total=0, erro="", lidas_agora=0)
        if not _estado.get("eu"):
            eu = _chamar("quem_sou_eu", {}, token) or {}
            _estado["eu"] = (eu.get("usuario") or {}).get("nome")
        agenda = _agenda(de, ate, token)
        cache = ler_json_dados(ARQ_CACHE, {}) or {}
        reler = [a for a in agenda if tudo or a["tarefa_id"] not in cache
                 or (cache[a["tarefa_id"]].get("experience") != "Lançado")]
        _estado.update(fase="Lendo Experience, Etapa, Apontamento e Agendamento de cada tarefa…", total=len(reler))
        for i, a in enumerate(reler, 1):
            r = _chamar("ver_tarefa", {"tarefa_id": a["tarefa_id"]}, token) or {}
            t = r.get("tarefa") or {}
            det = {k: t.get(k) for k in CAMPOS_DETALHE}
            det["usuario_cliente"] = (r.get("usuario_cliente") or {}).get("nome")
            det["lido_em"] = datetime.now().strftime("%d/%m/%Y %H:%M")
            cache[a["tarefa_id"]] = det
            _estado["feitas"] = i
            if i % 25 == 0:
                gravar_json_dados(ARQ_CACHE, cache)
        gravar_json_dados(ARQ_CACHE, cache)
        tarefas = []
        for a in agenda:
            if not a.get("data"):      # 22/12/2026 (Fragoso): tarefa sem data não aparece
                continue
            det = cache.get(a["tarefa_id"]) or {}
            tarefas.append({
                "id": a["tarefa_id"], "nome": a.get("tarefa"), "data": a.get("data"), "status": a.get("status"),
                "periodo": a.get("periodo"), "hora_ini": (a.get("hora_ini") or "")[:5], "hora_fim": (a.get("hora_fim") or "")[:5],
                "modalidade": a.get("modalidade"), "consultor": a.get("consultor"), "consultor_id": a.get("consultor_id"),
                "consultor_cor": a.get("cor"), "iniciais": a.get("iniciais"),
                "parceiro": a.get("cliente"), "lista": a.get("projeto"), "fase": a.get("fase"),
                "demanda": a.get("demanda"), "horas_previstas": a.get("horas_previstas"),
                "experience": det.get("experience"), "etapa": det.get("etapa"), "apontamento": det.get("apontamento"),
                "agendamento": det.get("agendamento"), "modulo_id": det.get("modulo_id"), "clickup_id": det.get("clickup_id"),
                "usuario_cliente": det.get("usuario_cliente"), "detalhamento": det.get("detalhamento"),
                "atualizado_em": det.get("atualizado_em"), "tem_os": det.get("tem_os"),
            })
        _estado.update(tarefas=tarefas, periodo=[de.strftime("%d/%m/%Y"), ate.strftime("%d/%m/%Y")],
                       atualizado=datetime.now().strftime("%d/%m/%Y %H:%M"), lidas_agora=len(reler), fase="")
        marcar_uso("pmo_lancar")
    except ErroUsuario as e:
        _estado.update(erro=str(e), fase="")
    except Exception as e:  # noqa: BLE001
        _estado.update(erro=f"{e.__class__.__name__}: {e}", fase="")
    finally:
        _estado["rodando"] = False


@rota("POST", "/api/pmo_lancar/carregar")
def carregar(req):
    de = datetime.strptime(req.corpo.get("de") or "", "%Y-%m-%d").date() if req.corpo.get("de") else None
    ate = datetime.strptime(req.corpo.get("ate") or "", "%Y-%m-%d").date() if req.corpo.get("ate") else None
    if not de or not ate:
        raise ErroUsuario("Informe o período.")
    if de > ate:
        raise ErroUsuario("A data inicial é maior que a final.")
    if (ate - de).days + 1 > MAX_DIAS:
        raise ErroUsuario(f"Período máximo de {MAX_DIAS} dias.")
    _token()
    with _trava:
        if _estado["rodando"]:
            raise ErroUsuario("Já há uma leitura do PMO em andamento. Aguarde terminar.")
        _estado["rodando"] = True
    threading.Thread(target=_carregar, args=(de, ate, bool(req.corpo.get("tudo"))), daemon=True, name="pmo_lancar").start()
    return 200, {"ok": True}


@rota("GET", "/api/pmo_lancar/estado")
def estado(req):
    com_tarefas = req.query.get("tarefas") == "1"
    e = {k: v for k, v in _estado.items() if k != "tarefas" or com_tarefas}
    e["tem_dados"] = bool(_estado["tarefas"])
    return 200, e


# ------------------------------------------------------------------ token (cofre)
# Caminho em /api/credenciais/: o servidor só aceita esta gravação pela página servida no próprio PC.
@rota("GET", "/api/credenciais/pmo")
def ver_token(req):
    import keyring
    return 200, {"cadastrado": bool(keyring.get_password(SERVICO_COFRE, CHAVE_TOKEN))}


@rota("POST", "/api/credenciais/pmo")
def gravar_token(req):
    exigir_confirmacao(req)
    import keyring
    token = str(req.corpo.get("token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token.startswith("pmo_mcp_") or len(token) < 20:
        raise ErroUsuario("Token inválido. Ele começa com pmo_mcp_.")
    eu = _chamar("quem_sou_eu", {}, token) or {}      # testa antes de gravar
    keyring.set_password(SERVICO_COFRE, CHAVE_TOKEN, token)
    _estado["eu"] = (eu.get("usuario") or {}).get("nome")
    return 200, {"ok": True, "usuario": _estado["eu"]}


# ------------------------------------------------------------------ edição (grava no PMO)
def _linha_da_tarefa(t, antiga):
    """Monta a linha da tela a partir de ver_tarefa, mantendo o que só a agenda traz."""
    nova = dict(antiga or {})
    nova.update({"nome": t.get("nome"), "data": t.get("data"), "status": t.get("status"), "periodo": t.get("periodo"),
                 "hora_ini": (t.get("hora_ini") or "")[:5], "hora_fim": (t.get("hora_fim") or "")[:5],
                 "modalidade": t.get("modalidade"), "experience": t.get("experience"), "etapa": t.get("etapa"),
                 "apontamento": t.get("apontamento"), "agendamento": t.get("agendamento"),
                 "atualizado_em": t.get("atualizado_em"), "consultor_id": t.get("responsavel_id")})
    if nova.get("consultor_id") != (antiga or {}).get("consultor_id"):
        for p in _equipe["lista"] or []:
            if p["id"] == nova["consultor_id"]:
                nova.update(consultor=p["nome"], consultor_cor=p.get("cor"), iniciais=p.get("iniciais"))
    return nova


def _log(registro):
    try:
        from nucleo import dados_arquivo
        with open(dados_arquivo(ARQ_LOG), "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    except OSError:
        pass


@rota("GET", "/api/pmo_lancar/opcoes")
def opcoes(req):
    """Equipe (para o Responsável) e as Etapas já vistas nas tarefas do PMO."""
    if _equipe["lista"] is None or req.query.get("recarregar") == "1":
        eq = _chamar("listar_equipe", {}) or []
        _equipe["lista"] = [{"id": p["id"], "nome": p["nome"], "cor": p.get("cor"), "iniciais": p.get("iniciais")}
                            for p in eq if p.get("ativo", True)]
    cache = ler_json_dados(ARQ_CACHE, {}) or {}
    etapas = sorted({v.get("etapa") for v in cache.values() if v.get("etapa")}, key=str.lower)
    return 200, {"equipe": sorted(_equipe["lista"], key=lambda p: p["nome"].lower()), "etapas": etapas}


@rota("POST", "/api/pmo_lancar/alterar")
def alterar(req):
    exigir_confirmacao(req)
    tid = str(req.corpo.get("id") or "")
    campos = {k: v for k, v in (req.corpo.get("campos") or {}).items() if k in CAMPOS_EDITAVEIS}
    if not tid or not campos:
        raise ErroUsuario("Nada para gravar.")
    if "nome" in campos:
        campos["nome"] = str(campos["nome"] or "").strip()
        if not campos["nome"]:
            raise ErroUsuario("O título não pode ficar vazio.")
    if "responsavel_id" in campos and not campos["responsavel_id"]:
        raise ErroUsuario("A tarefa precisa de um responsável.")
    if "data" in campos and not campos["data"]:
        raise ErroUsuario("A tarefa precisa de data.")
    token = _token()
    atual = (_chamar("ver_tarefa", {"tarefa_id": tid}, token) or {}).get("tarefa") or {}
    if not atual:
        raise ErroUsuario("Tarefa não encontrada no PMO.")
    visto = req.corpo.get("atualizado_em")
    if visto and atual.get("atualizado_em") and visto != atual.get("atualizado_em") and not req.corpo.get("mesmo_assim"):
        antiga = next((x for x in _estado["tarefas"] if x["id"] == tid), None)
        return 409, {"erro": "Esta tarefa foi alterada por outra pessoa (ou pelo sync) depois que a tela leu o PMO. "
                             "Confira o valor atual antes de gravar.", "tarefa": _linha_da_tarefa(atual, antiga)}
    dados = {"id": tid, "versao": atual.get("versao"), **campos}
    alterar_auto = (atual.get("experience") == "Lançado" and "experience" not in campos
                    and any(k in campos and str(campos[k] or "")[:5 if k.startswith("hora") else None] != str(atual.get(k) or "")[:5 if k.startswith("hora") else None] for k in CAMPOS_ALTERAR))
    if alterar_auto:
        dados["experience"] = "Alterar"
    previa = _chamar_bruto("salvar_tarefas", {"dados": dados}, token)
    codigo = previa.get("confirmacao")
    if not codigo:
        raise ErroUsuario(f"O PMO não aceitou a alteração: {previa.get('erro') or previa.get('mensagem') or previa}")
    fim = _chamar_bruto("salvar_tarefas", {"dados": dados, "confirmacao": codigo}, token)
    if fim.get("ok") is False:
        raise ErroUsuario(f"O PMO recusou: {fim.get('erro') or fim.get('mensagem') or fim}")
    depois = (_chamar("ver_tarefa", {"tarefa_id": tid}, token) or {}).get("tarefa") or {}
    nao_gravou = [k for k in dados if k not in ("id", "versao")
                  and str(depois.get(k) or "")[:5 if k.startswith("hora") else None] != str(dados[k] or "")[:5 if k.startswith("hora") else None]]
    # atualiza cache e a lista da tela
    cache = ler_json_dados(ARQ_CACHE, {}) or {}
    det = cache.get(tid) or {}
    det.update({k: depois.get(k) for k in CAMPOS_DETALHE if k in depois})
    cache[tid] = det
    gravar_json_dados(ARQ_CACHE, cache)
    linha = None
    for i, x in enumerate(_estado["tarefas"]):
        if x["id"] == tid:
            linha = _estado["tarefas"][i] = _linha_da_tarefa(depois, x)
    _log({"em": datetime.now().isoformat(timespec="seconds"), "por": _estado.get("eu"), "tarefa": tid,
          "nome": atual.get("nome"), "de": {k: atual.get(k) for k in dados if k not in ("id", "versao")},
          "para": {k: v for k, v in dados.items() if k not in ("id", "versao")}, "experience_auto_alterar": alterar_auto,
          "nao_gravou": nao_gravou})
    return 200, {"ok": not nao_gravou, "tarefa": linha or _linha_da_tarefa(depois, None),
                 "experience_auto_alterar": alterar_auto, "nao_gravou": nao_gravou}


def _chamar_bruto(ferramenta, argumentos, token):
    """Como _chamar, mas devolve o corpo inteiro (salvar_tarefas responde com previa/confirmacao fora de 'resultado')."""
    import requests
    for _ in range(30):
        espera = PAUSA - (time.time() - _ultima_chamada[0])
        if espera > 0:
            time.sleep(espera)
        _ultima_chamada[0] = time.time()
        r = requests.post(URL_MCP, timeout=90, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": ferramenta, "arguments": argumentos}})
        if r.status_code in (401, 403):
            raise ErroUsuario("O PMO recusou o token (acesso negado).")
        r.raise_for_status()
        d = r.json()
        if d.get("error"):
            raise ErroUsuario(f"PMO: {d['error'].get('message') or d['error']}")
        texto = "".join(c.get("text", "") for c in (d.get("result") or {}).get("content") or [])
        if texto.startswith("LIMITE"):
            time.sleep(5)
            continue
        try:
            return json.loads(texto)
        except ValueError:
            raise ErroUsuario(f"PMO respondeu fora do padrão: {texto[:200]}")
    raise ErroUsuario("O PMO recusou por limite de chamadas várias vezes seguidas.")
