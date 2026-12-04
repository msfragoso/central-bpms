# -*- coding: utf-8 -*-
"""
Alerta de "correção" / indício de bug na Solução da OS (01/12/2026, pedido do Fragoso).

No "Revisar textos" do Aceite de OS, procura na Solução de cada OS palavras e frases que soem como correção de erro
ou bug na ferramenta (correção, corrigir, erro, problema, defeito, falha, bug, "não funciona", travou, chamado...),
sem diferenciar acento nem maiúscula. A IA de revisão (quando ligada) também aponta indício de bug sem palavra-chave.
Para cada OS achada: destaque na tela, sugestão de texto reescrito (IA; se a IA falhar, troca simples de palavras)
e e-mail para o Fragoso, uma vez por OS e texto. Só leitura: o texto só muda no Experience com "Aprovar e gravar".

Lista editável em dados/termos_correcao.json:
  {"termos": ["palavra", "prefixo*", "frase com espaços"], "ignorar": ["trecho que não deve alertar"]}
Os termos do arquivo SOMAM com os padrões abaixo; "ignorar" remove o alerta quando o trecho achado está dentro dele.
"""
import hashlib
import html
import re
import unicodedata
from datetime import datetime

from nucleo import gravar_json_dados, ler_json_dados

ARQ_TERMOS = "termos_correcao.json"
ARQ_AVISADOS = "alerta_correcao_avisados.json"

TERMOS_PADRAO = [
    # correção de erro
    "correcao", "correcoes", "corrig*", "corretiv*", "incorret*", "consert*", "retrabalho*", "refaz*", "refeit*", "refiz*",
    # erro / bug na ferramenta
    "erro", "erros", "errad*", "problema", "problemas", "problematic*", "defeito*", "falha", "falhas", "falhou", "falhando",
    "bug", "bugs", "inconsistencia", "inconsistencias", "inconsistente*", "instabilidade*", "instavel", "instaveis",
    "travou", "travando", "travamento*", "trava no*", "trava na*", "congel*", "exception", "nullpointer*",
    "nao funciona*", "nao esta funcionando", "nao estava funcionando", "parou de funcionar", "deixou de funcionar",
    "nao funcionou", "funcionando incorretamente", "comportamento inesperado", "comportamento estranho",
    "abertura de chamado", "abrir chamado", "aberto chamado", "chamado aberto", "chamado na sankhya", "chamado para a sankhya",
    "chamado no suporte", "acionado o suporte", "acionamos o suporte", "acionar o suporte", "ticket",
    "ora-*",
]

# Troca simples usada só quando a IA não responde. Sempre revisar antes de gravar.
TROCAS_RESERVA = {
    "correcao": "ajuste", "correcoes": "ajustes", "corrigir": "ajustar", "corrigido": "ajustado", "corrigida": "ajustada",
    "corrigidos": "ajustados", "corrigidas": "ajustadas", "corrigindo": "ajustando", "corrigimos": "ajustamos",
    "corrigiu": "ajustou", "corrige": "ajusta", "corrigi": "ajustei", "conserto": "ajuste", "consertar": "ajustar",
    "consertado": "ajustado", "consertada": "ajustada", "retrabalho": "revisão", "refeito": "revisado", "refeita": "revisada",
    "refazer": "revisar", "erro": "ponto de ajuste", "erros": "pontos de ajuste", "problema": "ponto de atenção",
    "problemas": "pontos de atenção", "defeito": "ponto de ajuste", "defeitos": "pontos de ajuste", "falha": "inconsistência",
    "falhas": "inconsistências", "bug": "ponto de ajuste", "bugs": "pontos de ajuste",
}


def _norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()


def _padroes():
    cfg = ler_json_dados(ARQ_TERMOS, {}) or {}
    termos, vistos = [], set()
    for t in TERMOS_PADRAO + [str(x) for x in cfg.get("termos") or []]:
        n = _norm(t).strip()
        if n and n not in vistos:
            vistos.add(n)
            termos.append(n)
    regex = []
    for n in termos:
        prefixo = n.endswith("*")
        base = re.escape(n.rstrip("*")).replace(r"\ ", r"\s+")
        regex.append(re.compile(r"(?<![\w-])" + base + (r"[\w-]*" if prefixo else r"(?![\w])")))
    ignorar = [_norm(x).strip() for x in cfg.get("ignorar") or [] if str(x).strip()]
    return regex, ignorar


