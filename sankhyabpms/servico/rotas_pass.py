"""
17/12/2026 (Fragoso): no login manual do Sankhya Pass, a extensão do Chrome (extensao_sankhya_pass) preenche o código
quando ele marca o autenticador do PC (ex.: SK-Pass-Auto).

Só a extensão recebe o código: a origem chrome-extension://ID não pode ser imitada por uma página da internet, e o ID
é fixo (vem da "key" do manifest.json). O código nunca vai para log.
"""
import totp

CAMINHO = "/api/pass/codigo"
ORIGEM = "chrome-extension://pcjfoelgnfmpjofnogpkcffcpikkglbb"


def responder(corpo):
    nome = totp.nome_dispositivo()
    if not nome or not totp.configurado():
        return 200, {"erro": "Falta gravar a chave e o nome do autenticador: rode o Configurar_Autenticador_OM.bat."}
    if str(corpo.get("nome") or "").strip().casefold() != nome.casefold():
        return 200, {"outro": True}
    codigo = totp.codigo_atual()
    if not codigo:
        return 200, {"erro": "A Central não conseguiu gerar o código. Digite o código do celular."}
    return 200, {"codigo": codigo, "segundos": totp.segundos_restantes(totp.chave_do_cofre())}
