# -*- coding: utf-8 -*-
"""
Painel e histórico de ajustes do Aceite de OS (15/12/2026, pedido do Fragoso).

A cada "Revisar textos" concluído, os ajustes de cada OS vão para dados/aceite_ajustes_historico.jsonl (1 linha por
ajuste) e a tela mostra só o total por consultor. O histórico sai em Excel pelo link "Histórico de ajustes" do painel.
Fica só neste computador (dados/ não vai para o GitHub) e nada é gravado no Experience nem no ClickUp.

Sem repetição: a mesma OS com o mesmo tipo, "de" e "para" é uma linha só. Se o mesmo texto é revisado de novo, as
sugestões antigas que não foram gravadas dão lugar às da última revisão (a IA pode sugerir diferente a cada vez).
"""
import hashlib
import io
import json
import os
import threading
from collections import Counter, defaultdict
from datetime import datetime

from nucleo import dados_arquivo

ARQ_HISTORICO = "aceite_ajustes_historico.jsonl"
SEM_NOME = "Consultor não informado"
TIPOS = ["Termo padrão", "Ajuste da IA", "Acento ou grafia", "Nome ou sigla", "Caixa alta convertida", "Outros ajustes",
         "Ponto a conferir", "Correção/bug", "Aderência ao título"]
FORA_DO_TOTAL = {"Ponto a conferir", "Correção/bug", "Aderência ao título"}   # não mudam o texto sozinhos
_TIPO_DO_MOTIVO = {"Termo padrão": "Termo padrão", "IA": "Ajuste da IA", "Acento ou grafia": "Acento ou grafia", "Nome ou sigla": "Nome ou sigla"}
_trava = threading.Lock()


def _agora():
    return datetime.now().isoformat(timespec="seconds")


def montar(resultados, revisoes, aderencias, correcoes):
    """Devolve (itens, totais): um item por ajuste e {consultor: total de ajustes} das OS com Solução."""
    quando, itens, totais = _agora(), {}, Counter()
    for r in resultados:
        for o in r["os"]:
            k, texto = f"{r['fap']}|{o['id']}", o.get("_solucao") or ""
            consultor = (o.get("_executante") or "").strip() or SEM_NOME
            if texto.strip():
                totais[consultor] += 0   # quem não teve ajuste também aparece
            rv, c, a = revisoes.get(k), correcoes.get(k), aderencias.get(k)
            base = {"revisado_em": quando, "consultor": consultor, "os": o.get("numos_sankhya") or "", "order_id": o["id"], "data_os": o.get("date_done") or "",
                    "parceiro": r["parceiro"], "fap": r["fap"]}

            def add(tipo, de="", para="", motivo="", fonte="corretor"):
                chave = (str(o["id"]), tipo, de, para)
                if chave in itens:
                    itens[chave]["qtd"] += 1
                else:
                    itens[chave] = {**base, "tipo": tipo, "de": de, "para": para, "motivo": motivo, "fonte": fonte, "qtd": 1,
                                    "texto": hashlib.sha1(" ".join(texto.split()).encode("utf-8")).hexdigest()[:12], "gravado_em": ""}
                if tipo not in FORA_DO_TOTAL:
                    totais[consultor] += 1

            if rv:
                da_ia = rv.get("fonte") == "IA"
                for j in rv["ajustes"]:
                    motivo = j.get("motivo") or ""
                    add(_TIPO_DO_MOTIVO.get(motivo, "Outros ajustes"), j.get("de") or "", j.get("para") or "", motivo, "IA" if motivo == "IA" else "corretor")
                if rv.get("caixa_alta"):
                    add("Caixa alta convertida", motivo="Texto em maiúsculas convertido para formato de frase", fonte="IA" if da_ia else "corretor")
                elif da_ia and not rv["ajustes"]:
                    add("Ajuste da IA", motivo="Texto ajustado pela IA, sem a lista dos trechos", fonte="IA")
                for j in rv.get("conferir") or []:
                    add("Ponto a conferir", j.get("trecho") or "", ", ".join(j.get("opcoes") or []), j.get("motivo") or "")
            if c:
                ind = c.get("indicio_ia") or ""
                add("Correção/bug", ", ".join(c.get("termos") or []), "", f"IA apontou: {ind}" if ind else "Termo de correção/bug na Solução", "IA" if ind else "corretor")
            if a:
                ia = a.get("sugestao_ia_titulo") or ""
                add("Aderência ao título", a.get("titulo") or "", ia, (a.get("motivo_ia") or "Título sugerido pela IA") if ia else "Sem palavras em comum com a tarefa", "IA" if ia else "corretor")
    return list(itens.values()), dict(totais)


def _chave(x):
    # no título, a sugestão da IA muda a cada revisão: vale uma linha por título atual
    return str(x["order_id"]), x["tipo"], x["de"], "" if x["tipo"] == "Aderência ao título" else x["para"]


