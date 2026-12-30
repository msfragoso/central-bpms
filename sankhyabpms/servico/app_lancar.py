# -*- coding: utf-8 -*-
"""
Lançar tarefa no ClickUp -- mesma regra da tela_lancamento.py (Tkinter),
usando o motor clickup_tasks/lancar_tarefas_clickup.py sem alteração.
"""
import json
import os
from datetime import date

from nucleo import PASTAS, ErroUsuario, data_br, exigir_confirmacao, gravar_json_dados, ler_json_dados, marcar_uso, rota

ARQ_MEMORIA = "ultimo_lancamento.json"

# 30/12/2026 (Fragoso): lançamento SUSPENSO. A chave fica em dados/lancar_suspenso.json, lida a cada pedido:
#   {"suspenso": true, "desde": "30/12/2026", "motivo": "..."}
# Para voltar a lançar: trocar "suspenso" para false (ou apagar o arquivo). Não precisa reiniciar o serviço.
# Pacote distribuído (outros PCs): a mesma chave vai junto do código, ao lado deste arquivo
# (servico/lancar_suspenso.json); para reativar lá, publicar versão nova do pacote sem ela.
# Basta uma das duas dizer "suspenso": true. Sem nenhuma, a tela funciona normalmente.
ARQ_SUSPENSO = "lancar_suspenso.json"


def _suspensao():
    junto_do_codigo = None
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ARQ_SUSPENSO), encoding="utf-8") as f:
            junto_do_codigo = json.load(f)
    except (OSError, ValueError):
        pass
    for dados in (ler_json_dados(ARQ_SUSPENSO), junto_do_codigo):
        if isinstance(dados, dict) and dados.get("suspenso"):
            return dados
    return None


def _barrar_se_suspenso():
    s = _suspensao()
    if s:
        desde = f" desde {s['desde']}" if s.get("desde") else ""
        motivo = f" Motivo: {s['motivo']}" if s.get("motivo") else ""
        raise ErroUsuario(f"Lançamento de tarefas por esta tela está suspenso{desde}.{motivo}")


def _motor():
    import lancar_tarefas_clickup as m  # importa credenciais (cofre do Windows) na 1ª vez
    m.atualizar_opcoes_parceiro()  # 04/11/2026: o pacote público não leva a lista de parceiros
    return m


