# -*- coding: utf-8 -*-
"""
Aceite de OS (aceite_os/enviar_aceite_os.py) -- mesmo fluxo da tela_aceite_os.py:
"Conferir" só lê o Experience; "Enviar marcadas" gera o aceite e dispara o
e-mail do Experience para os aprovadores (sem volta), FAP a FAP, com a
reconferência que o próprio motor já faz em enviar_fap.
"""
import json
import os
from datetime import date, datetime, timedelta

from nucleo import GERENTE, PASTA_DADOS, PASTAS, ErroUsuario, exigir_confirmacao, marcar_uso, periodo_br, rota, tem_mojibake

ESTADO = {"token": None, "resultados": {}, "revisado": False, "sem_referencia": {}, "aderencias": {}, "correcoes": {}}


def _core():
    import enviar_aceite_os as core
    return core


def _login(core, t, novo=False):
    """Conferir sempre faz login novo; o envio reaproveita o token da conferência (como a tela Tk)."""
    if ESTADO["token"] and not novo:
        return ESTADO["token"]
    from credenciais import EXPERIENCE_USER, EXPERIENCE_PASS
    t.log("Login no Experience...")
    token = core.exp.login(EXPERIENCE_USER, EXPERIENCE_PASS)
    if not token:
        raise RuntimeError("Falha no login do Experience.")
    ESTADO["token"] = token
    return token


def _bloq_fap(r):
    """16/11/2026: bloqueios que seguram a FAP inteira (o motor antigo não separava; aí vale tudo)."""
    return r.get("bloqueios_fap", r["bloqueios"])


def _situacao_os(r, o):
    """16/11/2026 (Fragoso): bloqueio por OS. PRONTA, BLOQUEADA (liberável na tela) ou BLOQUEADA pela FAP (não liberável)."""
    if _bloq_fap(r):
        return "BLOQUEADA", False
    if o.get("_bloqueios"):
        return "BLOQUEADA", True
    return "PRONTA", False


def _linha(r):
    if _bloq_fap(r) or (r["os"] and all(o.get("_bloqueios") for o in r["os"])):
        situacao = "BLOQUEADA"
    elif r["os"]:
        situacao = "PRONTA"
    else:
        situacao = "VAZIA"
    def os_(o):
        sit, liberavel = _situacao_os(r, o) if any(x is o for x in r["os"]) else ("FORA", False)
        return {"id": o.get("id"), "num": o.get("numos_sankhya"), "data": o.get("date_done"), "realizado": o.get("diff_time"),
                "situacao": sit, "liberavel": liberavel, "bloqueios": list(o.get("_bloqueios") or []),
                "processo": o.get("process_names"), "ok": o.get("_realizado_ok", True),
                "executante": o.get("_executante") or "", "inicio": o.get("_inicio") or "",
                "fim": o.get("_fim") or "", "intervalo": o.get("_intervalo") or "",
                "alertas": o.get("_alertas") or [], "solucao": o.get("_solucao") or ""}
    return {
        "fap": r["fap"], "parceiro": r["parceiro"], "situacao": situacao,
        "num_os": [o.get("numos_sankhya") for o in r["os"]], "horas": r["total_horas"] if r["os"] else "",
        "aprovadores": [{"nome": a.get("person_name"), "email": a.get("email")} for a in r["aprovadores"]],
        "bloqueios": r["bloqueios"], "bloqueios_fap": _bloq_fap(r), "os": [os_(o) for o in r["os"]],
        "fora_periodo": [os_(o) for o in r["fora_periodo"]],
    }


def _preencher_executantes(token, resultados, periodo, log):
    """
    A lista de OS do aceite (available-accepted-os) não traz quem executou.
    Busca numa única consulta só de leitura (search_orders, a mesma da
    conferência) o person_name de cada OS, pelo número Sankhya.
    """
    from experience_api.orders import search_orders
    com_os = [r for r in resultados if r["impl_id"] and (r["os"] or r["fora_periodo"])]
    if not com_os:
        return
    impl_ids = sorted({r["impl_id"] for r in com_os})
    de = periodo[0].isoformat()
    ate = (periodo[1] + timedelta(days=1)).isoformat()
    nomes = {}
    try:
        for integrada in ("S", ""):
            for o in search_orders(token, impl_ids, de, ate, integrated=integrada) or []:
                num = str(o.get("numos_sankhya") or "")
                if num and o.get("person_name") and num not in nomes:
                    nomes[num] = o["person_name"]
    except Exception as e:  # executante é só informativo: nunca derruba a conferência
        log(f"Aviso: não consegui buscar os executantes ({e}).")
        return
    for r in com_os:
        for o in r["os"] + r["fora_periodo"]:
            o["_executante"] = nomes.get(str(o.get("numos_sankhya") or ""), "")


def _min(hhmm):
    try:
        h, m = str(hhmm or "").strip().split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, TypeError):
        return None


def _conferir_horarios(token, resultados, log):
    """
    Regras de VERIFICAR (pedido do Fragoso, 13/10/2026), só sinalizam, não bloqueiam:
      - mais de 8h realizadas sem intervalo lançado;
      - horas realizadas quebradas: fora de :00 / :30 (ex.: 15:45, 15:01, 16:03).
    O horário de início/fim/intervalo vem das tarefas da OS (get_order_tasks, só leitura).
    """
    from experience_api.orders import get_order_tasks, extrair_solucao
    todas = [o for r in resultados for o in r["os"]]
    for i, o in enumerate(todas, 1):
        alertas = []
        try:
            tarefas = get_order_tasks(token, o["id"]) or []
        except Exception as e:  # informativo: nunca derruba a conferência
            log(f"  Aviso: não consegui ler os horários da OS {o.get('numos_sankhya')} ({e}).")
            tarefas = []
        # 02/12/2026: o Experience às vezes devolve a mesma Sub-OS repetida (bug conhecido de /orders/{id}/tasks,
        # ver experience_api/orders.py). Repetidas iguais entram uma vez só: antes a Solução aparecia duplicada na
        # tela e o intervalo podia ser somado duas vezes.
        unicas, vistas = [], set()
        for x in tarefas:
            chave = (x.get("hour_to_start"), x.get("hour_to_finish"), x.get("hour_to_lunch"), x.get("additional_information"))
            if chave not in vistas:
                vistas.add(chave)
                unicas.append(x)
        tarefas = unicas
        inicio = min((x.get("hour_to_start") for x in tarefas if x.get("hour_to_start")), default="")
        fim = max((x.get("hour_to_finish") for x in tarefas if x.get("hour_to_finish")), default="")
        intervalos = [_min(x.get("hour_to_lunch")) or 0 for x in tarefas]
        intervalo = sum(intervalos)
        realizado = _min(o.get("diff_time"))
        o["_inicio"], o["_fim"] = inicio, fim
        # Solução da OS (16/10/2026): mesmo texto da Consulta de OS, das tarefas da OS.
        o["_solucao"] = "\n\n".join(s for s in (extrair_solucao(x.get("additional_information")) for x in tarefas) if s)
        o["_intervalo"] = f"{intervalo // 60:02d}:{intervalo % 60:02d}" if tarefas else ""
        if realizado is not None and realizado > 8 * 60 and tarefas and intervalo == 0:
            alertas.append(f"{o.get('diff_time')} h sem intervalo lançado")
        # 13/10/2026: horas quebradas só olham o REALIZADO (início/fim/intervalo não).
        if realizado is not None and realizado % 30:
            alertas.append(f"horas realizadas quebradas: {o.get('diff_time')}")
        o["_alertas"] = alertas
        if i % 10 == 0:
            log(f"  horários conferidos: {i}/{len(todas)}")


