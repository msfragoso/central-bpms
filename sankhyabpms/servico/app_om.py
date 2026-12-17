# -*- coding: utf-8 -*-
"""
Sankhya-OM: conexão por login assistido (ver om_sessao.py) e consulta das OS
da tela "Consulta de OS" (entidade ItemOrdemServico), igual à que a tela faz
ao clicar em Aplicar: período de execução + executantes + tempo gasto > 0.

A consulta devolve a mesma tabela que a conferência já recebia do Experience
ou da planilha exportada do OM (colunas "Dt execução", "Núm. OS", ...), então
o motor de conferencia_os não muda. Diferença: entram as OS de todas as FAPs,
inclusive de outras BPs (horas cruzadas), porque o filtro é por executante.
Só leitura.
"""
import re

from nucleo import CONFIG, ErroUsuario, rota
from om_sessao import OM

# Executantes marcados na Consulta de OS do Fragoso (HAR de 06/10/2026).
# Dá para trocar em config.json, chave "om_executantes" (lista de CODUSU).
EXECUTANTES_PADRAO = [5147, 5224, 11886, 6514, 9863, 5163, 12870, 8695, 12464, 10435, 8591, 4818, 9800, 5447, 3960]

CAMPOS = ["NUMOS", "NUMITEM", "INICEXEC", "HRINICIAL", "HRFINAL", "INTERVALO", "TEMPGASTO", "CODUSU",
          "Executante.NOMEUSU", "SOLUCAO", "OrdemServico.NUFAP", "OrdemServico.CODPARC",
          "OrdemServico.Parceiro.NOMEPARC"]


def executantes():
    lista = CONFIG.get("om_executantes") or EXECUTANTES_PADRAO
    return [int(x) for x in lista]


# 23/11/2026 (Fragoso): Marcelo liberado na Conferência de OS. O CODUSU dele no OM não estava
# na lista acima e não é conhecido aqui, então entra pelo nome de usuário (NOMEUSU, padrão
# NOME.SOBRENOME). Dá para trocar em config.json, chave "om_executantes_nomes" (padrões LIKE).
# 07/12/2026 (Fragoso): Filipe Capulo liberado na Conferência de OS, pelo mesmo caminho.
EXECUTANTES_NOMES_PADRAO = ["MARCELO%FRAGOSO%", "FILIPE%CAPULO%"]
# 01/12/2026 (Fragoso, caso João Pedro Teixeira): além da lista fixa, a conferência passa os
# responsáveis do ClickUp do período (conferencia_os/consultores_auto.py). Cada um é buscado
# pelo e-mail Sankhya (TSIUSU.EMAIL) e pelo usuário provável (parte antes do @ / NOME.SOBRENOME).
# Nível 0 = nomes + e-mails; 1 = só nomes (se o OM recusar o campo EMAIL); 2 = só a lista de CODUSU.
_NIVEL_FILTRO = 0
_IDENTIDADES = []          # [(nome ClickUp, e-mail, [NOMEUSU])] da conferência em andamento
_SUBCONSULTA_NOMES_OK = True  # compatibilidade: False quando o OM recusou a busca por nome


def executantes_nomes():
    lista = CONFIG.get("om_executantes_nomes")
    if lista is None:
        lista = EXECUTANTES_NOMES_PADRAO
    # só letras, números, ponto, % e _ (vai dentro do SQL do OM)
    return [p for p in (re.sub(r"[^A-Z0-9.%_]", "", str(x).upper()) for x in lista) if p.strip("%")]


def _limpo(txt, extra=""):
    return re.sub(r"[^A-Z0-9._" + extra + "]", "", str(txt).upper())


def _filtro_executantes(codusus):
    filtro = f"this.CODUSU IN ({','.join(map(str, codusus))})"
    if _NIVEL_FILTRO >= 2:
        return filtro
    conds = [f"UPPER(U.NOMEUSU) LIKE '{n}'" for n in executantes_nomes()]
    usuarios = sorted({_limpo(u) for _, _, us in _IDENTIDADES for u in us if _limpo(u)})
    if usuarios:
        conds.append("UPPER(U.NOMEUSU) IN (" + ",".join(f"'{u}'" for u in usuarios) + ")")
    if _NIVEL_FILTRO == 0:
        emails = sorted({_limpo(e, "@-") for _, e, _ in _IDENTIDADES if e and _limpo(e, "@-")})
        if emails:
            conds.append("UPPER(U.EMAIL) IN (" + ",".join(f"'{e}'" for e in emails) + ")")
    if conds:
        filtro = f"({filtro} OR this.CODUSU IN (SELECT U.CODUSU FROM TSIUSU U WHERE {' OR '.join(conds)}))"
    return filtro