def _ler():
    """(linhas, ilegíveis). Só a falta do arquivo conta como vazio: outro erro sobe, para não regravar por cima."""
    linhas, ruins = [], []
    try:
        with open(dados_arquivo(ARQ_HISTORICO), encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                try:
                    x = json.loads(l)
                    _chave(x)
                    linhas.append(x)
                except (ValueError, KeyError, TypeError):
                    ruins.append(l.rstrip("\n"))
    except FileNotFoundError:
        pass
    return linhas, ruins


def _gravar(linhas, ruins):
    caminho = dados_arquivo(ARQ_HISTORICO)
    with open(caminho + ".tmp", "w", encoding="utf-8") as f:
        for x in linhas:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
        for l in ruins:
            f.write(l + "\n")
    os.replace(caminho + ".tmp", caminho)


def guardar(itens, log=print):
    """Soma a revisão ao histórico. Falha vira aviso no log: nunca derruba a revisão."""
    try:
        with _trava:
            antigas, ruins = _ler()
            novas = {_chave(x): x for x in itens}
            revisados = {(str(x["order_id"]), x["texto"]) for x in itens}
            linhas, inclusas = [], len(novas)
            for x in antigas:
                n = novas.pop(_chave(x), None)
                if n:   # já estava guardado: mantém a data da primeira vez e o "gravado"
                    inclusas -= 1
                    linhas.append(x if x.get("gravado_em") else {**n, "revisado_em": x["revisado_em"]})
                elif x.get("gravado_em") or x["tipo"] == "Aderência ao título" or (str(x["order_id"]), x.get("texto")) not in revisados:
                    linhas.append(x)
            _gravar(linhas + list(novas.values()), ruins)
        log(f"Histórico de ajustes: {inclusas} novo(s), {len(linhas) + len(novas)} guardado(s) em dados/{ARQ_HISTORICO}.")
    except Exception as e:
        log(f"Aviso: não consegui guardar o histórico de ajustes ({e.__class__.__name__}: {e}).")


def marcar_gravado(order_id, titulo=False, ainda_tem_correcao=False):
    """Depois de "Aprovar e gravar": marca os ajustes da OS (ou o do título da tarefa). Nunca derruba a gravação."""
    try:
        with _trava:
            linhas, ruins = _ler()
            mudou = False
            for x in linhas:
                if str(x["order_id"]) != str(order_id) or x.get("gravado_em") or (x["tipo"] == "Aderência ao título") != titulo:
                    continue
                if x["tipo"] == "Correção/bug" and ainda_tem_correcao:
                    continue
                x["gravado_em"], mudou = _agora(), True
            if mudou:
                _gravar(linhas, ruins)
    except Exception as e:
        print(f"Aviso: histórico de ajustes não atualizado ({e.__class__.__name__}: {e}).")


def excel():
    """Bytes do .xlsx: aba Resumo (mês da OS x consultor x tipo) e aba Detalhes (todas as linhas)."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    with _trava:
        linhas, _ = _ler()

    def data(s, f):
        try:
            return datetime.strptime(str(s), f)
        except ValueError:
            return None

    def aba(ws, cab, corpo, larguras):
        for i, linha in enumerate([cab] + corpo, 1):
            for j, v in enumerate(linha, 1):
                c = ws.cell(i, j)
                if isinstance(v, str):
                    c.value = ILLEGAL_CHARACTERS_RE.sub("", v)
                    c.data_type = "s"   # texto começando com "=" não vira fórmula
                else:
                    c.value = v
                    if isinstance(v, datetime):
                        c.number_format = "dd/mm/yyyy hh:mm" if v.hour or v.minute else "dd/mm/yyyy"
                if i == 1:
                    c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0A7A52")
                    c.alignment = Alignment(wrap_text=True, vertical="center")
        for col, w in zip(ws.iter_cols(min_row=1, max_row=1), larguras):
            ws.column_dimensions[col[0].column_letter].width = w
        ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions

    grupos = defaultdict(Counter)
    for x in linhas:
        d = data(x["data_os"], "%d/%m/%Y")
        grupos[(d.strftime("%Y-%m") if d else "sem data", x["consultor"])][x["tipo"]] += x.get("qtd", 1)
    total = lambda c: sum(n for t, n in c.items() if t not in FORA_DO_TOTAL)
    corpo = [[f"{m[5:]}/{m[:4]}" if m != "sem data" else m, nome, total(c)] + [c.get(t, 0) for t in TIPOS]
             for (m, nome), c in sorted(grupos.items(), key=lambda g: (g[0][0], -total(g[1]), g[0][1]))]
    wb = Workbook()
    wb.active.title = "Resumo"
    aba(wb.active, ["Mês da OS", "Consultor", "Total de ajustes"] + TIPOS, corpo, [12, 34] + [13] * 10)
    det = sorted(linhas, key=lambda x: x["revisado_em"], reverse=True)
    aba(wb.create_sheet("Detalhes"), ["Revisado em", "Consultor", "OS", "Data da OS", "Parceiro", "FAP", "Tipo", "De", "Para", "Qtd", "Motivo", "Fonte", "Gravado em"],
        [[data(x["revisado_em"], "%Y-%m-%dT%H:%M:%S") or x["revisado_em"], x["consultor"], str(x["os"]), data(x["data_os"], "%d/%m/%Y") or x["data_os"], x["parceiro"], str(x["fap"]),
          x["tipo"], x["de"], x["para"], x.get("qtd", 1), x.get("motivo", ""), x.get("fonte", ""), data(x.get("gravado_em"), "%Y-%m-%dT%H:%M:%S") or ""] for x in det],
        [17, 34, 12, 12, 36, 10, 22, 36, 36, 6, 40, 11, 17])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue(), len(linhas)
