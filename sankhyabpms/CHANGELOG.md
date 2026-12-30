# Central BP-MS — histórico de versões

Formato da versão: **MAIOR.MENOR.CORREÇÃO** (ex.: 1.2.3)
- **MAIOR**: mudança grande, que muda o jeito de usar ou exige reinstalar.
- **MENOR**: tela ou função nova.
- **CORREÇÃO**: ajustes e correções, sem função nova.

Cada publicação no GitHub ganha uma versão aqui, a mesma no rodapé das telas e
uma etiqueta (tag) `vX.Y.Z` no repositório.

## 1.31.0 — 30/12/2026
- Lançar ClickUp: lançamento de tarefas SUSPENSO. A tela abre, mostra o aviso vermelho "Lançamento suspenso"
  e o botão fica desligado; o serviço também recusa o lançamento antes de chamar o ClickUp.
- Central do PC: a mesma trava fica em dados/lancar_suspenso.json ("suspenso": false ou apagar o arquivo reativa).
- A trava do pacote vem no arquivo servico/lancar_suspenso.json do pacote; para reativar, sai uma versão nova sem ele.

## 1.30.1 — 23/12/2026
- Agrupado p/Lançar (PMO): o editor e o filtro de Etapa mostram todas as opções do campo Etapa do ClickUp (antes só as
  que já apareciam nas tarefas lidas).
- Agrupado p/Lançar (PMO): botão "Ajustar à tela" (ligado por padrão). Etapa, Name, Agendamento, Agenda, Usuário cliente
  e Apontamento se ajustam para a tabela caber na janela sem rolagem lateral.

## 1.30.0 — 22/12/2026
- Tela nova "Agrupado p/Lançar (PMO)": recria a view do ClickUp lendo as tarefas do PMO pelo MCP dele (token no cofre do
  Windows, colado pela própria tela). Período vem do filtro de Data (padrão: esta semana); tarefa sem data não aparece.
- Filtros no padrão do ClickUp (E/OU, grupos, todas as opções de data), Agrupar por qualquer campo, ordenação em vários
  níveis, colunas com largura ajustável, mostrar/ocultar e mover (arrastar ou ▲ ▼). Coluna Módulo mostra só o código,
  porque o PMO não devolve o nome.
- Edição na célula grava no PMO (prévia + confirmação, confere se a tarefa mudou desde a leitura). Tarefa "Lançado" com
  Responsável, Data ou Período alterado passa para "Alterar".

## 1.29.1 — 18/12/2026
- Experience pelo Sankhya Pass: o login parava na tela "Escolha uma conta" do Google e esperava o clique manual. A Central
  confundia a tela do Google com a do Pass (o endereço do Google leva o do Pass no link de retorno); agora decide pelo site
  da página e escolhe a conta sozinha.

## 1.29.0 — 17/12/2026
- Experience pelo Sankhya Pass: a sessão do Experience passa a vir da janela do Chrome que a Central mantém logada para o
  Sankhya-OM, com o mesmo autenticador. Substitui o login pelo Sankhya ID com código por e-mail (1.23.0). Na tela
  Credenciais dá para conectar de novo ou esquecer a sessão guardada.
- Aceite de OS: painel com o total de ajustes por consultor na última revisão e "Histórico de ajustes" em Excel. O
  histórico fica só neste computador.
- Aceite de OS, textos: Solução toda em maiúsculas vira formato de frase; "auxílio" e "apoio" viram "atendimento"; texto com
  acento quebrado é corrigido e não é mais gravado.
- Verificação de Pedidos: coluna "Descrição da FAP", lida do Experience, que também entra na busca.
- Chat x OS: opção de gerar também o relatório em HTML5, e o comparativo WhatsApp x OS passa a consultar as tarefas do
  ClickUp no período.
- Conferência de OS: mais um executante liberado na busca das OS pelo nome de usuário no OM.