def _hhmm(valor):
    """800 -> '08:00', 1830 -> '18:30' (formato HHMM do OM)."""
    s = re.sub(r"\D", "", str(valor or ""))
    if not s:
        return ""
    s = s.zfill(4)
    return f"{s[:-2].zfill(2)}:{s[-2:]}"


def _minutos(valor):
    """TEMPGASTO vem em minutos: 480 -> '08:00'."""
    try:
        m = int(float(valor))
    except (TypeError, ValueError):
        return ""
    return f"{m // 60:02d}:{m % 60:02d}"


def buscar_os(data_ini, data_fim, log=print, identidades=None):
    """Devolve (DataFrame no formato da conferência, total de OS lidas).
    identidades: responsáveis do ClickUp do período, ver consultores_auto.identidades_om."""
    global _NIVEL_FILTRO, _IDENTIDADES, _SUBCONSULTA_NOMES_OK
    codusus = executantes()
    _IDENTIDADES = list(identidades or [])
    _NIVEL_FILTRO = 0
    log(f"Consultando OS no Sankhya-OM de {data_ini:%d/%m/%Y} a {data_fim:%d/%m/%Y} "
        f"({len(codusus)} executante(s) fixos + {len(_IDENTIDADES)} responsável(is) do ClickUp)...")
    # 26/10/2026 (caso Jean, OS 7184247 de 15/10 sumida da conferência de 01 a 20/10): o OM
    # devolve no máximo 150 linhas por consulta e informa total=150, sem avisar que cortou.
    # Consulta em blocos de até 7 dias; bloco que bater no teto é dividido de novo (até 1 dia).
    try:
        linhas, i = _buscar_em_blocos(codusus, data_ini, data_fim, log), {c: n for n, c in enumerate(CAMPOS)}
    finally:
        _SUBCONSULTA_NOMES_OK = _NIVEL_FILTRO < 2
    total = len(linhas)
    if _NIVEL_FILTRO == 1:
        log("⚠ O OM não aceitou a busca pelo e-mail: consultores novos foram buscados só pelo usuário (NOME.SOBRENOME).")
    elif _NIVEL_FILTRO >= 2 and (executantes_nomes() or _IDENTIDADES):
        log("⚠ O OM não aceitou a busca por nome/e-mail: só entraram as OS da lista fixa de executantes.")
    if executantes_nomes() and _NIVEL_FILTRO < 2:
        n = sum(1 for l in linhas if "MARCELO" in str(l[i["Executante.NOMEUSU"]]).upper())
        log(f"  Marcelo: {n} OS no período.")
    _log_por_responsavel(linhas, i, log)
    return _montar_df(linhas, i, total, log)


def _log_por_responsavel(linhas, i, log):
    """Quantas OS vieram de cada responsável do ClickUp que a lista fixa não cobre (só log)."""
    if not _IDENTIDADES:
        return
    from collections import Counter
    usuarios = Counter(str(l[i["Executante.NOMEUSU"]]).upper() for l in linhas)
    sem_os = []
    for nome, email, us in _IDENTIDADES:
        n = sum(usuarios.get(u, 0) for u in us)
        if n:
            log(f"  {nome}: {n} OS no OM ({', '.join(u for u in us if usuarios.get(u))}).")
        else:
            sem_os.append(nome)
    if sem_os:
        log("  Sem OS no OM pelo usuário provável (pode ter vindo pelo e-mail ou pela lista fixa, "
            "ou não apontou no período): " + ", ".join(sem_os) + ".")


TETO_OM = 150