@rota("GET", "/api/aceite/opcoes")
def opcoes(req):
    segunda = date.today() - timedelta(days=date.today().weekday())
    ini = segunda - timedelta(days=7)
    return 200, {"de": ini.strftime("%d/%m/%Y"), "ate": (ini + timedelta(days=6)).strftime("%d/%m/%Y")}


def _sem_aceite_fora(res, info, log):
    """
    02/12/2026: OS que o Experience lista como "Aceite não gerado" mas que não entraram na conferência
    (a lista de OS disponíveis para aceite do projeto não traz, ou o projeto deu erro). Antes sumiam sem aviso.
    """
    por_fap = {r["fap"]: r for r in res}
    saida = []
    for fap, lista in (info.get("sem_aceite") or {}).items():
        r = por_fap.get(fap)
        ids = {str(o.get("id")) for o in (r["os"] + r["fora_periodo"])} if r else set()
        motivo = "; ".join(_bloq_fap(r)) if r and _bloq_fap(r) else "o Experience não oferece esta OS em Gerar Novo Aceite"
        for o in lista:
            if str(o.get("id")) not in ids:
                saida.append(f"OS {o.get('numos_sankhya')} ({o.get('company_name') or fap}, FAP {fap}, "
                             f"{o.get('order_done_date')}, {o.get('person_name') or '?'}): {motivo}")
    for o in info.get("sem_fap") or []:
        saida.append(f"OS {o.get('numos_sankhya')} ({o.get('company_name')}, {o.get('order_done_date')}): projeto sem FAP no Experience")
    for linha in saida:
        log(f"  Sem aceite e fora da lista: {linha}")
    return saida


@rota("POST", "/api/aceite/conferir")
def conferir(req):
    periodo = periodo_br(req.corpo.get("de"), req.corpo.get("ate"))
    faps_txt = [f.strip() for f in (req.corpo.get("faps") or "").replace(";", ",").split(",") if f.strip()]

    def trabalho(t):
        core = _core()
        token = _login(core, t, novo=True)
        t.log(f"Período: {periodo[0]:%d/%m/%Y} a {periodo[1]:%d/%m/%Y}")
        # 02/12/2026 (Fragoso): começa pelas OS "Aceite não gerado" do Experience; só essas FAPs são conferidas.
        info = {}
        faps = core.universo_de_faps(faps_txt or None, token, periodo=periodo, info=info, log=t.log)
        res = core.conferir_todas(token, faps, periodo, t.log)
        fora_do_aceite = _sem_aceite_fora(res, info, t.log)
        t.log("Buscando os executantes das OS (só leitura)...")
        _preencher_executantes(token, res, periodo, t.log)
        # 15/12/2026 (Fragoso): o painel de ajustes mostra o consultor. Sem nome na busca acima, usa o da lista
        # "Aceite não gerado", que a conferência já leu.
        nomes = {str(o.get("id")): o.get("person_name") for lista in (info.get("sem_aceite") or {}).values() for o in lista}
        for o in (o for r in res for o in r["os"] + r["fora_periodo"]):
            o["_executante"] = o.get("_executante") or nomes.get(str(o.get("id"))) or ""
        t.log("Conferindo início, fim e intervalo de cada OS (só leitura)...")
        _conferir_horarios(token, res, t.log)
        verificar = sum(1 for r in res for o in r["os"] if o.get("_alertas"))
        ESTADO["resultados"] = {r["fap"]: r for r in res}
        ESTADO["sem_referencia"] = {}
        ESTADO["aderencias"] = {}
        ESTADO["correcoes"] = {}
        ESTADO["revisado"] = False  # 10/11/2026: toda conferência nova exige nova verificação dos textos antes do envio
        t.adicionar_arquivo("Prévia (.csv)", core.salvar_csv(res))
        # 16/11/2026: contagem por OS (o aceite é um por OS desde 09/10).
        sits = [_situacao_os(r, o) for r in res for o in r["os"]]
        prontas = sum(1 for s_, _ in sits if s_ == "PRONTA")
        liberaveis = sum(1 for s_, lib in sits if lib)
        bloq = len(sits) - prontas
        vazias = sum(1 for r in res if not r["os"] and not r["bloqueios"])
        marcar_uso("aceite")
        aviso = ""
        if "sem_aceite" in info:
            n_sem = sum(len(v) for v in info["sem_aceite"].values()) + len(info.get("sem_fap") or [])
            aviso = f" O Experience tem {n_sem} OS sem aceite no período."
            if fora_do_aceite:
                aviso += (f" {len(fora_do_aceite)} delas não aparecem para gerar aceite: "
                          + "; ".join(fora_do_aceite) + ".")
        return {"mensagem": f"Conferência concluída: {prontas} OS pronta(s), {bloq} OS bloqueada(s) ({liberaveis} liberável(is) na tela), "
                            f"{vazias} FAP(s) sem OS no período (ocultas), {verificar} OS para VERIFICAR.{aviso} Nada foi enviado.",
                "resultado": {"linhas": [_linha(r) for r in res if r["os"] or r["bloqueios"]], "sem_aceite_fora": fora_do_aceite}}

    t = GERENTE.iniciar("aceite_conferir", "Aceite de OS - conferência (só leitura)", trabalho,
                        pasta=PASTAS["aceite"])
    return 200, {"tarefa": t.id}