## 1.28.0 — 17/12/2026
- Atalho Ctrl+Alt+P: digita o código do autenticador do PC no campo onde está o cursor, para o login no Navegador
  Sankhya (que não aceita extensão). Só funciona no Navegador Sankhya, no Chrome e no Brave, e não tecla Enter. Se não
  puder digitar, toca um aviso e o motivo fica em dados\servico.log.
- Pacote "só Lançar ClickUp": a 1.27.0 exigia um arquivo que esse pacote não leva; corrigido antes de publicar.

## 1.27.0 — 17/12/2026
- Login manual no Sankhya Pass: extensão do Chrome (pasta `extensao_sankhya_pass`) que preenche o código de verificação
  quando você marca o autenticador do PC (ex.: SK-Pass-Auto). Não clica em Entrar, não mexe se você já digitou, e
  depois de um código recusado só preenche se você marcar a opção de novo. A Central entrega o código só a essa extensão.

## 1.26.1 — 15/12/2026
- Configurar_Autenticador_OM.bat: a colagem no campo oculto podia falhar e terminar em "Nada gravado" sem explicar.
  Agora basta copiar a chave e teclar Enter: ele acha a chave copiada, pergunta se grava e limpa a cópia depois.
- Autenticador do Sankhya-OM: a chave só entra em uso depois de confirmar que o Sankhya Pass aceitou o código no
  cadastro, ou que ele é igual ao do celular. Se não, ela fica guardada sem uso, para a Central não digitar código errado e bloquear a conta.

## 1.26.0 — 14/12/2026
- Código de verificação lido no Gmail: depois que a Central usa o código (Experience ou Sankhya-OM), aquele e-mail vai
  para a lixeira do Gmail (fica lá 30 dias). Só o e-mail com aquele código: se a busca achar mais de uma conversa, ou
  a conversa aberta não tiver o código, nada é mexido. Liga/desliga na tela Credenciais (vem ligado).

## 1.25.3 — 14/12/2026
- Leitura do código no Gmail: não abria nunca ("feed do Gmail não abriu com a sessão desta janela"). A busca era feita
  fora do navegador, e o Google prende a sessão ao próprio navegador. Agora o Gmail é lido numa aba escondida da
  janela do Sankhya-OM (o feed, e se ele não abrir, a lista de não lidos da Sankhya com "código"), fechada em
  seguida. Continua só lendo. Quando falha, o log e o "Testar leitura do e-mail" dizem o motivo.

## 1.25.2 — 11/12/2026
- Sankhya-OM com autenticador: com mais de um autenticador na conta, a Central marca o do PC (nome gravado pelo
  `Configurar_Autenticador_OM.bat`) antes de digitar o código. Passa a digitar o código só uma vez por login: se o
  Sankhya Pass recusar, a janela fica com você (antes podia tentar duas vezes, e códigos errados seguidos bloqueiam a
  conta).

## 1.25.1 — 11/12/2026
- Lançar ClickUp: a tarefa avulsa passa a entrar na tarefa pai "Atendimento Avulso da Base" da lista do parceiro
  (nome novo da antiga "1-Atendimento Base", renomeada no ClickUp em 10/12/2026), com o mês dentro dela, como antes.
  Sem o ajuste, o Lançar criava uma "1-Atendimento Base" duplicada. O nome antigo ainda é aceito, com aviso para renomear;
  com duas pais na lista, usa a aberta e mais antiga.
- Status Report: "Atendimento Avulso da Base" continua agrupado em "Atendimentos avulsos".

## 1.25.0 — 10/12/2026
- Sankhya-OM com autenticador: quando o Sankhya Pass pede o código de verificação, a Central gera o código de 6
  dígitos no próprio PC (mesmo código do Google Authenticator) e digita uma vez por tela. A chave do autenticador fica
  só no cofre do Windows, gravada pelo novo `Configurar_Autenticador_OM.bat`. Sem chave gravada, segue como antes
  (leitura do e-mail ou digitação na janela do OM).

