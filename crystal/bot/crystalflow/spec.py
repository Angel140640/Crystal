"""
Crystal Flow — catálogo de blocos (fonte única da verdade).

Este arquivo é usado em DOIS lugares (cópia idêntica):
  • crystal/arcane → o motor confere se todo bloco tem implementação;
  • api       → entrega o catálogo ao editor visual (Blockly) da dashboard e
                valida o que o usuário salva.

Formato de cada linha do catálogo:

    <tipo> <id_do_bloco> | <mensagem com [CAMPOS]> | <dica opcional>

  tipos:  hat   = bloco de evento (chapéu, começa um script)
          stmt  = bloco de ação (encaixa em cima/embaixo)
          end   = ação que encerra o script (nada embaixo)
          c     = bloco em C (um corredor [DO:s])
          c2    = bloco em C com dois corredores ([DO:s] e [ELSE:s])
          val   = reporter (devolve um valor)
          bool  = reporter booleano (hexágono)

  campos: [NOME:tipo:padrão]
          t = encaixe de texto (com valor padrão editável)   n = encaixe numérico
          a = encaixe qualquer                              b = encaixe booleano
          d = lista suspensa  (padrão = "Rótulo=valor|Rótulo=valor")
          f = campo de texto digitado no próprio bloco      s = corredor (blocos dentro)
          x = variável (persistente)                        l = lista (persistente)
"""
from __future__ import annotations

import re

VERSION = 1

# (id, rótulo, matiz Blockly 0-360, tipo de flyout)
CATEGORIAS = [
    ("eventos", "⚡ Eventos", 48),
    ("evento_dados", "📡 Dados do evento", 40),
    ("controle", "🔁 Controle", 32),
    ("funcoes", "🧩 Funções", 330),
    ("operadores", "➕ Operadores", 125),
    ("texto", "🔤 Texto", 175),
    ("listas", "📋 Listas", 20),
    ("variaveis", "📦 Variáveis", 8),
    ("tempo", "⏰ Tempo", 200),
    ("mensagens", "💬 Mensagens", 215),
    ("membros", "👤 Membros", 262),
    ("cargos", "🎭 Cargos", 300),
    ("canais", "📁 Canais", 160),
    ("servidor", "🖥️ Servidor", 190),
    ("moderacao", "🛡️ Moderação", 0),
    ("xp_economia", "⭐ XP e Economia", 52),
    ("web_ia", "🌐 Web e IA", 245),
    ("util", "🎲 Utilidades", 85),
]