# ---------------------------------------------------------------- revisão do texto da Solução (10/11/2026)
MARCADOR_SOLUCAO = "--- Informações Adicionais ---"
LIMITE_SOLUCAO = 8000


def _localizar_os(fap, oid):
    r = ESTADO["resultados"].get(str(fap))
    o = next((x for x in (r["os"] if r else []) if str(x["id"]) == str(oid)), None)
    # 16/11/2026: OS bloqueada também pode ter o texto corrigido (o Experience ainda confere se a OS aceita edição).
    if not o:
        raise ErroUsuario("Esta OS não está na última conferência. Clique em Conferir de novo.")
    return r, o


@rota("POST", "/api/aceite/revisar-textos")
def revisar_textos(req):
    """Só lê: passa o corretor local nas Soluções da última conferência."""
    # 16/11/2026 (Fragoso): a verificação roda também nas OS bloqueadas, para dar para ajustar antes de liberar.
    textos = {f"{r['fap']}|{o['id']}": o.get("_solucao") or "" for r in ESTADO["resultados"].values() for o in r["os"]}
    if not textos:
        raise ErroUsuario("Clique em Conferir antes de revisar os textos.")

    def trabalho(t):
        import revisor_texto
        t.log(f"Revisando {len(textos)} texto(s) neste computador. Nada é gravado nesta etapa.")
        revisoes = revisor_texto.revisar_varios(textos, t.log)
        for k, v in revisoes.items():
            v["original"] = textos[k]
        t.log("Comparando a Solução com o título e o Detalhamento das tarefas (só leitura)...")
        aderencias, sem_referencia, tarefas = _aderencias(_login(_core(), t), t, revisoes)
        indicios = {}
        _revisar_com_ia(t, textos, revisoes, aderencias, sem_referencia, tarefas, indicios)
        correcoes = _alerta_correcao(t, textos, revisoes, indicios)
        ESTADO["correcoes"] = correcoes
        # 15/12/2026 (Fragoso): os detalhes dos ajustes ficam guardados em dados/; a tela mostra só o total por consultor.
        totais = None
        try:
            import painel_ajustes
            ajustes, totais = painel_ajustes.montar(ESTADO["resultados"].values(), revisoes, aderencias, correcoes)
            painel_ajustes.guardar(ajustes, t.log)
        except Exception as e:   # o painel nunca derruba a revisão
            t.log(f"Aviso: o painel de ajustes falhou ({e.__class__.__name__}: {e}).")
        ESTADO["sem_referencia"] = sem_referencia
        ESTADO["aderencias"] = aderencias   # 11/11/2026: o título também pode ser ajustado no "Conferir aderência"
        ESTADO["revisado"] = True
        marcar_uso("aceite")
        return {"mensagem": f"Revisão concluída: {len(revisoes)} de {len(textos)} texto(s) com ajuste ou ponto a conferir e "
                            f"{len(aderencias)} para conferir a aderência à demanda"
                            + (f", {len(correcoes)} com CORREÇÃO/BUG no texto (destacadas em vermelho)" if correcoes else "") + ". Nada foi gravado.",
                "resultado": {"revisoes": revisoes, "aderencias": aderencias, "sem_referencia": sem_referencia, "correcoes": correcoes, "ajustes_por_consultor": totais}}

    t = GERENTE.iniciar("aceite_revisar", "Aceite de OS - revisão dos textos", trabalho, pasta=PASTAS["aceite"])
    return 200, {"tarefa": t.id}


@rota("GET", "/api/aceite/ajustes/historico")
def historico_ajustes(req):
    """Excel do histórico de ajustes guardado em dados/ (a tela baixa a partir do base64)."""
    import base64
    import painel_ajustes
    conteudo, n = painel_ajustes.excel()
    if not n:
        raise ErroUsuario("Ainda não há ajustes guardados. O histórico começa no próximo Revisar textos.")
    return 200, {"nome": f"historico_ajustes_aceite_{datetime.now():%Y%m%d_%H%M}.xlsx", "linhas": n, "conteudo_b64": base64.b64encode(conteudo).decode("ascii")}


def _marcar_ajustes(order_id, **op):
    try:
        import painel_ajustes
        painel_ajustes.marcar_gravado(order_id, **op)
    except ImportError:
        pass


def _aderencias(token, t, revisoes):
    """
    Aderência da Solução à demanda (10/11/2026): acha a tarefa pela TAG do lançamento original e compara com o título
    e o Detalhamento. Só lê. Falha em uma OS não derruba a revisão.
    """
    import requests
    from concurrent.futures import ThreadPoolExecutor
    import aderencia_texto as AT
    from app_conferencia import _tag_do_lancamento
    from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
    cache, alvos, sem_tarefa = {}, [], 0
    for r in ESTADO["resultados"].values():
        for o in r["os"]:
            pedido = {"implantation_id": r["impl_id"], "person_name": o.get("_executante"), "application_code": o.get("application_code")}
            try:
                tag = _tag_do_lancamento(token, cache, pedido, o.get("date_done"), o.get("_inicio"))
            except Exception:
                tag = None
            if tag and (o.get("_solucao") or "").strip():
                alvos.append((f"{r['fap']}|{o['id']}", tag, o["_solucao"]))
            else:
                sem_tarefa += 1

    def ler(item):
        k, tag, sol = item
        try:
            resp = requests.get(f"{CLICKUP_API}/task/{tag}", headers=CLICKUP_HEADERS, timeout=20)
            resp.raise_for_status()
            tarefa = resp.json()
        except requests.RequestException:
            return k, None, sol
        det = next((c.get("value") or "" for c in tarefa.get("custom_fields") or [] if c.get("name") == "Detalhamento"), "")
        return k, (tarefa.get("name") or "", str(det or ""), tarefa.get("url") or f"https://app.clickup.com/t/{tag}", tag), sol

    termos = AT.termos()
    saida, sem_ref, todas, contagem = {}, {}, {}, {"conferir": 0, "ok": 0, "ignorar": 0, "falha": 0}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for k, dados, sol in ex.map(ler, alvos):
            if dados is None:
                contagem["falha"] += 1
                continue
            todas[k] = {"titulo": dados[0], "detalhamento": dados[1], "url": dados[2], "tarefa": dados[3], "solucao": sol}
            situacao = AT.avaliar(dados[0], dados[1], sol, termos)
            contagem[situacao] += 1
            if situacao == "conferir":
                saida[k] = {"titulo": dados[0], "detalhamento": dados[1], "url": dados[2], "tarefa": dados[3], "solucao": sol}
            elif situacao == "ignorar":
                texto_base = (revisoes.get(k) or {}).get("sugerido") or sol
                novo_titulo, novo_detalhe = AT.sugerir(dados[0], dados[1], texto_base, termos)
                sem_ref[k] = {"titulo": dados[0], "detalhamento": dados[1], "url": dados[2], "tarefa": dados[3], "motivo": AT.motivo_sem_referencia(dados[0], dados[1], termos),
                              "sugestao_titulo": novo_titulo, "sugestao_detalhamento": novo_detalhe}
    t.log(f"Aderência: {contagem['conferir']} a conferir, {contagem['ok']} ok, {contagem['ignorar']} sem boa referência, "
          f"{sem_tarefa} sem tarefa localizada, {contagem['falha']} com falha de leitura.")
    return saida, sem_ref, todas