def achar(texto, padroes=None):
    """Devolve os trechos achados, com a grafia original do texto (sem repetir). A normalização NFKD de texto
    em português (letras com acento combinável) mantém o mesmo número de caracteres depois de tirar os acentos
    só quando o texto vem composto (NFC); por isso o texto é recomposto antes."""
    texto = unicodedata.normalize("NFC", texto or "")
    if not texto.strip():
        return []
    regex, ignorar = padroes or _padroes()
    norm = _norm(texto)
    if len(norm) != len(texto):   # caractere raro que muda de tamanho: devolve a grafia sem acento
        texto = norm
    achados = []
    for rx in regex:
        for m in rx.finditer(norm):
            trecho_n = m.group(0)
            ctx = norm[max(0, m.start() - 60): m.end() + 60]
            if any(trecho_n in ig and ig in ctx for ig in ignorar):
                continue
            original = texto[m.start():m.end()]
            if original.lower() not in (a.lower() for a in achados):
                achados.append(original)
    return achados


def sugestao_reserva(texto):
    """Troca palavra a palavra (sem IA). Mantém maiúscula inicial e caixa alta."""
    def troca(m):
        p = m.group(0)
        novo = TROCAS_RESERVA.get(_norm(p))
        if not novo:
            return p
        if p.isupper() and len(p) > 1:
            return novo.upper()
        return novo[:1].upper() + novo[1:] if p[:1].isupper() else novo
    return re.sub(r"[^\W\d_]+", troca, unicodedata.normalize("NFC", texto or ""))


INSTRUCOES_IA = """Você revisa a SOLUÇÃO de ordens de serviço (OS) de consultores de implantação do ERP Sankhya, em português do Brasil.
O texto vai para o cliente aprovar as horas. O gestor não quer que a Solução soe como correção de erro do consultor nem como
bug, defeito ou problema da ferramenta (palavras como correção, corrigir, erro, problema, defeito, falha, bug, "não funciona", travou, chamado).

Para cada caso, reescreva a SOLUÇÃO descrevendo de forma objetiva e profissional a atividade realizada e o resultado entregue
(ex.: "Ajustada a regra de ...", "Revisada a parametrização de ...", "Validado o processo de ..."), sem essas palavras.
Regras: não invente fatos, não omita atividades realizadas, mantenha termos técnicos, telas, rotinas, códigos, números e nomes
exatamente como estão, mantenha a ordem das informações e corrija ortografia e concordância. Se o trecho registra um fato que não
dá para reescrever sem mudar o sentido (ex.: chamado aberto na Sankhya com número), mantenha o fato com redação neutra.
Em "motivo", diga em uma frase curta o que soava como correção ou bug."""

ESQUEMA_IA = {
    "type": "OBJECT",
    "properties": {"casos": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {"id": {"type": "STRING"}, "solucao_sugerida": {"type": "STRING"}, "motivo": {"type": "STRING"}},
        "required": ["id", "solucao_sugerida", "motivo"]}}},
    "required": ["casos"],
}