CATALOGO = r"""
## eventos
hat flow_start | quando o Flow for ligado ou reiniciado
hat evt_every | a cada [N:n:5] [UNIT:d:minutos=m|segundos=s|horas=h]
hat evt_daily | todo dia às [TIME:f:20:00] (horário de Brasília)
hat evt_weekly | toda [DAY:d:segunda=0|terça=1|quarta=2|quinta=3|sexta=4|sábado=5|domingo=6] às [TIME:f:20:00]
hat evt_signal | quando receber o sinal [NAME:f:meu-sinal]
hat evt_member_join | quando um membro entrar no servidor
hat evt_member_leave | quando um membro sair do servidor
hat evt_member_ban | quando um membro for banido
hat evt_member_unban | quando um membro for desbanido
hat evt_member_timeout | quando um membro receber timeout
hat evt_member_untimeout | quando um membro tiver o timeout removido
hat evt_member_nick | quando um membro mudar de apelido
hat evt_role_given | quando um membro receber o cargo [ROLE:a:] (vazio = qualquer)
hat evt_role_removed | quando um membro perder o cargo [ROLE:a:] (vazio = qualquer)
hat evt_member_boost | quando um membro impulsionar o servidor
hat evt_message | quando uma mensagem [MODE:d:qualquer texto=any|contiver=contains|começar com=starts|terminar com=ends|for igual a=equals] [TEXT:t:oi]
hat evt_message_in | quando uma mensagem for enviada no canal [CH:a:]
hat evt_mention_bot | quando o bot for mencionado
hat evt_message_attach | quando uma mensagem tiver anexo ou imagem
hat evt_message_edit | quando uma mensagem for editada
hat evt_message_delete | quando uma mensagem for apagada
hat evt_command | quando alguém usar o comando [NAME:f:ola] (com o prefixo do servidor)
hat evt_reaction_add | quando alguém reagir com [EMOJI:t:] (vazio = qualquer)
hat evt_reaction_remove | quando alguém tirar a reação [EMOJI:t:] (vazio = qualquer)
hat evt_voice_join | quando alguém entrar em um canal de voz
hat evt_voice_leave | quando alguém sair de um canal de voz
hat evt_voice_move | quando alguém trocar de canal de voz
hat evt_channel_create | quando um canal for criado
hat evt_channel_delete | quando um canal for apagado
hat evt_role_create | quando um cargo for criado
hat evt_role_delete | quando um cargo for apagado
hat evt_thread_create | quando um tópico for criado
hat evt_invite_create | quando um convite for criado
hat evt_ticket_open | quando um ticket for aberto
hat evt_ticket_claim | quando um ticket for reivindicado
hat evt_ticket_close | quando um ticket for fechado
hat evt_level_up | quando alguém subir de nível
hat evt_button | quando o botão [ID:f:meu-botao] for clicado
hat evt_select | quando o menu [ID:f:meu-menu] for usado
hat evt_modal | quando o formulário [ID:f:meu-form] for enviado

## evento_dados
val ev_member | membro do evento | Quem causou o evento (entrou, falou, clicou…)
val ev_channel | canal do evento
val ev_role | cargo do evento
val ev_message_id | ID da mensagem do evento
val ev_text | texto da mensagem do evento
val ev_message_link | link da mensagem do evento
val ev_old_text | texto antigo (mensagem editada)
val ev_attachment | link do primeiro anexo da mensagem
val ev_reason | motivo (ban, timeout…)
val ev_emoji | emoji da reação
val ev_args | argumentos do comando (texto depois do comando)
val ev_arg | argumento nº [N:n:1] do comando
val ev_old_value | valor antigo (apelido, canal de voz…)
val ev_new_value | valor novo (apelido, canal de voz…)
val ev_level | nível alcançado
val ev_data | dados do sinal recebido
val ev_select_value | opção escolhida no menu
val ev_input | resposta nº [N:n:1] do formulário
val ev_ticket_number | número do ticket
val ev_invite | link do convite criado

## controle
stmt ctl_wait | esperar [SEC:n:1] segundos
c ctl_repeat | repetir [N:n:10] vezes [DO:s]
c ctl_while | repetir enquanto [COND:b] [DO:s]
c ctl_until | repetir até [COND:b] [DO:s]
c ctl_foreach | para cada [NAME:f:item] em [LIST:a] [DO:s] | Use "variável temporária item" para ler o item
c ctl_range | contar [NAME:f:i] de [A:n:1] até [B:n:10] [DO:s]
c ctl_if | se [COND:b] então [DO:s]
c2 ctl_ifelse | se [COND:b] então [DO:s] senão [ELSE:s]
c2 ctl_try | tentar [DO:s] se der erro [ELSE:s]
c ctl_chance | com [P:n:50]% de chance [DO:s]
c ctl_cooldown | no máximo 1 vez a cada [SEC:n:30] s por [KEY:a:] [DO:s] | A chave separa os contadores (ex.: o ID do membro)
c ctl_later | daqui a [SEC:n:60] segundos, em segundo plano [DO:s]
stmt ctl_wait_until | esperar até [COND:b] (máx. 10 min)
stmt ctl_signal | enviar o sinal [NAME:f:meu-sinal] com dados [DATA:a:]
stmt ctl_comment | // [TEXT:f:comentário]
end ctl_stop | parar este script
end ctl_break | sair do laço
end ctl_continue | pular para a próxima repetição

## funcoes
hat proc_def | definir a função [NAME:f:minha-funcao]
stmt proc_call | executar a função [NAME:f:minha-funcao] com [A1:a:] [A2:a:] [A3:a:]
val proc_call_val | resultado da função [NAME:f:minha-funcao] com [A1:a:] [A2:a:] [A3:a:]
val proc_arg | argumento nº [N:n:1] da função
end proc_return | devolver [VALUE:a:]

## operadores
val op_add | [A:n:0] + [B:n:0]
val op_sub | [A:n:0] − [B:n:0]
val op_mul | [A:n:0] × [B:n:0]
val op_div | [A:n:0] ÷ [B:n:1]
val op_mod | resto de [A:n:0] ÷ [B:n:2]
val op_pow | [A:n:2] elevado a [B:n:2]
val op_round | arredondar [A:n:0]
val op_math | [FN:d:valor absoluto=abs|para baixo=floor|para cima=ceil|raiz quadrada=sqrt|seno=sin|cosseno=cos|logaritmo natural=ln|log base 10=log10] de [A:n:0]
val op_min | menor entre [A:n:0] e [B:n:0]
val op_max | maior entre [A:n:0] e [B:n:0]
val op_clamp | limitar [A:n:0] entre [MIN:n:0] e [MAX:n:100]
val op_random | número aleatório de [A:n:1] até [B:n:10]
val op_percent | [A:n:50]% de [B:n:200]
bool op_eq | [A:a:] = [B:a:]
bool op_ne | [A:a:] ≠ [B:a:]
bool op_gt | [A:n:0] > [B:n:0]
bool op_lt | [A:n:0] < [B:n:0]
bool op_ge | [A:n:0] ≥ [B:n:0]
bool op_le | [A:n:0] ≤ [B:n:0]
bool op_between | [A:n:5] está entre [MIN:n:1] e [MAX:n:10]
bool op_and | [A:b] e [B:b]
bool op_or | [A:b] ou [B:b]
bool op_not | não [A:b]
bool op_true | verdadeiro
bool op_false | falso
bool op_chance | sorte de [P:n:50]%
bool op_is_empty | [A:a:] está vazio?
bool op_is_number | [A:a:] é um número?
val op_null | vazio
val op_to_number | converter [A:a:] em número
val op_if | se [C:b] então [A:a:sim] senão [B:a:não]

## texto
val tx_join | juntar [A:t:Olá ] e [B:t:mundo]
val tx_join3 | juntar [A:t:] [B:t:] [C:t:]
val tx_length | tamanho de [T:t:texto]
val tx_letter | letra nº [N:n:1] de [T:t:texto]
val tx_sub | letras [A:n:1] a [B:n:3] de [T:t:texto]
bool tx_contains | [T:t:] contém [S:t:]
bool tx_starts | [T:t:] começa com [S:t:]
bool tx_ends | [T:t:] termina com [S:t:]
val tx_replace | em [T:t:] trocar [S:t:] por [R:t:]
val tx_upper | [T:t:] em MAIÚSCULAS
val tx_lower | [T:t:] em minúsculas
val tx_title | [T:t:] com Iniciais Maiúsculas
val tx_trim | [T:t:] sem espaços nas pontas
val tx_split | dividir [T:t:a,b,c] por [SEP:t:,] | Devolve uma lista
val tx_repeat | repetir [T:t:ab] [N:n:3] vezes
val tx_reverse | [T:t:] de trás para frente
val tx_index | posição de [S:t:] em [T:t:] | 0 se não achar
val tx_count | quantas vezes [S:t:] aparece em [T:t:]
bool tx_regex | [T:t:] combina com a regex [R:t:]
val tx_regex_get | primeiro trecho de [T:t:] que combina com [R:t:]
val tx_noaccent | [T:t:] sem acentos
val tx_words | nº de palavras de [T:t:]
val tx_newline | quebra de linha
val tx_number_fmt | formatar [N:n:1234567] com [D:n:0] casas e separador de milhar
val tx_pad | preencher [T:t:7] com [C:t:0] até [N:n:2] caracteres
bool tx_has_link | [T:t:] tem link?
bool tx_has_invite | [T:t:] tem convite de Discord?
val tx_caps_pct | % de MAIÚSCULAS em [T:t:]
val tx_mentions | nº de menções em [T:t:]
val tx_emoji_count | nº de emojis em [T:t:]
val tx_max_repeat | maior sequência de letra repetida em [T:t:]
val tx_trunc | cortar [T:t:] em [N:n:100] caracteres
val tx_style | [T:t:texto] em [S:d:negrito=bold|itálico=italic|sublinhado=underline|riscado=strike|código=code|bloco de código=block|spoiler=spoiler]
val tx_url_encode | codificar para URL [T:t:]
val tx_escape | [T:t:] sem formatação do Discord

## listas
val ls_new | lista com os itens [TEXT:t:a,b,c] (separados por vírgula)
val ls_empty | lista vazia
val ls_range | lista de números de [A:n:1] até [B:n:10]
stmt ls_add | adicionar [ITEM:a:coisa] à lista [LIST:a:]
stmt ls_insert | inserir [ITEM:a:coisa] na posição [N:n:1] da lista [LIST:a:]
stmt ls_delete | apagar o item [N:n:1] da lista [LIST:a:]
stmt ls_remove | remover [ITEM:a:coisa] da lista [LIST:a:]
stmt ls_clear | apagar todos os itens da lista [LIST:a:]
stmt ls_replace | trocar o item [N:n:1] da lista [LIST:a:] por [ITEM:a:coisa]
val ls_item | item nº [N:n:1] da lista [LIST:a:]
val ls_first | primeiro item de [LIST:a:]
val ls_last | último item de [LIST:a:]
val ls_length | tamanho da lista [LIST:a:]
bool ls_contains | a lista [LIST:a:] contém [ITEM:a:coisa]
val ls_index | posição de [ITEM:a:coisa] na lista [LIST:a:]
val ls_join | juntar a lista [LIST:a:] com [SEP:t:, ]
val ls_random | item aleatório da lista [LIST:a:]
val ls_sort | lista [LIST:a:] ordenada
val ls_reverse | lista [LIST:a:] invertida
val ls_unique | lista [LIST:a:] sem repetidos
val ls_shuffle | lista [LIST:a:] embaralhada
val ls_slice | itens [A:n:1] a [B:n:3] da lista [LIST:a:]
val ls_sum | soma dos itens da lista [LIST:a:]
val ls_concat | lista [A:a:] + lista [B:a:]
val ls_copy | cópia da lista [LIST:a:]

## variaveis
stmt var_set | definir [VAR:x] para [VALUE:a:0]
stmt var_change | mudar [VAR:x] em [VALUE:n:1]
val var_get | [VAR:x]
stmt tmp_set | definir a variável temporária [NAME:f:x] para [VALUE:a:0]
stmt tmp_change | mudar a variável temporária [NAME:f:x] em [VALUE:n:1]
val tmp_get | variável temporária [NAME:f:x]
stmt gv_set | definir a variável global de nome [NAME:t:pontos] para [VALUE:a:0]
val gv_get | variável global de nome [NAME:t:pontos]
stmt mv_set | definir [NAME:f:pontos] de [M:a:] para [VALUE:a:0] | Memória por membro (fica salva)
stmt mv_change | mudar [NAME:f:pontos] de [M:a:] em [VALUE:n:1]
val mv_get | [NAME:f:pontos] de [M:a:]
val mv_top | top [N:n:10] membros por [NAME:f:pontos] (lista de IDs)
stmt mv_reset | zerar [NAME:f:pontos] de todos os membros

## tempo
val tm_now | agora (timestamp em segundos)
val tm_hour | hora atual
val tm_minute | minuto atual
val tm_weekday | dia da semana (0 = segunda)
val tm_day | dia do mês
val tm_month | mês atual
val tm_year | ano atual
val tm_format | agora formatado como [FMT:t:%d/%m/%Y %H:%M]
val tm_fmt_ts | [TS:n:0] formatado como [FMT:t:%d/%m/%Y %H:%M]
val tm_discord | [TS:n:0] no estilo do Discord [STYLE:d:relativo=R|data e hora=f|só data=d|só hora=t|data longa=F]
val tm_duration | [SEC:n:5400] segundos em texto
val tm_parse | texto [T:t:1h 30min] em segundos
val tm_since_days | dias desde [TS:n:0]

## mensagens
stmt msg_send | enviar [TEXT:t:Olá, {membro}!] no canal [CH:a:] (vazio = canal do evento)
stmt msg_reply | responder à mensagem do evento: [TEXT:t:Olá!]
stmt msg_reply_id | responder à mensagem [ID:a:] no canal [CH:a:]: [TEXT:t:]
stmt msg_dm | enviar DM para [M:a:]: [TEXT:t:Olá!]
stmt msg_embed | enviar embed no canal [CH:a:] título [TITLE:t:Título] descrição [DESC:t:Texto] cor [COLOR:t:#8B5CF6] imagem [IMG:t:] miniatura [THUMB:t:] rodapé [FOOT:t:]
stmt msg_embed_ext | enviar embed no canal [CH:a:] título [TITLE:t:] descrição [DESC:t:] cor [COLOR:t:#8B5CF6] campo 1 [F1N:t:] [F1V:t:] campo 2 [F2N:t:] [F2V:t:] campo 3 [F3N:t:] [F3V:t:] imagem [IMG:t:] rodapé [FOOT:t:]
stmt msg_embed_dm | enviar embed por DM para [M:a:] título [TITLE:t:Título] descrição [DESC:t:Texto] cor [COLOR:t:#8B5CF6]
stmt msg_buttons | enviar [TEXT:t:Clique abaixo] no canal [CH:a:] com botão [LABEL:t:Clique] id [ID:f:meu-botao] cor [STYLE:d:azul=primary|cinza=secondary|verde=success|vermelho=danger]
stmt msg_buttons3 | enviar [TEXT:t:] no canal [CH:a:] com botões [L1:t:Sim] id [I1:f:sim] [L2:t:Não] id [I2:f:nao] [L3:t:] id [I3:f:]
stmt msg_link_button | enviar [TEXT:t:] no canal [CH:a:] com botão de link [LABEL:t:Abrir] [URL:t:https://]
stmt msg_menu | enviar [TEXT:t:Escolha:] no canal [CH:a:] com menu id [ID:f:meu-menu] opções [OPTS:t:Opção A,Opção B]
stmt msg_edit | editar a mensagem [ID:a:] no canal [CH:a:] para [TEXT:t:]
stmt msg_delete | apagar a mensagem [ID:a:] no canal [CH:a:]
stmt msg_delete_event | apagar a mensagem do evento
stmt msg_react | reagir com [EMOJI:t:👍] à mensagem do evento
stmt msg_react_id | reagir com [EMOJI:t:👍] à mensagem [ID:a:] no canal [CH:a:]
stmt msg_pin | fixar a mensagem [ID:a:] no canal [CH:a:]
stmt msg_unpin | desafixar a mensagem [ID:a:] no canal [CH:a:]
stmt msg_purge | apagar [N:n:10] mensagens do canal [CH:a:]
stmt msg_purge_user | apagar [N:n:10] mensagens de [M:a:] no canal [CH:a:]
stmt msg_thread | criar o tópico [NAME:t:Discussão] no canal [CH:a:]
stmt msg_thread_from | criar o tópico [NAME:t:Discussão] a partir da mensagem do evento
stmt msg_typing | mostrar "digitando…" no canal [CH:a:]
stmt msg_answer | responder ao clique/menu/formulário: [TEXT:t:Feito!] [EPH:d:só para a pessoa=1|para todos=0]
stmt msg_modal | abrir formulário id [ID:f:meu-form] título [TITLE:t:Formulário] pergunta 1 [Q1:t:Qual o seu nome?] pergunta 2 [Q2:t:] pergunta 3 [Q3:t:]
stmt msg_webhook | enviar pelo webhook [URL:t:https://discord.com/api/webhooks/...] a mensagem [TEXT:t:]
val msg_get | texto da mensagem [ID:a:] no canal [CH:a:]
val msg_author | autor da mensagem [ID:a:] no canal [CH:a:]
val msg_last | ID da última mensagem enviada pelo Flow
val msg_react_count | nº de reações [EMOJI:t:👍] na mensagem [ID:a:] no canal [CH:a:]

## membros
val mb_id | ID de [M:a:] | Aceita menção, ID ou nome; vazio = membro do evento
val mb_name | nome de [M:a:]
val mb_user | usuário (@) de [M:a:]
val mb_mention | menção de [M:a:]
val mb_avatar | avatar de [M:a:]
val mb_nick | apelido de [M:a:]
val mb_top_role | maior cargo de [M:a:]
val mb_roles | lista de cargos de [M:a:]
val mb_roles_count | nº de cargos de [M:a:]
val mb_voice_channel | canal de voz de [M:a:]
val mb_created_ts | criação da conta de [M:a:] (timestamp)
val mb_joined_ts | entrada no servidor de [M:a:] (timestamp)
val mb_age_days | idade da conta de [M:a:] em dias
val mb_joined_days | dias no servidor de [M:a:]
val mb_timeout_left | segundos de timeout restantes de [M:a:]
val mb_warns | nº de avisos de [M:a:]
val mb_punish_count | nº de punições [TYPE:d:todas=all|ban=ban|kick=kick|mute=mute|aviso=warn] de [M:a:]
val mb_find | achar membro [T:t:] | Devolve o ID
bool mb_has_role | [M:a:] tem o cargo [R:a:]
bool mb_has_perm | [M:a:] tem a permissão [P:t:administrator]
bool mb_is_bot | [M:a:] é bot?
bool mb_is_admin | [M:a:] é administrador?
bool mb_is_owner | [M:a:] é o dono do servidor?
bool mb_is_booster | [M:a:] é booster?
bool mb_in_voice | [M:a:] está em canal de voz?
bool mb_exists | [M:a:] está no servidor?
stmt mb_ban | banir [M:a:] motivo [REASON:t:] apagando [D:n:0] dias de mensagens
stmt mb_unban | desbanir o ID [ID:a:] motivo [REASON:t:]
stmt mb_kick | expulsar [M:a:] motivo [REASON:t:]
stmt mb_timeout | dar timeout em [M:a:] por [SEC:n:600] segundos, motivo [REASON:t:]
stmt mb_untimeout | remover o timeout de [M:a:]
stmt mb_warn | avisar [M:a:] motivo [REASON:t:]
stmt mb_warn_clear | limpar os avisos de [M:a:]
stmt mb_nickname | mudar o apelido de [M:a:] para [NICK:t:] (vazio = remover)
stmt mb_role_add | dar o cargo [R:a:] a [M:a:]
stmt mb_role_remove | tirar o cargo [R:a:] de [M:a:]
stmt mb_role_toggle | alternar o cargo [R:a:] em [M:a:]
stmt mb_move | mover [M:a:] para o canal de voz [CH:a:]
stmt mb_disconnect | desconectar [M:a:] da voz
stmt mb_vmute | [ON:d:silenciar=1|dessilenciar=0] [M:a:] na voz
stmt mb_vdeaf | [ON:d:ensurdecer=1|desensurdecer=0] [M:a:] na voz

## cargos
stmt rl_create | criar o cargo [NAME:t:Novo cargo] cor [COLOR:t:#8B5CF6] permissões [PERMS:t:] destacar [HOIST:d:não=0|sim=1] mencionável [MENT:d:não=0|sim=1] | Permissões: nomes separados por vírgula (ex.: administrator,ban_members)
stmt rl_delete | apagar o cargo [R:a:]
stmt rl_edit | editar o cargo [R:a:] novo nome [NAME:t:] cor [COLOR:t:] (vazio = manter)
stmt rl_perms_add | ligar as permissões [PERMS:t:] no cargo [R:a:]
stmt rl_perms_remove | desligar as permissões [PERMS:t:] no cargo [R:a:]
val rl_find | ID do cargo chamado [NAME:t:]
val rl_last | ID do último cargo criado pelo Flow
val rl_name | nome do cargo [R:a:]
val rl_mention | menção do cargo [R:a:]
val rl_color | cor do cargo [R:a:]
val rl_members | nº de membros com o cargo [R:a:]
val rl_member_list | lista de membros com o cargo [R:a:]
bool rl_exists | o cargo [R:a:] existe?
bool rl_dangerous | o cargo [R:a:] tem permissões perigosas?

## canais
stmt ch_create | criar o canal [NAME:t:novo-canal] tipo [TYPE:d:texto=text|voz=voice|categoria=category|anúncios=news|fórum=forum] na categoria [CAT:a:] privado [PRIV:d:não=0|sim=1]
stmt ch_delete | apagar o canal [CH:a:]
stmt ch_rename | renomear o canal [CH:a:] para [NAME:t:]
stmt ch_topic | mudar o tópico do canal [CH:a:] para [TEXT:t:]
stmt ch_slowmode | modo lento do canal [CH:a:] em [SEC:n:5] segundos
stmt ch_lock | trancar o canal [CH:a:] (ninguém fala)
stmt ch_unlock | destrancar o canal [CH:a:]
stmt ch_hide | esconder o canal [CH:a:] de todos
stmt ch_show | mostrar o canal [CH:a:] para todos
stmt ch_perm | no canal [CH:a:] para [TARGET:a:] a permissão [PERM:t:send_messages] = [VAL:d:permitir=1|negar=0|neutro=-1]
stmt ch_add_user | deixar [M:a:] ver e falar no canal [CH:a:]
stmt ch_remove_user | tirar o acesso de [M:a:] ao canal [CH:a:]
stmt ch_move | mover o canal [CH:a:] para a categoria [CAT:a:]
stmt ch_clone | clonar o canal [CH:a:]
stmt ch_nsfw | canal [CH:a:] NSFW: [ON:d:sim=1|não=0]
stmt ch_vlimit | limite de pessoas na voz [CH:a:] em [N:n:0]
stmt ch_archive | arquivar o tópico [CH:a:]
val ch_find | ID do canal chamado [NAME:t:geral]
val ch_last | ID do último canal criado pelo Flow
val ch_name | nome do canal [CH:a:]
val ch_mention | menção do canal [CH:a:]
val ch_type | tipo do canal [CH:a:]
val ch_category | categoria do canal [CH:a:]
val ch_voice_count | nº de pessoas no canal de voz [CH:a:]
val ch_voice_members | lista de pessoas no canal de voz [CH:a:]
val ch_topic_get | tópico do canal [CH:a:]
bool ch_exists | o canal [CH:a:] existe?

## servidor
val sv_name | nome do servidor
val sv_id | ID do servidor
val sv_members | nº de membros
val sv_humans | nº de pessoas (sem bots)
val sv_bots | nº de bots
val sv_boosts | nº de boosts
val sv_tier | nível de boost
val sv_owner | ID do dono do servidor
val sv_created_days | idade do servidor em dias
val sv_channels | nº de canais
val sv_roles | nº de cargos
val sv_emojis | nº de emojis
val sv_icon | ícone do servidor
val sv_bans | nº de banidos
val sv_prefix | prefixo do bot neste servidor
val sv_invite | criar convite no canal [CH:a:] válido por [SEC:n:86400] s com [USES:n:0] usos (0 = ilimitado)
stmt sv_rename | renomear o servidor para [NAME:t:]

## moderacao
stmt ml_log | registrar no canal de logs de moderação: [TEXT:t:]
val ml_channel | ID do canal de logs de moderação

## xp_economia
val xp_get | XP total de [M:a:]
val xp_level | nível de [M:a:]
stmt xp_add | dar [N:n:100] XP a [M:a:]
stmt xp_set | definir o XP de [M:a:] como [N:n:0]
val xp_rank | posição de [M:a:] no ranking de XP
val xp_top | top [N:n:10] do ranking de XP (lista de IDs)
val ec_balance | moedas na carteira de [M:a:]
stmt ec_add | dar [N:n:100] moedas a [M:a:]
stmt ec_remove | tirar [N:n:100] moedas de [M:a:]
stmt ec_set | definir as moedas de [M:a:] como [N:n:0]
stmt ec_transfer | transferir [N:n:100] moedas de [A:a:] para [B:a:]
bool ec_last_ok | a última transferência deu certo?
val ec_top | top [N:n:10] mais ricos (lista de IDs)

## web_ia
val http_get | buscar o texto de [URL:t:https://]
val http_post | enviar JSON [BODY:t:{}] para [URL:t:https://] e pegar a resposta
val js_get | no JSON [JSON:a:] pegar [PATH:t:dados.0.nome]
val ai_ask | 🤖 perguntar à IA: [PROMPT:t:Resuma em 1 frase:] (Premium de Servidor)

## util
val ut_dice | rolar um dado de [N:n:6] lados
val ut_coin | cara ou coroa
val ut_pick | escolher entre [A:t:pedra] [B:t:papel] [C:t:tesoura]
val ut_color | cor aleatória
val ut_id | código aleatório
stmt dbg_log | registrar no console do Flow: [TEXT:t:] | Aparece na aba Console do painel
"""