def _alerta_correcao(t, textos, revisoes, indicios):
    """01/12/2026 (Fragoso): Solução com "correção", erro, problema, defeito, bug etc. Destaque, sugestão e e-mail. Só lê."""
    try:
        import alerta_correcao
    except ImportError:
        t.log("Alerta de correção/bug não instalado.")
        return {}
    info = {}
    for r in ESTADO["resultados"].values():
        for o in r["os"]:
            info[f"{r['fap']}|{o['id']}"] = {"fap": r["fap"], "parceiro": r["parceiro"], "os": o.get("numos_sankhya"),
                                             "data": o.get("date_done"), "executante": o.get("_executante")}
    try:
        return alerta_correcao.verificar(t, {k: v for k, v in textos.items() if (v or "").strip()}, revisoes, info, indicios)
    except Exception as e:   # o alerta nunca derruba a revisão
        t.log(f"Aviso: o alerta de correção/bug falhou ({e.__class__.__name__}: {e}).")
        return {}


def _revisar_com_ia(t, textos, revisoes, aderencias, sem_referencia, tarefas, indicios=None):
    """
    16/11/2026 (Fragoso): com a chave do Gemini no cofre, a IA corrige a Solução (concordância, ortografia, pontuação)
    e sugere título para a tarefa quando o atual não descreve a demanda. Substitui a sugestão do corretor local só
    quando responde; qualquer falha mantém a do corretor. Nada é gravado aqui: tudo passa pela aprovação na tela.
    """
    try:
        import ia_revisao
    except ImportError:   # 19/11/2026: instalação sem o módulo de IA segue só com o corretor local
        t.log("Revisão por IA não instalada: fica só o corretor local.")
        return
    if not ia_revisao.disponivel():
        t.log("Revisão por IA desligada (sem chave do Gemini no cofre): fica só o corretor local.")
        return
    from concurrent.futures import ThreadPoolExecutor
    import revisor_texto
    glossario = revisor_texto.glossario()
    siglas = glossario["siglas"]
    itens = [(k, sol) for k, sol in textos.items() if (sol or "").strip()]
    t.log(f"Revisando {len(itens)} Solução(ões) com IA (Gemini). O texto, o título e o Detalhamento saem do computador para o Google.")

    import threading
    # 25/11/2026: várias Soluções por chamada (a cota grátis do Gemini conta chamadas por dia e por modelo) e,
    # com 3 lotes seguidos falhando sem nenhum acerto, a IA para nesta rodada em vez de insistir em todas.
    parar = threading.Event()
    seguidas = {"n": 0, "ok": 0}
    trava = threading.Lock()
    lotes = [itens[n:n + ia_revisao.LOTE] for n in range(0, len(itens), ia_revisao.LOTE)]

    def lote(grupo):
        if parar.is_set():
            return [(k, None, "IA interrompida nesta rodada (falhas seguidas)") for k, _ in grupo]
        pedido = []
        for n, (k, sol) in enumerate(grupo, 1):
            tar = tarefas.get(k) or {}
            pedido.append({"id": str(n), "solucao": sol, "titulo": tar.get("titulo") or "", "detalhamento": tar.get("detalhamento") or ""})
        try:
            res = ia_revisao.revisar_lote(pedido)
        except Exception as e:   # uma falha não derruba a revisão
            with trava:
                seguidas["n"] += 1
                if seguidas["n"] >= 3 and not seguidas["ok"]:
                    parar.set()
            return [(k, None, str(e)) for k, _ in grupo]
        with trava:
            seguidas["n"], seguidas["ok"] = 0, seguidas["ok"] + 1
        return [(k, res.get(str(n)), None if res.get(str(n)) else "a IA não devolveu este caso no lote")
                for n, (k, _) in enumerate(grupo, 1)]

    corrigidos, titulos, falhas = 0, 0, []
    with ThreadPoolExecutor(max_workers=2) as ex:
        resultados = (r for grupo in ex.map(lote, lotes) for r in grupo)
        for i, (k, res, erro) in enumerate(resultados, 1):
            if i % 10 == 0:
                t.log(f"  IA: {i}/{len(itens)}")
            if erro:
                falhas.append(erro)
                continue
            if indicios is not None and (res.get("indicio_bug") or "").strip():
                indicios[k] = res["indicio_bug"].strip()[:300]   # 01/12/2026: alerta de correção/bug
            novo = (res.get("solucao_corrigida") or "").strip()
            original = textos[k]
            mudancas = [{"de": m.get("de", ""), "para": m.get("para", ""), "motivo": "IA"} for m in res.get("mudancas") or []]
            # 11/12/2026 (Fragoso): Solução toda em MAIÚSCULAS voltava da IA ainda em maiúsculas. Se a IA não converteu,
            # a Central converte para formato de frase (mantém siglas e códigos, como o corretor local) e avisa na tela.
            caixa = revisor_texto.em_caixa_alta(original)
            if caixa and novo and revisor_texto.em_caixa_alta(novo):
                novo = revisor_texto.normalizar_caixa(novo, siglas)
                for m in mudancas:
                    if m["para"].isupper():
                        m["para"] = revisor_texto.normalizar_caixa(m["para"], siglas)   # 1ª letra maiúscula (Fragoso, 11/12)
            # 15/12/2026 (Fragoso): os termos padrão (auxílio/apoio -> atendimento) valem também com a IA ligada,
            # inclusive quando ela não viu nada a corrigir.
            novo, trocas = revisor_texto.aplicar_trocas(novo or original, glossario)
            mudancas += trocas
            if novo and " ".join(novo.split()) != " ".join(original.split()):
                revisoes[k] = {"original": original, "sugerido": novo, "fonte": "IA", "caixa_alta": caixa, "conferir": [],
                               "ajustes": mudancas}
                corrigidos += 1
            elif k in revisoes and (revisoes[k].get("fonte") != "IA"):
                revisoes.pop(k, None)   # a IA leu e não viu o que corrigir: some o selo do corretor local
            titulo = (res.get("titulo_sugerido") or "").strip()
            tar = tarefas.get(k)
            if titulo and tar and titulo != tar["titulo"]:
                base = aderencias.get(k) or dict(tar)
                base.update(sugestao_ia_titulo=titulo[:200], motivo_ia=(res.get("motivo_titulo") or "").strip())
                aderencias[k] = base
                sem_referencia.pop(k, None)   # a janela do "Conferir aderência" passa a mostrar a sugestão da IA
                titulos += 1
    t.log(f"IA: {corrigidos} texto(s) com correção, {titulos} título(s) sugerido(s), {len(falhas)} falha(s).")
    if falhas:
        t.log(f"  Primeira falha da IA: {falhas[0]}")
    if parar.is_set():
        t.log("  A IA parou depois de 3 lotes seguidos sem nenhum acerto; o restante ficou só com o corretor local.")