## 1.24.0 — 08/12/2026
- Código de verificação lido no Gmail: quando o Sankhya ID (Experience) ou o Sankhya Pass (Sankhya-OM) pede o código,
  a Central procura o e-mail da Sankhya no Gmail corporativo, usando o Google já conectado na janela do Sankhya-OM,
  e digita o código sozinha. Só lê os não lidos (não marca, não move, não apaga) e tenta uma vez por código; se não
  achar ou o código for recusado, volta para o caminho manual. Liga/desliga e "Testar leitura do e-mail" na tela
  Credenciais.
- Credenciais: no limite de códigos, o botão "Pedir código" aparece desativado com a hora em que libera.

## 1.23.0 — 08/12/2026
- Experience com o código de verificação do Sankhya ID (MFA por e-mail): a sessão fica guardada no cofre do Windows
  e é reaproveitada por todos os processos enquanto vale, então o código só é pedido quando ela vence.
- Quando o Sankhya ID pede o código, ou chega ao limite de códigos, os processos param sem tentar de novo (não gastam
  mais códigos) e todas as telas mostram a faixa avisando. Na tela Credenciais aparece o quadro "Código de
  verificação": digite o código do e-mail, peça reenvio ou, quando não houver código pendente, "Pedir código agora".
- Credenciais: "Testar e gravar" deixa de tratar o limite de códigos como senha recusada. Se o Sankhya ID pedir o
  código, a senha foi aceita: ela é gravada e o quadro do código aparece.

## 1.22.1 — 07/12/2026
- Lançar ClickUp, X-Interno: as listas voltaram a aparecer depois que as pastas e listas foram renomeadas no
  ClickUp ("Adm" virou a subpasta "1-Adm" dentro de "1-BP-MS"; listas "1-Treinamentos" e
  "1-Tickets Acompanhamento"). A busca agora é pelo ID da lista, então renomear não quebra mais.

## 1.22.0 — 04/12/2026
- Aceite de OS: alerta quando a Solução fala em correção, erro, problema, defeito ou qualquer coisa que pareça bug
  na ferramenta. A linha fica com faixa vermelha e os termos marcados, o botão "Correção/bug: ver sugestão" propõe
  um texto sem dar a entender erro, o aviso vai por e-mail uma vez por OS e o envio fica travado até gravar o texto
  limpo ou liberar "enviar com este texto". Termos extras em dados\termos_correcao.json.
- Aceite de OS: a conferência começa pelas OS com "Aceite não gerado" no Experience e passa a incluir projetos em
  qualquer status (o nome mostra "[projeto <status>]"), para não perder OS de projeto já concluído.
- Aceite de OS: botão "Ciente" nos aceites contestados ou recusados (só marca na Central; dá para desfazer).
- Aceite de OS, correções: tabela vazia ("Nenhuma FAP com OS no período") por erro na tela; "Revisar textos" caía
  com trecho só de espaço; Solução repetida e "Esta OS tem N tarefas" por Sub-OS duplicadas.
- Relatório de Status Report: coluna Etapa do projeto, Aceite (nº e situação) e Aprovador; consultor BP-MS pelo
  nome do Detalhamento; tarefas sem OS como previsto (até o fim do mês); resumo por mês com WMS x demais
  atendimentos e totais WMS nos resumos por frente e por consultor.
- Conferência de OS: responsável novo do ClickUp entra sozinho na conferência e as OS dele são buscadas no OM
  pelo e-mail Sankhya.
- Sankhya-Om: acesso à Agenda de Recursos (usado pelo Sync para as Horas Cruzadas), abrindo a tela para pegar a
  licença quando o OM pedir.

## 1.21.1 — 03/12/2026
- Reiniciar_Servico.bat: além das cópias do servidor.py, encerra o processo Python que estiver segurando a porta
  8766, confere se a porta ficou livre, sobe o serviço e testa a página por até 30 segundos. Termina dizendo OK ou
  mostrando quem está na porta e o fim do log. A lógica fica no novo Reiniciar_Servico.ps1.
