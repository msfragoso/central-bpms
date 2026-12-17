@echo off
chcp 65001 >nul
echo Grava a chave do autenticador do Sankhya Pass (Sankhya-OM) no cofre do Windows.
echo A chave nao fica em nenhum arquivo. Com ela, a Central gera sozinha o codigo de 6 digitos no login.
echo.
echo Antes, copie a chave (Ctrl+C) na tela do Sankhya Pass. Aqui, tecle so Enter: a Central acha a chave copiada e pergunta se grava.
echo Aceita a chave em texto (ex.: ABCD EFGH IJKL ...) ou o link otpauth://totp/... inteiro.
echo Para apagar a chave gravada, digite APAGAR.
echo.
cd /d "%~dp0servico"
python totp.py --configurar
echo.
echo Depois rode o Reiniciar_Servico.bat.
pause