def _dados_da_gravacao(token, core, r, o, original, texto, so_horario=False):
    """Confere se a OS pode ser alterada e monta o corpo igual ao da tela do Experience. Não grava nada."""
    from experience_api.orders import extrair_solucao, get_order_tasks, search_orders
    oid = int(o["id"])
    chk = core.post_com_retry(f"{core._BASE}/orders/check-edit", core.auth_headers(token), {"order_id": oid})
    if core._erro(chk):
        raise ErroUsuario(f"O Experience não liberou a edição: {core._erro(chk)}")
    c = chk.get("data") or {}
    motivos = [m for m, ok in (("o status do projeto não permite", c.get("impl_status_check")), ("o aceite não permite", c.get("acpt_status_check")),
                               ("a OS foi criada há mais de 30 dias", c.get("created_30days_check"))) if not ok]
    if c.get("accept_id") or c.get("accept_status"):
        motivos.append("a OS já tem aceite gerado")
    if c.get("has_integrated_orders") or c.get("was_integrated") or c.get("was_disputed"):
        motivos.append("o Experience marcou a OS como integrada ou contestada, caso ainda não testado")
    if motivos:
        raise ErroUsuario("Esta OS não pode ser alterada: " + "; ".join(motivos) + ".")
    tarefas = get_order_tasks(token, oid) or []
    # 02/12/2026 (Fragoso, OS 7204245): o Experience devolve a mesma Sub-OS repetida (até 20 cópias, bug conhecido de
    # /orders/{id}/tasks). Se todas as cópias são idênticas (data, horário, intervalo, texto e notas), é uma tarefa só e
    # a gravação segue. Se alguma for diferente, é OS com várias tarefas de verdade: continua bloqueado.
    copias = {(x.get("date_done"), x.get("hour_to_start"), x.get("hour_to_finish"), x.get("hour_to_lunch") or "00:00",
               x.get("additional_information") or "", x.get("additional_notes") or "") for x in tarefas}
    if len(copias) != 1:
        raise ErroUsuario(f"Esta OS tem {len(copias)} tarefas diferentes. Por segurança, corrija direto no Experience.")
    t = tarefas[0]
    info = t.get("additional_information") or ""
    if MARCADOR_SOLUCAO not in info and not so_horario:   # 16/11/2026: na correção de horário o texto não é tocado
        raise ErroUsuario("Não encontrei o início da Solução nesta OS. Corrija direto no Experience.")
    if " ".join(extrair_solucao(info).split()) != " ".join((original or "").split()):
        raise ErroUsuario("O texto desta OS mudou desde a conferência. Clique em Conferir de novo.")
    data_iso = datetime.strptime(t["date_done"], "%d/%m/%Y").date()
    linhas = []
    for integrada in ("S", ""):
        linhas += search_orders(token, [r["impl_id"]], data_iso.isoformat(), (data_iso + timedelta(days=1)).isoformat(), integrated=integrada) or []
    ordem = next((x for x in linhas if str(x.get("id") or x.get("order_id")) == str(oid)), None)
    if not ordem or not ordem.get("order_type_status") or not ordem.get("stage_id"):
        raise ErroUsuario("Não consegui ler o tipo e a etapa desta OS. Corrija direto no Experience.")
    return {"date_done": t["date_done"], "order_type": ordem["order_type_status"], "order_id": oid, "hour_to_start": t["hour_to_start"], "hour_to_finish": t["hour_to_finish"],
            "hour_to_lunch": t.get("hour_to_lunch") or "00:00", "additional_information": info if so_horario else info.split(MARCADOR_SOLUCAO, 1)[0] + MARCADOR_SOLUCAO + "\n" + texto,
            "additional_notes": t.get("additional_notes") or "", "implantation_id": r["impl_id"], "person_id": core.SOLICITANTE_PERSON_ID, "has_order_type_changed": False,
            "is_accept_os_exclusion_confirmed": False, "accept_os_id": None, "accept_status": None, "stage_id": ordem["stage_id"], "has_integrated_orders": False}


CAMPO_OBS_CLICKUP = "3578f234-88e7-4d88-aabe-a61713834101"  # X-Observações OS
MARCADOR_OBS = "Solução:\n"