_TOKEN = re.compile(r"\[([A-Z0-9_]+):([tnabdfxls])(?::([^\]]*))?\]")

# Tipos de bloco que existem só dentro do editor (não têm handler obrigatório)
BLOCOS_SOMBRA = {"shadow_text", "shadow_num"}


def _parse_dropdown(txt: str):
    ops = []
    for p in (txt or "").split("|"):
        if "=" in p:
            r, v = p.rsplit("=", 1)
            ops.append([r, v])
        elif p:
            ops.append([p, p])
    return ops or [["—", ""]]


def _build():
    blocos, ordem = {}, []
    cat = None
    for linha in CATALOGO.strip().splitlines():
        linha = linha.strip()
        if not linha:
            continue
        if linha.startswith("## "):
            cat = linha[3:].strip()
            continue
        partes = [p.strip() for p in linha.split(" | ")]
        kind, tid = partes[0].split(" ", 1)
        msg = partes[1]
        tip = partes[2] if len(partes) > 2 else ""
        args = []

        def sub(m):
            args.append({"name": m.group(1), "kind": m.group(2), "default": m.group(3) or ""})
            return f"%{len(args)}"

        texto = _TOKEN.sub(sub, msg)
        blocos[tid.strip()] = {"type": tid.strip(), "kind": kind, "cat": cat, "msg": msg,
                               "text": texto, "args": args, "tip": tip}
        ordem.append(tid.strip())
    return blocos, ordem