def _sugerir_com_ia(itens, log):
    """itens = {k: texto}. Devolve {k: (sugestao, motivo)} só dos que a IA respondeu. Falha nunca derruba a revisão."""
    try:
        import ia_revisao
        if not ia_revisao.disponivel():
            return {}
    except ImportError:
        return {}
    chaves, saida = list(itens), {}
    for n in range(0, len(chaves), ia_revisao.LOTE):
        grupo = chaves[n:n + ia_revisao.LOTE]
        entrada = "\n\n".join(f"=== CASO {i} ===\nSOLUÇÃO DA OS:\n{itens[k]}" for i, k in enumerate(grupo, 1))
        try:
            res = ia_revisao._com_reserva(INSTRUCOES_IA, entrada, ESQUEMA_IA)
        except Exception as e:
            log(f"  Alerta de correção: a IA não respondeu ({e}); fica a troca simples de palavras.")
            if n == 0 and len(chaves) > ia_revisao.LOTE:
                return saida   # primeiro lote falhou: não insiste nos outros nesta rodada
            continue
        for c in res.get("casos") or []:
            try:
                k = grupo[int(c.get("id")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            sug = str(c.get("solucao_sugerida") or "").strip()
            if sug:
                saida[k] = (sug, str(c.get("motivo") or "").strip())
    return saida


def verificar(t, textos, revisoes, info, indicios_ia=None):
    """
    textos = {k: Solução atual}; revisoes = sugestões da revisão (a correção da IA vira a base da sugestão);
    info = {k: {fap, parceiro, os, data, executante}}; indicios_ia = {k: trecho} apontado pela IA da revisão.
    Devolve {k: {original, termos, sugerido, fonte, motivo}} e manda o e-mail dos casos novos.
    """
    padroes = _padroes()
    achados = {}
    for k, texto in textos.items():
        termos = achar(texto, padroes)
        ind = ((indicios_ia or {}).get(k) or "").strip()
        if termos or ind:
            achados[k] = {"original": texto, "termos": termos, "indicio_ia": ind}
    if not achados:
        t.log("Alerta de correção/bug: nenhuma Solução com esses termos.")
        return {}
    t.log(f"Alerta de correção/bug: {len(achados)} Solução(ões) com termos ou indício de bug. Preparando sugestão de texto...")
    base = {k: ((revisoes.get(k) or {}).get("sugerido") or a["original"]) for k, a in achados.items()}
    ia = _sugerir_com_ia(base, t.log)
    for k, a in achados.items():
        if k in ia:
            a.update(sugerido=ia[k][0], fonte="IA", motivo=ia[k][1])
        else:
            a.update(sugerido=sugestao_reserva(base[k]), fonte="troca simples", motivo="")
        a["restam"] = achar(a["sugerido"], padroes)
    t.log(f"  Sugestões: {sum(1 for a in achados.values() if a['fonte'] == 'IA')} pela IA, "
          f"{sum(1 for a in achados.values() if a['fonte'] != 'IA')} por troca simples.")
    try:
        msg = _avisar(achados, info)
    except Exception as e:   # e-mail é aviso: nunca derruba a revisão
        msg = f"E-mail do alerta não enviado ({e.__class__.__name__}: {e})."
    t.log(f"  {msg}")
    return achados


def _chave_aviso(k, a, info):
    i = info.get(k) or {}
    return f"{i.get('os') or k}|{hashlib.sha1(' '.join(a['original'].split()).encode('utf-8')).hexdigest()[:12]}"


def _avisar(achados, info):
    avisados = ler_json_dados(ARQ_AVISADOS, {}) or {}
    novos = [(k, a) for k, a in achados.items() if _chave_aviso(k, a, info) not in avisados]
    if not novos:
        return "Todas já tinham sido avisadas por e-mail antes."
    erro = _enviar_email(novos, info)
    if erro:
        return f"E-mail do alerta não enviado: {erro}"
    agora = datetime.now().isoformat(timespec="seconds")
    for k, a in novos:
        avisados[_chave_aviso(k, a, info)] = agora
    gravar_json_dados(ARQ_AVISADOS, avisados)
    return f"E-mail enviado com {len(novos)} OS nova(s) com correção/bug no texto."


def _enviar_email(novos, info):
    import configparser
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    import keyring
    from clickup_sync.os_data_diferente import SMTP_INI
    cfg = configparser.ConfigParser()
    cfg.read(SMTP_INI, encoding="utf-8")
    email = cfg.get("gmail", "email", fallback="").strip()
    senha = (keyring.get_password("sankhya_experience_sync", "GMAIL_APP_PASSWORD") or "").strip()
    if not email or not senha:
        return "Gmail não configurado (smtp_config.ini / senha de app no cofre)"
    e = html.escape

    def marcar(texto, termos):
        s = e(texto or "")
        for termo in sorted(termos, key=len, reverse=True):
            s = re.sub(re.escape(e(termo)), lambda m: f"<b style='background:#fde8e8;color:#b42318'>{m.group(0)}</b>", s, flags=re.I)
        return s.replace("\n", "<br>")

    linhas = "".join(
        f"<tr><td>{e(str((info.get(k) or {}).get('parceiro') or ''))}<br><small>FAP {e(str((info.get(k) or {}).get('fap') or ''))}</small></td>"
        f"<td>{e(str((info.get(k) or {}).get('os') or ''))}<br><small>{e(str((info.get(k) or {}).get('data') or ''))} · {e(str((info.get(k) or {}).get('executante') or ''))}</small></td>"
        f"<td>{e(', '.join(a['termos'])) or '-'}{('<br><small>IA: ' + e(a['indicio_ia']) + '</small>') if a.get('indicio_ia') else ''}</td>"
        f"<td>{marcar(a['original'], a['termos'])}</td>"
        f"<td>{e(a['sugerido']).replace(chr(10), '<br>')}<br><small>({e(a['fonte'])}{(': ' + e(a['motivo'])) if a.get('motivo') else ''})</small></td></tr>"
        for k, a in novos)
    corpo = (f"<p><b>{len(novos)} OS com texto de correção ou bug na Solução</b> (Aceite de OS, antes do envio):</p>"
             "<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse;font-family:Segoe UI,Arial,sans-serif;font-size:13px;vertical-align:top'>"
             "<tr style='background:#fde8e8'><th>Parceiro</th><th>OS</th><th>Termos</th><th>Solução atual</th><th>Sugestão</th></tr>"
             f"{linhas}</table><p style='color:#5b6b63;font-size:12px'>Nada foi alterado. Para trocar o texto, use o botão "
             "\"Correção/bug\" da OS na tela Aceite de OS da Central (grava no Experience e no ClickUp só com a sua aprovação). "
             f"Aviso automático da Central BP-MS; cada OS e texto é avisado uma vez ({datetime.now():%d/%m/%Y %H:%M}).</p>")
    msg = MIMEMultipart("alternative")
    msg["From"] = f"Central BP-MS <{email}>"
    msg["To"] = email
    msg["Subject"] = f"[Central BP-MS] {len(novos)} OS com correção/bug no texto (Aceite de OS)"
    msg.attach(MIMEText(corpo, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(email, senha)
        s.sendmail(email, [email], msg.as_string())
    return None