def _atualizar_observacoes(token, r, o, texto):
    """
    10/11/2026 (Fragoso): depois de corrigir a OS, troca só a parte da Solução no X-Observações OS da tarefa, mantendo
    número da OS, horário e tempo. A OS já está gravada: uma falha aqui vira aviso. Devolve (ok, mensagem).
    """
    import re
    import requests
    from app_conferencia import _tag_do_lancamento
    from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
    pedido = {"implantation_id": r["impl_id"], "person_name": o.get("_executante"), "application_code": o.get("application_code")}
    try:
        tag = _tag_do_lancamento(token, {}, pedido, o.get("date_done"), o.get("_inicio"))
        if not tag:
            return False, "não localizei a tarefa no ClickUp; ajuste o X-Observações OS à mão"
        url = f"{CLICKUP_API}/task/{tag}"
        leitura = requests.get(url, headers=CLICKUP_HEADERS, timeout=20)
        leitura.raise_for_status()
        atual = next((c.get("value") or "" for c in leitura.json().get("custom_fields") or [] if c.get("id") == CAMPO_OBS_CLICKUP), "")
        if not str(atual).strip():
            return True, "X-Observações OS ainda vazio; a Conferência preenche"
        num = re.search(r"OS (\d+)\]", atual)
        if num and str(o.get("numos_sankhya")) != num.group(1):
            return False, f"o X-Observações OS da tarefa é da OS {num.group(1)}; ajuste à mão"
        if MARCADOR_OBS not in atual:
            return False, "o X-Observações OS está em outro formato; ajuste à mão"
        novo = atual.split(MARCADOR_OBS, 1)[0] + MARCADOR_OBS + texto
        if novo.strip() == atual.strip():
            return True, "X-Observações OS já estava igual"
        grava = requests.post(f"{url}/field/{CAMPO_OBS_CLICKUP}", headers=CLICKUP_HEADERS, json={"value": novo}, timeout=30)
        grava.raise_for_status()
        return True, "X-Observações OS atualizado no ClickUp"
    except requests.RequestException as e:
        return False, f"falha ao atualizar o ClickUp ({e.__class__.__name__}); ajuste o X-Observações OS à mão"


CAMPO_DETALHAMENTO_CLICKUP = "e74bba2f-032d-4e2e-8f37-ec19011312c0"


def _barrar_acento_quebrado(*textos):
    """04/12/2026 (Fragoso): nada com acento quebrado ("integraÃ§Ã£o") vai para o ClickUp ou o Experience."""
    if any(tem_mojibake(t) for t in textos):
        raise ErroUsuario("O texto tem acentos quebrados (ex.: \"Ã§\" no lugar de \"ç\"). Corrija na caixa ou clique em Conferir de novo. Nada foi gravado.")


@rota("POST", "/api/aceite/tarefa/ajustar")
def ajustar_tarefa(req):
    """Grava no ClickUp o título e o Detalhamento aprovados na tela, tarefa a tarefa. Só muda o que foi alterado."""
    import requests
    from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
    exigir_confirmacao(req)
    k = f"{req.corpo.get('fap')}|{req.corpo.get('os')}"
    # 11/11/2026: vale para o "Sem referência" e para o "Conferir aderência".
    a = ESTADO["sem_referencia"].get(k) or (ESTADO.get("aderencias") or {}).get(k)
    if not a or not a.get("tarefa"):
        raise ErroUsuario("Esta tarefa não está na última verificação. Clique em Conferir de novo.")
    titulo, detalhamento = (req.corpo.get("titulo") or "").strip(), (req.corpo.get("detalhamento") or "").strip()
    if not titulo or len(titulo) > 200 or len(detalhamento) > LIMITE_SOLUCAO:
        raise ErroUsuario("Confira o título (até 200 caracteres) e o Detalhamento.")
    _barrar_acento_quebrado(titulo, detalhamento)
    url = f"{CLICKUP_API}/task/{a['tarefa']}"

    def ler():
        resp = requests.get(url, headers=CLICKUP_HEADERS, timeout=20)
        resp.raise_for_status()
        dados = resp.json()
        return dados.get("name") or "", next((str(c.get("value") or "") for c in dados.get("custom_fields") or [] if c.get("id") == CAMPO_DETALHAMENTO_CLICKUP), "")

    try:
        nome_atual, det_atual = ler()
        if nome_atual != a["titulo"] or det_atual.strip() != a["detalhamento"].strip():
            raise ErroUsuario("A tarefa mudou no ClickUp desde a verificação. Clique em Conferir de novo.")
        mudou = []
        if detalhamento != det_atual.strip():
            requests.post(f"{url}/field/{CAMPO_DETALHAMENTO_CLICKUP}", headers=CLICKUP_HEADERS, json={"value": detalhamento}, timeout=30).raise_for_status()
            mudou.append("Detalhamento")
        if titulo != nome_atual:
            requests.put(url, headers=CLICKUP_HEADERS, json={"name": titulo}, timeout=30).raise_for_status()
            mudou.append("título")
        if not mudou:
            raise ErroUsuario("Nada foi alterado.")
        nome_novo, det_novo = ler()
    except requests.RequestException as e:
        raise ErroUsuario(f"O ClickUp recusou a alteração ({e.__class__.__name__}). Confira a tarefa antes de tentar de novo.")
    if nome_novo != titulo or det_novo.strip() != detalhamento:
        raise ErroUsuario("O ClickUp respondeu OK, mas o texto lido de volta é diferente. Confira a tarefa.")
    with open(os.path.join(PASTA_DADOS, "tarefa_ajustes.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "tarefa": a["tarefa"], "chave": k, "titulo_antes": a["titulo"], "titulo_depois": titulo,
                            "detalhamento_antes": a["detalhamento"], "detalhamento_depois": detalhamento}, ensure_ascii=False) + "\n")
    if titulo != a["titulo"]:
        _marcar_ajustes(req.corpo.get("os"), titulo=True)
    ESTADO["sem_referencia"].pop(k, None)
    aderente = None
    if k in (ESTADO.get("aderencias") or {}):
        # Reavalia a aderência com o título/Detalhamento novos: se passou, o selo some.
        import aderencia_texto as AT
        sol = ESTADO["aderencias"][k].get("solucao") or ""
        aderente = AT.avaliar(titulo, detalhamento, sol, AT.termos()) == "ok"   # "ignorar" (título genérico) não conta como aderente
        if aderente:
            ESTADO["aderencias"].pop(k, None)
        else:
            ESTADO["aderencias"][k].update(titulo=titulo, detalhamento=detalhamento)
    marcar_uso("aceite")
    msg = f"{' e '.join(mudou).capitalize()} atualizado(s) no ClickUp."
    if aderente is not None:
        msg += " Agora a Solução tem aderência à tarefa." if aderente else " A Solução ainda não tem palavras em comum com a tarefa (ou o título ficou genérico): confira."
    return 200, {"mensagem": msg, "aderente": aderente}