def _consultar_bloco(codusus, data_ini, data_fim, campos=None):
    corpo = {
        "dataSetID": "001", "entityName": "ItemOrdemServico", "standAlone": True, "fields": campos or CAMPOS,
        "tryJoinedFields": True, "parallelLoader": True,
        "crudListener": "br.com.sankhya.mgeserv.model.helpper.OSCRUDListener",
        "criteria": {
            "expression": (f"(this.INICEXEC >= ? AND this.INICEXEC <= ? AND {_filtro_executantes(codusus)}) "
                           f"AND (ItemOrdemServico.TEMPGASTO > 0)"),
            "parameters": [{"type": "D", "value": f"{data_ini:%d/%m/%Y}"},
                           {"type": "D", "value": f"{data_fim:%d/%m/%Y}"}],
        },
        "txProperties": {"nome.tela": "ConsultaOs"},
        "ignoreListenerMethods": "interceptMetadata", "useDefaultRowsLimit": False,
    }
    extra = {"application": "ConsultaOS", "resourceID": "br.com.sankhya.os.con.consultaOs",
             "allowConcurrentCalls": "true"}
    global _NIVEL_FILTRO
    try:
        resp = OM.chamar("DatasetSP.loadRecords", corpo, extra)
    except Exception as e:
        tem_extra = bool(executantes_nomes() or _IDENTIDADES)
        if _NIVEL_FILTRO >= 2 or not tem_extra:
            raise
        # OM recusou a subconsulta: tenta sem o e-mail; depois só com a lista de CODUSU, como antes.
        _NIVEL_FILTRO += 1
        print(f"⚠ OM recusou a busca de executante (nível {_NIVEL_FILTRO - 1}: {e}); tentando de novo mais simples.")
        return _consultar_bloco(codusus, data_ini, data_fim, campos)
    corpo_resp = resp.get("responseBody") or {}
    return corpo_resp.get("result") or []


