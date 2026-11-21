/* Tradução (pt → en/es) das telas logadas: /dashboard, /dashboard/<id> e /daily.
 * Funciona por texto exato (nós de texto, placeholders, title, aria-label) e acompanha
 * conteúdo inserido depois pelo JS da página (MutationObserver). O que não está no
 * dicionário — nomes de servidores, canais, comandos, conteúdo digitado — fica intacto.
 * Depende de static/i18n.js (window.crystalI18n + evento "crystal-lang"). */
(function () {
    'use strict';
    var D = {};
    function a(pt, en, es) { D[pt] = [en, es]; }
    var P = []; // padrões com grupos: [regex, en, es]
    function p(re, en, es) { P.push([re, en, es]); }

    /* ── Lista de servidores (/dashboard) ── */
    a('Dashboard', 'Dashboard', 'Dashboard');
    a('Seus Servidores', 'Your Servers', 'Tus Servidores');
    a('Seus', 'Your', 'Tus'); a('Servidores', 'Servers', 'Servidores');
    a('Selecione um servidor para configurar o Crystal. Apenas servidores onde você é', 'Select a server to configure Crystal. Only servers where you are', 'Selecciona un servidor para configurar Crystal. Solo aparecen los servidores donde eres');
    a('Administrador', 'Administrator', 'Administrador');
    a('e o bot está presente aparecem aqui.', 'and the bot is present are shown here.', 'y el bot está presente.');
    a('Configurar', 'Configure', 'Configurar');
    a('Sair', 'Log out', 'Salir');
    a('Nenhum servidor encontrado', 'No servers found', 'No se encontró ningún servidor');
    a('Não encontramos servidores onde você é administrador', 'We could not find servers where you are an administrator', 'No encontramos servidores donde seas administrador');
    a('e', 'and', 'y');
    a('o Crystal está presente.', 'Crystal is present.', 'Crystal está presente.');
    a('Adicionar o Crystal a um servidor', 'Add Crystal to a server', 'Añadir Crystal a un servidor');
    a('Adicionar ao Discord', 'Add to Discord', 'Añadir a Discord');

    /* ── Daily ── */
    a('Recompensa Diária', 'Daily Reward', 'Recompensa Diaria');
    a('Resgate seus rubis e aumente sua fortuna no Crystal!', 'Claim your rubies and grow your fortune on Crystal!', '¡Reclama tus rubíes y aumenta tu fortuna en Crystal!');
    a('Verificação de Segurança', 'Security Check', 'Verificación de Seguridad');
    a('Resgatar Rubis', 'Claim Rubies', 'Reclamar Rubíes');
    a('Tudo pronto por hoje!', 'All done for today!', '¡Todo listo por hoy!');
    a('Você já coletou sua recompensa.', 'You already collected your reward.', 'Ya recogiste tu recompensa.');
    a('Volte amanhã para manter seu streak!', 'Come back tomorrow to keep your streak!', '¡Vuelve mañana para mantener tu racha!');
    a('Voltar ao Dashboard', 'Back to Dashboard', 'Volver al Panel');
    a('Segurança & Anti-Alt', 'Security & Anti-Alt', 'Seguridad y Anti-Alt');
    a('O uso de contas alternativas (alts) para resgatar recompensas múltiplas é estritamente proibido e resultará em banimento permanente.', 'Using alternate accounts (alts) to claim multiple rewards is strictly prohibited and will result in a permanent ban.', 'Está estrictamente prohibido usar cuentas alternativas (alts) para reclamar recompensas múltiples y resultará en un baneo permanente.');
    a('Coleta de Dados', 'Data Collection', 'Recopilación de Datos');
    a('Para sua segurança e prevenção de fraudes, registramos seu endereço IP e ID do Discord durante o resgate.', 'For your security and fraud prevention, we record your IP address and Discord ID when you claim.', 'Por tu seguridad y para prevenir fraudes, registramos tu dirección IP y tu ID de Discord al reclamar.');
    a('Sistema de Streak', 'Streak System', 'Sistema de Racha');
    a('Cada dia consecutivo aumenta seu bônus em 5% (máximo de 50%). Não perca um dia ou o streak voltará a 1!', 'Each consecutive day increases your bonus by 5% (max 50%). Miss a day and your streak goes back to 1!', 'Cada día consecutivo aumenta tu bono un 5% (máximo 50%). ¡Si pierdes un día, la racha vuelve a 1!');
    a('Processando...', 'Processing...', 'Procesando...');
    a('Tentar Novamente', 'Try Again', 'Intentar de Nuevo');
    a('Ocorreu um erro ao resgatar.', 'An error occurred while claiming.', 'Ocurrió un error al reclamar.');
    a('Erro de conexão com o servidor.', 'Connection error with the server.', 'Error de conexión con el servidor.');
    p(/^STREAK: (\d+) DIAS$/, 'STREAK: $1 DAYS', 'RACHA: $1 DÍAS');
    p(/^Último resgate: (.*)$/, 'Last claim: $1', 'Último reclamo: $1');
    p(/^🎉 Sucesso! Você recebeu ([\d.,]+) Rubis! Seu streak agora é de (\d+) dias\.$/, '🎉 Success! You received $1 Rubies! Your streak is now $2 days.', '🎉 ¡Éxito! Recibiste $1 Rubíes. Tu racha ahora es de $2 días.');

    /* ── Dashboard do servidor: navegação e seções ── */
    a('‹ Voltar', '‹ Back', '‹ Volver');
    a('⚙️ Geral', '⚙️ General', '⚙️ General');
    a('· ⚙️ Geral', '· ⚙️ General', '· ⚙️ General');
    a('Configurações Gerais', 'General Settings', 'Configuración General');
    a('Prefixo do Bot', 'Bot Prefix', 'Prefijo del Bot');
    a('Prefixo para comandos de texto do bot.', 'Prefix for the bot\'s text commands.', 'Prefijo para los comandos de texto del bot.');
    a('Máximo 5 caracteres. Padrão:', 'Max 5 characters. Default:', 'Máximo 5 caracteres. Predeterminado:');
    a('💾 Salvar', '💾 Save', '💾 Guardar');
    a('▶️ YouTube', '▶️ YouTube', '▶️ YouTube');
    a('💎 Premium', '💎 Premium', '💎 Premium');
    a('⭐ Sistema de XP', '⭐ XP System', '⭐ Sistema de XP');
    a('Sistema de XP', 'XP System', 'Sistema de XP');
    a('🎨 Embed', '🎨 Embed', '🎨 Embed');
    a('🎫 Tickets', '🎫 Tickets', '🎫 Tickets');
    a('👋 Boas-vindas', '👋 Welcome', '👋 Bienvenida');
    a('Boas-vindas', 'Welcome', 'Bienvenida');
    a('🚪 Saída de Membros', '🚪 Member Leave', '🚪 Salida de Miembros');
    a('Saída de Membros', 'Member Leave', 'Salida de Miembros');
    a('🤖 IA Moderação', '🤖 AI Moderation', '🤖 Moderación IA');
    a('IA de Moderação', 'AI Moderation', 'Moderación por IA');
    a('🤝 Parcerias', '🤝 Partnerships', '🤝 Alianzas');
    a('Sistema de Parcerias', 'Partnership System', 'Sistema de Alianzas');
    a('🧩 Comandos Personalizados', '🧩 Custom Commands', '🧩 Comandos Personalizados');
    a('Comandos Personalizados', 'Custom Commands', 'Comandos Personalizados');
    a('📋 Logs de Moderação', '📋 Moderation Logs', '📋 Registros de Moderación');
    a('Logs de Moderação', 'Moderation Logs', 'Registros de Moderación');
    a('💬 Texto', '💬 Text', '💬 Texto');
    a('📋 Ambos', '📋 Both', '📋 Ambos');
    a('Carregando…', 'Loading…', 'Cargando…');
    a('Carregando status…', 'Loading status…', 'Cargando estado…');
    a('Ícone do servidor', 'Server icon', 'Icono del servidor');
    a('Seções', 'Sections', 'Secciones');

    /* ── Campos comuns ── */
    a('Mensagem', 'Message', 'Mensaje'); a('Título', 'Title', 'Título'); a('Descrição', 'Description', 'Descripción');
    a('Cor', 'Color', 'Color'); a('Rodapé', 'Footer', 'Pie'); a('Conteúdo', 'Content', 'Contenido');
    a('Pré-visualização', 'Preview', 'Vista previa'); a('Fechar', 'Close', 'Cerrar'); a('Thumbnail', 'Thumbnail', 'Miniatura');
    a('Miniatura pequena', 'Small thumbnail', 'Miniatura pequeña');
    a('Thumbnail (URL)', 'Thumbnail (URL)', 'Miniatura (URL)');
    a('Thumbnail (URL, opcional)', 'Thumbnail (URL, optional)', 'Miniatura (URL, opcional)');
    a('Imagem (URL)', 'Image (URL)', 'Imagen (URL)');
    a('Imagem (URL, opcional)', 'Image (URL, optional)', 'Imagen (URL, opcional)');
    a('Banner / Imagem grande (URL)', 'Banner / Large image (URL)', 'Banner / Imagen grande (URL)');
    a('Imagem grande (URL ou', 'Large image (URL or', 'Imagen grande (URL o');
    a('Fields do Embed', 'Embed Fields', 'Campos del Embed');
    a('➕ Adicionar Field', '➕ Add Field', '➕ Añadir Campo');
    a('Inline', 'Inline', 'En línea');
    a('Nome do field', 'Field name', 'Nombre del campo');
    a('Valor do field', 'Field value', 'Valor del campo');
    a('Nenhum field adicionado.', 'No fields added.', 'Ningún campo añadido.');
    a('Embed do Painel', 'Panel Embed', 'Embed del Panel');
    a('Formato da notificação', 'Notification format', 'Formato de la notificación');
    a('Variáveis:', 'Variables:', 'Variables:');
    a('Todos os campos aceitam as variáveis de usuário/servidor.', 'All fields accept user/server variables.', 'Todos los campos aceptan variables de usuario/servidor.');
    a('Avatar do membro', 'Member avatar', 'Avatar del miembro');
    a('Avatar de quem usou', 'Avatar of who used it', 'Avatar de quien lo usó');
    a('Ícone do servidor', 'Server icon', 'Icono del servidor');
    a('— Desativado —', '— Disabled —', '— Desactivado —');
    a('— Nenhum —', '— None —', '— Ninguno —');
    a('— Nenhuma —', '— None —', '— Ninguna —');
    a('— Selecione um canal —', '— Select a channel —', '— Selecciona un canal —');
    a('— Mesmo canal da mensagem —', '— Same channel as the message —', '— Mismo canal del mensaje —');
    a('➕ Inserir variável...', '➕ Insert variable...', '➕ Insertar variable...');
    a('Canal atual:', 'Current channel:', 'Canal actual:');
    a('Só preencha de novo se quiser trocar de canal — deixe como está pra manter o atual.', 'Only fill this in again if you want to change channels — leave it as is to keep the current one.', 'Solo vuelve a rellenarlo si quieres cambiar de canal — déjalo como está para mantener el actual.');
    a('Deixe em branco para usar o embed padrão.', 'Leave blank to use the default embed.', 'Déjalo en blanco para usar el embed predeterminado.');
    a('Deixe em branco para notificar no canal onde o membro enviou a mensagem.', 'Leave blank to notify in the channel where the member sent the message.', 'Déjalo en blanco para notificar en el canal donde el miembro envió el mensaje.');
    a('❌ Cancelar', '❌ Cancel', '❌ Cancelar');
    a('✅ OK', '✅ OK', '✅ OK');
    a('📋 Copiar', '📋 Copy', '📋 Copiar');
    a('🗑️ Excluir', '🗑️ Delete', '🗑️ Eliminar');
    a('🗑️ Excluir configuração', '🗑️ Delete configuration', '🗑️ Eliminar configuración');
    a('Variáveis disponíveis', 'Available variables', 'Variables disponibles');
    a('ID do usuário', 'User ID', 'ID del usuario');
    a('Menção do usuário', 'User mention', 'Mención del usuario');
    a('Nome de exibição', 'Display name', 'Nombre para mostrar');
    a('Nível atingido', 'Level reached', 'Nivel alcanzado');
    a('Link do vídeo', 'Video link', 'Enlace del vídeo');
    a('Título do vídeo', 'Video title', 'Título del vídeo');
    a('Miniatura do vídeo', 'Video thumbnail', 'Miniatura del vídeo');
    a('miniatura do vídeo', 'video thumbnail', 'miniatura del vídeo');
    a('(vira link pro vídeo)', '(becomes a link to the video)', '(se convierte en enlace al vídeo)');
    a('Vira', 'Becomes', 'Se convierte en');
    a('Use', 'Use', 'Usa');
    a('ícone do servidor', 'server icon', 'icono del servidor');

    /* ── Boas-vindas / saída ── */
    a('Ativar boas-vindas', 'Enable welcome message', 'Activar bienvenida');
    a('Canal de boas-vindas', 'Welcome channel', 'Canal de bienvenida');
    a('Mensagem do canal', 'Channel message', 'Mensaje del canal');
    a('Mensagem da DM', 'DM message', 'Mensaje por DM');
    a('Enviar DM ao entrar', 'Send DM on join', 'Enviar DM al entrar');
    a('Mensagem enviada quando alguém entra no servidor.', 'Message sent when someone joins the server.', 'Mensaje enviado cuando alguien entra al servidor.');
    a('Mensagem enviada quando alguém sai do servidor.', 'Message sent when someone leaves the server.', 'Mensaje enviado cuando alguien sale del servidor.');
    a('Ativar mensagem de saída', 'Enable leave message', 'Activar mensaje de salida');
    a('Canal de saída', 'Leave channel', 'Canal de salida');
    a('Mensagem de saída', 'Leave message', 'Mensaje de salida');

    /* ── XP ── */
    a('Ativar sistema de XP', 'Enable XP system', 'Activar sistema de XP');
    a('Quando desativado, os membros deixam de ganhar XP ao enviar mensagens.', 'When disabled, members stop earning XP from messages.', 'Cuando está desactivado, los miembros dejan de ganar XP al enviar mensajes.');
    a('Ativar mensagens de level-up', 'Enable level-up messages', 'Activar mensajes de subida de nivel');
    a('Quando desativado, ninguém é avisado ao subir de nível, mas os cargos de nível continuam sendo entregues.', 'When disabled, nobody is notified on level up, but level roles are still granted.', 'Cuando está desactivado, nadie recibe aviso al subir de nivel, pero los roles de nivel se siguen entregando.');
    a('Canal de notificação de level-up', 'Level-up notification channel', 'Canal de notificación de subida de nivel');
    a('Configure onde e como as notificações de level-up são enviadas.', 'Configure where and how level-up notifications are sent.', 'Configura dónde y cómo se envían las notificaciones de subida de nivel.');
    a('Mensagem de level-up', 'Level-up message', 'Mensaje de subida de nivel');
    a('Zona de Perigo', 'Danger Zone', 'Zona de Peligro');
    a('Ações irreversíveis do sistema de XP.', 'Irreversible XP system actions.', 'Acciones irreversibles del sistema de XP.');
    a('Resetar XP do servidor', 'Reset server XP', 'Reiniciar XP del servidor');
    a('🗑️ Resetar XP do servidor', '🗑️ Reset server XP', '🗑️ Reiniciar XP del servidor');
    a('Zera o XP e o nível de todos os membros deste servidor. Essa ação não pode ser desfeita.', 'Resets the XP and level of every member in this server. This action cannot be undone.', 'Pone a cero el XP y el nivel de todos los miembros de este servidor. Esta acción no se puede deshacer.');

    /* ── Tickets ── */
    a('Sistema de Tickets', 'Ticket System', 'Sistema de Tickets');
    a('Configure cargos de staff, categoria e o canal de logs.', 'Configure staff roles, category and the logs channel.', 'Configura los roles de staff, la categoría y el canal de registros.');
    a('Cargos de Staff', 'Staff Roles', 'Roles de Staff');
    a('Selecione os cargos que terão acesso aos tickets.', 'Select the roles that will have access to tickets.', 'Selecciona los roles que tendrán acceso a los tickets.');
    a('Nome da Categoria', 'Category Name', 'Nombre de la Categoría');
    a('Nome da categoria onde os canais de ticket serão criados.', 'Name of the category where ticket channels will be created.', 'Nombre de la categoría donde se crearán los canales de ticket.');
    a('Canal de logs dos Tickets', 'Ticket logs channel', 'Canal de registros de Tickets');
    a('Painéis de Ticket', 'Ticket Panels', 'Paneles de Ticket');
    a('Painéis enviados neste servidor (', 'Panels sent in this server (', 'Paneles enviados en este servidor (');
    a('Novo Painel', 'New Panel', 'Nuevo Panel');
    a('➕ Criar Painel', '➕ Create Panel', '➕ Crear Panel');
    a('💾 Salvar Painel', '💾 Save Panel', '💾 Guardar Panel');
    a('Editando:', 'Editing:', 'Editando:');
    a('Tipo de Painel', 'Panel Type', 'Tipo de Panel');
    a('🔘 Botões', '🔘 Buttons', '🔘 Botones');
    a('🔽 Menu Suspenso', '🔽 Dropdown Menu', '🔽 Menú Desplegable');
    a('Botões do Painel', 'Panel Buttons', 'Botones del Panel');
    a('Opções do Menu Suspenso', 'Dropdown Menu Options', 'Opciones del Menú Desplegable');
    a('Até 25 botões. Cada um abre um ticket na categoria indicada (opcional).', 'Up to 25 buttons. Each opens a ticket in the given category (optional).', 'Hasta 25 botones. Cada uno abre un ticket en la categoría indicada (opcional).');
    a('Até 25 opções. Cada opção abre um ticket quando selecionada.', 'Up to 25 options. Each option opens a ticket when selected.', 'Hasta 25 opciones. Cada opción abre un ticket al seleccionarla.');
    a('➕ Adicionar Botão', '➕ Add Button', '➕ Añadir Botón');
    a('➕ Adicionar Opção', '➕ Add Option', '➕ Añadir Opción');
    a('Canal onde o painel será enviado', 'Channel where the panel will be sent', 'Canal donde se enviará el panel');
    a('Escolha o canal de envio, configure a embed e os itens do painel.', 'Choose the channel, configure the embed and the panel items.', 'Elige el canal de envío, configura el embed y los elementos del panel.');
    a('Ao editar um painel já enviado, o canal não pode ser alterado.', 'When editing an already sent panel, the channel cannot be changed.', 'Al editar un panel ya enviado, no se puede cambiar el canal.');
    a('Nenhum painel criado ainda.', 'No panels created yet.', 'Ningún panel creado todavía.');
    a('Nenhum botão adicionado.', 'No buttons added.', 'Ningún botón añadido.');
    a('Nenhum botão adicionado. Adicione até 25.', 'No buttons added. Add up to 25.', 'Ningún botón añadido. Añade hasta 25.');
    a('Nenhuma opção adicionada. Adicione até 25 opções.', 'No options added. Add up to 25 options.', 'Ninguna opción añadida. Añade hasta 25 opciones.');
    a('Categoria do ticket (opcional)', 'Ticket category (optional)', 'Categoría del ticket (opcional)');
    a('Label (obrigatório)', 'Label (required)', 'Etiqueta (obligatoria)');
    a('Label (obrigatório, máx 100)', 'Label (required, max 100)', 'Etiqueta (obligatoria, máx 100)');
    a('Label (obrigatório, máx 80)', 'Label (required, max 80)', 'Etiqueta (obligatoria, máx 80)');
    a('Descrição (opcional, máx 100 chars)', 'Description (optional, max 100 chars)', 'Descripción (opcional, máx 100 car.)');
    a('Botões de Link (até 5)', 'Link Buttons (up to 5)', 'Botones de Enlace (hasta 5)');
    a('Nenhum botão adicionado.', 'No buttons added.', 'Ningún botón añadido.');
    a('Emoji', 'Emoji', 'Emoji');
    a('🎫 Suporte', '🎫 Support', '🎫 Soporte');

    /* ── IA de moderação ── */
    a('Configurações do moderador automático baseado em IA.', 'Settings for the AI-based auto moderator.', 'Configuración del moderador automático basado en IA.');
    a('Ativar IA de moderação', 'Enable AI moderation', 'Activar moderación por IA');
    a('Canal de Logs', 'Logs Channel', 'Canal de Registros');
    a('Canal onde as ações de moderação (ban, mute, kick, warn) serão registradas.', 'Channel where moderation actions (ban, mute, kick, warn) will be logged.', 'Canal donde se registrarán las acciones de moderación (ban, mute, kick, warn).');
    a('Bloquear links automaticamente', 'Block links automatically', 'Bloquear enlaces automáticamente');
    a('Punir contas muito novas', 'Punish very new accounts', 'Castigar cuentas muy nuevas');
    a('Idade mínima da conta (dias)', 'Minimum account age (days)', 'Edad mínima de la cuenta (días)');
    a('Punição para contas novas', 'Punishment for new accounts', 'Castigo para cuentas nuevas');
    a('Duração do mute (minutos)', 'Mute duration (minutes)', 'Duración del mute (minutos)');
    a('Punições progressivas', 'Progressive punishments', 'Castigos progresivos');
    a('Limite de avisos até punição máxima', 'Warning limit before maximum punishment', 'Límite de avisos hasta el castigo máximo');
    a('Punição máxima', 'Maximum punishment', 'Castigo máximo');
    a('1ª punição', '1st punishment', '1.er castigo');
    a('Ban', 'Ban', 'Ban'); a('Kick', 'Kick', 'Kick'); a('Mute', 'Mute', 'Mute');
    a('Prompt personalizado da IA (opcional)', 'Custom AI prompt (optional)', 'Prompt personalizado de la IA (opcional)');
    a('Canais Armadilha', 'Trap Channels', 'Canales Trampa');
    a('Qualquer mensagem enviada nesses canais é punida automaticamente (ou avaliada pela IA, se você definir um prompt extra).', 'Any message sent in these channels is punished automatically (or evaluated by the AI, if you set an extra prompt).', 'Cualquier mensaje enviado en estos canales es castigado automáticamente (o evaluado por la IA, si defines un prompt extra).');
    a('➕ Adicionar Canal Armadilha', '➕ Add Trap Channel', '➕ Añadir Canal Trampa');
    a('💾 Salvar Canais Armadilha', '💾 Save Trap Channels', '💾 Guardar Canales Trampa');
    a('Nenhum canal armadilha configurado.', 'No trap channels configured.', 'Ningún canal trampa configurado.');
    a('Motivo da punição', 'Punishment reason', 'Motivo del castigo');
    a('Minutos de mute (se aplicável)', 'Mute minutes (if applicable)', 'Minutos de mute (si aplica)');
    a('Prompt extra p/ IA avaliar antes de punir (opcional — deixe em branco para punir sempre)', 'Extra prompt for the AI to evaluate before punishing (optional — leave blank to always punish)', 'Prompt extra para que la IA evalúe antes de castigar (opcional — déjalo en blanco para castigar siempre)');
    a('Instruções extras de como a IA deve analisar mensagens neste servidor...', 'Extra instructions on how the AI should analyze messages in this server...', 'Instrucciones extra sobre cómo la IA debe analizar los mensajes en este servidor...');
    a('❌ Esse canal já é uma armadilha.', '❌ That channel is already a trap.', '❌ Ese canal ya es una trampa.');

    /* ── Parcerias ── */
    a('Ativar sistema de parcerias', 'Enable partnership system', 'Activar sistema de alianzas');
    a('Canal de Parcerias', 'Partnerships Channel', 'Canal de Alianzas');
    a('Embed automática publicada quando alguém anuncia uma parceria no canal configurado.', 'Automatic embed posted when someone announces a partnership in the configured channel.', 'Embed automático publicado cuando alguien anuncia una alianza en el canal configurado.');
    a('Link de convite padrão (opcional)', 'Default invite link (optional)', 'Enlace de invitación predeterminado (opcional)');
    a('— é substituído pela mensagem que a pessoa mandou no canal. Não há outras variáveis aqui (esta embed não é por membro).', '— is replaced by the message the person sent in the channel. There are no other variables here (this embed is not per member).', '— se sustituye por el mensaje que la persona envió en el canal. No hay otras variables aquí (este embed no es por miembro).');

    /* ── YouTube ── */
    a('Notificações do YouTube', 'YouTube Notifications', 'Notificaciones de YouTube');
    a('Avisa no servidor quando o canal postar um vídeo novo. Só vídeos postados depois de definir o canal são notificados.', 'Notifies the server when the channel posts a new video. Only videos posted after the channel is set are notified.', 'Avisa en el servidor cuando el canal publique un vídeo nuevo. Solo se notifican los vídeos publicados después de definir el canal.');
    a('Canal do YouTube', 'YouTube Channel', 'Canal de YouTube');
    a('Canal de avisos (Discord)', 'Notification channel (Discord)', 'Canal de avisos (Discord)');
    a('Ativar notificações', 'Enable notifications', 'Activar notificaciones');
    a('@NomeDoCanal, link do canal (pode ter ?si=) ou ID (UC...)', '@ChannelName, channel link (may include ?si=) or ID (UC...)', '@NombreDelCanal, enlace del canal (puede tener ?si=) o ID (UC...)');

    /* ── Comandos personalizados ── */
    a('Crie comandos de', 'Create', 'Crea comandos de');
    a('prefixo', 'prefix', 'prefijo');
    a('próprios deste servidor (ex.:', 'commands exclusive to this server (e.g.:', 'propios de este servidor (ej.:');
    a('*nome', '*name', '*nombre'); a('/nome', '/name', '/nombre');
    a(', usando o prefixo configurado do bot): texto, embed e botões de link. Também é possível importar/exportar em JSON.', ', using the bot\'s configured prefix): text, embed and link buttons. You can also import/export as JSON.', ', usando el prefijo configurado del bot): texto, embed y botones de enlace. También se puede importar/exportar en JSON.');
    a('➕ Novo Comando', '➕ New Command', '➕ Nuevo Comando');
    a('Novo Comando', 'New Command', 'Nuevo Comando');
    a('Nome do comando', 'Command name', 'Nombre del comando');
    a('. Só letras, números, - e _ (sem espaços).', '. Letters, numbers, - and _ only (no spaces).', '. Solo letras, números, - y _ (sin espacios).');
    a('💾 Salvar Comando', '💾 Save Command', '💾 Guardar Comando');
    a('Nenhum comando personalizado ainda.', 'No custom commands yet.', 'Ningún comando personalizado todavía.');
    a('Importar / Exportar JSON', 'Import / Export JSON', 'Importar / Exportar JSON');
    a('Cole um JSON para preencher o formulário acima, ou gere o JSON do que está no formulário agora.', 'Paste a JSON to fill in the form above, or generate the JSON of what is currently in the form.', 'Pega un JSON para rellenar el formulario de arriba, o genera el JSON de lo que hay ahora en el formulario.');
    a('⬆️ Aplicar JSON', '⬆️ Apply JSON', '⬆️ Aplicar JSON');
    a('⬇️ Gerar JSON', '⬇️ Generate JSON', '⬇️ Generar JSON');
    a('Botões de Link (até 5)', 'Link Buttons (up to 5)', 'Botones de Enlace (hasta 5)');
    a('Label e uma URL válida (http/https) são obrigatórios.', 'Label and a valid URL (http/https) are required.', 'La etiqueta y una URL válida (http/https) son obligatorias.');

    /* ── Premium ── */
    a('Premium de Servidor', 'Server Premium', 'Premium de Servidor');
    a('Ative o Premium neste servidor usando o seu plano pessoal. Enquanto estiver ativo, o servidor ganha: até', 'Activate Premium on this server using your personal plan. While active, the server gets: up to', 'Activa el Premium en este servidor con tu plan personal. Mientras esté activo, el servidor obtiene: hasta');
    a('7 painéis de ticket', '7 ticket panels', '7 paneles de ticket');
    a('(em vez de 3),', '(instead of 3),', '(en lugar de 3),');
    a('até', 'up to', 'hasta');
    a('30 comandos personalizados', '30 custom commands', '30 comandos personalizados');
    a('(em vez de 20) e', '(instead of 20) and', '(en lugar de 20) y');
    a('15 mensagens automáticas', '15 automatic messages', '15 mensajes automáticos');
    a('(em vez de 5).', '(instead of 5).', '(en lugar de 5).');
    a('❌ Você precisa ter um plano', '❌ You need an active', '❌ Necesitas tener un plan');
    a('Premium pessoal', 'personal Premium', 'Premium personal');
    a('ativo para ativar o Premium', 'plan to activate Premium', 'activo para activar el Premium');
    a('neste servidor. Adquira o Premium no nosso servidor oficial ou use', 'on this server. Get Premium in our official server or use', 'en este servidor. Consigue el Premium en nuestro servidor oficial o usa');
    a('/vip status', '/vip status', '/vip status');
    a('no Discord para conferir seu plano.', 'on Discord to check your plan.', 'en Discord para comprobar tu plan.');
    a('Status neste servidor', 'Status on this server', 'Estado en este servidor');
    a('Seus servidores com Premium ativo', 'Your servers with active Premium', 'Tus servidores con Premium activo');
    a('💎 Ativar Premium neste servidor', '💎 Activate Premium on this server', '💎 Activar Premium en este servidor');
    a('🗑️ Remover Premium deste servidor', '🗑️ Remove Premium from this server', '🗑️ Quitar Premium de este servidor');
    a('Não foi possível ativar.', 'Could not activate.', 'No se pudo activar.');
    a('Não foi possível remover.', 'Could not remove.', 'No se pudo quitar.');
    a('Não foi possível resetar.', 'Could not reset.', 'No se pudo reiniciar.');
    p(/^Você pode ativar em mais (\d+) servidor\(es\)\.$/, 'You can activate it on $1 more server(s).', 'Puedes activarlo en $1 servidor(es) más.');
    p(/^Você atingiu o limite de (\d+) servidores com Premium ativo\. Remova o Premium de outro servidor antes de ativar aqui\.$/, 'You reached the limit of $1 servers with active Premium. Remove Premium from another server before activating it here.', 'Alcanzaste el límite de $1 servidores con Premium activo. Quita el Premium de otro servidor antes de activarlo aquí.');
    a('servidor (ID', 'server (ID', 'servidor (ID');

    /* ── Crystal Codes ── */
    a('Crystal Codes', 'Crystal Codes', 'Crystal Codes');
    a('🔑 Crystal Codes — Tokens', '🔑 Crystal Codes — Tokens', '🔑 Crystal Codes — Tokens');
    a('📁 Crystal Codes — Arquivos', '📁 Crystal Codes — Files', '📁 Crystal Codes — Archivos');
    a('Tokens da Crystal Codes', 'Crystal Codes Tokens', 'Tokens de Crystal Codes');
    a('Arquivos da Crystal Codes', 'Crystal Codes Files', 'Archivos de Crystal Codes');
    a('Execução da Crystal Codes neste servidor', 'Crystal Codes execution on this server', 'Ejecución de Crystal Codes en este servidor');
    a('Gere um token para autorizar seus scripts', 'Generate a token to authorize your scripts', 'Genera un token para autorizar tus scripts');
    a('a rodar', 'to run', 'para ejecutar');
    a('neste servidor. Guarde-o com carinho: ele só é exibido uma vez, na hora da criação.', 'on this server. Keep it safe: it is only shown once, when it is created.', 'en este servidor. Guárdalo bien: solo se muestra una vez, al crearlo.');
    a('tokens ativos por servidor. Cada token só funciona para', 'active tokens per server. Each token only works for', 'tokens activos por servidor. Cada token solo funciona para');
    a('este', 'this', 'este');
    a('Veja a', 'See the', 'Consulta la');
    a('documentação da linguagem', 'language documentation', 'documentación del lenguaje');
    a('para aprender a escrever seus próprios scripts', 'to learn how to write your own scripts', 'para aprender a escribir tus propios scripts');
    a('Gerencie os arquivos', 'Manage the files', 'Gestiona los archivos');
    a('deste servidor: faça upload de um', 'of this server: upload a', 'de este servidor: sube un');
    a('.zip', '.zip', '.zip'); a('.cc', '.cc', '.cc');
    a('com', 'with', 'con');
    a('seus scripts, baixe tudo de volta ou edite um arquivo diretamente aqui pelo navegador.', 'your scripts, download everything back or edit a file directly here in the browser.', 'tus scripts, descárgalo todo de nuevo o edita un archivo directamente aquí en el navegador.');
    a('substitui os arquivos com o mesmo nome. Apenas arquivos', 'replaces files with the same name. Only', 'reemplaza los archivos con el mismo nombre. Solo se importan los archivos');
    a('dentro do zip são importados.', 'files inside the zip are imported.', 'dentro del zip.');
    a('O upload de um', 'Uploading a', 'Subir un');
    a('Arquivos (', 'Files (', 'Archivos (');
    a('⬆️ Upload .zip', '⬆️ Upload .zip', '⬆️ Subir .zip');
    a('⬇️ Baixar .zip', '⬇️ Download .zip', '⬇️ Descargar .zip');
    a('📄 Novo arquivo', '📄 New file', '📄 Nuevo archivo');
    a('💾 Salvar arquivo', '💾 Save file', '💾 Guardar archivo');
    a('➕ Gerar token', '➕ Generate token', '➕ Generar token');
    a('Nome do novo token', 'New token name', 'Nombre del nuevo token');
    a('Tokens ativos', 'Active tokens', 'Tokens activos');
    a('Nenhum token criado ainda.', 'No tokens created yet.', 'Ningún token creado todavía.');
    a('Nenhum arquivo .cc enviado ainda.', 'No .cc files uploaded yet.', 'Ningún archivo .cc subido todavía.');
    a('✅ Copie agora — não será mostrado de novo', '✅ Copy now — it will not be shown again', '✅ Cópialo ahora — no se mostrará de nuevo');
    a('Erro ao carregar arquivos.', 'Error loading files.', 'Error al cargar los archivos.');
    a('Erro ao carregar tokens.', 'Error loading tokens.', 'Error al cargar los tokens.');
    a('🟢 Ligado — os arquivos .cc ativos deste servidor estão rodando.', '🟢 On — this server\'s active .cc files are running.', '🟢 Activado — los archivos .cc activos de este servidor se están ejecutando.');
    a('🔴 Desligado — nenhum script Crystal Codes será executado, mesmo com tokens válidos.', '🔴 Off — no Crystal Codes script will run, even with valid tokens.', '🔴 Desactivado — no se ejecutará ningún script de Crystal Codes, aunque haya tokens válidos.');
    a('ex: script-boas-vindas', 'e.g. welcome-script', 'ej: script-bienvenida');
    a('meucomando', 'mycommand', 'micomando');

    a('(em vez de 3), até', '(instead of 3), up to', '(en lugar de 3), hasta');
    a('(em vez de 20) e até', '(instead of 20) and up to', '(en lugar de 20) y hasta');
    a('ativo para ativar o Premium neste servidor. Adquira o Premium no nosso servidor oficial ou use', 'plan to activate Premium on this server. Get Premium in our official server or use', 'activo para activar el Premium en este servidor. Consigue el Premium en nuestro servidor oficial o usa');
    a('a rodar neste servidor. Guarde-o com carinho: ele só é exibido uma vez, na hora da criação. Veja a', 'to run on this server. Keep it safe: it is only shown once, when it is created. See the', 'para ejecutar en este servidor. Guárdalo bien: solo se muestra una vez, al crearlo. Consulta la');
    a('com seus scripts, baixe tudo de volta ou edite um arquivo diretamente aqui pelo navegador.', 'with your scripts, download everything back or edit a file directly here in the browser.', 'con tus scripts, descárgalo todo de nuevo o edita un archivo directamente aquí en el navegador.');
    a('Máximo de', 'Maximum of', 'Máximo de');
    a('membros', 'members', 'miembros');
    a('Nome do servidor', 'Server name', 'Nombre del servidor');
    a('ID do servidor', 'Server ID', 'ID del servidor');
    a('Quantidade de membros', 'Member count', 'Cantidad de miembros');
    a('🛡️ Verificação', '🛡️ Verification', '🛡️ Verificación');
    a('Sistema de Verificação', 'Verification System', 'Sistema de Verificación');
    a('Proteja o servidor com um captcha: o membro só recebe o cargo de verificado depois de passar no desafio. Também dá para configurar pelo Discord com', 'Protect the server with a captcha: members only get the verified role after passing the challenge. You can also configure it on Discord with', 'Protege el servidor con un captcha: el miembro solo recibe el rol de verificado tras superar el desafío. También puedes configurarlo en Discord con');
    a('/verificação painel', '/verificação painel', '/verificação painel');
    a('Ativar verificação', 'Enable verification', 'Activar verificación');
    a('Status atual:', 'Current status:', 'Estado actual:');
    a('🟢 ativado', '🟢 enabled', '🟢 activado');
    a('🔴 desativado', '🔴 disabled', '🔴 desactivado');
    a('· Verificados:', '· Verified:', '· Verificados:');
    a('Modo de verificação', 'Verification mode', 'Modo de verificación');
    a('🔘 Botão — clique + mini-captcha de emoji (menos seguro)', '🔘 Button — click + emoji mini-captcha (less secure)', '🔘 Botón — clic + mini-captcha de emoji (menos seguro)');
    a('🔤 Palavra-chave — código aleatório em imagem distorcida', '🔤 Keyword — random code in a distorted image', '🔤 Palabra clave — código aleatorio en imagen distorsionada');
    a('🔗 Aplicativo — autorizar o app da Crystal no perfil', '🔗 App — authorize the Crystal app on your profile', '🔗 Aplicación — autorizar la app de Crystal en el perfil');
    a('O membro clica em Verificar e acerta um mini-captcha de emoji. Rápido, porém menos seguro contra bots.', 'The member clicks Verify and solves an emoji mini-captcha. Fast, but less secure against bots.', 'El miembro hace clic en Verificar y resuelve un mini-captcha de emoji. Rápido, pero menos seguro contra bots.');
    a('O membro recebe uma imagem com um código de letras distorcidas e precisa digitá-lo (3 tentativas).', 'The member receives an image with a code of distorted letters and must type it (3 attempts).', 'El miembro recibe una imagen con un código de letras distorsionadas y debe escribirlo (3 intentos).');
    a('O membro autoriza o app da Crystal em api.crystalbot.xyz/verify. Registre essa URL de redirect no portal do Discord.', 'The member authorizes the Crystal app at api.crystalbot.xyz/verify. Register that redirect URL in the Discord portal.', 'El miembro autoriza la app de Crystal en api.crystalbot.xyz/verify. Registra esa URL de redirección en el portal de Discord.');
    a('Canal do painel', 'Panel channel', 'Canal del panel');
    a('Cargo dado ao se verificar', 'Role given on verification', 'Rol dado al verificarse');
    a('— Selecione um cargo —', '— Select a role —', '— Selecciona un rol —');
    a('O cargo da Crystal precisa estar', 'Crystal\'s role must be', 'El rol de Crystal debe estar');
    a('acima', 'above', 'por encima');
    a('deste cargo na lista de cargos do servidor.', 'this role in the server\'s role list.', 'de este rol en la lista de roles del servidor.');
    a('Cargo removido ao se verificar (opcional)', 'Role removed on verification (optional)', 'Rol quitado al verificarse (opcional)');
    a('Mensagem do painel', 'Panel message', 'Mensaje del panel');
    a('🎨 Editor simples', '🎨 Simple editor', '🎨 Editor simple');
    a('📥 JSON (/criar embed / container)', '📥 JSON (/criar embed / container)', '📥 JSON (/criar embed / container)');
    a('Título', 'Title', 'Título');
    a('JSON da mensagem', 'Message JSON', 'JSON del mensaje');
    a('Cole o JSON exportado do', 'Paste the JSON exported from', 'Pega el JSON exportado de');
    a('ou do', 'or from', 'o de');
    a('. O botão de verificação é adicionado automaticamente.', '. The verify button is added automatically.', '. El botón de verificación se añade automáticamente.');
    a('📤 Salvar e enviar painel', '📤 Save and send panel', '📤 Guardar y enviar panel');
    a('📨 O painel já foi enviado — enviar de novo atualiza a mensagem existente.', '📨 The panel was already sent — sending again updates the existing message.', '📨 El panel ya fue enviado — volver a enviarlo actualiza el mensaje existente.');
    a('📨 O painel ainda não foi enviado.', '📨 The panel has not been sent yet.', '📨 El panel aún no fue enviado.');
    a('✅ Painel enviado/atualizado no Discord!', '✅ Panel sent/updated on Discord!', '✅ ¡Panel enviado/actualizado en Discord!');
    a('Escolha o cargo dado ao se verificar antes de ativar.', 'Choose the role given on verification before enabling.', 'Elige el rol dado al verificarse antes de activar.');
    /* ── Mensagens de status / confirmações ── */
    a('✅ Configuração salva com sucesso!', '✅ Settings saved successfully!', '✅ ¡Configuración guardada con éxito!');
    a('✅ Configuração excluída.', '✅ Configuration deleted.', '✅ Configuración eliminada.');
    a('✅ JSON aplicado ao formulário.', '✅ JSON applied to the form.', '✅ JSON aplicado al formulario.');
    a('✅ Painel atualizado! A mensagem no Discord já foi editada.', '✅ Panel updated! The message on Discord has been edited.', '✅ ¡Panel actualizado! El mensaje en Discord ya fue editado.');
    a('❌ Erro ao abrir arquivo.', '❌ Error opening file.', '❌ Error al abrir el archivo.');
    a('❌ Falha ao carregar status.', '❌ Failed to load status.', '❌ Error al cargar el estado.');
    a('❌ Falha na requisição.', '❌ Request failed.', '❌ Falló la solicitud.');
    a('❌ Falha no upload.', '❌ Upload failed.', '❌ Falló la subida.');
    a('❌ Label é obrigatório!', '❌ Label is required!', '❌ ¡La etiqueta es obligatoria!');
    a('❌ Label e uma URL válida (http/https) são obrigatórios.', '❌ Label and a valid URL (http/https) are required.', '❌ La etiqueta y una URL válida (http/https) son obligatorias.');
    a('❌ Máximo de 25 botões atingido.', '❌ Maximum of 25 buttons reached.', '❌ Máximo de 25 botones alcanzado.');
    a('❌ Máximo de 25 opções atingido.', '❌ Maximum of 25 options reached.', '❌ Máximo de 25 opciones alcanzado.');
    a('❌ Máximo de 5 botões atingido.', '❌ Maximum of 5 buttons reached.', '❌ Máximo de 5 botones alcanzado.');
    a('❌ Nome e valor são obrigatórios!', '❌ Name and value are required!', '❌ ¡El nombre y el valor son obligatorios!');
    a('Excluir a configuração de notificações do YouTube deste servidor?', 'Delete this server\'s YouTube notification settings?', '¿Eliminar la configuración de notificaciones de YouTube de este servidor?');
    a('Apagar este painel? A mensagem também será removida do Discord.', 'Delete this panel? The message will also be removed from Discord.', '¿Eliminar este panel? El mensaje también se quitará de Discord.');
    a('Resetar o XP de TODOS os membros deste servidor? Essa ação não pode ser desfeita.', 'Reset the XP of ALL members in this server? This action cannot be undone.', '¿Reiniciar el XP de TODOS los miembros de este servidor? Esta acción no se puede deshacer.');
    a('erro', 'error', 'error');
    a('❌ Erro:', '❌ Error:', '❌ Error:');
    a('❌ JSON inválido:', '❌ Invalid JSON:', '❌ JSON no válido:');
    p(/^❌ Erro: (.*)$/, '❌ Error: $1', '❌ Error: $1');
    p(/^❌ JSON inválido: (.*)$/, '❌ Invalid JSON: $1', '❌ JSON no válido: $1');
    p(/^❌ Limite de (\d+) painéis de ticket atingido\.$/, '❌ Limit of $1 ticket panels reached.', '❌ Límite de $1 paneles de ticket alcanzado.');
    p(/^Apagar "(.*)"\? Isso não pode ser desfeito\.$/, 'Delete "$1"? This cannot be undone.', '¿Eliminar "$1"? Esto no se puede deshacer.');
    p(/^Apagar o comando \/(.*)\? Isso não pode ser desfeito\.$/, 'Delete the command /$1? This cannot be undone.', '¿Eliminar el comando /$1? Esto no se puede deshacer.');
    a('🔘 botões', '🔘 buttons', '🔘 botones');

    /* ───────── motor ───────── */
    var lang = 'pt', busy = false;
    var SKIP = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, CODE: 0, NOSCRIPT: 1 };
    function norm(t) { return t.replace(/\s+/g, ' ').trim(); }
    function lookup(core, l) {
        var i = l === 'en' ? 0 : 1, e = D[core];
        if (e) return e[i];
        for (var k = 0; k < P.length; k++) {
            var m = core.match(P[k][0]);
            if (m) return core.replace(P[k][0], P[k][i + 1]);
        }
        var v = core.match(/^(\{[^}]+\}) — (.+)$/);
        if (v && D[v[2]]) return v[1] + ' — ' + D[v[2]][i];
        return null;
    }
    function tr(core, l) { return l === 'pt' ? core : lookup(core, l); }

    function doText(n) {
        var par = n.parentNode;
        if (!par || SKIP[par.nodeName] || (par.closest && par.closest('[data-no-i18n]'))) return;
        var cur = n.data;
        if (n.__pt === undefined || cur !== n.__out) n.__pt = cur;
        var m = n.__pt.match(/^(\s*)([\s\S]*?)(\s*)$/);
        var core = norm(m[2]);
        var out = n.__pt;
        if (core) {
            var t = tr(core, lang);
            if (t !== null && t !== undefined) out = m[1] + t + m[3];
        }
        n.__out = out;
        if (out !== cur) n.data = out;
    }
    var ATTRS = ['placeholder', 'title', 'aria-label'];
    function doAttrs(el) {
        ATTRS.forEach(function (a) {
            if (!el.hasAttribute || !el.hasAttribute(a)) return;
            var k = '__pt_' + a, o = '__out_' + a, cur = el.getAttribute(a);
            if (el[k] === undefined || cur !== el[o]) el[k] = cur;
            var t = tr(norm(el[k]), lang), out = (t !== null && t !== undefined) ? t : el[k];
            el[o] = out;
            if (out !== cur) el.setAttribute(a, out);
        });
    }
    function walk(root) {
        if (!root) return;
        if (root.nodeType === 3) { doText(root); return; }
        if (root.nodeType !== 1) return;
        doAttrs(root);
        var w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, null);
        var n;
        while ((n = w.nextNode())) { if (n.nodeType === 3) doText(n); else doAttrs(n); }
    }
    function run(root) { busy = true; try { walk(root || document.body); } finally { busy = false; } }

    var obs = new MutationObserver(function (muts) {
        if (busy) return;
        busy = true;
        try {
            muts.forEach(function (m) {
                if (m.type === 'characterData') doText(m.target);
                else if (m.type === 'attributes') doAttrs(m.target);
                else m.addedNodes.forEach(walk);
            });
        } finally { busy = false; }
    });

    function setLang(l) { lang = l || 'pt'; run(); }
    function start() {
        lang = (window.crystalI18n && window.crystalI18n.get && window.crystalI18n.get()) || 'pt';
        run();
        obs.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    }
    document.addEventListener('crystal-lang', function (e) { setLang(e.detail); });
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

    // confirm()/alert() também em outros idiomas
    ['confirm', 'alert'].forEach(function (fn) {
        var orig = window[fn];
        window[fn] = function (msg) {
            var t = lang === 'pt' ? null : lookup(norm(String(msg)), lang);
            return orig.call(window, t || msg);
        };
    });
})();