@rota("POST", "/api/aceite/solucao/gravar")
def gravar_solucao(req):
    """Grava no Experience o texto aprovado na tela. Não gera aceite nem envia e-mail."""
    exigir_confirmacao(req)
    original, texto = req.corpo.get("original") or "", (req.corpo.get("texto") or "").strip()
    if not texto or len(texto) > LIMITE_SOLUCAO:
        raise ErroUsuario(f"O texto precisa ter de 1 a {LIMITE_SOLUCAO} caracteres.")
    if texto == original.strip():
        raise ErroUsuario("O texto não mudou.")
    _barrar_acento_quebrado(texto)
    r, o = _localizar_os(req.corpo.get("fap"), req.corpo.get("os"))
    import requests
    from experience_api.orders import extrair_solucao, get_order_tasks
    from credenciais import EXPERIENCE_USER, EXPERIENCE_PASS
    core = _core()
    token = core.exp.login(EXPERIENCE_USER, EXPERIENCE_PASS)
    if not token:
        raise ErroUsuario("Falha no login do Experience.")
    corpo = _dados_da_gravacao(token, core, r, o, original, texto)
    resp = requests.post(f"{core._BASE}/orders/update", headers=core.auth_headers(token), json=corpo, timeout=60)  # sem repetição automática
    body = core._safe_json(resp)
    if resp.status_code != 200 or core._erro(body):
        raise ErroUsuario(f"O Experience recusou a alteração: {core._erro(body) or resp.status_code}. Nada foi registrado como corrigido.")
    agora = extrair_solucao((get_order_tasks(token, int(o["id"])) or [{}])[0].get("additional_information"))
    if " ".join(agora.split()) != " ".join(texto.split()):
        raise ErroUsuario("O Experience respondeu OK, mas o texto lido de volta é diferente. Confira esta OS na tela do Experience.")
    o["_solucao"] = agora
    clickup_ok, clickup_msg = _atualizar_observacoes(token, r, o, agora)
    with open(os.path.join(PASTA_DADOS, "solucao_correcoes.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "fap": r["fap"], "order_id": o["id"], "os": o.get("numos_sankhya"), "antes": original, "depois": agora, "clickup": clickup_msg}, ensure_ascii=False) + "\n")
    # 01/12/2026: o alerta de correção/bug é refeito com o texto gravado (a indicação da IA não vale mais).
    correcao = []
    try:
        import alerta_correcao
        correcao = alerta_correcao.achar(agora)
    except ImportError:
        pass
    k = f"{r['fap']}|{o['id']}"
    if correcao:
        ESTADO["correcoes"][k] = {"original": agora, "termos": correcao, "indicio_ia": "", "sugerido": alerta_correcao.sugestao_reserva(agora),
                                  "fonte": "troca simples", "motivo": "texto gravado ainda tem esses termos"}
        ESTADO["correcoes"][k]["restam"] = alerta_correcao.achar(ESTADO["correcoes"][k]["sugerido"])
    else:
        ESTADO["correcoes"].pop(k, None)
    _marcar_ajustes(o["id"], ainda_tem_correcao=bool(correcao))
    marcar_uso("aceite")
    return 200, {"solucao": agora, "clickup_ok": clickup_ok, "correcao": ESTADO["correcoes"].get(k), "mensagem": f"Solução da OS {o.get('numos_sankhya')} corrigida no Experience. {clickup_msg}. Nenhum aceite foi gerado."}


def _hhmm(v, campo):
    import re
    v = (v or "").strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ErroUsuario(f"{campo}: use HH:MM (ex.: 14:00).")
    return v


@rota("POST", "/api/aceite/horario/gravar")
def gravar_horario(req):
    """
    16/11/2026 (Fragoso): corrige início, fim e intervalo de uma OS no Experience, direto da tela do Aceite.
    Mesmas travas da correção da Solução (check-edit, OS sem aceite, uma tarefa só, OS igual à da conferência),
    o texto da OS não muda, relê depois e registra em dados\\horario_correcoes.jsonl. Não gera aceite.
    """
    exigir_confirmacao(req)
    inicio, fim = _hhmm(req.corpo.get("inicio"), "Início"), _hhmm(req.corpo.get("fim"), "Fim")
    intervalo = _hhmm(req.corpo.get("intervalo") or "00:00", "Intervalo")
    realizado = _min(fim) - _min(inicio) - _min(intervalo)
    if realizado <= 0:
        raise ErroUsuario("O fim precisa ser depois do início, descontado o intervalo.")
    r, o = _localizar_os(req.corpo.get("fap"), req.corpo.get("os"))
    antes = {"inicio": o.get("_inicio"), "fim": o.get("_fim"), "intervalo": o.get("_intervalo"), "realizado": o.get("diff_time")}
    if (req.corpo.get("inicio_antes") or "") != (antes["inicio"] or "") or (req.corpo.get("fim_antes") or "") != (antes["fim"] or ""):
        raise ErroUsuario("O horário desta OS mudou desde a conferência. Clique em Conferir de novo.")
    if (inicio, fim, intervalo) == (antes["inicio"], antes["fim"], antes["intervalo"] or "00:00"):
        raise ErroUsuario("O horário não mudou.")
    import requests
    from experience_api.orders import get_order_tasks
    from credenciais import EXPERIENCE_USER, EXPERIENCE_PASS
    core = _core()
    token = core.exp.login(EXPERIENCE_USER, EXPERIENCE_PASS)
    if not token:
        raise ErroUsuario("Falha no login do Experience.")
    sol = o.get("_solucao") or ""
    corpo = _dados_da_gravacao(token, core, r, o, sol, sol, so_horario=True)   # texto da OS vai intacto
    if corpo["hour_to_start"] != antes["inicio"] or corpo["hour_to_finish"] != antes["fim"]:
        raise ErroUsuario("O horário desta OS no Experience não é o da conferência. Clique em Conferir de novo.")
    corpo.update(hour_to_start=inicio, hour_to_finish=fim, hour_to_lunch=intervalo)
    resp = requests.post(f"{core._BASE}/orders/update", headers=core.auth_headers(token), json=corpo, timeout=60)  # sem repetição automática
    body = core._safe_json(resp)
    if resp.status_code != 200 or core._erro(body):
        raise ErroUsuario(f"O Experience recusou a alteração: {core._erro(body) or resp.status_code}. Nada foi alterado.")
    agora = (get_order_tasks(token, int(o["id"])) or [{}])[0]
    if agora.get("hour_to_start") != inicio or agora.get("hour_to_finish") != fim or (agora.get("hour_to_lunch") or "00:00") != intervalo:
        raise ErroUsuario("O Experience respondeu OK, mas o horário lido de volta é diferente. Confira esta OS na tela do Experience.")
    # Atualiza a conferência em memória; o motor confere de novo no Experience antes de enviar.
    txt = f"{realizado // 60:02d}:{realizado % 60:02d}"
    o.update(_inicio=inicio, _fim=fim, _intervalo=intervalo, diff_time=txt)
    o["_realizado_ok"] = bool(core.REGEX_REALIZADO_OK.match(txt))
    o["_bloqueios"] = [b for b in (o.get("_bloqueios") or []) if not b.startswith("tempo quebrado")]
    if not o["_realizado_ok"]:
        o["_bloqueios"].append(f"tempo quebrado: Realizado {txt} (só vale :00 ou :30)")
    num = str(o.get("numos_sankhya"))
    r["bloqueios"] = [b for b in r["bloqueios"] if not (b.startswith("tempo quebrado:") and f"OS {num} " in b)]
    if not o["_realizado_ok"]:
        r["bloqueios"].append(f"tempo quebrado: OS {num} de {o.get('date_done')} com Realizado {txt}")
    alertas = [a for a in (o.get("_alertas") or []) if not a.startswith(("horas realizadas quebradas", f"{antes['realizado']} h sem intervalo"))]
    if realizado % 30:
        alertas.append(f"horas realizadas quebradas: {txt}")
    if realizado > 8 * 60 and intervalo == "00:00":
        alertas.append(f"{txt} h sem intervalo lançado")
    o["_alertas"] = alertas
    with open(os.path.join(PASTA_DADOS, "horario_correcoes.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "fap": r["fap"], "order_id": o["id"], "os": o.get("numos_sankhya"),
                            "data": o.get("date_done"), "antes": antes, "depois": {"inicio": inicio, "fim": fim, "intervalo": intervalo, "realizado": txt}},
                           ensure_ascii=False) + "\n")
    marcar_uso("aceite")
    return 200, {"linha": _linha(r), "mensagem": f"Horário da OS {num} corrigido no Experience: {inicio}–{fim}, intervalo {intervalo}, Realizado {txt}. "
                                                 "O X-Observações OS do ClickUp não foi alterado. Nenhum aceite foi gerado."}


@rota("POST", "/api/aceite/enviar")
def enviar(req):
    """Um aceite por OS (09/10/2026): itens = [{"fap": "27956", "os": <id da OS no Experience>}, ...]."""
    exigir_confirmacao(req)
    if not ESTADO.get("revisado"):
        raise ErroUsuario("A verificação dos textos precisa terminar antes do envio. Aguarde ou clique em Revisar textos.")
    itens = req.corpo.get("itens") or []
    if not itens:
        raise ErroUsuario("Nenhuma OS marcada.")
    selecionadas = []
    for it in itens:
        f, oid = str(it.get("fap") or ""), str(it.get("os") or "")
        r = ESTADO["resultados"].get(f)
        if not r:
            raise ErroUsuario(f"A FAP {f} não está na última conferência. Clique em Conferir de novo.")
        o = next((x for x in r["os"] if str(x["id"]) == oid), None)
        if _bloq_fap(r) or not o:
            raise ErroUsuario(f"A OS {oid} da FAP {f} não está pronta para envio.")
        # 16/11/2026 (Fragoso): OS bloqueada só vai se foi liberada na tela com os mesmos motivos de agora.
        liberar = [str(m) for m in (it.get("liberar") or [])]
        if o.get("_bloqueios") and sorted(liberar) != sorted(o["_bloqueios"]):
            raise ErroUsuario(f"A OS {o.get('numos_sankhya') or oid} da FAP {f} está bloqueada e não foi liberada: {'; '.join(o['_bloqueios'])}.")
        # 01/12/2026 (Fragoso): texto com correção/bug só vai se gravado sem os termos ou liberado na tela.
        cor = (ESTADO.get("correcoes") or {}).get(f"{f}|{oid}")
        if cor and not it.get("liberar_texto"):
            raise ErroUsuario(f"A OS {o.get('numos_sankhya') or oid} da FAP {f} tem correção/bug no texto "
                              f"({', '.join(cor.get('termos') or []) or 'indício apontado pela IA'}). Grave a sugestão ou libere o texto na tela.")
        selecionadas.append((r, oid, o, liberar if o.get("_bloqueios") else None, cor))
    for r, oid, o, liberar, cor in selecionadas:
        if liberar:
            _registrar_liberacao(r, o, liberar)
        if cor:
            _registrar_liberacao(r, o, [f"texto com correção/bug: {', '.join(cor.get('termos') or []) or cor.get('indicio_ia') or ''}"])

    def trabalho(t):
        core = _core()
        token = _login(core, t)
        ok_total, situacao = 0, {}
        for r, oid, _o, liberar, _cor in selecionadas:
            ok, msg = core.enviar_os(token, r, oid, liberar=liberar)
            t.log(msg)
            situacao[f"{r['fap']}|{oid}"] = "ENVIADA" if ok else "FALHOU"
            ok_total += ok
        t.adicionar_arquivo("Registro de envios (.jsonl)", core.ARQ_LOG_ENVIOS)
        marcar_uso("aceite")
        return {"mensagem": f"Envio concluído: {ok_total} de {len(selecionadas)} aceite(s) de OS enviado(s).",
                "resultado": {"situacao": situacao}}

    t = GERENTE.iniciar("aceite_enviar", "Aceite de OS - envio", trabalho, pasta=PASTAS["aceite"])
    return 200, {"tarefa": t.id}


def _registrar_liberacao(r, o, motivos):
    """16/11/2026: quem, quando, qual OS e qual regra foi ignorada. Fica em dados\\aceite_liberacoes.jsonl."""
    try:
        quem = os.getlogin()
    except OSError:
        quem = os.environ.get("USERNAME") or "?"
    with open(os.path.join(PASTA_DADOS, "aceite_liberacoes.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"quando": datetime.now().isoformat(timespec="seconds"), "usuario_windows": quem, "fap": r["fap"],
                            "parceiro": r["parceiro"], "order_id": o.get("id"), "os": o.get("numos_sankhya"), "data": o.get("date_done"),
                            "realizado": o.get("diff_time"), "regras_ignoradas": motivos}, ensure_ascii=False) + "\n")


# 11/11/2026: aceites contestados pelo cliente (aviso por e-mail, terças e quintas)
import aceite_contestados  # noqa: E402,F401
