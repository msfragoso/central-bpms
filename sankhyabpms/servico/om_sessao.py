# -*- coding: utf-8 -*-
"""
Sessão do Sankhya-OM por login assistido.

O login do OM só é feito pela página oficial (ela gera um token de
autorização próprio, que não imitamos). Por isso a Central abre o Chrome do
PC num perfil só dela (dados/om_perfil), na página do OM, e quem faz o login
é o usuário. Com o login feito, as telas do OM chamam /mge/service.sbr com o
parâmetro mgeSession e o cabeçalho sktk; a Central lê esses dois valores das
chamadas que o próprio OM faz e usa a mesma sessão para as consultas de
leitura (DatasetSP.loadRecords), pelo contexto do navegador (mesmos cookies).

O Playwright (API síncrona) só pode ser usado pela thread que o abriu, então
tudo roda numa thread dedicada que recebe trabalhos por uma fila.
"""
import html as html_mod
import json
import os
import queue
import re
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlparse

from nucleo import dados_arquivo, gravar_json_dados, ler_json_dados

URL_OM = "https://skw.sankhya.com.br/mge/"
URL_EXPERIENCE = "https://experience.sankhya.com.br/"   # 16/12/2026: login pelo Sankhya Pass (sessao_experience)
SERVICO = "https://skw.sankhya.com.br/mge/service.sbr"
PERFIL = dados_arquivo("om_perfil")
ARQ_LOGIN_PARADO = "om_login_parado.json"
ESPERA_TELA_LOGIN_MS = 30000
# 05/11/2026: a página pede ao Chrome uma credencial salva, e o popup "Fazer login como" prende o login
# (é janela do navegador, a automação não alcança). Aqui o Chrome responde "nenhuma" e a página segue.
SEM_POPUP_DE_LOGIN = """
if (navigator.credentials) {
  navigator.credentials.get = () => Promise.resolve(null);
  navigator.credentials.store = (c) => Promise.resolve(c);
}
"""
COFRE = "sankhya_experience_sync"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def _user32():
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    return u


def _janelas_visiveis(pid):
    """Janelas de navegador visíveis do processo do Chrome informado."""
    import ctypes
    from ctypes import wintypes
    u = _user32()
    achadas = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def ver(hwnd, _):
        dono = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(dono))
        if dono.value == pid and u.IsWindowVisible(hwnd):
            classe = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(hwnd, classe, 64)
            if classe.value == "Chrome_WidgetWin_1":
                achadas.append(hwnd)
        return True

    u.EnumWindows(ver, 0)
    return achadas


def _pid_chrome_do_perfil(perfil):
    filtro = os.path.basename(perfil).replace("'", "")
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | Where-Object { "
           f"$_.CommandLine -like '*{filtro}*' -and $_.CommandLine -notlike '*--type=*' }} | "
           "Select-Object -First 1 -ExpandProperty ProcessId")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                       text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    return int(r.stdout.strip())


def credenciais_om():
    """(usuário, senha) do OM no cofre. O login é único (Fragoso, 05/11/2026): sem dados próprios, usa os do Experience."""
    import keyring
    usuario = (keyring.get_password(COFRE, "OM_USER") or keyring.get_password(COFRE, "EXPERIENCE_USER") or "").strip()
    if not usuario:
        return None
    senha = keyring.get_password(COFRE, "OM_PASS") or keyring.get_password(COFRE, "EXPERIENCE_PASS") or ""
    return (usuario, senha) if senha else None


ARQ_MFA_CONFIG = "credenciais_mfa.json"


def ler_email_ligado():
    """08/12/2026 (Fragoso): ler o código de verificação no Gmail sozinho. Ligado por padrão (pedido dele)."""
    return (ler_json_dados(ARQ_MFA_CONFIG) or {}).get("ler_email", True)


def lixeira_ligada():
    """14/12/2026 (Fragoso): depois de usar o código, mandar o e-mail para a lixeira. Ligado por padrão (pedido dele)."""
    return (ler_json_dados(ARQ_MFA_CONFIG) or {}).get("lixeira", True)