- Serviço: grava no log "atendendo em ... (PID)" ou "NÃO SUBIU: porta em uso pelo PID x" (antes saía calado).
  Logo após subir, faz um autoteste da própria página; se não responder, grava em dados\travamento.log onde cada
  parte do programa estava parada.

## 1.21.0 — 23/11/2026
- Tela nova "Relatório de Status Report": horas de um parceiro no período, por frente de trabalho (ou etapa) e
  por consultor. Lê as OS no Sankhya-Om e as tarefas da pasta do parceiro no ClickUp (só leitura), mostra uma
  prévia para conferir e ajustar (frente, consultor, atividade, incluir ou deixar de fora, com o motivo) e gera o
  relatório em PDF, Excel e HTML. As horas bonificadas em OS e em planilha aparecem separadas, sem duplicar
  lançamento. Os arquivos ficam só neste computador, em dados\relatorios.
- Conferência de OS: o Marcelo entra na busca das OS pelo nome de usuário no OM. Se o OM recusar essa busca, a
  conferência segue só com a lista de executantes, como antes, e avisa no log.

## 1.20.0 — 23/11/2026
- Permissões ClickUp: dá para escolher vários usuários de uma vez. A lista mostra todos os usuários para marcar
  com clique (o campo de cima só filtra); o mesmo nível e as mesmas pastas/listas valem para todos, e a Central
  aplica usuário por usuário, conferindo cada item.
- Permissões ClickUp: antes de aplicar, a tela lê o nível atual de cada usuário e, quando o nível novo é menor
  que o atual, pergunta antes de rebaixar: cancelar tudo, prosseguir só nos demais ou rebaixar mesmo. O registro
  guarda o nível anterior e marca os rebaixamentos.

## 1.19.0 — 19/11/2026
- Aceite de OS: o bloqueio passa a ser por OS. Uma OS bloqueada (por exemplo, tempo quebrado) não segura mais as
  outras da FAP, e pode ser liberada na tela, uma a uma, com o motivo à vista e registro no log; o envio mostra
  "LIBERADA FORA DA REGRA". Bloqueio da FAP inteira continua sem liberação.
- Aceite de OS: dá para corrigir início, fim e intervalo da OS no Experience sem sair da tela, e a verificação
  dos textos roda também nas OS bloqueadas, para ajustar antes de liberar.
- Sync: quando o projeto tem mais de um Pedido liberado e o saldo não desempata, a tela mostra o quadro
  "Escolha o Pedido para lançar". Marque o Pedido e até onde vale a escolha (só estas tarefas, a lista do
  ClickUp ou o projeto inteiro); o sync roda de novo só para aquela FAP e aquelas datas.
- Acompanhamento de Projetos: o Cronograma Sintético aparece logo depois do Kick off / Check-in na documentação.

## 1.18.0 — 16/11/2026
- Verificação de Pedidos: novo campo "Parceiro ou FAP" para filtrar a tabela depois da consulta, sem consultar de novo
  (com sugestões, botão Limpar e contagem das linhas que ficaram fora do filtro escolhido).
- Aceite de OS: no "Conferir aderência" dá para ajustar o título e o Detalhamento da tarefa e gravar no ClickUp;
  a aderência é reavaliada na hora e o aviso some quando a Solução passa a ter palavras em comum com a tarefa.
- Chat x OS: a conversão do tempo de atendimento em OS aparece como faixa, de "comprovada" a "possível";
  tarefas do ClickUp com Origem = Whatsapp confirmam o vínculo. O histórico ganhou a coluna "Conversão possível".
- Sync: o subtítulo da tela deixa de citar o saldo dos pedidos.

## 1.17.1 — 11/11/2026
- Aceite de OS: a verificação de aceites recusados ou contestados passa a rodar de segunda a sábado, às 08h,
  13h e 17h (antes, só terças e quintas).