BLOCOS, ORDEM = _build()
CAT_IDS = {c[0] for c in CATEGORIAS}


def default_value(arg: dict):
    k, d = arg["kind"], arg["default"]
    if k == "n":
        try:
            return float(d) if "." in d else int(d)
        except ValueError:
            return 0
    return d


def to_blockly(b: dict) -> dict:
    """Definição JSON de bloco no formato do Blockly."""
    args0 = []
    for a in b["args"]:
        k = a["kind"]
        if k in "tna":
            args0.append({"type": "input_value", "name": a["name"]})
        elif k == "b":
            args0.append({"type": "input_value", "name": a["name"], "check": "Boolean"})
        elif k == "d":
            args0.append({"type": "field_dropdown", "name": a["name"], "options": _parse_dropdown(a["default"])})
        elif k == "f":
            args0.append({"type": "field_input", "name": a["name"], "text": a["default"]})
        elif k == "s":
            args0.append({"type": "input_statement", "name": a["name"]})
        elif k in "xl":
            args0.append({"type": "field_variable", "name": a["name"],
                          "variable": "item" if k == "x" else "lista",
                          "variableTypes": [""] if k == "x" else ["lista"],
                          "defaultType": "" if k == "x" else "lista"})
    # Blockly exige que o message tenha todos os %n; corpos em C ficam com a última linha vazia
    d = {"type": b["type"], "message0": b["text"], "args0": args0,
         "style": "cf_" + b["cat"], "tooltip": b["tip"] or re.sub(r"\[[^\]]*\]", "…", b["msg"]),
         "inputsInline": True}
    k = b["kind"]
    if k == "hat":
        d["nextStatement"] = None
    elif k in ("stmt", "c", "c2"):
        d["previousStatement"] = None
        d["nextStatement"] = None
    elif k == "end":
        d["previousStatement"] = None
    elif k == "val":
        d["output"] = None
    elif k == "bool":
        d["output"] = "Boolean"
    return d