class _Om:
    def __init__(self):
        self._fila = queue.Queue()
        self._thread = None
        self._pw = None
        self._ctx = None
        self.sessao = None      # {"mgeSession": ..., "sktk": ..., "quando": ...}
        self.estado = "desconectado"   # desconectado | aguardando_login | conectado | erro
        self.mensagem = ""
        self.sktk_consulta = None       # (mgeSession, sktk) vistos na tela Consulta de OS
        self._pagina_consulta = None
        self.janela_oculta = False
        self._pid_chrome = None
        self._janelas_ocultas = []

    # ---------------------------------------------------------------- thread
    def _garantir_thread(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._laco, daemon=True, name="om-playwright")
        self._thread.start()

    def _laco(self):
        while True:
            try:
                funcao, resposta = self._fila.get(timeout=0.5)
            except queue.Empty:
                self._ocioso()
                continue
            try:
                resposta.put((True, funcao()))
            except Exception as e:  # noqa: BLE001 -- devolve o erro para quem pediu
                resposta.put((False, e))

    def _ocioso(self):
        """
        Na API síncrona do Playwright os eventos (como o de requisição, usado para
        pegar a sessão) só são processados durante uma chamada ao navegador. Com
        a janela aberta e nada para fazer, espera um pouco "dentro" do navegador
        para os eventos chegarem, e também procura a sessão no endereço das telas.
        """
        if self._ctx is None:
            return
        try:
            paginas = self._ctx.pages
            if not paginas:
                return
            paginas[0].wait_for_timeout(300)
            if not self.sessao and time.time() - getattr(self, "_ultima_busca", 0) > 3:
                self._ultima_busca = time.time()
                self._sessao_pelas_telas()
            self._responder_aviso_restaurar()
            # Logado e sem a Consulta de OS aberta: abre a tela uma vez por sessão.
            if self.sessao and not self._consulta_pronta() and                     getattr(self, "_abriu_consulta_em", None) != self.sessao["mgeSession"] and                     time.time() - self.sessao.get("quando", 0) > 5:
                self._abrir_tela_consulta()
            # 29/10/2026 (Fragoso): com o login feito e a Consulta de OS pronta, a janela do OM
            # sai da frente; só volta quando precisar de login de novo.
            # 04/11/2026 (Fragoso): além de minimizar, some também da barra de tarefas.
            if self._consulta_pronta() and getattr(self, "_minimizada_em", None) != self.sessao["mgeSession"]:
                self._minimizada_em = self.sessao["mgeSession"]
                self._ocultar_janela()
        except Exception:
            pass

    def _janela(self, estado):
        """Minimiza ("minimized") ou traz de volta ("normal") a janela do OM. Thread do Playwright."""
        try:
            if estado == "normal":
                self._mostrar_janelas_ocultas()
            pagina = self._ctx.pages[0]
            cdp = self._ctx.new_cdp_session(pagina)
            wid = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": estado}})
            cdp.detach()
            if estado == "normal":
                pagina.bring_to_front()
        except Exception:
            pass

    def _ocultar_janela(self):
        """Minimiza e tira a janela da tela e da barra de tarefas; o Chrome e a tela seguem abertos.
        Se não conseguir ocultar, a janela só fica minimizada. Thread do Playwright."""
        self._janela("minimized")
        try:
            hwnds = _janelas_visiveis(self._pid_do_chrome())
            for hwnd in hwnds:
                _user32().ShowWindow(hwnd, 0)   # SW_HIDE
            self._janelas_ocultas = hwnds
            self.janela_oculta = bool(hwnds)
            print(f"[OM] janela oculta automaticamente ou pelo botão: {len(hwnds)} janela(s)", flush=True)
        except Exception as e:
            print(f"[OM] não consegui ocultar a janela, ela fica só minimizada: {e}", flush=True)

    def _mostrar_janelas_ocultas(self):
        for hwnd in self._janelas_ocultas:
            _user32().ShowWindow(hwnd, 5)   # SW_SHOW
        self._janelas_ocultas = []
        self.janela_oculta = False

    def _pid_do_chrome(self):
        """PID do processo principal do Chrome que usa o perfil do OM."""
        if not self._pid_chrome:
            self._pid_chrome = _pid_chrome_do_perfil(PERFIL)
        return self._pid_chrome

    # 04/11/2026 (Fragoso): o Reiniciar_Servico encerra o Chrome à força e o OM pergunta se quer
    # "Restaurar telas". A Central abre a Consulta de OS sozinha, então responde "Não" a esse aviso.
    _JS_AVISO_RESTAURAR = r"""() => {
        const todos = (raiz, saida = []) => {
            if (raiz.shadowRoot) todos(raiz.shadowRoot, saida);
            for (const el of raiz.querySelectorAll('*')) {
                saida.push(el);
                if (el.shadowRoot) todos(el.shadowRoot, saida);
            }
            return saida;
        };
        const texto = (el) => (el.innerText ?? el.textContent ?? '').trim();
        const pai = (el) => el.parentElement || (el.getRootNode() && el.getRootNode().host) || null;
        const elementos = todos(document).filter((el) => !['SCRIPT', 'STYLE', 'TEMPLATE'].includes(el.tagName));
        const aviso = elementos.filter((el) => /sua última saída do sistema aconteceu inesperadamente/i.test(el.textContent || ''));
        const mensagem = aviso[aviso.length - 1];
        if (!mensagem) return false;
        const botoes = elementos.filter((el) => texto(el) === 'Não' && !Array.from(el.children).some((f) => texto(f) === 'Não'));
        // Sobe só até a caixa do aviso: nunca clica em um "Não" de fora dela (filtros da tela, por exemplo).
        for (let caixa = mensagem; caixa && caixa !== document.body && caixa !== document.documentElement; caixa = pai(caixa)) {
            const dentro = todos(caixa);
            const botao = botoes.find((b) => dentro.includes(b));
            if (botao) { botao.click(); return true; }
        }
        return false;
    }"""

    def _responder_aviso_restaurar(self):
        """Procura o aviso nos primeiros 2 minutos de cada sessão e responde uma vez. Thread do Playwright."""
        if not self.sessao or getattr(self, "_aviso_respondido_em", None) == self.sessao["mgeSession"]:
            return
        agora = time.time()
        # 09/11/2026: 15 min em vez de 2: enquanto a leitura dos Chamados ocupa o navegador, esta checagem não roda.
        if agora - self.sessao.get("quando", 0) > 900 or agora - getattr(self, "_ultimo_aviso", 0) < 2:
            return
        self._ultimo_aviso = agora
        for pagina in self._ctx.pages:
            for frame in pagina.frames:
                try:
                    if frame.evaluate(self._JS_AVISO_RESTAURAR):
                        self._aviso_respondido_em = self.sessao["mgeSession"]
                        print("[OM] aviso 'Restaurar telas' respondido com Não.", flush=True)
                        return
                except Exception:
                    pass

    def _consulta_pronta(self):
        return bool(self.sessao and self.sktk_consulta and self.sktk_consulta[0] == self.sessao["mgeSession"])

    # Endereço da tela dentro do OM: system.jsp#app/<ID da tela em base64>.
    # ID "br.com.sankhya.os.con.consultaOs" (confirmado pelo Fragoso em "Configurar
    # tela" do OM, 07/10/2026). Abrir por aqui é o mesmo que abrir pelo menu.
    URL_TELA_CONSULTA = ("https://skw.sankhya.com.br/mge/system.jsp#app/"
                         "YnIuY29tLnNhbmtoeWEub3MuY29uLmNvbnN1bHRhT3M=")

    def _abrir_tela_consulta(self):
        """Abre a Consulta de OS na janela do OM (sem filtrar nem aplicar). Thread do Playwright."""
        self._abriu_consulta_em = self.sessao["mgeSession"]
        pagina = self._ctx.pages[0]
        if "system.jsp" in (pagina.url or ""):
            pagina.evaluate("u => { location.href = u; }", self.URL_TELA_CONSULTA)
        else:
            pagina.goto(self.URL_TELA_CONSULTA, wait_until="domcontentloaded", timeout=60000)

    # Procura o mgeSession no endereço da tela, nos endereços que a página já
    # carregou (lista de recursos do navegador) e no próprio HTML/variáveis.
    _JS_SESSAO = r"""() => {
        const re = /mgeSession=([A-Za-z0-9_\-]+)/;
        const fontes = [location.href];
        try { performance.getEntriesByType('resource').forEach(e => fontes.push(e.name)); } catch (e) {}
        try { if (window.mgeSession) return String(window.mgeSession); } catch (e) {}
        for (const f of fontes) { const m = re.exec(f || ''); if (m) return m[1]; }
        try { const m = re.exec(document.documentElement.innerHTML); if (m) return m[1]; } catch (e) {}
        return '';
    }"""

    def _sessao_pelas_telas(self):
        for pagina in self._ctx.pages:
            for frame in pagina.frames:
                url = frame.url or ""
                if "skw.sankhya.com.br" not in url:
                    continue
                mge = (parse_qs(urlparse(url).query).get("mgeSession") or [""])[0]
                if not mge:
                    try:
                        mge = frame.evaluate(self._JS_SESSAO) or ""
                    except Exception:
                        mge = ""
                if mge:
                    self.sessao = {"mgeSession": mge, "sktk": "", "quando": time.time()}
                    self.estado = "conectado"
                    self.mensagem = "Conectado ao Sankhya-OM."
                    return True
        return False

    def _executar(self, funcao, timeout=120):
        self._garantir_thread()
        resposta = queue.Queue()
        self._fila.put((funcao, resposta))
        ok, valor = resposta.get(timeout=timeout)
        if not ok:
            raise valor
        return valor

    # ---------------------------------------------------------------- navegador
    def _abrir(self):
        if self._ctx is not None:
            try:
                self._ctx.pages  # ainda vivo?
                return
            except Exception:
                self._ctx = None
        try:
            # A pasta de bibliotecas do usuário só entra no sys.path se já existia
            # quando o serviço subiu; um pip install --user feito depois não seria visto.
            import importlib
            import site
            if os.path.isdir(site.getusersitepackages()):
                site.addsitedir(site.getusersitepackages())
            importlib.invalidate_caches()
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError(r"Falta instalar o Playwright neste PC: dê duplo clique em "
                               r"C:\sankhyabpms\Instalar_Playwright.bat e tente de novo.")
        if self._pw is None:
            self._pw = sync_playwright().start()
        os.makedirs(PERFIL, exist_ok=True)
        opcoes = dict(headless=False, no_viewport=True, chromium_sandbox=True, args=["--start-maximized"])
        if os.path.isfile(CHROME):
            opcoes["executable_path"] = CHROME
        else:
            opcoes["channel"] = "chrome"
        self._pid_chrome = None
        self._ctx = self._pw.chromium.launch_persistent_context(PERFIL, **opcoes)
        self._ctx.add_init_script(SEM_POPUP_DE_LOGIN)
        self._ctx.on("request", self._ver_requisicao)
        self._ctx.on("close", lambda *_: self._fechou())

    def _fechou(self):
        self._ctx = None
        self.sessao = None
        self.estado = "desconectado"
        self.mensagem = "A janela do Sankhya-OM foi fechada."
        self.janela_oculta = False
        self._janelas_ocultas = []
        self._pid_chrome = None

    def _ver_requisicao(self, req):
        """Guarda mgeSession/sktk das chamadas que o próprio OM faz depois do login."""
        try:
            if "service.sbr" in req.url and "agenda.recursos" in req.url:   # 02/12/2026: Agenda de Recursos
                q = parse_qs(urlparse(req.url).query)
                mge = (q.get("mgeSession") or [""])[0]
                sktk = req.headers.get("sktk") or ""
                if mge and sktk:
                    self.sktk_agenda = (mge, sktk)
                if "/mgeos/" in req.url:
                    return
            if "/mge/service.sbr" not in req.url:
                return
            q = parse_qs(urlparse(req.url).query)
            mge = (q.get("mgeSession") or [""])[0]
            sktk = req.headers.get("sktk") or ""
            if mge and "consultaOs" in ((q.get("resourceID") or [""])[0]) and sktk:
                self.sktk_consulta = (mge, sktk)   # token da licença da tela Consulta de OS
            if mge and "CentralNotas" in ((q.get("resourceID") or [""])[0]) and sktk:
                self.sktk_central = (mge, sktk)    # token da licença da Central de Vendas
            if mge:
                antigo = self.sessao or {}
                self.sessao = {"mgeSession": mge, "sktk": antigo.get("sktk", "") if antigo.get("mgeSession") == mge else "",
                               "quando": antigo.get("quando") or time.time()}
                self.estado = "conectado"
                self.mensagem = "Conectado ao Sankhya-OM."
        except Exception:
            pass

    def conectar(self):
        """Abre (ou traz para frente) a janela do OM. O login é feito pelo usuário."""
        def abrir():
            self._abrir()
            pagina = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
            if "skw.sankhya.com.br" not in (pagina.url or ""):
                pagina.goto(URL_OM, wait_until="domcontentloaded", timeout=60000)
            if self.estado != "conectado":
                self._janela("normal")   # precisa do login: a janela volta para a frente
                self.estado = "aguardando_login"
                self.mensagem = "Faça o login na janela do Sankhya-OM que abriu."
                self._login_automatico(pagina)
            else:
                self._janela("normal")   # já logado: o botão mostra a janela oculta
            return True
        return self._executar(abrir, timeout=200)   # 09/11/2026: abertura + até 60s da tela de login + 30s do login

    def _log_login(self, texto):
        """Rastro do login automático em dados/om_login.log (nunca usuário nem senha)."""
        try:
            with open(dados_arquivo("om_login.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%d/%m/%Y %H:%M:%S") + " " + texto + "\n")
        except OSError:
            pass

    def _parar_login(self, motivo):
        """Uma tentativa só: repetir login recusado pode bloquear a conta. Volta a tentar depois de gravar de novo."""
        self._log_login(f"parado: {motivo}")
        gravar_json_dados(ARQ_LOGIN_PARADO, {"motivo": motivo, "quando": time.strftime("%d/%m/%Y %H:%M")})
        self.mensagem = f"Login automático parado: {motivo} Continue na janela do Sankhya-OM."

    def _login_automatico(self, pagina):
        """
        05/11/2026 (Fragoso): preenche usuário e senha do cofre na página oficial do OM. Só segue pelo
        caminho esperado. Qualquer outro pedido (código, troca de senha, aviso, senha recusada) para
        na hora, com a janela aberta, sem tentar de novo. Nunca registra a senha.
        """
        if ler_json_dados(ARQ_LOGIN_PARADO):
            self._log_login("não tentou: login automático parado desde a última recusa")
            return
        try:
            cred = credenciais_om()
        except Exception:
            cred = None
        if not cred:
            return
        try:
            # 07/12/2026 (Fragoso): o login passou para o Sankhya Pass (pass.snk.services, tela "Sankhya Finance"),
            # em duas etapas: e-mail (input#email-input) + botão "Próximo" (#kc-login), depois a senha.
            # Mantém a tela antiga (input#user + "Prosseguir") funcionando.
            campo_usuario = pagina.locator("input#user:visible, input#email-input:visible, "
                                           "form#kc-form-login input[name=username]:visible").first
            campo_senha = pagina.locator("input[type=password]:visible").first
            # Só o botão de envio do formulário de login: nunca o "Entrar com Sankhya Pass" nem os das telas de código,
            # que têm outra estrutura (account-button) e continuam sendo com o usuário.
            botao_prosseguir = pagina.locator(
                "form#kc-form-login button#kc-login:visible, form#kc-form-login input#kc-login:visible, "
                "button[type=submit]:visible:has-text('Prosseguir'), button[type=submit]:visible:has-text('Próximo')").first
            try:
                # 09/11/2026 (Fragoso, "Prosseguir" sem clique): na tela de senha existe um input#user ESCONDIDO (para o
                # gerenciador de senhas); sem o :visible, a espera travava nele e o login nunca seguia.
                campo_usuario.or_(campo_senha).first.wait_for(state="visible", timeout=ESPERA_TELA_LOGIN_MS)
            except Exception:
                if "accounts.google.com" in (pagina.url or ""):
                    return self._login_google(pagina, cred[0])   # 07/12/2026: já abriu direto na escolha de conta do Google
                self._log_login(f"tela de login não apareceu em {ESPERA_TELA_LOGIN_MS // 1000}s (url: {(pagina.url or '')[:80]})")
                return   # sem tela de login: já está logado ou a página mudou; segue pelo fluxo normal
            self.mensagem = "Entrando no Sankhya-OM com o usuário do cofre..."
            if campo_usuario.is_visible():
                campo_usuario.fill(cred[0])
                botao_prosseguir.click(timeout=15000)
                self._log_login("usuário preenchido e Próximo/Prosseguir clicado")
                # 07/12/2026 (Fragoso): no Sankhya Pass, e-mail @sankhya.com.br vai para o login do Google
                # ("Escolha uma conta"). Aí a Central só clica na conta do cofre; senha/2FA do Google ficam com o usuário.
                limite_etapa = time.time() + 20
                while time.time() < limite_etapa:
                    if "accounts.google.com" in (pagina.url or ""):
                        return self._login_google(pagina, cred[0])
                    if campo_senha.count() and campo_senha.is_visible():
                        break
                    pagina.wait_for_timeout(500)
                else:
                    return self._parar_login("o OM não pediu a senha depois do usuário.")
            elif pagina.get_by_text(cred[0]).count() == 0:
                # O OM lembra o último usuário e já abre na senha: só segue se for o mesmo do cofre.
                return self._parar_login("a tela de senha é de outro usuário.")
            outros = [c for c in pagina.locator("input:visible").all()
                      if (c.get_attribute("type") or "text").lower() not in ("password", "hidden", "checkbox")
                      and c.get_attribute("id") not in ("user", "email-input")
                      and c.get_attribute("name") != "username"
                      and c.get_attribute("readonly") is None and c.get_attribute("disabled") is None]
            if outros:
                return self._parar_login("o OM pediu mais um dado junto com a senha.")
            campo_senha.fill(cred[1])
            botao_prosseguir.click(timeout=15000)
            self._log_login("senha preenchida e botão de envio clicado")
            limite = time.time() + 30
            while time.time() < limite and not self.sessao:
                pagina.wait_for_timeout(500)
                if not self.sessao:
                    self._sessao_pelas_telas()
                if not self.sessao and self._codigo_sankhya_pass(pagina):
                    limite = max(limite, time.time() + 30)
            if not self.sessao:
                return self._parar_login("o login não terminou. Pode ser senha recusada, código ou troca de senha.")
            self.mensagem = "Conectado ao Sankhya-OM."
        except Exception as e:
            self._log_login(f"erro no login automático: {e.__class__.__name__}")
            self._parar_login("a página do OM não seguiu o caminho esperado.")

    def _login_google(self, pagina, email):
        """
        07/12/2026 (Fragoso): Sankhya Pass -> "Fazer login com o Google" -> "Escolha uma conta".
        Clica só na conta igual à do cofre. Se o Google pedir senha, código ou confirmação, NÃO digita nada:
        deixa a janela na frente para o usuário terminar (sem marcar login parado, porque não houve recusa).
        """
        self._log_login("Sankhya Pass mandou para o login do Google")
        email_l = email.strip().lower()
        try:
            conta = pagina.locator(f'[data-identifier="{email_l}" i]:visible, [data-email="{email_l}" i]:visible').first
            try:
                conta.wait_for(state="visible", timeout=15000)
            except Exception:
                conta = pagina.get_by_text(email_l, exact=True).first
                if not (conta.count() and conta.is_visible()):
                    self._log_login("Google: conta do cofre não apareceu na lista")
                    self.mensagem = "O Google pediu a conta. Escolha sua conta na janela do Sankhya-OM."
                    return
            conta.click(timeout=10000)
            self._log_login("Google: conta do cofre clicada")
            limite = time.time() + 45
            while time.time() < limite and not self.sessao:
                pagina.wait_for_timeout(500)
                url = pagina.url or ""
                if "accounts.google.com" in url and pagina.locator("input[type=password]:visible, input[type=tel]:visible").count():
                    self._log_login("Google pediu senha/código: login fica com o usuário")
                    self.mensagem = "O Google pediu senha ou código. Termine o login na janela do Sankhya-OM."
                    return
                if not self.sessao and "skw.sankhya.com.br" in url:
                    self._sessao_pelas_telas()
                if not self.sessao and self._codigo_sankhya_pass(pagina):
                    limite = max(limite, time.time() + 30)   # depois do código, espera o OM abrir
            if self.sessao:
                self.mensagem = "Conectado ao Sankhya-OM."
                self._log_login("Google: login concluído")
            else:
                self._log_login(f"Google: login não terminou em 45s (url: {(pagina.url or '')[:80]})")
                self.mensagem = "O login pelo Google não terminou. Continue na janela do Sankhya-OM."
        except Exception as e:
            self._log_login(f"Google: erro {e.__class__.__name__}")
            self.mensagem = "O login pelo Google não seguiu o caminho esperado. Continue na janela do Sankhya-OM."

    def _codigo_sankhya_pass(self, pagina):
        """
        08/12/2026 (Fragoso): tela "Digite o código de verificação" do Sankhya Pass. Se a leitura do e-mail
        estiver ligada (tela Credenciais), busca o código no Gmail e digita UMA vez por tela. Devolve True se
        digitou. Código recusado ou não encontrado: a janela fica com o usuário, sem nova tentativa.
        """
        try:
            if "pass.snk.services" not in (pagina.url or ""):
                return False
            if not pagina.get_by_text(re.compile(r"c[óo]digo de verifica", re.I)).count():
                return False
            campo = pagina.locator("input:visible:not([type=hidden]):not([type=radio]):not([type=checkbox])").first
            if not campo.count():
                return False
            # 11/12/2026: uma tentativa por login, não por URL. A cada código errado o Sankhya Pass troca a URL
            # da tela, e a regra antiga digitava duas vezes; códigos errados seguidos bloqueiam a conta (10/12).
            if time.time() - getattr(self, "_codigo_pass_quando", 0) < 180:
                return False
            if pagina.get_by_text(re.compile(r"inv[áa]lido", re.I)).count():
                self._log_login("Sankhya Pass recusou o código: sem nova tentativa, fica com o usuário")
                self.mensagem = "O Sankhya Pass recusou o código. Termine o login na janela do Sankhya-OM."
                self._codigo_pass_quando = time.time()
                return False
            self._codigo_pass_quando = time.time()
            # 10/12/2026 (Fragoso): o código passou a vir do autenticador (TOTP). Com a chave no cofre
            # (Configurar_Autenticador_OM.bat), a Central gera o código no PC e digita UMA vez por tela.
            import totp
            if totp.configurado():
                cod = totp.codigo_atual()
                if cod:
                    # Com mais de um autenticador na conta, a tela mostra um botão de rádio por nome (ex.:
                    # "Note Brave" / "Note Chrome") e só aceita o código do marcado: marca o que está no cofre.
                    nome = totp.nome_dispositivo()
                    radios = pagina.locator("input[type=radio]:visible")
                    if radios.count() > 1:
                        if not nome:
                            self._log_login("Sankhya Pass: vários autenticadores e nenhum nome no cofre, fica com o usuário")
                            self.mensagem = ("O Sankhya Pass tem mais de um autenticador. Rode o "
                                             "Configurar_Autenticador_OM.bat e informe o nome do autenticador do PC.")
                            return False
                        alvo = pagina.get_by_label(nome, exact=True)
                        if not alvo.count():
                            alvo = pagina.locator("label", has_text=nome).first
                        if not alvo.count():
                            self._log_login("Sankhya Pass: autenticador do cofre não aparece na tela, fica com o usuário")
                            self.mensagem = f"O autenticador \"{nome}\" não aparece no Sankhya Pass. Termine o login na janela do OM."
                            return False
                        alvo.first.check() if alvo.first.evaluate("e => e.tagName") == "INPUT" else alvo.first.click()
                        self._log_login(f"Sankhya Pass: autenticador {nome} marcado")
                        cod = totp.codigo_atual()
                    self._log_login("Sankhya Pass pediu o código: gerado pelo autenticador do PC")
                    campo.fill(cod)
                    botao = pagina.locator("button[type=submit]:visible, input[type=submit]:visible").first
                    if botao.count():
                        botao.click(timeout=10000)
                    else:
                        campo.press("Enter")
                    self.mensagem = "Código do autenticador digitado. Entrando no Sankhya-OM..."
                    return True
            if not ler_email_ligado():
                self._log_login("Sankhya Pass pediu o código: leitura do e-mail desligada, fica com o usuário")
                self.mensagem = "O Sankhya-OM pediu o código de verificação. Digite o código na janela do OM."
                return False
            self._log_login("Sankhya Pass pediu o código de verificação: lendo o e-mail")
            self.mensagem = "Buscando o código de verificação no seu e-mail..."
            cod = self._ler_codigo(time.time() - 120, espera=90)
            if not cod:
                self.mensagem = "Não achei o código no e-mail. Digite o código na janela do Sankhya-OM."
                return False
            campo.fill(cod)
            botao = pagina.locator("button[type=submit]:visible, input[type=submit]:visible").first
            if botao.count():
                botao.click(timeout=10000)
            else:
                campo.press("Enter")
            self._log_login("Sankhya Pass: código do e-mail digitado")
            self.mensagem = "Código digitado. Entrando no Sankhya-OM..."
            self._lixeira_codigo(cod)   # código já usado: o e-mail vai para a lixeira (dá para recuperar por 30 dias)
            return True
        except Exception as e:
            self._log_login(f"Sankhya Pass: erro no código {e.__class__.__name__}")
            return False

    # ---------------------------------------------------------------- Experience pelo Sankhya Pass
    def sessao_experience(self, espera=240):
        """
        16/12/2026 (Fragoso): o Experience passou para o Sankhya Pass. Abre o Experience numa aba desta mesma
        janela (já logada no Pass para o OM), deixa o próprio site trocar o código do Pass pela sessão e lê a
        sessão (sessionStorage "xp_sessao"). Se o Pass pedir e-mail, Google ou código do autenticador, segue o
        caminho do login do OM; o que só a pessoa pode fazer (senha/2FA do Google) fica na janela, que vem
        para a frente. Devolve a sessão; se não terminar, RuntimeError com o motivo. Nunca registra a sessão.
        """
        def fazer():
            self._abrir()
            try:
                pagina = self._ctx.new_page()
            except Exception as e:
                # 16/12/2026: depois do Reiniciar_Servico o Chrome antigo pode ter sido fechado e o contexto
                # guardado está morto (TargetClosedError). Abre de novo uma vez.
                self._log_login(f"Experience: janela do Chrome fechada ({e.__class__.__name__}), abrindo de novo")
                self._ctx = None
                self._abrir()
                pagina = self._ctx.new_page()
            try:
                return self._pass_experience(pagina, espera)
            finally:
                try:
                    pagina.close()
                except Exception:
                    pass
        return self._executar(fazer, timeout=espera + 120)

    def _pass_experience(self, pagina, espera):
        self._log_login("Experience: buscando sessão pelo Sankhya Pass")
        pagina.goto(URL_EXPERIENCE, wait_until="domcontentloaded", timeout=60000)
        try:
            cred = credenciais_om()
        except Exception:
            cred = None
        parado = bool(ler_json_dados(ARQ_LOGIN_PARADO))
        feito = set()
        inicio = time.time()
        mostrou = False
        precisa_pessoa = False
        while time.time() - inicio < espera:
            url = pagina.url or ""
            # 18/12/2026: decide pelo HOST da página. O endereço do Google ("Escolha uma conta") leva
            # "pass.snk.services" nos parâmetros de retorno, e a checagem antiga pelo texto do endereço
            # caía no ramo do Pass e nunca clicava na conta.
            host = (urlparse(url).hostname or "").lower()
            if host == "experience.sankhya.com.br" and "/auth/" not in url:
                try:
                    tok = pagina.evaluate("() => window.sessionStorage.getItem('xp_sessao')")
                except Exception:
                    tok = None
                if tok:
                    self._log_login(f"Experience: sessão obtida em {int(time.time() - inicio)}s")
                    if self._consulta_pronta():
                        if mostrou:
                            self._ocultar_janela()
                    elif (self._ctx.pages[0].url or "about:blank") == "about:blank":
                        self._janela("minimized")   # janela aberta só para o Experience: sai da frente
                    return tok
            elif host == "pass.snk.services" and cred:
                email = pagina.locator("input#email-input:visible, form#kc-form-login input[name=username]:visible").first
                senha = pagina.locator("input[type=password]:visible").first
                botao = pagina.locator("form#kc-form-login button#kc-login:visible, form#kc-form-login input#kc-login:visible").first
                if "email" not in feito and email.count() and botao.count():
                    email.fill(cred[0])
                    botao.click(timeout=15000)
                    feito.add("email")
                    self._log_login("Experience: Pass pediu o e-mail, preenchido e Próximo clicado")
                elif "senha" not in feito and senha.count() and botao.count():
                    if parado:
                        precisa_pessoa = True
                        self.mensagem = "Login automático parado desde a última recusa. Termine o login do Experience na janela."
                    else:
                        senha.fill(cred[1])
                        botao.click(timeout=15000)
                        feito.add("senha")
                        self._log_login("Experience: Pass pediu a senha, preenchida e enviada")
                elif self._codigo_sankhya_pass(pagina):
                    feito.add("codigo")
                    self._log_login("Experience: código do autenticador digitado no Pass")
            elif host == "accounts.google.com":
                if pagina.locator("input[type=password]:visible, input[type=tel]:visible").count():
                    precisa_pessoa = True
                    self.mensagem = "O Google pediu senha ou código. Termine o login do Experience na janela do Chrome da Central."
                elif "google" not in feito and cred:
                    # 16/12/2026: na tela "Escolha uma conta" o [data-identifier] nem sempre está visível;
                    # cai para o texto do e-mail, como no login do OM.
                    email_l = cred[0].strip().lower()
                    conta = pagina.locator(f'[data-identifier="{email_l}" i]:visible, [data-email="{email_l}" i]:visible').first
                    if not conta.count():
                        conta = pagina.get_by_text(re.compile(rf"^\s*{re.escape(email_l)}\s*$", re.I)).first
                    if conta.count() and conta.is_visible():
                        conta.click(timeout=10000)
                        feito.add("google")
                        self._log_login("Experience: Google, conta do cofre clicada")
            if not mostrou and (precisa_pessoa or time.time() - inicio > 45):
                mostrou = True
                self._janela("normal")
                try:
                    pagina.bring_to_front()
                except Exception:
                    pass
                if not precisa_pessoa:
                    self.mensagem = "O login do Experience pelo Sankhya Pass está demorando. Confira a janela do Chrome da Central."
                self._log_login(f"Experience: janela mostrada para o usuário (url: {url[:80]})")
            pagina.wait_for_timeout(700)
        self._log_login(f"Experience: login não terminou em {espera}s (url: {(pagina.url or '')[:80]})")
        raise RuntimeError(f"O login do Experience pelo Sankhya Pass não terminou em {espera // 60} min. "
                           "Termine o login na janela do Chrome da Central (a mesma do OM) e tente de novo.")

    def ocultar(self):
        """Oculta de novo a janela que o usuário pediu para ver."""
        def fazer():
            if self._ctx is not None:
                self._ocultar_janela()
            return True
        return self._executar(fazer)

    # ---------------------------------------------------------------- tela Consulta de OS
    URL_CONSULTA = ("https://skw.sankhya.com.br/mgeos/ConsultaOS.xhtml5?mgeSession={s}"
                    "&resourceID=br.com.sankhya.os.con.consultaOs")

    def _token_consulta(self, forcar=False):
        """
        O OM só aceita a consulta de OS com a licença da tela aberta (token sktk
        que a tela recebe ao abrir). Abrir o arquivo interno da tela
        (ConsultaOS.xhtml5) fora do OM não funciona (testado em 06/10/2026), então a
        Central abre a tela pelo endereço system.jsp#app/<ID> (igual ao menu) e usa
        o token que ela recebe. Roda na thread do Playwright.
        """
        mge = self.sessao["mgeSession"]
        if forcar:
            self.sktk_consulta = None
        espera = 5
        if not self._consulta_pronta():
            self._abrir_tela_consulta()   # abre pelo endereço da tela e espera ela carregar
            espera = 40
        limite = time.time() + espera
        while time.time() < limite and not (self.sktk_consulta and self.sktk_consulta[0] == mge):
            paginas = self._ctx.pages if self._ctx else []
            if not paginas:
                break
            paginas[0].wait_for_timeout(500)
        if not (self.sktk_consulta and self.sktk_consulta[0] == mge):
            self._janela("normal")   # o usuário precisa da janela para abrir a tela
            self._minimizada_em = None
            raise RuntimeError("Abra a tela 'Consulta de OS' pelo menu do Sankhya-OM, na janela da Central "
                               "(não precisa filtrar nem aplicar), e tente de novo.")
        return self.sktk_consulta[1]

    # ---------------------------------------------------------------- consultas
    def chamar(self, servico, corpo, extra_query=None):
        """POST em /mge/service.sbr com a sessão do usuário. Devolve o JSON da resposta."""
        if not self.sessao:
            raise RuntimeError("Sankhya-OM não conectado. Clique em 'Conectar ao Sankhya-OM' e faça o login.")
        sessao = dict(self.sessao)

        def fazer(tentativa=1):
            self._abrir()
            if (extra_query or {}).get("resourceID", "").endswith("consultaOs"):
                sessao["sktk"] = self._token_consulta(forcar=tentativa > 1)
            params = {"serviceName": servico, "outputType": "json", "preventTransform": "false",
                      "mgeSession": sessao["mgeSession"], "vss": "1"}
            params.update(extra_query or {})
            cab = {"Content-Type": "application/json; charset=UTF-8", "Origin": "https://skw.sankhya.com.br",
                   "Referer": URL_OM}
            if sessao.get("sktk"):
                cab["sktk"] = sessao["sktk"]
            r = self._ctx.request.post(SERVICO, params=params, headers=cab,
                                       data=json.dumps({"serviceName": servico, "requestBody": corpo}),
                                       timeout=120000)
            texto = r.text()
            try:
                j = json.loads(texto)
            except ValueError:
                raise RuntimeError(f"O OM respondeu algo inesperado (HTTP {r.status}). A sessão pode ter expirado.")
            if str(j.get("status")) != "1":
                msg = j.get("statusMessage") or j.get("statusMessageID") or str(j)[:300]
                if "licen" in str(msg).lower():
                    self.sktk_consulta = None
                    self._janela("normal")   # a mensagem pede para usar a janela: ela não pode estar oculta
                    self._minimizada_em = None
                    raise RuntimeError("A licença da tela Consulta de OS expirou no Sankhya-OM. Abra a tela "
                                       "'Consulta de OS' de novo pelo menu do OM, na janela da Central, e tente outra vez.")
                if "sess" in str(msg).lower() or str(j.get("status")) == "3":
                    self.sessao = None
                    self.estado = "desconectado"
                    self.mensagem = "A sessão do Sankhya-OM expirou. Conecte de novo."
                raise RuntimeError(f"OM: {msg}")
            return j
        return self._executar(fazer, timeout=180)

    # ---------------------------------------------------------------- Central de Vendas
    # 05/11/2026: ajuste de horas de pedido (ver om_ajuste_pedido.py). A tela abre numa aba própria
    # da janela do OM, para não tirar a Consulta de OS do lugar.
    URL_TELA_CENTRAL = ("https://skw.sankhya.com.br/mge/system.jsp#app/"
                        "YnIuY29tLnNhbmtoeWEuY29tLm1vdi5DZW50cmFsTm90YXM=")
    RESOURCE_CENTRAL = "br.com.sankhya.com.mov.CentralNotas"

    def _token_central(self):
        mge = self.sessao["mgeSession"]
        pronto = lambda: getattr(self, "sktk_central", None) and self.sktk_central[0] == mge
        if not pronto():
            pagina = getattr(self, "_pagina_central", None)
            if pagina is None or pagina.is_closed():
                pagina = self._ctx.new_page()
                self._pagina_central = pagina
            pagina.goto(self.URL_TELA_CENTRAL, wait_until="domcontentloaded", timeout=60000)
            limite = time.time() + 45
            while time.time() < limite and not pronto():
                pagina.wait_for_timeout(500)
        if not pronto():
            raise RuntimeError("A Central de Vendas não abriu na janela do Sankhya-OM. Nada foi alterado. "
                               "Clique em 'Mostrar janela do OM' para ver o que aconteceu e tente de novo.")
        return self.sktk_central[1]

    def chamar_central(self, modulo, servico, corpo):
        """POST com a licença da Central de Vendas. Só status "1" é sucesso: qualquer aviso do OM vira erro."""
        if not self.sessao:
            raise RuntimeError("Sankhya-OM não conectado. Conecte e faça o login.")

        def fazer():
            self._abrir()
            sktk = self._token_central()
            r = self._ctx.request.post(
                f"https://skw.sankhya.com.br/{modulo}/service.sbr",
                params={"serviceName": servico, "application": "CentralNotasStack", "outputType": "json",
                        "preventTransform": "false", "mgeSession": self.sessao["mgeSession"],
                        "resourceID": self.RESOURCE_CENTRAL, "vss": "1"},
                headers={"Content-Type": "application/json; charset=UTF-8", "Origin": "https://skw.sankhya.com.br",
                         "Referer": "https://skw.sankhya.com.br/mgecom/CentralNotasStack.xhtml5", "sktk": sktk},
                data=json.dumps({"serviceName": servico, "requestBody": corpo}), timeout=120000)
            try:
                j = json.loads(r.text())
            except ValueError:
                raise RuntimeError(f"O OM respondeu algo inesperado (HTTP {r.status}). A sessão pode ter expirado.")
            if str(j.get("status")) != "1":
                raise RuntimeError(f"O OM não confirmou ({servico}): {j.get('statusMessage') or j.get('statusMessageID') or str(j)[:300]}")
            return j
        return self._executar(fazer, timeout=180)

    # ---------------------------------------------------------------- Agenda de Recursos
    # 02/12/2026 (Fragoso): tarefas do ClickUp com Origem = "Horas Cruzadas" viram evento na
    # Agenda de Recursos (ver C:\sankhya_integracao\clickup_sync\om_agenda.py). A tela chama
    # /mgeos/service.sbr. Primeiro tenta sem a licença da tela; se o OM pedir, abre a tela numa aba
    # própria da janela do OM para pegar o token (sktk) e tenta de novo.
    URL_TELA_AGENDA = ("https://skw.sankhya.com.br/mge/system.jsp#app/"
                       "YnIuY29tLnNhbmtoeWEub3MubW92LmFnZW5kYS5yZWN1cnNvcw==")
    RESOURCE_AGENDA = "br.com.sankhya.os.mov.agenda.recursos"

    def _token_agenda(self, forcar=False):
        mge = self.sessao["mgeSession"]
        pronto = lambda: getattr(self, "sktk_agenda", None) and self.sktk_agenda[0] == mge
        if pronto() and not forcar:
            return self.sktk_agenda[1]
        if not forcar:
            return ""
        self.sktk_agenda = None
        pagina = getattr(self, "_pagina_agenda", None)
        if pagina is None or pagina.is_closed():
            pagina = self._ctx.new_page()
            self._pagina_agenda = pagina
        pagina.goto(self.URL_TELA_AGENDA, wait_until="domcontentloaded", timeout=60000)
        limite = time.time() + 45
        while time.time() < limite and not pronto():
            pagina.wait_for_timeout(500)
        if not pronto():
            raise RuntimeError("A tela Agenda de Recursos não abriu na janela do Sankhya-OM (sem a licença da tela). "
                               "Nada foi gravado. Clique em 'Mostrar janela do OM' para ver o que aconteceu.")
        return self.sktk_agenda[1]

    def chamar_agenda(self, servico, corpo):
        """POST na Agenda de Recursos (/mgeos). Só status "1" é sucesso."""
        if not self.sessao:
            raise RuntimeError("Sankhya-OM não conectado. Conecte e faça o login.")

        def fazer():
            self._abrir()
            ultimo = None
            for tentativa in (1, 2):
                # 02/12/2026 (2º teste): sem a licença da tela, carregarAgendas responde "1" mas não traz os eventos
                # e o Sync criava duplicado. Agora sempre com a licença: abre a tela se ainda não tiver o sktk.
                ja_tem = getattr(self, "sktk_agenda", None) and self.sktk_agenda[0] == self.sessao["mgeSession"]
                sktk = self._token_agenda(forcar=tentativa > 1 or not ja_tem)
                cab = {"Content-Type": "application/json; charset=UTF-8", "Origin": "https://skw.sankhya.com.br",
                       "Referer": URL_OM}
                if sktk:
                    cab["sktk"] = sktk
                r = self._ctx.request.post(
                    "https://skw.sankhya.com.br/mgeos/service.sbr",
                    params={"serviceName": servico, "application": "AgendaRecursos", "outputType": "json",
                            "preventTransform": "false", "mgeSession": self.sessao["mgeSession"],
                            "resourceID": self.RESOURCE_AGENDA, "vss": "1"},
                    headers=cab, data=json.dumps({"serviceName": servico, "requestBody": corpo}), timeout=120000)
                try:
                    j = json.loads(r.text())
                except ValueError:
                    raise RuntimeError(f"O OM respondeu algo inesperado (HTTP {r.status}). A sessão pode ter expirado.")
                if str(j.get("status")) == "1":
                    return j
                ultimo = j.get("statusMessage") or j.get("statusMessageID") or str(j)[:300]
                # 02/12/2026 (1º teste): "A sessão com o serviço de autenticação da licença expirou" é falta
                # da licença da TELA (sktk), não queda do login: não derruba a sessão, abre a tela e tenta de novo.
                licenca = "licen" in str(ultimo).lower()
                if not licenca and ("sess" in str(ultimo).lower() or str(j.get("status")) == "3"):
                    self.sessao = None
                    self.estado = "desconectado"
                    self.mensagem = "A sessão do Sankhya-OM expirou. Conecte de novo."
                    break
                if tentativa == 2 or not licenca and sktk:
                    break   # já foi com a licença nova da tela: o erro é do próprio OM
            raise RuntimeError(f"O OM não confirmou ({servico}): {ultimo}")
        return self._executar(fazer, timeout=180)

    # 06/11/2026 (Fragoso): portal de chamados (ajuda.sankhya.com.br, Zendesk) com o mesmo login Sankhya ID.
    PORTAL_CHAMADOS = "https://ajuda.sankhya.com.br"

    def ler_chamado(self, numero):
        """
        Só leitura: status e últimas respostas de um chamado do portal, pela sessão do navegador da Central.
        Se o portal pedir login, abre a página do chamado (o login Sankhya ID costuma entrar sozinho) e tenta de
        novo uma vez. Devolve {"request": {...}, "comments": [...], "users": [...]} ou levanta RuntimeError.
        """
        numero = int(numero)

        def api():
            r1 = self._ctx.request.get(f"{self.PORTAL_CHAMADOS}/api/v2/requests/{numero}.json",
                                       params={"include": "users"}, timeout=60000)
            if r1.status != 200:
                return None, r1.status
            r2 = self._ctx.request.get(f"{self.PORTAL_CHAMADOS}/api/v2/requests/{numero}/comments.json",
                                       params={"sort_order": "desc", "per_page": "5", "include": "users"}, timeout=60000)
            comentarios = json.loads(r2.text()) if r2.status == 200 else {}
            corpo1 = json.loads(r1.text())
            req = corpo1.get("request") or {}
            req["status_label"] = rotulo_por_api(req)
            req["etapa"] = campo_por_api(req, "Etapa")
            req["status_resolvido"] = campo_por_api(req, "Status Resolvido")  # 10/11/2026 (Fragoso)
            req["numero_os"] = campo_por_api(req, "Numero OS")                 # 10/11/2026 (Fragoso)
            req["data_execucao"] = campo_por_api(req, "Data da Execução")     # 10/11/2026 (Fragoso)
            # 06/11/2026 (Fragoso): quem é quem no chamado (solicitante, atribuído, você) para distinguir quem respondeu
            usuarios = {u.get("id"): u for u in (corpo1.get("users") or []) + (comentarios.get("users") or []) if u.get("id")}
            return {"request": req, "comments": comentarios.get("comments") or [], "users": list(usuarios.values()),
                    "eu": eu_no_portal()}, 200

        def eu_no_portal():
            if getattr(self, "_eu_portal", None) is None:
                try:
                    r = self._ctx.request.get(f"{self.PORTAL_CHAMADOS}/api/v2/users/me.json", timeout=30000)
                    self._eu_portal = (json.loads(r.text()).get("user") or {}).get("id") if r.status == 200 else None
                except Exception:
                    self._eu_portal = None
            return self._eu_portal

        def rotulo_por_api(req):
            """Rótulo do status personalizado pela API do portal, a mesma sessão das demais leituras."""
            cid = req.get("custom_status_id")
            if not cid:
                self._log_login(f"chamado {numero}: portal não informou custom_status_id")
                return ""
            try:
                r = self._ctx.request.get(f"{self.PORTAL_CHAMADOS}/api/v2/custom_statuses/{cid}.json", timeout=30000)
                if r.status == 200:
                    cs = json.loads(r.text()).get("custom_status") or {}
                    return cs.get("end_user_label") or cs.get("agent_label") or ""
                self._log_login(f"chamado {numero}: custom_statuses respondeu HTTP {r.status}")
            except Exception as e:
                self._log_login(f"chamado {numero}: custom_statuses falhou ({e.__class__.__name__})")
            return ""

        def campo_por_api(req, titulo):
            """
            Campo do chamado pelo título no portal, pela API (Etapa em 09/11/2026, Status Resolvido em 10/11/2026).
            A leitura da tela num Chrome invisível foi retirada: o portal responde com a verificação anti-robô do
            Cloudflare, que a Central não contorna. A lista de campos é lida uma vez por sessão.
            """
            valores = {c.get("id"): c.get("value") for c in req.get("custom_fields") or []}
            if not valores:
                self._log_login(f"chamado {numero}: portal não informou custom_fields")
                return ""
            try:
                if getattr(self, "_campos_portal", None) is None:
                    r = self._ctx.request.get(f"{self.PORTAL_CHAMADOS}/api/v2/ticket_fields.json",
                                              params={"locale": "pt-br"}, timeout=30000)
                    if r.status != 200:
                        self._log_login(f"chamado {numero}: ticket_fields respondeu HTTP {r.status}")
                        return ""
                    self._campos_portal = json.loads(r.text()).get("ticket_fields") or []
                alvo = titulo.strip().lower()
                campo = next((c for c in self._campos_portal
                              if alvo in ((c.get("title_in_portal") or "").strip().lower(), (c.get("title") or "").strip().lower())), None)
                if not campo:
                    self._log_login(f"chamado {numero}: campo {titulo} não veio em ticket_fields ({len(self._campos_portal)} campos)")
                    return ""
                valor = valores.get(campo.get("id"))
                opcoes = {o.get("value"): o.get("name") for o in campo.get("custom_field_options") or []}
                return opcoes.get(valor) or (valor if isinstance(valor, str) else "") or ""
            except Exception as e:
                self._log_login(f"chamado {numero}: leitura do campo {titulo} falhou ({e.__class__.__name__})")
                return ""

        def fazer():
            # 09/11/2026 (print do Fragoso): a leitura dos Chamados abria a janela do OM na frente do usuário.
            janela_nova = self._ctx is None
            self._abrir()
            if janela_nova:
                self._ocultar_janela()
            dados, status = api()
            if dados is not None:
                return dados
            if status == 404:
                raise RuntimeError("Chamado não encontrado no portal (ou sem acesso para este login).")
            self._janela("normal")   # o portal pediu login: aí a janela precisa aparecer
            pagina = self._ctx.new_page()
            try:
                pagina.goto(f"{self.PORTAL_CHAMADOS}/hc/pt-br/requests/{numero}", wait_until="load", timeout=60000)
                try:
                    pagina.wait_for_url(f"{self.PORTAL_CHAMADOS}/hc/**", timeout=30000)
                except Exception:
                    pass
                dados, status = api()
                if dados is not None:
                    pagina.close()
                    return dados
                # 06/11/2026 (Fragoso): o andamento se lê na própria tela do chamado depois do login no ID.
                if "/hc/" in (pagina.url or "") and f"/requests/{numero}" in (pagina.url or ""):
                    dados = self._ler_tela_chamado(pagina, numero)
                    if dados:
                        pagina.close()
                        return dados
            except Exception:
                pass
            raise RuntimeError("O portal de chamados pediu login. Entre com o Sankhya ID na janela do navegador da "
                               "Central e clique em Atualizar de novo.")
        return self._executar(fazer, timeout=180)

    _JS_TELA_CHAMADO = r"""() => {
        const t = (el) => (el ? (el.innerText || el.textContent || '').trim() : '');
        const titulo = t(document.querySelector('h1'));
        let status = '';
        const rotulo = document.querySelector('[class*="status-label"], .request-status, [data-status]');
        if (rotulo) status = t(rotulo);
        if (!status) {
          for (const dt of document.querySelectorAll('dt')) {
            if (/status/i.test(t(dt))) { status = t(dt.nextElementSibling); break; }
          }
        }
        const comentarios = [...document.querySelectorAll('.comment, li[id^="request_comment"], article.comment')].map((c) => ({
          autor: t(c.querySelector('.comment-author, [class*="author"]')).split('\n')[0],
          quando: (c.querySelector('time[datetime]') || {}).getAttribute ? c.querySelector('time[datetime]').getAttribute('datetime') : '',
          texto: t(c.querySelector('.comment-body, [class*="comment-body"], .zd-comment')) || t(c),
        })).filter((c) => c.texto);
        return { titulo, status, comentarios };
    }"""
    _STATUS_TELA = {"novo": "new", "aberto": "open", "aguardando": "pending", "pendente": "pending", "em espera": "hold",
                    "resolvido": "solved", "solucionado": "solved", "fechado": "closed", "encerrado": "closed"}

    def _ler_tela_chamado(self, pagina, numero):
        """Lê título, status e a última resposta da tela do chamado (quando a API do portal não responde)."""
        try:
            pagina.wait_for_selector("h1", timeout=20000)
        except Exception:
            return None
        d = pagina.evaluate(self._JS_TELA_CHAMADO)
        if not d or not d.get("titulo"):
            return None
        rotulo = (d.get("status") or "").strip().lower()
        status = next((v for k, v in self._STATUS_TELA.items() if k in rotulo), rotulo)
        comentarios = d.get("comentarios") or []
        ult = max(comentarios, key=lambda c: c.get("quando") or "") if comentarios else None
        return {"request": {"id": numero, "status": status, "subject": d["titulo"], "status_label": d.get("status") or "",
                            "updated_at": (ult or {}).get("quando") or ""},
                "comments": [{"author_id": 0, "created_at": ult.get("quando"), "plain_body": ult.get("texto")}] if ult else [],
                "users": [{"id": 0, "name": (ult or {}).get("autor") or ""}]}

    def status(self):
        pronta = bool(self.sessao and self.sktk_consulta and self.sktk_consulta[0] == self.sessao["mgeSession"])
        return {"estado": self.estado, "mensagem": self.mensagem, "consulta_pronta": pronta,
                "janela_oculta": self.janela_oculta,
                "desde": time.strftime("%d/%m %H:%M", time.localtime(self.sessao["quando"])) if self.sessao else None}


    # ---------------------------------------------------------------- código por e-mail (08/12/2026)
    # Fragoso, 08/12/2026: o Sankhya ID (Experience) e o Sankhya Pass (OM) pedem código por e-mail. A pedido
    # dele, a Central lê o código no Gmail corporativo usando a sessão do Google que já existe no perfil desta
    # janela (feed Atom do Gmail: só os não lidos da caixa de entrada; nada é marcado, movido ou apagado).
    # O código nunca vai para log. Cada código é usado uma vez só.
    _codigos_usados = set()

    def _feed_gmail(self, email):
        import xml.etree.ElementTree as ET
        ns = {"a": "http://purl.org/atom/ns#"}
        # 14/12/2026: pelo ctx.request (fora do navegador) o feed nunca abriu: o Google prende a sessão ao
        # navegador (cookies "Device Bound Sessions"). Agora abre o feed numa aba de verdade, escondida junto
        # com a janela do OM, e fecha a aba em seguida. O motivo de cada falha fica em self.feed_motivos.
        self.feed_motivos = []
        aba = None
        try:
            aba = self._ctx.new_page()
            for u in range(4):
                url = f"https://mail.google.com/mail/u/{u}/feed/atom"
                try:
                    resp = aba.goto(url, wait_until="load", timeout=20000)
                    corpo = resp.body() if resp else b""
                    status = resp.status if resp else 0
                    tipo = (resp.headers.get("content-type", "") if resp else "")
                except Exception as e:
                    self.feed_motivos.append(f"u/{u}: erro {e.__class__.__name__}")
                    continue
                if status != 200 or b"<feed" not in corpo[:500]:
                    self.feed_motivos.append(f"u/{u}: HTTP {status}, {tipo.split(';')[0] or 'sem tipo'}, "
                                             f"foi para {urlparse(aba.url or '').netloc}{urlparse(aba.url or '').path[:40]}")
                    continue
                try:
                    raiz = ET.fromstring(corpo)
                except ET.ParseError:
                    self.feed_motivos.append(f"u/{u}: feed ilegível")
                    continue
                titulo = (raiz.findtext("a:title", "", ns) or "").lower()
                if email and email.lower() not in titulo:
                    self.feed_motivos.append(f"u/{u}: é de outra conta")
                    continue
                break
            else:
                return None
        finally:
            try:
                if aba:
                    aba.close()
            except Exception:
                pass
        itens = []
        for e in raiz.findall("a:entry", ns):
            itens.append({"assunto": e.findtext("a:title", "", ns) or "", "resumo": e.findtext("a:summary", "", ns) or "",
                          "quando": e.findtext("a:issued", "", ns) or e.findtext("a:modified", "", ns) or "",
                          "de": (e.findtext("a:author/a:name", "", ns) or "") + " <" + (e.findtext("a:author/a:email", "", ns) or "") + ">"})
        return {"conta": u, "itens": itens}

    _JS_GMAIL = r"""() => Array.from(document.querySelectorAll('tr.zA')).slice(0, 8).map(tr => ({
        assunto: (tr.querySelector('span.bog') || {}).innerText || '',
        resumo: (tr.querySelector('span.y2') || {}).innerText || '',
        de: ((tr.querySelector('span[email]') || {getAttribute: () => ''}).getAttribute('email') || '') + ' ' +
            ((tr.querySelector('.yX, .yW') || {}).innerText || ''),
        nao_lido: tr.classList.contains('zE')}))"""

    def _gmail_web(self, email):
        """
        14/12/2026: plano B quando o feed não abre. Abre a busca do Gmail numa aba escondida e lê só assunto e
        trecho dos não lidos da Sankhya que falam de código (nada é aberto, marcado, movido ou apagado).
        Ao abrir a lista, o Gmail não marca nada como lido.
        """
        aba = None
        try:
            aba = self._ctx.new_page()
            for u in range(4):
                try:
                    aba.goto(f"https://mail.google.com/mail/u/{u}/#search/is%3Aunread+sankhya+c%C3%B3digo",
                             wait_until="domcontentloaded", timeout=30000)
                    aba.wait_for_selector("tr.zA, td.TC", timeout=20000)   # linhas ou "nenhuma mensagem"
                except Exception as e:
                    self.feed_motivos = (getattr(self, "feed_motivos", []) or []) + [
                        f"web u/{u}: {e.__class__.__name__}, foi para {urlparse(aba.url or '').netloc}"]
                    continue
                if email and email.lower() not in (aba.title() or "").lower():
                    self.feed_motivos = (getattr(self, "feed_motivos", []) or []) + [f"web u/{u}: é de outra conta"]
                    continue
                itens = [dict(it, quando="") for it in aba.evaluate(self._JS_GMAIL) if it.get("nao_lido")]
                return {"conta": u, "itens": itens, "via": "web"}
            return None
        finally:
            try:
                if aba:
                    aba.close()
            except Exception:
                pass

    @staticmethod
    def _quando_ts(txt):
        from datetime import datetime, timezone
        try:
            return datetime.strptime(txt[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except Exception:
            return 0

    @staticmethod
    def _extrair_codigo(texto):
        # Código: 6 letras maiúsculas/dígitos (ex.: A3JFQZ). Primeiro o que vem logo depois de "código".
        m = re.search(r"(?i:c[óo]digo)[^A-Za-z0-9]{0,60}?(?:[a-zà-ú ]{0,40}?[:\s])?\b([A-Z0-9]{6})\b", texto)
        if m:
            return m.group(1)
        for t in re.findall(r"\b([A-Z0-9]{6})\b", texto):
            if re.search(r"[0-9]", t):
                return t
        return None

    def _ler_codigo(self, desde, espera=90):
        """Thread do Playwright. Procura o código num e-mail da Sankhya chegado depois de `desde`."""
        cred = None
        try:
            cred = credenciais_om()
        except Exception:
            pass
        email = (cred or ("",))[0]
        limite = time.time() + espera
        while time.time() < limite:
            feed = self._feed_gmail(email) or self._gmail_web(email)
            if feed is None:
                self._log_login("e-mail: não consegui abrir o Gmail com a sessão do Google desta janela ("
                                + "; ".join(getattr(self, "feed_motivos", []) or ["sem detalhe"]) + ")")
                return None
            for it in feed["itens"]:
                if it["quando"] and self._quando_ts(it["quando"]) < desde - 60:
                    continue
                if "sankhya" not in (it["de"] + it["assunto"] + it["resumo"]).lower():
                    continue
                cod = self._extrair_codigo(it["assunto"] + " " + it["resumo"])
                if cod and cod not in self._codigos_usados:
                    self._codigos_usados.add(cod)
                    self._conta_gmail = feed["conta"]
                    self._log_login("e-mail: código encontrado no Gmail")
                    return cod
            try:
                (self._ctx.pages[0] if self._ctx.pages else None).wait_for_timeout(5000)
            except Exception:
                time.sleep(5)
        self._log_login(f"e-mail: nenhum código novo da Sankhya em {espera}s")
        return None

    def _lixeira_codigo(self, cod):
        """
        14/12/2026 (Fragoso): manda para a lixeira do Gmail SÓ o e-mail que trouxe este código, depois de usado.
        Busca pelo próprio código numa aba escondida, abre a conversa e clica em Excluir (vai para a lixeira, não
        apaga de vez). Se achar mais de uma conversa ou não achar o botão, não mexe em nada. Thread do Playwright.
        """
        if not cod or not lixeira_ligada():
            return False
        u = getattr(self, "_conta_gmail", 0) or 0
        aba = None
        try:
            aba = self._ctx.new_page()
            aba.goto(f"https://mail.google.com/mail/u/{u}/#search/in%3Ainbox+sankhya+{cod}",
                     wait_until="domcontentloaded", timeout=30000)
            aba.wait_for_selector("tr.zA, td.TC", timeout=20000)
            aba.wait_for_timeout(1500)
            linhas = aba.locator("tr.zA:visible")
            n = linhas.count()
            if n != 1:
                self._log_login(f"e-mail: lixeira não feita ({n} conversas na busca pelo código)")
                return False
            linhas.first.click(timeout=10000)
            excluir = aba.locator('div[act="10"]:visible').first
            excluir.wait_for(state="visible", timeout=15000)
            if cod not in (aba.locator("div[role=main]").first.inner_text(timeout=10000) or ""):
                self._log_login("e-mail: lixeira não feita (a conversa aberta não tem o código)")
                return False
            excluir.click(timeout=10000)
            aba.wait_for_timeout(2000)
            self._log_login("e-mail: e-mail do código enviado para a lixeira")
            return True
        except Exception as e:
            self._log_login(f"e-mail: lixeira não feita ({e.__class__.__name__})")
            return False
        finally:
            try:
                if aba:
                    aba.close()
            except Exception:
                pass

    def lixeira_codigo_email(self, cod):
        """Para o Experience, depois que o Sankhya ID aceitou o código."""
        return self._executar(lambda: self._lixeira_codigo(cod) if self._ctx is not None else False, timeout=90)

    def ler_codigo_email(self, desde, espera=90):
        """Para o Experience: abre a janela do OM só se precisar (e a oculta de novo) e lê o código."""
        def fazer():
            abriu = self._ctx is None
            self._abrir()
            if abriu:
                self._ocultar_janela()
            return self._ler_codigo(desde, espera)
        return self._executar(fazer, timeout=espera + 60)

    def diag_email(self):
        """Só leitura, para conferir o formato: últimos e-mails da Sankhya, com códigos mascarados."""
        def fazer():
            abriu = self._ctx is None
            self._abrir()
            if abriu:
                self._ocultar_janela()
            cred = credenciais_om() or ("",)
            feed = self._feed_gmail(cred[0]) or self._gmail_web(cred[0])
            if feed is None:
                return {"ok": False, "motivo": "feed do Gmail não abriu com a sessão desta janela ("
                        + "; ".join(getattr(self, "feed_motivos", []) or ["sem detalhe"]) + ")"}
            mask = lambda s: re.sub(r"\b[A-Z0-9]{6}\b", lambda m: "######" if re.search(r"\d", m.group(0)) else m.group(0), s)
            sank = [it for it in feed["itens"] if "sankhya" in (it["de"] + it["assunto"] + it["resumo"]).lower()]
            return {"ok": True, "via": feed.get("via", "feed"), "conta": feed["conta"], "nao_lidos": len(feed["itens"]),
                    "sankhya": [{k: (mask(v) if isinstance(v, str) else v) for k, v in it.items()} | {"achou_codigo": bool(self._extrair_codigo(it["assunto"] + " " + it["resumo"]))}
                                for it in sank[:5]]}
        return self._executar(fazer, timeout=90)


OM = _Om()


def _diagnostico_js():
    return r"""() => {
        const re = /mgeSession=([A-Za-z0-9_\-]+)/g, achados = [];
        const add = (fonte, txt) => { let m; re.lastIndex = 0; while ((m = re.exec(txt || ''))) achados.push([fonte, m[1]]); };
        add('location', location.href);
        try { performance.getEntriesByType('resource').forEach(e => add('recurso:' + e.name.split('?')[0].slice(-60), e.name)); } catch (e) {}
        try { add('html', document.documentElement.innerHTML); } catch (e) {}
        const vars = {};
        for (const k of ['mgeSession', 'MGE_SESSION', 'sessionId', 'SESSIONID']) { try { if (window[k]) vars[k] = String(window[k]); } catch (e) {} }
        return {achados, vars, cookies: document.cookie.split(';').map(c => c.split('=')[0].trim())};
    }"""


def diagnostico():
    """Onde aparece mgeSession na janela do OM (valores mascarados). Só leitura."""
    def fazer():
        out = []
        mascara = lambda v: (v[:4] + "…" + v[-3:]) if v and len(v) > 8 else v
        for pi, pagina in enumerate(OM._ctx.pages if OM._ctx else []):
            for frame in pagina.frames:
                try:
                    d = frame.evaluate(_diagnostico_js())
                except Exception as e:
                    d = {"erro": str(e)[:100]}
                out.append({"pagina": pi, "frame": (frame.url or "").split("?")[0][-80:],
                            "achados": [[f, mascara(v)] for f, v in (d.get("achados") or [])][:15],
                            "vars": {k: mascara(v) for k, v in (d.get("vars") or {}).items()},
                            "cookies": d.get("cookies"), "erro": d.get("erro")})
        return {"sessao_atual": mascara((OM.sessao or {}).get("mgeSession", "")), "frames": out}
    return OM._executar(fazer)