## 1.17.0 — 11/11/2026
- Nova tela Liberação GP de Melhores Práticas: lê, nas etapas Validação do escopo e Folha | Validação do escopo
  de uma FAP, os módulos e procedimentos de melhores práticas, e grava, um por vez e só depois da confirmação,
  "MP Completa" com a Liberação GP nos pendentes marcados. Procedimentos já preenchidos, "não se aplica" e do
  cliente ficam de fora. Relê antes e confere depois.
- Nova tela Acompanhamento de Projetos: etapas, módulos concluídos, encerramento e documentos de todos os
  projetos ativos (sem avulsos), com a documentação monitorada por etapa (gerado ou sem documento), alertas
  (etapa vencida, etapa sem documento, Cronograma Sintético faltando), HTML5 para compartilhar e e-mail dos
  alertas novos às 08h. Só leitura.
- Aceite de OS: quadro e e-mail de aceites recusados ou contestados pelo cliente no mês, com as OS, quem
  recusou e o motivo. Verifica às terças e quintas (08h, 13h e 17h) e pelo botão. Só leitura.

## 1.16.0 — 11/11/2026
- Conferência de OS: botão novo "📊 Prazo de apontamento (HTML)". Lê no Sankhya-OM as OS do período e mostra,
  por consultor da unidade, quantos dias passam entre a execução e o fechamento da OS: média em dias úteis e
  corridos, mediana, máximo, % dentro do prazo e média por mês. Gera um HTML5, que pode ser impresso em PDF,
  e um Excel com fórmulas. Lançamentos em planilha não entram. A lista da unidade, o prazo e os feriados
  ficam só no computador. Só leitura.

## 1.15.0 — 10/11/2026
- Chat x OS: aceita o backup de mensagens do Total Chat e passa a medir o tempo ativo de cada atendente pelas
  mensagens que ele escreveu, sem contar o almoço (12h às 14h) nem pausas de mais de 60 minutos sem escrever
  em nenhum chat. Sem o backup do mês, segue o critério anterior. O backup fica só no computador.

## 1.14.0 — 10/11/2026
- Nova tela Chat x OS: cruza os atendimentos do Total Chat com as OS do Sankhya-OM no mês e gera PDF e
  Excel com o tempo de conversa, quanto dele tem OS vinculada, índice de apontamento por atendente,
  evolução semanal e histórico entre meses. Só leitura.
- Aceite de OS: antes do envio, a Central revisa sozinha o texto da Solução com um corretor instalado no
  próprio computador (Instalar_LanguageTool.bat; o texto não sai da máquina) e mostra a aderência da
  Solução ao título e ao Detalhamento da tarefa. A correção aprovada é gravada na OS no Experience e no
  X-Observações OS da tarefa. Tarefas sem boa referência ganham sugestão de título e Detalhamento para
  aprovar. O envio só libera depois da verificação.
- Conferência de OS: apontamentos aguardando o GP passam a ligar na tarefa pela TAG do lançamento original.
- Chamados: Etapa, Status Resolvido (com cores e aviso por e-mail quando muda), Número OS e Data da
  Execução lidos do portal; nova aba Resumo, uma linha por chamado; a leitura não mostra mais a janela.

## 1.13.1 — 09/11/2026
- Sankhya-OM: o login automático agora preenche a senha e clica em Prosseguir sozinho, também na
  tela que já lembra o usuário. Cada tentativa fica registrada, sem usuário nem senha.
- Chamados: mostra o solicitante, o atribuído e as 3 últimas mensagens, com uma cor para cada papel
  (Atendente, Suporte, Solicitante, Você). O aviso de resposta nova diz de quem é.

## 1.13.0 — 06/11/2026
- Nova tela Chamados: acompanha os chamados do portal ajuda.sankhya.com.br (cola um ou vários links,
  exclui quando quiser). Lê o andamento com o login Sankhya ID do navegador da Central, sem abrir abas
  e só leitura: status igual ao do portal, assunto, última resposta e dias sem movimento. Sinais de
  resposta nova, aguardando você, acompanhamento vencido e parado, com cores por status, parceiro em
  etiqueta editável e adiamento com um clique. Leitura automática de hora em hora nos dias úteis (sem
  feriados), aviso no topo das telas e e-mail só com o que é novo. Os chamados ficam só no computador.
