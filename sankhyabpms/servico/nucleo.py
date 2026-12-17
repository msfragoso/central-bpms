# -*- coding: utf-8 -*-
"""
Núcleo do serviço local da Central BP-MS (HTML5).

- Lê config.json (pasta dos motores, porta).
- Põe as pastas dos motores no sys.path (os motores continuam em
  C:\\sankhya_integracao até a mudança para sankhyabpms -- basta trocar
  "pasta_motores" no config.json).
- Gerente de tarefas: roda UM processo longo por vez (conferência, Fase 3,
  aceite, sync), com log ao vivo, perguntas Sim/Não para a página e
  arquivos de saída para baixar. Um por vez de propósito: vários motores
  gravam arquivos na pasta atual (os.chdir) e o sync nunca pode rodar em
  paralelo consigo mesmo.
"""
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import date, datetime

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_WEB = os.path.join(RAIZ, "web")
PASTA_DADOS = os.path.join(RAIZ, "dados")

CONFIG_PADRAO = {"pasta_motores": r"C:\sankhya_integracao", "porta": 8766, "abrir_navegador": True}


def ler_config():
    cfg = dict(CONFIG_PADRAO)
    try:
        with open(os.path.join(RAIZ, "config.json"), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


CONFIG = ler_config()
# pasta_motores relativa (pacote para outro PC) é resolvida a partir da pasta da Central.
MOTORES = os.path.normpath(os.path.join(RAIZ, CONFIG["pasta_motores"]))
PASTAS = {
    "raiz": MOTORES,
    "conferencia": os.path.join(MOTORES, "conferencia_os"),
    "aceite": os.path.join(MOTORES, "aceite_os"),
    "clickup_tasks": os.path.join(MOTORES, "clickup_tasks"),
}


def preparar_sys_path():
    for p in (PASTAS["raiz"], PASTAS["conferencia"], PASTAS["aceite"], PASTAS["clickup_tasks"]):
        if p not in sys.path:
            sys.path.append(p)
    # v1.2.0: pasta atual fixa na da conferência (Fase 3 e Conferência gravam arquivos com
    # caminho relativo); os outros motores usam caminhos completos. Ver Gerente.iniciar.
    if os.path.isdir(PASTAS["conferencia"]):
        os.chdir(PASTAS["conferencia"])


def para_json(obj):
    """json.dumps que aceita date/datetime/set/DataFrame (vira texto)."""
    def padrao(o):
        if isinstance(o, (date, datetime)):
            return o.strftime("%d/%m/%Y")
        if isinstance(o, set):
            return sorted(o)
        return str(o)
    return json.dumps(obj, ensure_ascii=False, default=padrao)


def dados_arquivo(nome):
    os.makedirs(PASTA_DADOS, exist_ok=True)
    return os.path.join(PASTA_DADOS, nome)


def ler_json_dados(nome, padrao=None):
    try:
        with open(dados_arquivo(nome), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def gravar_json_dados(nome, valor):
    with open(dados_arquivo(nome), "w", encoding="utf-8") as f:
        json.dump(valor, f, ensure_ascii=False, indent=2)


def marcar_uso(chave):
    usos = ler_json_dados("ultimo_uso.json", {}) or {}
    usos[chave] = datetime.now().strftime("%d/%m %H:%M")
    gravar_json_dados("ultimo_uso.json", usos)


# ============================================================================
# TAREFAS (processos longos)
# ============================================================================

class Cancelada(Exception):
    pass


class Tarefa:
    def __init__(self, tipo, titulo):
        self.id = uuid.uuid4().hex[:12]
        self.tipo = tipo
        self.titulo = titulo
        self.estado = "rodando"          # rodando | aguardando | concluida | erro | cancelada
        self.inicio = datetime.now()
        self.fim = None
        self.mensagem = ""
        self.resultado = None
        self.arquivos = []               # [(rotulo, caminho)]
        self._linhas = []
        self._parcial = ""
        self._lock = threading.Lock()
        self._pergunta = None
        self._evento = threading.Event()
        self._resposta = None

    # ---- log
    def escrever(self, texto):
        if not texto:
            return
        with self._lock:
            texto = self._parcial + str(texto)
            partes = texto.split("\n")
            self._parcial = partes.pop()
            self._linhas.extend(partes)

    def log(self, msg):
        self.escrever(str(msg) + "\n")

    def linhas_desde(self, n):
        with self._lock:
            linhas = self._linhas[n:]
            total = len(self._linhas)
            if self._parcial and self.estado not in ("rodando", "aguardando"):
                linhas = linhas + [self._parcial]
        return linhas, total

    # ---- perguntas para a página (bloqueiam o motor até a resposta)
    def perguntar(self, titulo, texto, opcoes):
        """opcoes = [{"valor": ..., "rotulo": ..., "estilo": "primario|perigo|neutro"}]"""
        with self._lock:
            self._pergunta = {"id": uuid.uuid4().hex[:8], "titulo": titulo, "texto": texto, "opcoes": opcoes}
            self._evento.clear()
            self.estado = "aguardando"
        self._evento.wait()
        with self._lock:
            self._pergunta = None
            self.estado = "rodando"
            return self._resposta

    def responder(self, pergunta_id, valor):
        with self._lock:
            if not self._pergunta or self._pergunta["id"] != pergunta_id:
                return False
            self._resposta = valor
        self._evento.set()
        return True

    def adicionar_arquivo(self, rotulo, caminho):
        if caminho:
            caminho = os.path.abspath(caminho)
            if os.path.isfile(caminho):
                self.arquivos.append((rotulo, caminho))

    def estado_json(self, desde=0):
        linhas, total = self.linhas_desde(desde)
        return {
            "id": self.id, "tipo": self.tipo, "titulo": self.titulo, "estado": self.estado,
            "inicio": self.inicio.strftime("%d/%m/%Y %H:%M:%S"),
            "fim": self.fim.strftime("%d/%m/%Y %H:%M:%S") if self.fim else None,
            "mensagem": self.mensagem, "resultado": self.resultado,
            "linhas": linhas, "total_linhas": total,
            "pergunta": self._pergunta,
            "arquivos": [{"indice": i, "rotulo": r, "nome": os.path.basename(c)}
                         for i, (r, c) in enumerate(self.arquivos)],
        }


class Ocupado(Exception):
    def __init__(self, tarefa):
        super().__init__(f"Não dá para rodar agora junto com: {tarefa.titulo} (espere terminar)")
        self.tarefa = tarefa


# ---------------------------------------------------------------- vários processos (22/10/2026, v1.2.0)
# Processos que ALTERAM a mesma coisa não podem rodar juntos; leitura com leitura, pode.
GRUPOS_EXCLUSIVOS = {
    "experience": {"sync", "sync_sem_os_excluir", "sync_incluir", "aceite_enviar"},   # mexem nos lançamentos
    "clickup_escrita": {"borracha", "permissoes", "conferencia"},                     # alteram o ClickUp
    "email": {"agenda_teste", "agenda_enviar"},
}
MAX_SIMULTANEOS = 3
_tarefa_da_thread = threading.local()

# Threads que um processo abre (pools dos motores) herdam a marca do processo, para o
# que elas imprimirem ir para o log certo quando houver mais de um processo rodando.
_thread_init_original = threading.Thread.__init__
_thread_run_original = threading.Thread.run


def _thread_init(self, *a, **k):
    _thread_init_original(self, *a, **k)
    self._bpms_tarefa = getattr(_tarefa_da_thread, "t", None)


def _thread_run(self):
    if getattr(self, "_bpms_tarefa", None) is not None:
        _tarefa_da_thread.t = self._bpms_tarefa
    _thread_run_original(self)


threading.Thread.__init__ = _thread_init
threading.Thread.run = _thread_run


def _grupos(tipo):
    return {g for g, tipos in GRUPOS_EXCLUSIVOS.items() if tipo in tipos}


class Gerente:
    def __init__(self):
        self.tarefas = {}
        self._lock = threading.Lock()

    @property
    def ativas(self):
        return [t for t in list(self.tarefas.values()) if t.estado in ("rodando", "aguardando")]

    @property
    def ativa(self):
        """A mais recente das que estão rodando (compatibilidade com telas antigas)."""
        lista = self.ativas
        return lista[-1] if lista else None

    def iniciar(self, tipo, titulo, funcao, pasta=None):
        """
        funcao(tarefa) roda numa thread; o que ela imprimir vai para o log da
        tarefa. Retorno: dict com "mensagem" (texto final) e opcional
        "resultado" (dados para a página).

        Desde a v1.2.0 roda até MAX_SIMULTANEOS processos juntos, exceto: o mesmo
        tipo duas vezes, ou dois do mesmo grupo de GRUPOS_EXCLUSIVOS. "pasta" não
        troca mais a pasta atual (os.chdir vale para o programa inteiro): o serviço
        sobe já na pasta da conferência, a única cujos motores gravam em caminho
        relativo; os demais usam caminhos completos.
        """
        with self._lock:
            ativas = self.ativas
            for a in ativas:
                if a.tipo == tipo or (_grupos(a.tipo) & _grupos(tipo)):
                    raise Ocupado(a)
            if len(ativas) >= MAX_SIMULTANEOS:
                raise Ocupado(ativas[0])
            t = Tarefa(tipo, titulo)
            self.tarefas[t.id] = t
            # guarda só as 30 últimas (as que estão rodando ficam)
            for antigo in list(self.tarefas)[:-30]:
                if self.tarefas[antigo].estado not in ("rodando", "aguardando"):
                    self.tarefas.pop(antigo, None)

        def rodar():
            _tarefa_da_thread.t = t
            try:
                retorno = funcao(t) or {}
                t.mensagem = retorno.get("mensagem", "Concluído.")
                t.resultado = retorno.get("resultado")
                t.estado = retorno.get("estado", "concluida")
            except Cancelada as e:
                t.log(f"\n⏹ CANCELADO: {e}")
                t.mensagem = str(e) or "Cancelado pelo usuário."
                t.estado = "cancelada"
            except BaseException as e:  # noqa: BLE001 -- SystemExit dos motores também conta
                t.log(f"\n❌ ERRO: {e}")
                t.log(traceback.format_exc())
                t.mensagem = str(e) or e.__class__.__name__
                t.estado = "erro"
            finally:
                t.fim = datetime.now()
                _tarefa_da_thread.t = None

        threading.Thread(target=rodar, daemon=True, name=f"tarefa-{t.id}").start()
        return t

    def obter(self, tarefa_id):
        return self.tarefas.get(tarefa_id)


GERENTE = Gerente()


class RoteadorSaida:
    """
    Substitui sys.stdout/sys.stderr: enquanto há tarefa rodando, tudo que os
    motores imprimem vai para o log dela (como a ScrolledText das telas Tk).
    Sem tarefa, vai para o console original (se existir -- no pythonw é None).
    """
    def __init__(self, original):
        self.original = original
        self.encoding = "utf-8"

    def write(self, texto):
        # v1.2.0: cada processo escreve no SEU log (pela thread dele). Threads auxiliares
        # que os motores abrem não têm a marca: vão para o processo mais recente.
        t = getattr(_tarefa_da_thread, "t", None) or GERENTE.ativa
        if t is not None and t.estado in ("rodando", "aguardando"):
            t.escrever(texto)
        if self.original is not None:
            try:
                self.original.write(texto)
            except Exception:
                pass
        return len(texto) if texto else 0

    def flush(self):
        if self.original is not None:
            try:
                self.original.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def instalar_log_de_erros():
    """
    No pythonw (sem janela) não existe console: erros e uma eventual parada do
    serviço sumiam sem rastro (visto em 07/10/2026). Grava tudo em dados/servico.log.
    """
    import threading as _th
    import traceback as _tb
    arq = open(dados_arquivo("servico.log"), "a", encoding="utf-8", buffering=1)
    arq.write(f"\n===== serviço iniciado em {datetime.now():%d/%m/%Y %H:%M:%S} =====\n")
    if sys.stderr is None:
        sys.stderr = arq

    def _registrar(tipo, valor, tb, onde="principal"):
        arq.write(f"[{datetime.now():%d/%m %H:%M:%S}] erro não tratado ({onde}):\n")
        arq.write("".join(_tb.format_exception(tipo, valor, tb)))

    sys.excepthook = _registrar
    _th.excepthook = lambda a: _registrar(a.exc_type, a.exc_value, a.exc_traceback, f"thread {a.thread.name}")
    import atexit
    atexit.register(lambda: arq.write(f"[{datetime.now():%d/%m %H:%M:%S}] serviço encerrado\n"))


def instalar_roteador():
    if not isinstance(sys.stdout, RoteadorSaida):
        sys.stdout = RoteadorSaida(sys.stdout)
    if not isinstance(sys.stderr, RoteadorSaida):
        sys.stderr = RoteadorSaida(sys.stderr)


# ============================================================================
# ROTAS
# ============================================================================

ROTAS = {}   # (metodo, caminho) -> funcao(req) -> (status, corpo)


class Requisicao:
    def __init__(self, metodo, caminho, query, corpo):
        self.metodo = metodo
        self.caminho = caminho
        self.query = query      # dict str -> str
        self.corpo = corpo      # dict (JSON) ou {}
        self.partes = []        # pedaços variáveis do caminho (ex.: id da tarefa)


class ErroUsuario(Exception):
    """Erro de validação: vira HTTP 400 com a mensagem para mostrar na tela."""


def rota(metodo, caminho):
    def registrar(f):
        ROTAS[(metodo, caminho)] = f
        return f
    return registrar


def resolver_rota(metodo, caminho):
    f = ROTAS.get((metodo, caminho))
    if f:
        return f, []
    # rotas com parâmetro: /api/tarefas/<id>, /api/tarefas/<id>/responder ...
    pedacos = caminho.strip("/").split("/")
    for (m, modelo), f in ROTAS.items():
        if m != metodo:
            continue
        mp = modelo.strip("/").split("/")
        if len(mp) != len(pedacos):
            continue
        vars_ = []
        for a, b in zip(mp, pedacos):
            if a == "*":
                vars_.append(b)
            elif a != b:
                break
        else:
            return f, vars_
    return None, []


def data_br(texto, campo="Data"):
    """'DD/MM/AAAA' -> date. ErroUsuario se inválida."""
    try:
        return datetime.strptime((texto or "").strip().replace("-", "/"), "%d/%m/%Y").date()
    except ValueError:
        raise ErroUsuario(f"{campo} inválida. Use DD/MM/AAAA.")


def periodo_br(de, ate):
    a, b = data_br(de, "Data inicial"), data_br(ate, "Data final")
    if a > b:
        raise ErroUsuario("A data inicial é maior que a final.")
    return a, b


def exigir_confirmacao(req):
    """Ações que enviam ou alteram dados só rodam com confirmar=true (vem do modal da página)."""
    if req.corpo.get("confirmar") is not True:
        raise ErroUsuario("Ação não confirmada.")


def agora_txt():
    return time.strftime("%d/%m/%Y %H:%M:%S")


# 04/12/2026 (Fragoso): acentos quebrados ("integraÃ§Ã£o") na sugestão da IA. Causa: o streaming do Gemini vem como
# text/event-stream sem charset e o requests lia como ISO-8859-1. Corrigido na leitura (ia_revisao/app_ias); estas
# funções desfazem o que ainda chegar quebrado e servem de trava antes de gravar no ClickUp/Experience.
_MOJI_CONT = "\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013\u2014\u2018-\u201a\u201c-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122"   # 2º/3º byte do UTF-8 lido como cp1252
_MOJI_RE = re.compile(f"[\u00c2-\u00f4][{_MOJI_CONT}]{{1,3}}")


def _moji_bytes(trecho):
    saida = bytearray()
    for ch in trecho:
        try:
            saida += ch.encode("cp1252")
        except UnicodeEncodeError:
            saida += ch.encode("latin-1")   # 0x81, 0x8d, 0x8f, 0x90, 0x9d não existem no cp1252
    return bytes(saida)


def _moji_desfaz(m):
    try:
        novo = _moji_bytes(m.group(0)).decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return m.group(0)
    # só aceita o que vira acento/pontuação comum (evita mexer em texto certo como "RÉ°")
    return novo if all("\u0080" <= c <= "\u017f" or "\u2010" <= c <= "\u20ac" or c == "\u2122" for c in novo) else m.group(0)


def corrigir_mojibake(texto):
    if not isinstance(texto, str):
        return texto
    for _ in range(3):
        novo = _MOJI_RE.sub(_moji_desfaz, texto)
        if novo == texto:
            break
        texto = novo
    return texto


def tem_mojibake(texto):
    return isinstance(texto, str) and corrigir_mojibake(texto) != texto