def _buscar_em_blocos(codusus, data_ini, data_fim, log, campos=None):
    from datetime import timedelta
    linhas, vistos = [], set()
    pendentes = []
    d = data_ini
    while d <= data_fim:
        pendentes.append((d, min(d + timedelta(days=6), data_fim)))
        d += timedelta(days=7)
    while pendentes:
        a, b = pendentes.pop(0)
        lote = _consultar_bloco(codusus, a, b, campos)
        if len(lote) >= TETO_OM and a < b:
            meio = a + timedelta(days=(b - a).days // 2)
            pendentes[:0] = [(a, meio), (meio + timedelta(days=1), b)]
            continue
        if len(lote) >= TETO_OM:
            log(f"⚠ Em {a:%d/%m/%Y} o OM devolveu {len(lote)} OS (o teto da consulta): pode faltar OS nesse dia.")
        for l in lote:
            chave = (l[0], l[1])  # NUMOS, NUMITEM
            if chave not in vistos:
                vistos.add(chave)
                linhas.append(l)
    return linhas


def _montar_df(linhas, i, total, log):
    import pandas as pd
    from dados_conferencia import _garantir_coluna_tag_clickup, eh_pessoa_excluida_sankhya
    registros, excluidas = [], 0
    for l in linhas:
        nome = l[i["Executante.NOMEUSU"]]
        if eh_pessoa_excluida_sankhya(nome):
            excluidas += 1
            continue
        registros.append({
            "Dt execução": l[i["INICEXEC"]],
            "Núm. OS": l[i["NUMOS"]],
            "Sub-OS": l[i["NUMITEM"]],
            "Nome (Executante)": nome,
            "Número Unico FAP": l[i["OrdemServico.NUFAP"]],
            "Nome Parceiro (Parceiro)": l[i["OrdemServico.Parceiro.NOMEPARC"]],
            "Cód. Parceiro": l[i["OrdemServico.CODPARC"]],
            "Tempo gasto": _minutos(l[i["TEMPGASTO"]]),
            "Hora Inicial": _hhmm(l[i["HRINICIAL"]]),
            "Hora Final": _hhmm(l[i["HRFINAL"]]),
            "Intervalo": _hhmm(l[i["INTERVALO"]]),
            "Nro.único do pedido": "",
            "Solução": l[i["SOLUCAO"]],
        })
    if excluidas:
        log(f"  {excluidas} OS de pessoas excluídas (Elson) ignoradas.")
    colunas = ["Dt execução", "Núm. OS", "Sub-OS", "Nome (Executante)", "Número Unico FAP",
               "Nome Parceiro (Parceiro)", "Cód. Parceiro", "Tempo gasto", "Hora Inicial", "Hora Final", "Intervalo",
               "Nro.único do pedido", "Solução"]
    df = _garantir_coluna_tag_clickup(pd.DataFrame(registros, columns=colunas))
    log(f"{len(df)} OS lidas do Sankhya-OM (de {len(set(df['Número Unico FAP']))} FAP(s)). Nada foi alterado no OM.")
    return df, total


@rota("POST", "/api/om/conectar")
def conectar(req):
    OM.conectar()
    return 200, OM.status()


@rota("POST", "/api/om/ocultar")
def ocultar(req):
    OM.ocultar()
    return 200, OM.status()


@rota("GET", "/api/om/status")
def status(req):
    return 200, OM.status()


@rota("POST", "/api/om/teste")
def teste(req):
    """Consulta de leitura para conferir a conexão: devolve quantas OS há no período."""
    from nucleo import periodo_br
    ini, fim = periodo_br(req.corpo.get("de"), req.corpo.get("ate"))
    msgs = []
    df, total = buscar_os(ini, fim, msgs.append)
    if df is None:
        raise ErroUsuario("Sem resposta do OM.")
    amostra = df.head(5)[["Dt execução", "Núm. OS", "Nome (Executante)", "Número Unico FAP",
                          "Nome Parceiro (Parceiro)", "Hora Inicial", "Hora Final", "Tempo gasto"]]
    return 200, {"total": total, "lidas": len(df), "faps": sorted(set(map(str, df["Número Unico FAP"]))),
                 "os": [f"{o}/{s}" for o, s in zip(df["Núm. OS"], df["Sub-OS"])],
                 "amostra": amostra.to_dict("records"), "log": msgs}


@rota("GET", "/api/om/diagnostico")
def diagnostico(req):
    from om_sessao import diagnostico as d
    return 200, d()


# ----------------------------------------------------------------------------
# Relatório das OS de um parceiro (16/10/2026, pedido do Fragoso): as mesmas
# informações da tela Consulta de OS do OM, filtradas por parceiro. Só leitura.
# ----------------------------------------------------------------------------
def _html_relatorio_parceiro(parceiro, ini, fim, df, gerado_em):
    from html import escape as e

    def minutos(h):
        try:
            hh, mm = str(h).split(":")[:2]
            return int(hh) * 60 + int(mm)
        except ValueError:
            return 0
    total = sum(minutos(h) for h in df["Tempo gasto"])
    por_exec = df.groupby("Nome (Executante)")["Tempo gasto"].agg(lambda s: sum(minutos(h) for h in s))
    por_fap = df.groupby("Número Unico FAP")["Tempo gasto"].agg(lambda s: sum(minutos(h) for h in s))
    hm = lambda m: f"{m // 60:02d}:{m % 60:02d}"
    resumo = "".join(f"<tr><td>{e(str(k))}</td><td class='c'>{int((df['Nome (Executante)'] == k).sum())}</td>"
                     f"<td class='c'>{hm(v)}</td></tr>" for k, v in por_exec.sort_values(ascending=False).items())
    faps = " · ".join(f"FAP {e(str(k))}: {hm(v)}" for k, v in por_fap.items())
    linhas = "".join(
        f"<tr><td>{e(str(r['Dt execução']))}</td><td>{e(str(r['Núm. OS']))}</td><td>{e(str(r['Nome (Executante)']))}</td>"
        f"<td>{e(str(r['Número Unico FAP']))}</td><td class='c'>{e(str(r['Hora Inicial']))}–{e(str(r['Hora Final']))}</td>"
        f"<td class='c'>{e(str(r['Intervalo']))}</td><td class='c'><b>{e(str(r['Tempo gasto']))}</b></td>"
        f"<td class='sol'>{e(str(r['Solução'] or '')).replace(chr(10), '<br>')}</td></tr>"
        for _, r in df.iterrows())
    nome_parc = e(str(df["Nome Parceiro (Parceiro)"].iloc[0])) if len(df) else e(parceiro)
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>OS {nome_parc}</title>
<style>@page{{size:A4 landscape;margin:12mm}} body{{font-family:Segoe UI,Arial,sans-serif;color:#14211b;font-size:11px}}
h1{{color:#0a7a52;font-size:20px;margin:0}} .sub{{color:#5b6b63;margin:4px 0 14px}}
.box{{border:2px solid #0a7a52;background:#e5f3ec;border-radius:8px;padding:10px 14px;margin-bottom:14px;font-size:12px}}
table{{border-collapse:collapse;width:100%}} th{{background:#0a7a52;color:#fff;text-align:left;padding:6px}}
td{{border-bottom:1px solid #d7e0db;padding:5px 6px;vertical-align:top}} tr:nth-child(even) td{{background:#f3f6f4}}
.c{{text-align:center;white-space:nowrap}} .sol{{font-size:10px;color:#33443c}} tr{{break-inside:avoid}}
th,td{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}</style></head><body>
<h1>Ordens de Serviço — {nome_parc}</h1>
<div class="sub">Execução de {ini:%d/%m/%Y} a {fim:%d/%m/%Y} · fonte: Sankhya-OM (Consulta de OS) · gerado em {gerado_em}</div>
<div class="box"><b>{len(df)} OS</b> · <b>{hm(total)}</b> horas realizadas · {faps}
<table style="margin-top:8px;width:auto;min-width:50%"><tr><th>Executante</th><th class="c">OS</th><th class="c">Horas</th></tr>{resumo}</table></div>
<table><tr><th>Execução</th><th>Nº OS</th><th>Executante</th><th>FAP</th><th class="c">Horário</th><th class="c">Intervalo</th>
<th class="c">Tempo gasto</th><th>Solução</th></tr>{linhas}</table></body></html>"""


@rota("POST", "/api/om/relatorio-parceiro")
def relatorio_parceiro(req):
    import os
    from datetime import datetime
    from nucleo import GERENTE, ErroUsuario, dados_arquivo, periodo_br
    from clickup_sync.text_matching import normalizar_texto
    ini, fim = periodo_br(req.corpo.get("de"), req.corpo.get("ate"))
    parceiro = (req.corpo.get("parceiro") or "").strip()
    if not parceiro:
        raise ErroUsuario("Informe o parceiro.")
    if OM.status().get("estado") != "conectado":
        raise ErroUsuario("O Sankhya-OM não está conectado. Conecte pela tela da Conferência de OS.")

    def trabalho(t):
        df, _ = buscar_os(ini, fim, t.log)
        alvo = normalizar_texto(parceiro)
        df = df[df["Nome Parceiro (Parceiro)"].map(lambda n: alvo in normalizar_texto(n or ""))].copy()
        df["_ord"] = df["Dt execução"].map(lambda d: datetime.strptime(str(d)[:10], "%d/%m/%Y") if d else datetime.min)
        df = df.sort_values(["_ord", "Hora Inicial"]).drop(columns="_ord")
        t.log(f"{len(df)} OS do parceiro '{parceiro}' no período.")
        if df.empty:
            return {"mensagem": f"Nenhuma OS do parceiro '{parceiro}' entre {ini:%d/%m/%Y} e {fim:%d/%m/%Y}."}
        os.makedirs(dados_arquivo("relatorios"), exist_ok=True)
        base = os.path.join(dados_arquivo("relatorios"), f"OS {parceiro} {ini:%d-%m-%Y} a {fim:%d-%m-%Y}")
        df.drop(columns=[c for c in ("Tag ClickUp", "Nro.único do pedido") if c in df.columns]).to_excel(base + ".xlsx", index=False)
        t.adicionar_arquivo("OS do parceiro (.xlsx)", base + ".xlsx")
        with open(base + ".html", "w", encoding="utf-8") as f:
            f.write(_html_relatorio_parceiro(parceiro, ini, fim, df, datetime.now().strftime("%d/%m/%Y às %Hh%M")))
        t.adicionar_arquivo("Relatório (HTML)", base + ".html")
        try:
            from pdf_relatorio import html_para_pdf
            t.adicionar_arquivo("Relatório (PDF)", html_para_pdf(base + ".html"))
        except Exception as e:
            t.log(f"⚠ PDF não gerado ({e}); o HTML e o Excel estão prontos.")
        return {"mensagem": f"Relatório gerado: {len(df)} OS de {parceiro}. Nada foi alterado no OM.",
                "resultado": {"pasta": dados_arquivo("relatorios"), "arquivo": base}}

    t = GERENTE.iniciar("om_relatorio", f"OS do parceiro {parceiro} (OM, só leitura)", trabalho)
    return 200, {"tarefa": t.id}


# ----------------------------------------------------------------------------
# Prazo de apontamento (11/11/2026, pedido do Fragoso): exporta as OS do período
# com as datas de execução e de fechamento, para medir quantos dias cada
# consultor leva para apontar. Só leitura. O campo de fechamento é descoberto
# na hora (o OM recusa campo que não existe), e o arquivo diz qual foi usado.
# ----------------------------------------------------------------------------
CAMPOS_DATA_CANDIDATOS = ["OrdemServico.DTFECHAMENTO", "OrdemServico.DHFECHAMENTO", "TERMEXEC", "DHENTRADA",
                          "DTENTRADA", "OrdemServico.DHCHAMADA", "OrdemServico.DTALTER", "DTALTER"]


@rota("POST", "/api/om/prazo-apontamento")
def prazo_apontamento(req):
    import os
    import pandas as pd
    from nucleo import GERENTE, dados_arquivo, periodo_br
    ini, fim = periodo_br(req.corpo.get("de"), req.corpo.get("ate"))
    if OM.status().get("estado") != "conectado":
        raise ErroUsuario("O Sankhya-OM não está conectado. Conecte pela tela da Conferência de OS.")

    def trabalho(t):
        codusus = executantes()
        validos = []
        for c in CAMPOS_DATA_CANDIDATOS:
            try:
                _consultar_bloco(codusus, fim, fim, CAMPOS + [c])
                validos.append(c)
            except Exception as e:
                t.log(f"Campo {c} não aceito pelo OM ({str(e)[:80]}).")
        t.log(f"Campos de data aceitos: {', '.join(validos) or 'nenhum'}")
        campos = CAMPOS + validos
        linhas = _buscar_em_blocos(codusus, ini, fim, t.log, campos)
        df = pd.DataFrame(linhas, columns=campos[:len(linhas[0])] if linhas else campos)
        df = df.drop(columns=["SOLUCAO"], errors="ignore")
        os.makedirs(dados_arquivo("relatorios"), exist_ok=True)
        arq = os.path.join(dados_arquivo("relatorios"), f"OM prazo apontamento {ini:%d-%m-%Y} a {fim:%d-%m-%Y}.xlsx")
        df.to_excel(arq, index=False)
        t.adicionar_arquivo("OS com datas (.xlsx)", arq)
        return {"mensagem": f"{len(df)} itens de OS exportados. Campos de data: {', '.join(validos)}. Nada foi alterado no OM.",
                "resultado": {"arquivo": arq, "campos": validos}}

    t = GERENTE.iniciar("om_prazo", "Prazo de apontamento (OM, só leitura)", trabalho)
    return 200, {"tarefa": t.id}


@rota("POST", "/api/om/indicador-prazo")
def indicador_prazo(req):
    """Indicador de prazo de apontamento (HTML5 + Excel), botão da tela Conferência de OS. Só leitura."""
    from nucleo import GERENTE, periodo_br
    import os
    import indicador_prazo as ind
    ini, fim = periodo_br(req.corpo.get("de"), req.corpo.get("ate"))
    destino = (req.corpo.get("destino") or "").strip()
    if OM.status().get("estado") != "conectado":
        raise ErroUsuario("O Sankhya-OM não está conectado. Conecte pelo botão desta tela.")

    def trabalho(t):
        from nucleo import dados_arquivo
        campos = CAMPOS + ["OrdemServico.DTFECHAMENTO"]
        t.log(f"Lendo as OS de {ini:%d/%m/%Y} a {fim:%d/%m/%Y} no Sankhya-OM (só leitura)...")
        linhas = _buscar_em_blocos(executantes(), ini, fim, t.log, campos)
        t.log(f"{len(linhas)} OS lidas.")
        pasta = destino if destino and os.path.isdir(destino) else dados_arquivo("relatorios")
        h, x, n = ind.gerar(linhas, campos, ini, fim, pasta, t.log)
        if not h:
            return {"mensagem": "Nenhuma OS fechada da unidade no período."}
        t.adicionar_arquivo("Indicador (HTML)", h)
        t.adicionar_arquivo("Indicador (Excel)", x)
        t.log(f"Arquivos em {pasta}")
        return {"mensagem": f"Indicador de prazo gerado com {n} OS. Nada foi alterado no OM.", "resultado": {"arquivo": h}}

    t = GERENTE.iniciar("om_indicador_prazo", "Indicador de prazo de apontamento (OM, só leitura)", trabalho)
    return 200, {"tarefa": t.id}