- Sync: listas sem número de FAP no nome ficam fora (também na contagem da tela).
- Lançar ClickUp: ícone azul no atalho e no navegador, para não confundir com a Central (verde).

## 1.12.0 — 06/11/2026
- Nova tela Organograma: pessoas da Sankhya por grupo e área (começa com os PO de Produtos), com
  demandas resumidas por área e busca por pessoa, área ou demanda. Os nomes ficam só no computador.
- Lançar ClickUp: destinos específicos por parceiro, fora das listas Avulso (a tarefa nasce como
  subtarefa de uma tarefa pai escolhida). Configurados no próprio computador.
- Conferência de OS: quando o tempo de uma OS muda no Sankhya depois de gravado (ex.: intervalo
  corrigido), o tempo rastreado da tarefa é ajustado, com aviso para conferir no X-Observações OS e o
  arquivo "OS com tempo alterado no Sankhya" na tela. Entrada de tempo lançada à mão não é apagada.
- Organograma e Lançar: a tela avisa quando o serviço ainda está na versão anterior.

## 1.11.0 — 06/11/2026
- Lançar ClickUp, para quem acessa só algumas pastas e listas: o Responsável lista as pessoas das
  tarefas que a conta enxerga (antes vinha só o próprio nome) e a tela abre na hora, com as listas
  guardadas no computador e atualizadas em segundo plano.
- Conferência de OS: a tarefa-gêmea (mais de uma tarefa com a mesma OS) só vale na mesma FAP e com o
  Período dentro do horário da OS; a TAG ID continua decidindo sozinha. O tempo da OS é dividido entre
  as gêmeas pelo Período de cada uma e cada caso é sinalizado para conferir (aviso no X-Observações OS
  e o arquivo "Gêmeas com tempo dividido" na tela).

## 1.10.0 — 05/11/2026
- Aceite de OS: confere todas as FAPs ativas. Além da lista fixa, entram as listas abertas do
  ClickUp e os projetos Em Andamento no Experience (de 34 para 68 FAPs).
- Verificação de Pedidos: filtros Em alerta, Medição, Empreito, Banco de Horas e Todos; a tela e
  o e-mail mostram de onde vem cada dado (pedidos e saldos do Experience, tarefas do ClickUp); o
  botão do OM deixa claro que serve só para ajustar horas.

## 1.9.0 — 05/11/2026
- Sankhya-OM: quando a Central precisa do OM, ela abre a janela, entra com o login do cofre e
  continua sozinha. Faz uma tentativa só e para se o OM pedir qualquer outra coisa ou recusar.
- Credenciais: seção Login do Sankhya-OM. Por padrão usa o mesmo login do Experience, e a senha
  nova gravada vale para os dois.
- Conferência de OS e Ajustar no OM não exigem mais clicar em Conectar antes.

## 1.8.0 — 05/11/2026
- Nova tela Verificação de Pedidos: compara o saldo dos pedidos 110401 e 110501 com as tarefas
  de OS da semana, às 08h e pelo botão, e avisa por e-mail. Pedido que não é Medição é sinalizado.
- Verificação de Pedidos: sem login no Experience, a verificação para em vez de gerar alertas
  falsos, e a checagem das 08h tenta entrar só uma vez por dia.
- Ajustar no OM, na Verificação de Pedidos: só pedido 104 - SERV MEDIÇÃO e só a quantidade, com
  o recálculo do OM e sempre com confirmação. O ajuste no Experience continua manual.
- Nova tela Credenciais: testa e grava a senha do Experience, com aviso de senha expirada em
  todas as telas.
- Sync: botão Parar Sync. Tarefa sem responsável não vai para o Experience. Grupos grandes não
  repetem a alteração de lançamentos que já estão certos.