def toolbox_block(b: dict) -> dict:
    ent = {"kind": "block", "type": b["type"]}
    ins = {}
    for a in b["args"]:
        if a["kind"] in "ta":
            ins[a["name"]] = {"shadow": {"type": "shadow_text", "fields": {"TEXT": a["default"]}}}
        elif a["kind"] == "n":
            ins[a["name"]] = {"shadow": {"type": "shadow_num", "fields": {"NUM": default_value(a)}}}
    if ins:
        ent["inputs"] = ins
    return ent


def editor_payload() -> dict:
    """Tudo que o editor visual precisa."""
    defs = [{"type": "shadow_text", "message0": "%1", "args0": [{"type": "field_input", "name": "TEXT", "text": ""}],
             "output": None, "style": "cf_sombra"},
            {"type": "shadow_num", "message0": "%1", "args0": [{"type": "field_number", "name": "NUM", "value": 0}],
             "output": None, "style": "cf_sombra"}]
    defs += [to_blockly(BLOCOS[t]) for t in ORDEM]
    cats = []
    for cid, label, hue in CATEGORIAS:
        itens = [toolbox_block(BLOCOS[t]) for t in ORDEM if BLOCOS[t]["cat"] == cid]
        cats.append({"id": cid, "name": label, "hue": hue, "blocks": itens})
    return {"version": VERSION, "definitions": defs, "categories": cats,
            "total_blocos": len(ORDEM)}