def _memoria():
    dados = ler_json_dados(ARQ_MEMORIA)
    if dados is None:
        # 1ª vez: aproveita o último lançamento da tela antiga
        try:
            with open(os.path.join(PASTAS["clickup_tasks"], "ultimo_lancamento.json"), encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            dados = {}
    return dados


@rota("GET", "/api/lancar/opcoes")
def opcoes(req):
    m = _motor()
    return 200, {
        "parceiros": sorted(m.OPCOES_PARCEIRO.keys(), key=lambda s: m.remover_acentos(s).lower()),
        "origens": list(m.OPCOES_ORIGEM.keys()),
        "periodos": list(m.atualizar_opcoes_periodo().keys()),  # 26/10/2026: opções atuais do ClickUp
        "membros": m.carregar_membros_cache(),
        "memoria": _memoria(),
        "suspenso": _suspensao(),  # 30/12/2026
    }


@rota("POST", "/api/lancar/membros")
def atualizar_membros(req):
    m = _motor()
    membros = m.listar_membros_workspace()
    m.salvar_membros_cache(membros)
    return 200, {"membros": membros}


# 06/11/2026 (Fragoso): destinos liberados de forma específica, fora das listas "Avulso" -- a tarefa nasce
# como subtarefa de uma tarefa pai escolhida (ex.: "Acompanhamento" de uma lista de projeto). Os destinos
# ficam em dados/lancar_destinos.json, só neste computador (nomes de clientes não vão para o código):
# [{"parceiro": "...", "lista_id": "...", "pai_id": "...", "rotulo": "..."}]
ARQ_DESTINOS = "lancar_destinos.json"
PREFIXO_DESTINO = "destino-"


def _destinos(parceiro=None):
    lista = ler_json_dados(ARQ_DESTINOS, []) or []
    return [(i, d) for i, d in enumerate(lista) if parceiro is None or d.get("parceiro") == parceiro]


@rota("GET", "/api/lancar/faps")
def faps(req):
    m = _motor()
    parceiro = req.query.get("parceiro", "")
    if parceiro not in m.OPCOES_PARCEIRO:
        raise ErroUsuario(f"O parceiro '{parceiro}' não é válido. Selecione um da lista.")
    lista = m.listar_faps_do_parceiro(parceiro, req.query.get("forcar") == "1")
    lista = list(lista) + [{"id": f"{PREFIXO_DESTINO}{i}", "nome": d.get("rotulo") or "Destino específico", "pasta": ""}
                           for i, d in _destinos(parceiro)]
    return 200, {"faps": lista}


@rota("GET", "/api/lancar/periodo")
def periodo(req):
    m = _motor()
    m.atualizar_opcoes_periodo()
    return 200, {"periodo": m.interpretar_periodo(req.query.get("texto", ""))}


PARCEIRO_HC = "X-Horas Cruzadas"
PARCEIRO_INTERNO = "X-Interno"
# 04/11/2026 (Fragoso): além de Adm / Particular, o X-Interno lança em Treinamentos e Tickets Acompanhamento.
# 07/12/2026 (Fragoso): as pastas/listas foram renomeadas no ClickUp ("Adm" virou a subpasta "1-Adm" dentro
# de "1-BP-MS"; "Treinamentos" -> "1-Treinamentos"; "Tickets Acompanhamento" -> "1-Tickets Acompanhamento").
# A busca passou a ser pelo ID da lista (não quebra em renomeação); o nome só serve de reserva,
# ignorando o prefixo "1-", se um dia a lista for recriada com outro ID.
LISTAS_INTERNO = [  # (id da lista, nome de reserva, pasta de reserva, usa subtarefa do mês)
    ("901325615809", "particular", "adm", True),
    ("901310087203", "treinamentos", "bp-ms", False),
    ("901325719104", "tickets acompanhamento", "bp-ms", False),
]


def _sem_prefixo(nome):
    """'1-Adm' -> 'adm'; '1-Tickets Acompanhamento' -> 'tickets acompanhamento'."""
    import re
    return re.sub(r"^\s*\d+\s*-\s*", "", nome or "").strip().lower()


def _pastas_ou_erro():
    """Pastas que a conta alcança; a conta com acesso só a algumas pastas e listas também entra."""
    try:
        return _motor().pastas_do_espaco()
    except ErroUsuario:
        raise
    except Exception as e:
        raise ErroUsuario(str(e))


def _lista_por_id(lista_id):
    """(pasta, lista) lendo GET /list/{id}; None se a conta não alcança a lista."""
    try:
        import requests
        from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
        r = requests.get(f"{CLICKUP_API}/list/{lista_id}", headers=CLICKUP_HEADERS, timeout=30)
        if r.status_code != 200:
            return None
        l = r.json()
        return (l.get("folder") or {"name": ""}), {"id": l.get("id") or lista_id, "name": l.get("name") or ""}
    except Exception:
        return None


def _listas_interno():
    """Listas do X-Interno que a conta alcança. Adm / Particular usa a subtarefa do mês; as outras, não."""
    pastas, _ = _pastas_ou_erro()
    todas = [(f, l) for f in pastas for l in f.get("lists", [])]
    saida = []
    for lista_id, nome_reserva, pasta_reserva, mensal in LISTAS_INTERNO:
        achada = next(((f, l) for f, l in todas if str(l["id"]) == lista_id), None) or next(
            ((f, l) for f, l in todas
             if _sem_prefixo(l["name"]) == nome_reserva and _sem_prefixo(f["name"]) == pasta_reserva), None)
        if not achada:
            # A subpasta "1-Adm" fica dentro de "1-BP-MS"; se a leitura das pastas não trouxer subpastas,
            # pergunta a lista direto pelo ID (só leitura). Sem acesso, a lista fica de fora.
            achada = _lista_por_id(lista_id)
        if not achada:
            continue
        f, l = achada
        nome = f"{f['name'].strip()} / {l['name'].strip()}" if mensal else l["name"].strip()
        saida.append({"id": str(l["id"]), "nome": nome, "mensal": mensal})
    if not saida:
        raise ErroUsuario("Não achei as listas do X-Interno (1-Adm / Particular, 1-Treinamentos, "
                          "1-Tickets Acompanhamento). Sua conta do ClickUp pode não ter acesso a elas.")
    return saida


@rota("GET", "/api/lancar/interno")
def interno(req):
    listas = _listas_interno()
    return 200, {"lista": listas[0]["nome"], "listas": listas}


def _cu_get(caminho):
    import requests
    from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
    r = requests.get(f"{CLICKUP_API}{caminho}", headers=CLICKUP_HEADERS, timeout=60)
    if r.status_code != 200:
        raise ErroUsuario(f"ClickUp respondeu {_motor().motivo_clickup(r)} ao listar ({caminho.split('?')[0]}).")
    return r.json()


@rota("GET", "/api/lancar/hc/pastas")
def hc_pastas(req):
    """X-Horas Cruzadas: pastas (e subpastas) do PMO BP-MS com as listas abertas (sem 'Z' na frente)."""
    pastas, _ = _pastas_ou_erro()
    saida = [{"id": str(f["id"]), "nome": f["name"],
              "listas": [{"id": str(l["id"]), "nome": l["name"]} for l in f.get("lists", [])
                         if not l["name"].strip().upper().startswith("Z")]}
             for f in sorted(pastas, key=lambda x: x["name"].lower())]
    padrao = next((p["id"] for p in saida if "horas cruzadas" in p["nome"].lower()), "")
    return 200, {"pastas": saida, "padrao": padrao}


@rota("GET", "/api/lancar/hc/tarefas")
def hc_tarefas(req):
    """Tarefas pai possíveis da lista (só as de 1º nível, abertas)."""
    lista = (req.query.get("lista") or "").strip()
    if not lista.isdigit():
        raise ErroUsuario("Lista inválida.")
    tarefas, pagina = [], 0
    while pagina < 10:
        lote = _cu_get(f"/list/{lista}/task?archived=false&subtasks=false&include_closed=false&page={pagina}").get("tasks", [])
        tarefas += [{"id": t["id"], "nome": t["name"], "status": (t.get("status") or {}).get("status", "")}
                    for t in lote if not t.get("parent")]
        if len(lote) < 100:
            break
        pagina += 1
    return 200, {"tarefas": sorted(tarefas, key=lambda t: t["nome"].lower())}


@rota("GET", "/api/lancar/hc/pais")
def hc_pais(req):
    """
    X-Horas Cruzadas (22/10/2026, ajuste do Fragoso): a tela mostra só as TAREFAS PAI
    (elas já têm o nome e o código do parceiro, ex.: "Tratalyx ... (83410)"), de todas as
    listas abertas da pasta "Horas Cruzadas". A lista sai da própria tarefa pai.
    """
    _, d = hc_pastas(req)
    pasta = next((p for p in d["pastas"] if p["id"] == d["padrao"]), None)
    if not pasta:
        raise ErroUsuario("Não achei a pasta 'Horas Cruzadas' no PMO BP-MS. Sua conta do ClickUp pode não ter acesso a ela.")
    pais = []
    for l in pasta["listas"]:
        class _Q:  # reaproveita hc_tarefas
            query = {"lista": l["id"]}
        _, t = hc_tarefas(_Q())
        apelidos = ler_json_dados(ARQ_APELIDOS_HC) or {}
        pais += [{"id": x["id"], "nome": x["nome"].strip(), "status": x["status"],
                  "lista_id": l["id"], "lista": l["nome"],
                  "apelido": apelidos.get(x["id"]) or nome_curto_parceiro(x["nome"])} for x in t["tarefas"]]
    return 200, {"pasta": pasta["nome"], "pais": sorted(pais, key=lambda x: x["nome"].lower())}


ARQ_APELIDOS_HC = "hc_apelidos.json"  # {id da tarefa pai: nome curto do parceiro}
_PALAVRAS_RAZAO_SOCIAL = {"serv", "servicos", "servico", "comercio", "com", "ind", "industria", "ltda", "sa", "s/a",
                          "me", "epp", "eireli", "transportes", "transporte", "seguranca", "ambientais", "solucoes",
                          "franchising", "franquias", "de", "do", "da", "dos", "das", "e", "&", "-"}


def nome_curto_parceiro(nome_pai):
    """
    Nome curto do parceiro (23/10/2026): "Tratalyx Serv. Ambientais do brasil Ltda (83410)" -> "Tratalyx".
    Tira o código "(nnnn)" e o que vem depois, e corta na 1ª palavra de razão social
    (Serv., Comércio, Ind., Ltda, Transportes...). A tela deixa editar e guarda por tarefa pai.
    """
    import re
    import unicodedata
    m = re.match(r"^(.*?)\s*\(\d+\)", nome_pai or "")
    nome = re.sub(r"\s*\(.*?\)", "", (m.group(1) if m else (nome_pai or ""))).strip()
    palavras = nome.split()
    curto = []
    for p in palavras:
        chave = unicodedata.normalize("NFKD", p).encode("ascii", "ignore").decode().lower().strip(".,")
        if chave in _PALAVRAS_RAZAO_SOCIAL:
            break
        curto.append(p)
    return " ".join(curto) or (palavras[0] if palavras else "")


def titulo_hc(nome_lista, parceiro, titulo):
    """
    X-Horas Cruzadas (23/10/2026, pedido do Fragoso): o título sempre começa com
    "<lista> (<parceiro curto>) - ", ex.: "Filial DC (Tratalyx) - Ajuste na nota fiscal".
    Se o título já vier com o prefixo, não repete.
    """
    prefixo = f"{(nome_lista or '').strip()} ({(parceiro or '').strip()}) - "
    titulo = (titulo or "").strip()
    return titulo if titulo.lower().startswith(prefixo.lower()) else prefixo + titulo


LIMITE_ANEXOS = 25 * 1024 * 1024  # soma dos arquivos


def _ler_anexos(lista):
    """[{nome, conteudo_b64}] da página -> [(nome, bytes)] (21/10/2026: anexar arquivo na tarefa)."""
    import base64
    import re
    saida, total = [], 0
    for a in lista or []:
        nome = re.sub(r'[\\/:*?"<>|]', "_", os.path.basename(str(a.get("nome") or "arquivo")))[:150]
        try:
            dados = base64.b64decode(a.get("conteudo_b64") or "", validate=True)
        except ValueError:
            raise ErroUsuario(f"Anexo '{nome}' inválido. Selecione o arquivo de novo.")
        total += len(dados)
        if total > LIMITE_ANEXOS:
            raise ErroUsuario("Os anexos passam de 25 MB no total. Anexe os maiores direto no ClickUp.")
        if dados:
            saida.append((nome, dados))
    return saida


def _enviar_anexos(task_id, anexos):
    """Anexa os arquivos na tarefa (API oficial: POST /task/{id}/attachment). Devolve avisos."""
    import requests
    from clickup_sync.config import CLICKUP_API, CLICKUP_HEADERS
    ok, falhas = [], []
    for nome, dados in anexos:
        try:
            r = requests.post(f"{CLICKUP_API}/task/{task_id}/attachment",
                              headers={"Authorization": CLICKUP_HEADERS["Authorization"]},
                              files={"attachment": (nome, dados)}, timeout=120)
            if r.status_code in (200, 201):
                ok.append(nome)
            else:
                falhas.append(f"{nome} (HTTP {r.status_code})")
        except requests.RequestException as e:
            falhas.append(f"{nome} ({e})")
    avisos = []
    if ok:
        avisos.append(f"📎 {len(ok)} anexo(s) incluído(s): {', '.join(ok)}")
    if falhas:
        avisos.append(f"⚠ Anexo(s) que NÃO entraram (anexe à mão no ClickUp): {', '.join(falhas)}")
    return avisos


@rota("POST", "/api/lancar")
def lancar(req):
    _barrar_se_suspenso()  # 30/12/2026: servidor recusa mesmo se a tela for burlada
    exigir_confirmacao(req)
    m = _motor()
    c = req.corpo
    parceiro = (c.get("parceiro") or "").strip()
    origem = (c.get("origem") or "").strip()
    titulo = titulo_digitado = (c.get("titulo") or "").strip()
    usuario = (c.get("usuario") or "").strip()
    detalhamento = (c.get("detalhamento") or "").strip()

    if not parceiro or not origem or not titulo or not detalhamento or not usuario:
        raise ErroUsuario("Parceiro, Origem, Título, Usuário cliente e Detalhamento são obrigatórios!")
    anexos = _ler_anexos(c.get("anexos"))
    if parceiro not in m.OPCOES_PARCEIRO:
        raise ErroUsuario(f"O parceiro '{parceiro}' não é válido. Selecione um da lista!")
    if origem not in m.OPCOES_ORIGEM:
        raise ErroUsuario("Selecione uma origem válida da lista!")
    parent_id = None
    if parceiro == PARCEIRO_HC:
        # X-Horas Cruzadas (22/10/2026): pasta, lista e tarefa pai escolhidas na tela.
        list_id = str(c.get("hc_lista_id") or "").strip()
        parent_id = str(c.get("hc_pai_id") or "").strip() or None
        if not list_id or not parent_id:
            raise ErroUsuario("Para X-Horas Cruzadas, escolha a pasta, a lista e a tarefa pai.")
        pai = _cu_get(f"/task/{parent_id}")
        apelido = (c.get("hc_apelido") or "").strip() or nome_curto_parceiro(pai.get("name"))
        titulo = titulo_hc((pai.get("list") or {}).get("name"), apelido, titulo)
        apelidos = ler_json_dados(ARQ_APELIDOS_HC) or {}
        if apelidos.get(parent_id) != apelido:
            apelidos[parent_id] = apelido
            gravar_json_dados(ARQ_APELIDOS_HC, apelidos)
    elif parceiro == PARCEIRO_INTERNO:
        listas = _listas_interno()
        escolhida = str(c.get("fap_id") or "").strip()
        # Sem escolha (tela antiga aberta): Adm / Particular, como antes.
        destino = next((l for l in listas if (l["id"] == escolhida if escolhida else l["mensal"])), None)
        if not destino:
            raise ErroUsuario("Selecione uma lista válida para o X-Interno.")
        list_id = destino["id"]
        interno_mensal = destino["mensal"]
    elif str(c.get("fap_id") or "").startswith(PREFIXO_DESTINO):
        # destino específico (ver _destinos): lista e tarefa pai fixas, sem 1-Atendimento Base nem mês
        try:
            destino = dict(_destinos())[int(str(c["fap_id"])[len(PREFIXO_DESTINO):])]
        except (KeyError, ValueError):
            raise ErroUsuario("Destino inválido. Recarregue a página e escolha de novo.")
        if destino.get("parceiro") != parceiro:
            raise ErroUsuario("Esse destino não é deste parceiro.")
        list_id = str(destino.get("lista_id") or "").strip()
        parent_id = str(destino.get("pai_id") or "").strip() or None
        if not parent_id:
            raise ErroUsuario("Destino sem tarefa pai configurada.")
    else:
        list_id = str(c.get("fap_id") or "").strip()
    if not list_id:
        raise ErroUsuario("Selecione a FAP em que a demanda deve ser lançada.")

    responsavel_id = c.get("responsavel_id") or None
    data_venc = data_br(c["vencimento"], "Data de vencimento") if (c.get("vencimento") or "").strip() else None
    if parceiro == PARCEIRO_INTERNO and interno_mensal:
        # X-Interno (22/10/2026): subtarefa do mês ("2026-10 Outubro"), que é tarefa de 1º
        # nível da lista Particular (sem "1-Atendimento Base"). Cria o mês se não existir.
        nome_mes = m.gerar_nome_mes_atual(data_venc if (data_venc and m.MES_PELA_DATA_VENCIMENTO) else None)
        parent_id = m.obter_ou_criar_subtarefa_mensal(list_id, None, nome_mes, m.OPCOES_PARCEIRO.get(parceiro))

    periodo = None
    if (c.get("periodo") or "").strip():
        m.atualizar_opcoes_periodo()
        periodo = m.interpretar_periodo(c["periodo"])
        if not periodo:
            raise ErroUsuario(f"Período '{c['periodo']}' não existe no ClickUp. Selecione uma opção da lista (ex.: 08h-10h).")
        if not data_venc:
            raise ErroUsuario("Período preenchido sem data. Informe a data de vencimento (dia do atendimento) ou apague o período.")

    avisos = []
    task_id = m.criar_demanda_padrao(
        titulo=titulo, detalhamento=detalhamento, parceiro=parceiro, usuario_cliente=usuario,
        origem=origem, responsavel_id=responsavel_id, data_vencimento=data_venc, periodo=periodo,
        list_id=list_id, avisos=avisos, parent_task_id=parent_id,
        sem_pai=parceiro == PARCEIRO_INTERNO and not interno_mensal,
    )
    if anexos:
        avisos.extend(_enviar_anexos(task_id, anexos))
    gravar_json_dados(ARQ_MEMORIA, {"parceiro": parceiro, "origem": origem, "titulo": titulo_digitado,
                                    "usuario": usuario, "detalhamento": detalhamento})
    marcar_uso("lancar")
    return 200, {"task_id": task_id, "avisos": avisos, "periodo": periodo,
                 "vencimento": data_venc.strftime("%d/%m/%Y") if data_venc else None,
                 "no_passado": bool(data_venc and data_venc < date.today())}