## 1.7.4 — 04/11/2026
- Lançar ClickUp: quando o ClickUp não libera os nomes da equipe para a conta, o Responsável já
  vem preenchido com o nome da própria pessoa.

## 1.7.3 — 04/11/2026
- Lançar ClickUp, X-Interno: além de Adm / Particular, dá para lançar nas listas Treinamentos e
  Tickets Acompanhamento, direto na lista. A tela mostra só as listas que a conta alcança.

## 1.7.2 — 04/11/2026
- Instalador e desinstalador do Lançar ClickUp: encerram de verdade o serviço aberto, que antes
  continuava rodando a versão antiga depois de instalar. A Central BP-MS no mesmo computador
  não é encerrada.

## 1.7.1 — 04/11/2026
- Lançar ClickUp: funciona para quem acessa só algumas pastas e listas do PMO BP-MS. Parceiros,
  FAPs, X-Interno e X-Horas Cruzadas passam a usar o que a conta enxerga, e uma lista sem
  nenhuma tarefa não aparece nesse caso. O erro agora mostra o motivo informado pelo ClickUp.

## 1.7.0 — 04/11/2026
- Lançar ClickUp: a atualização online agora é automática. Ao abrir a tela com versão nova,
  ele atualiza e recarrega sozinho. Se a versão não abrir, volta para a anterior e só tenta
  essa versão de novo com o clique em "Atualizar agora". Na Central segue com o botão.

## 1.6.1 — 04/11/2026
- Lançar ClickUp: a atualização online agora baixa o pacote anexado à versão (Release) no
  GitHub. O anexo é criado automaticamente ao publicar uma versão que muda o Lançar.

## 1.6.0 — 04/11/2026
- Atualização online, na Central e no pacote Lançar ClickUp: ao abrir a tela, aparece
  "Atualizar agora" quando há versão nova no GitHub. Com a confirmação, baixa e confere o
  pacote, guarda cópia da versão atual e reinicia. Se a nova não abrir, volta sozinha.
- Pacote Lançar ClickUp: publicado em `pacote-lancar/`, sem nomes, e-mails ou parceiros. A
  lista de parceiros agora vem do ClickUp, com o token de quem usa.
- Quem está em versão anterior precisa instalar a 1.6.0 à mão uma última vez.

## 1.5.0 — 04/11/2026
- Conferência de OS: com o login feito e a Consulta de OS pronta, a janela do Sankhya-OM
  some da tela e da barra de tarefas, e a consulta continua aberta. Ela volta sozinha
  quando precisar de login ou da sua ação.
- Botão "Mostrar janela" / "Ocultar janela do Sankhya-OM" na Conferência.
- A Central responde "Não" sozinha ao aviso "Restaurar telas" do OM, só na janela dela.

## 1.4.0 — 04/11/2026
- Início: cartões só com o nome e o ícone do módulo, e o cartão inteiro abre a tela. A
  explicação e o último uso ficam dentro de cada tela; "ou pelo Claude" foi para a tela
  da Agenda.
- Ícones nos módulos, nos atalhos do Início e no menu do topo.
- Sync: consultor fora do projeto é cadastrado automaticamente, o sync roda de novo só
  para aquela FAP e o resultado aparece na tela e no log. O que não der certo fica na
  tela com o motivo e "Tentar de novo".
- Agenda semanal: "Agenda fixa" também não aparece como tarefa pai no e-mail.

## 1.3.1 — 03/11/2026
- Agenda semanal: o e-mail mostra a tarefa pai numa etiqueta acima da subtarefa, em
  "Resumo da Demanda". Não aparece quando o pai é Atendimento Base, mês (ex.: 2026-10
  Outubro) ou quando só repete o nome da subtarefa.
- Conferência de OS: a janela do OM que ficava atrás da tela é minimizada depois de
  conectar, e volta ao normal quando precisa de login.