# ──────────────────────────────────────────────────────────────────────────────
# Validação do que o usuário salva
# ──────────────────────────────────────────────────────────────────────────────

MAX_TAMANHO_BYTES = 400_000
MAX_PROFUNDIDADE = 60


def validar_workspace(ws) -> list[str]:
    """Devolve a lista de problemas (vazia = ok). `ws` é o JSON do Blockly."""
    erros: list[str] = []
    if not isinstance(ws, dict):
        return ["Workspace inválido."]
    blocks = (ws.get("blocks") or {}).get("blocks") or []
    if not isinstance(blocks, list):
        return ["Estrutura de blocos inválida."]
    conhecidos = set(BLOCOS) | BLOCOS_SOMBRA
    total = 0

    def visita(b, prof):
        nonlocal total
        while b:                      # percorre a cadeia "next" sem recursão
            if not isinstance(b, dict):
                erros.append("Bloco inválido.")
                return
            total += 1
            if prof > MAX_PROFUNDIDADE:
                erros.append("Blocos aninhados demais.")
                return
            t = b.get("type")
            if t not in conhecidos:
                erros.append(f"Bloco desconhecido: {t!r}")
                return
            for inp in (b.get("inputs") or {}).values():
                if isinstance(inp, dict):
                    for k in ("block", "shadow"):
                        if inp.get(k):
                            visita(inp[k], prof + 1)
            b = (b.get("next") or {}).get("block")

    for b in blocks:
        visita(b, 0)
        if len(erros) > 10:
            break
    if total > 5000:
        erros.append("Blocos demais neste fluxo (máx. 5000).")
    return erros[:10]