## 1.3.0 — 28/10/2026
- Nova tela **Conferência Planilhas**: cruza as tarefas do ClickUp com Apontamento de
  planilha (Bonificado, Planilha - Serviços, Treinamento, Faturado) com a PLANILHA DE
  HORAS de cada consultor no Drive. Aponta horário/cliente diferente, falta na planilha,
  sem tarefa no ClickUp, conflito de horário e lançamento duplicado com OS (pelo horário
  do X-Observações OS).
- Relatório HTML5/PDF da Conferência Planilhas: 1ª página com o resumo de horas por
  consultor (ClickUp, planilha, diferença, conflito com OS e Horas Confirmadas), linha do
  consultor que expande os detalhes, e relatório separado dos Apontamentos travados
  (aba do ciclo da Fase 3) por consultor.
- "Fechar planilhas": preenche a OBS (Roboto 11, vermelho negrito; VISTO - data sem
  amarelo, alertas com a linha amarela), mantém o texto manual e a data do primeiro
  VISTO, e pergunta se cria a aba vazia do próximo ciclo (datas dd/mm/aaaa e abas
  ocultas preservadas; cópia de segurança antes de gravar).
- Conferência de OS: tarefa concluída só sai da conferência com OS Sankhya e tempo
  rastreado; sem OS para casar volta para "não iniciado" (só Apontamento OS Experience
  ou "(Apontamento OS)"). Pergunta se recria e vincula a tarefa quando ela foi excluída
  do ClickUp, e confere o campo OS Sankhya no ClickUp inteiro antes de listar sobra.
- Apontamentos travados (Fase 3): botões "Ciclo atual" e "Ciclo anterior".
- Início: botão "Organizar módulos" para arrastar os cartões; a ordem vale também para
  o menu do topo.
- Sync: modelo 63 (RH - 2a Fase) e módulo Distribuição na Trilha do Sucesso.

## 1.2.0 — 23/10/2026
- Nova tela **Backlog Base**: tarefas do PMO BP-MS por status (padrão Backlog Base),
  agrupadas por Agendamento, filtros por status, parceiro e responsável, ordenação por
  coluna e botão "Relatório HTML5" (arquivo único para guardar, enviar ou imprimir).
- Até 3 processos ao mesmo tempo na Central (os que mexem no mesmo sistema continuam
  um de cada vez); a pílula do topo mostra quantos estão rodando.
- Data da última atualização de cada módulo nos cartões e nas telas.
- Lançar ClickUp: X-Horas Cruzadas com busca só da tarefa pai (nome ou código do
  parceiro) e título "lista (parceiro curto) - título", com o nome curto editável e
  guardado por tarefa pai; parceiro X-Interno (lista Adm/Particular, tarefa do mês
  criada sozinha, Agenda Interno e Apontamento Ajuste Administrativo).
- Sync: seleção de vários consultores na mesma rodada.

## 1.1.0 — 21/10/2026
- Lançar ClickUp: campos 1, 2, 3, 4 (Usuário cliente) e 8 obrigatórios, com * vermelho;
  confirmação avisa quais campos opcionais ficaram vazios ("Lançar assim mesmo").
- Lançar ClickUp: anexar arquivos na tarefa (vários, somando a cada escolha ou
  arrastando, até 25 MB), enviados pelo anexo nativo do ClickUp.
- Rodapé de todas as telas com a versão ("by MarceloFragoso · vX.Y.Z") e este CHANGELOG.

## 1.0.0 — 21/10/2026
Primeira versão numerada (marca tudo o que foi publicado até o commit 9c43dab):
- Telas: Início, Lançar ClickUp, Sync tarefa ClickUp ⇄ Experience (com filtro por
  consultor), Conferência de OS (OM + travados do Experience + WhatsApp), Apontamentos
  travados (Fase 3 + relatório do ciclo), Aceite de OS (por OS, VERIFICAR, Solução),
  Agenda semanal, Atendimentos WhatsApp, Permissões ClickUp.
- Serviço local com módulos configuráveis e pacote "só Lançar ClickUp".
