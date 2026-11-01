/*
 * Crystal — tradução da página (pt / en / es)
 *
 * Como funciona:
 *  • O texto ORIGINAL (português) fica no próprio HTML. Elementos marcados com
 *      data-i18n="chave"        → innerHTML é trocado pelo texto do idioma
 *      data-i18n-ph="chave"     → placeholder
 *      data-i18n-alt="chave"    → alt de imagem
 *      data-i18n-aria="chave"   → aria-label
 *    O português original é guardado no próprio elemento, então voltar para
 *    "Português" restaura exatamente o que veio do servidor.
 *  • Idioma escolhido fica em localStorage ("crystal-lang"). Na 1ª visita usa
 *    o idioma do navegador (pt, en ou es; qualquer outro → pt).
 *  • Para traduzir um texto novo: coloque data-i18n="algo.chave" no elemento e
 *    adicione "algo.chave" em T.en e T.es abaixo.
 */
(function () {
    'use strict';

    var LANGS = {
        pt: { name: 'Português', flag: '/static/flags/br.svg', html: 'pt-br' },
        en: { name: 'English',   flag: '/static/flags/us.svg', html: 'en' },
        es: { name: 'Español',   flag: '/static/flags/es.svg', html: 'es' }
    };

    /* ───────────────────────── DICIONÁRIOS ───────────────────────── */
    var T = { en: {}, es: {} };

    function add(key, en, es) { T.en[key] = en; T.es[key] = es; }

    /* — Navegação / rodapé — */
    add('nav.home', 'Home', 'Inicio');
    add('nav.docs', 'Documentation', 'Documentación');
    add('nav.cmds', 'Commands', 'Comandos');
    add('nav.store', 'Store', 'Tienda');
    add('nav.contact', 'Contact', 'Contacto');
    add('nav.terms', 'Terms', 'Términos');
    add('nav.privacy', 'Privacy', 'Privacidad');
    add('nav.terms_full', 'Terms of Service', 'Términos de Servicio');
    add('nav.privacy_full', 'Privacy Policy', 'Política de Privacidad');
    add('btn.add', 'Add to Discord', 'Añadir a Discord');
    add('footer.made', 'Made with <i class="fi fi-rr-heart"></i> by <strong>arc4NG3Lane</strong>', 'Hecho con <i class="fi fi-rr-heart"></i> por <strong>arc4NG3Lane</strong>');
    add('footer.copy', '&copy; 2026 Crystal — All rights reserved.', '&copy; 2026 Crystal — Todos los derechos reservados.');
    add('footer.tagline', 'The all-in-one bot for your Discord server: moderation, economy, XP, giveaways and more.', 'El bot todo en uno para tu servidor de Discord: moderación, economía, XP, sorteos y más.');
    add('footer.col.site', 'Site', 'Sitio');
    add('footer.col.docs', 'Documentation', 'Documentación');
    add('footer.col.community', 'Community', 'Comunidad');
    add('footer.col.legal', 'Legal', 'Legal');
    add('footer.features', 'Features', 'Funciones');
    add('footer.demo', 'Command examples', 'Ejemplos de comandos');
    add('footer.docs.intro', 'Getting started', 'Primeros pasos');
    add('footer.docs.economy', 'Economy', 'Economía');
    add('footer.docs.mod', 'Moderation', 'Moderación');
    add('footer.docs.xp', 'XP & levels', 'XP y niveles');
    add('footer.docs.api', 'API', 'API');
    add('footer.support', 'Support server', 'Servidor de soporte');
    add('footer.dev', 'Developer', 'Desarrollador');
    add('demo.tab.live', 'Try it yourself', 'Pruébalo tú mismo');
    add('demo.input_ph', 'Message #general-chat', 'Mensaje para #chat-general');
    add('demo.hint', 'Type a command starting with <strong>/</strong> — or send a link and watch AI moderation act.', 'Escribe un comando que empiece con <strong>/</strong> — o envía un enlace y mira actuar a la moderación por IA.');
    add('demo.live.welcome', '👋 Hi! This is a demo chat. Type <code>/help</code> to see what you can try.', '👋 ¡Hola! Este es un chat de demostración. Escribe <code>/ayuda</code> para ver qué puedes probar.');

    /* — Página inicial — */
    add('hero.badge', 'Discord bot', 'Bot para Discord');
    add('hero.title', 'Meet <span class="gradient-text">Crystal</span>', 'Conoce a <span class="gradient-text">Crystal</span>');
    add('hero.desc',
        'A complete bot focused on <strong>fun</strong>, <strong>economy</strong> and <strong>community</strong> for your Discord server.',
        'Un bot completo centrado en la <strong>diversión</strong>, la <strong>economía</strong> y la <strong>comunidad</strong> para tu servidor de Discord.');
    add('hero.features', 'See Features', 'Ver Funciones');
    add('hero.mascot_alt', 'Crystal mascot lying down with a little smile', 'Mascota de Crystal tumbada con una sonrisita');
    add('stats.users', 'Users', 'Usuarios');
    add('stats.servers', 'Servers', 'Servidores');
    add('stats.commands', 'Commands', 'Comandos');
    add('feat.badge', 'Features', 'Funciones');
    add('feat.title', 'Everything you need <span class="gradient-text">in a single bot</span>', 'Todo lo que necesitas <span class="gradient-text">en un solo bot</span>');
    add('feat.desc', 'Crystal brings together the best features to make your server unique.', 'Crystal reúne las mejores funciones para hacer único tu servidor.');
    add('feat.1.t', 'Rubis Economy', 'Economía con Rubis');
    add('feat.1.d', 'A complete system with bank, daily, work, mining and much more.', 'Un sistema completo con banco, daily, trabajo, minería y mucho más.');
    add('feat.2.t', 'Casino', 'Casino');
    add('feat.2.d', 'Bets and games of chance to keep your server buzzing.', 'Apuestas y juegos de azar para animar el servidor.');
    add('feat.3.t', 'XP System', 'Sistema de XP');
    add('feat.3.d', 'Reward your most active members with levels and automatic roles.', 'Recompensa a tus miembros más activos con niveles y roles automáticos.');
    add('feat.4.t', 'Support Tickets', 'Tickets de Soporte');
    add('feat.4.d', 'Open tickets with one click for private, organized support.', 'Abre tickets con un clic para una atención privada y organizada.');
    add('feat.5.t', 'Moderation', 'Moderación');
    add('feat.5.d', 'Complete tools to keep your server safe and organized.', 'Herramientas completas para mantener tu servidor seguro y ordenado.');
    add('feat.6.t', 'Giveaways', 'Sorteos');
    add('feat.6.d', 'Create giveaways easily and engage your community.', 'Crea sorteos fácilmente y haz participar a tu comunidad.');
    add('feat.7.t', 'Join and Leave', 'Entradas y Salidas');
    add('feat.7.d', 'Create and configure join and leave messages for your server.', 'Crea y configura los mensajes de entrada y salida de tu servidor.');
    add('feat.8.t', 'And much more!', '¡Y mucho más!');
    add('feat.8.d', 'Explore every feature of the bot and make your server 1000% better.', 'Descubre todas las funciones del bot y mejora tu servidor un 1000%.');

    add('demo.badge', 'Examples', 'Ejemplos');
    add('demo.title', 'See Crystal <span class="gradient-text">in action</span>', 'Mira a Crystal <span class="gradient-text">en acción</span>');
    add('demo.desc', 'A few example commands, exactly how they look in your server.', 'Algunos comandos de ejemplo, tal como se ven en tu servidor.');
    add('demo.tab.iamod', 'AI Moderation', 'Moderación con IA');
    add('demo.tab.slot', 'Casino', 'Casino');
    add('demo.tab.giveaway', 'Giveaways', 'Sorteos');
    add('demo.tab.translate', 'Translation', 'Traducción');
    add('demo.aria', 'Example of a conversation on Discord', 'Ejemplo de conversación en Discord');
    add('demo.time', 'today at 8:41 PM', 'hoy a las 20:41');
    add('demo.iamod.removed', '🗑️ removed by AI', '🗑️ eliminado por la IA');
    add('demo.iamod.spam', 'Free Nitro! 🎁 Join my server: discord.gg/nitro-gratis', '¡Nitro gratis! 🎁 Únete a mi servidor: discord.gg/nitro-gratis');
    add('demo.iamod.warn',
        '⚠️ <span class="dc-mention">@Visitante</span>, your message was removed by AI moderation.<br><strong>Reason:</strong> Invite promotion / spam<br><strong>Status:</strong> 1st warning — further warnings will result in a harsher punishment',
        '⚠️ <span class="dc-mention">@Visitante</span>, tu mensaje fue eliminado por la moderación de IA.<br><strong>Motivo:</strong> Promoción de invitaciones / spam<br><strong>Estado:</strong> 1.er aviso — los próximos avisos tendrán un castigo mayor');
    add('demo.iamod.log.title', '🤖 AI Moderation', '🤖 Moderación con IA');
    add('demo.iamod.log.desc',
        '<strong>User:</strong> <span class="dc-mention">@Visitante</span> (<code>482915730164</code>)<br><strong>Channel:</strong> <span class="dc-mention">#chat-geral</span><br><strong>Reason:</strong> Invite promotion / spam<br><strong>Total warnings:</strong> 1/3<br><strong>Action:</strong> muted for 60 minutes<br><strong>Removed content:</strong> Free Nitro! 🎁 Join my server: discord.gg/nitro-gratis',
        '<strong>Usuario:</strong> <span class="dc-mention">@Visitante</span> (<code>482915730164</code>)<br><strong>Canal:</strong> <span class="dc-mention">#chat-geral</span><br><strong>Motivo:</strong> Promoción de invitaciones / spam<br><strong>Avisos totales:</strong> 1/3<br><strong>Acción:</strong> silenciado durante 60 minutos<br><strong>Contenido eliminado:</strong> ¡Nitro gratis! 🎁 Únete a mi servidor: discord.gg/nitro-gratis');
    add('demo.slot.title', '🎰 Crystal Slot Machine', '🎰 Tragaperras Crystal');
    add('demo.slot.win', '🎉 <strong>JACKPOT! 3 of a kind!</strong> <strong>+3,600 💎</strong>', '🎉 <strong>¡JACKPOT! ¡3 iguales!</strong> <strong>+3,600 💎</strong>');
    add('demo.slot.foot', '2 of a kind = +900 💎 │ 3 of a kind = +3,600 💎 │ The house keeps 10%', '2 iguales = +900 💎 │ 3 iguales = +3,600 💎 │ La casa se queda el 10%');
    add('demo.giveaway.title', '🎁 100,000 💎 Rubis Giveaway', '🎁 Sorteo de 100.000 💎 Rubis');
    add('demo.giveaway.desc', 'Click the button below to enter. Good luck, everyone!', 'Haz clic en el botón de abajo para participar. ¡Mucha suerte a todos!');
    add('demo.giveaway.winners', '🏆 Winners', '🏆 Ganadores');
    add('demo.giveaway.ends', '⏰ Ends in', '⏰ Termina en');
    add('demo.giveaway.ends_v', 'in 2 hours', 'en 2 horas');
    add('demo.giveaway.channel', '📢 Channel', '📢 Canal');
    add('demo.giveaway.btn', '🎉 Join', '🎉 Participar');
    add('demo.giveaway.nina', 'I joined! I really want those rubis 🤞', '¡Ya participé! Quiero muchísimo esos rubis 🤞');
    add('demo.note',
        'Use <strong>/</strong> or the server prefix. See the full list on the <a href="/comandos" style="color:var(--purple);text-decoration:underline;">Commands</a> page.',
        'Usa <strong>/</strong> o el prefijo del servidor. Mira la lista completa en la página de <a href="/comandos" style="color:var(--purple);text-decoration:underline;">Comandos</a>.');
    add('cta.title', 'Ready to bring your server <span class="gradient-text">to life?</span>', '¿Listo para dar <span class="gradient-text">más vida</span> a tu servidor?');
    add('cta.desc', 'Add Crystal in a few clicks and start using economy, moderation, tickets and much more.', 'Añade a Crystal en pocos clics y empieza a usar economía, moderación, tickets y mucho más.');
    add('cta.mascot_alt', 'Crystal mascot', 'Mascota de Crystal');

    /* — Contato — */
    add('contact.badge', 'Support', 'Soporte');
    add('contact.title', 'Get in <span class="gradient-text">Touch</span>', 'Ponte en <span class="gradient-text">Contacto</span>');
    add('contact.desc', 'Need help or have a suggestion? Pick one of the channels below.', '¿Necesitas ayuda o quieres hacer una sugerencia? Elige uno de los canales de abajo.');
    add('contact.discord.desc', 'Join our support server for fast assistance.', 'Únete a nuestro servidor de soporte para recibir atención rápida.');
    add('contact.discord.btn', 'Open Discord', 'Abrir Discord');
    add('contact.email', 'Email', 'Correo');
    add('contact.email.desc', 'For business inquiries or formal partnerships.', 'Para asuntos comerciales o colaboraciones formales.');
    add('contact.email.btn', 'Send Email', 'Enviar correo');

    /* — Loja — */
    add('store.title', 'Rubis <span class="gradient-text">Store!</span>', '¡Tienda de <span class="gradient-text">Rubis!</span>');
    add('store.desc', 'Buy Rubis safely and easily right here in <strong>Crystal</strong>\'s Rubis shop!', 'Compra Rubis de forma segura y práctica en la tiendita de Rubis de <strong>Crystal</strong>.');
    add('store.rubis', 'Rubis', 'Rubis');
    add('store.instant', 'Instant Delivery', 'Entrega inmediata');
    add('store.ticket', 'Open Ticket', 'Abrir ticket');
    add('store.buy', 'Buy Now', 'Comprar ahora');
    add('store.note1', 'Please note that this may change over time!', '¡Ten en cuenta que esto puede cambiar con el tiempo!');
    add('store.note2', 'Besides being a safe way to buy your Rubis, it also helps keep <strong>Crystal ★</strong> online!', 'Además de ser una forma segura de comprar tus Rubis, ¡también ayuda a mantener a <strong>Crystal ★</strong> en línea!');
    add('store.note3', '<strong>If you are interested in buying, open a ticket on the server!</strong>', '<strong>Si te interesa comprar, ¡abre un ticket en el servidor!</strong>');
    add('store.prem.title', 'Become <span class="gradient-text">Premium</span>', 'Hazte <span class="gradient-text">Premium</span>');
    add('store.prem.desc', 'Help keep Crystal running and get exclusive perks!', '¡Ayuda a mantener Crystal en funcionamiento y consigue ventajas exclusivas!');
    add('store.perks', 'Perks:', 'Ventajas:');
    add('store.perk1', 'Multiplier on commands like /daily and /trabalhar', 'Multiplicador en comandos como /daily y /trabalhar');
    add('store.perk2', 'No cooldowns in general', 'Sin cooldowns en general');
    add('store.perk3', 'New commands like /weekly (a weekly daily)', 'Comandos nuevos como /weekly (un daily semanal)');
    add('store.perk4', 'A special Title here on the server', 'Un título especial en el servidor');
    add('store.perk5', 'A special role here on the server', 'Un rol especial en el servidor');
    add('store.perk6', 'And many more perks!', '¡Y muchas más ventajas!');
    add('store.cmp.feature', 'Feature', 'Recurso');
    add('store.cmp.free', 'Free', 'Gratis');
    add('store.cmp.premium', 'Premium', 'Premium');
    add('store.cmp.more', 'And many more perks!', '¡Y muchas más ventajas!');
    add('store.p.daily', 'Reward from /daily and the site', 'Recompensa del /daily y del sitio');
    add('store.p.daily.p', '+50% (x1.5)', '+50% (x1,5)');
    add('store.p.work', 'Reward from /rubis trabalhar', 'Recompensa de /rubis trabalhar');
    add('store.p.weekly', '/daily weekly (weekly reward)', '/daily weekly (recompensa semanal)');
    add('store.p.bet', 'Max casino bet', 'Apuesta máxima en el casino');
    add('store.p.cc', 'Crystal Coin buy/sell fee', 'Comisión de compra/venta en Crystal Coin');
    add('store.p.corr', 'Stock market brokerage fee', 'Corretaje en la Bolsa');
    add('store.p.corr.f', '0.5%', '0,5%');
    add('store.p.corr.p', '0.25%', '0,25%');
    add('store.p.ir', 'Stock market profit tax', 'Impuesto sobre ganancias en la Bolsa');
    add('store.p.irdiv', 'Dividend tax', 'Impuesto sobre dividendos');
    add('store.p.snip', 'Saved texts (/mensagem colar)', 'Textos guardados (/mensagem colar)');
    add('store.p.sapo', 'Exclusive VIP Frog in the /sapinho shop', 'Sapo VIP exclusivo en la tienda de /sapinho');
    add('store.p.cd', 'Cooldowns', 'Cooldowns');
    add('store.p.cd.f', 'Normal', 'Normales');
    add('store.p.cd.p', 'No cooldowns', 'Sin cooldowns');
    add('store.p.title', 'Special title in the support server', 'Título especial en el servidor de soporte');
    add('store.p.role', 'Special role in the support server', 'Rol especial en el servidor de soporte');
    add('store.s.panels', 'Ticket panels', 'Paneles de ticket');
    add('store.s.cmds', 'Custom commands', 'Comandos personalizados');
    add('store.s.auto', 'Automatic messages', 'Mensajes automáticos');
    add('store.s.bkp', 'Server backups', 'Copias de seguridad del servidor');
    add('store.s.ia', '/ia criar — private AI channel', '/ia criar — canal privado con la IA');
    add('store.s.iamod', '/iamod verificar — AI message analysis', '/iamod verificar — análisis de mensajes con IA');
    add('store.s.scr', '/servidor criar — AI server setup', '/servidor criar — estructura del servidor con IA');
    add('store.cmp.personal', '💎 Personal Premium', '💎 Premium Personal');
    add('store.cmp.personal.d', 'Applies to your account, on any server.', 'Vale para tu cuenta, en cualquier servidor.');
    add('store.cmp.server', '🏠 Server Premium', '🏠 Premium de Servidor');
    add('store.cmp.server.d', 'Activate it on up to 3 servers using your Personal Premium (<code>/vip servidor ativar</code> or the Dashboard\'s Premium tab). Limits apply to every member of the server.', 'Actívalo en hasta 3 servidores con tu Premium Personal (<code>/vip servidor ativar</code> o la pestaña Premium del Dashboard). Los límites valen para todos los miembros del servidor.');
    add('store.perks_note', 'That\'s it for now! But there may be changes in the future.', '¡Por ahora es todo! Pero puede haber cambios en el futuro.');
    add('store.perks_cta', 'So don\'t waste time! Get your plan now!', '¡Así que no pierdas tiempo! ¡Compra tu plan ahora!');
    add('store.prices', 'Price List:', 'Lista de precios:');
    add('store.weekly', 'Weekly Plan', 'Plan semanal');
    add('store.weekly.d', '7 Days of Perks', '7 días de ventajas');
    add('store.monthly', 'Monthly Plan', 'Plan mensual');
    add('store.monthly.d', '30 Days of Perks', '30 días de ventajas');

    /* — Comandos (parte estática) — */
    add('cmds.badge', 'Full Reference', 'Referencia completa');
    add('cmds.title', 'All <span class="gradient-text">Commands</span>', 'Todos los <span class="gradient-text">Comandos</span>');
    add('cmds.desc',
        'Explore all of Crystal\'s commands, organized by category.<br>Use <strong>/</strong> or the prefix <strong>*</strong> to run any command.',
        'Explora todos los comandos de Crystal, organizados por categoría.<br>Usa <strong>/</strong> o el prefijo <strong>*</strong> para ejecutar cualquier comando.');
    add('cmds.legend.premium', 'Exclusive to subscribers', 'Exclusivo para suscriptores');
    add('cmds.legend.admin', 'Requires Admin permission', 'Requiere permiso de administrador');
    add('cmds.search', 'Search commands by name or description...', 'Buscar comandos por nombre o descripción...');
    add('cmds.all', 'All', 'Todos');
    add('cmds.empty', 'No commands found for this search.', 'No se encontraron comandos para esta búsqueda.');
    add('cmds.usage', 'Usage', 'Uso');

    /* — Páginas legais — */
    add('legal.badge', 'Legal', 'Legal');
    add('termos.h1', 'Terms of <span class="gradient-text">Service</span>', 'Términos de <span class="gradient-text">Servicio</span>');
    add('privacidade.h1', 'Privacy <span class="gradient-text">Policy</span>', 'Política de <span class="gradient-text">Privacidad</span>');

    T.en['termos.body'] = `
            <ol>
                <li><strong>Real-World Trading:</strong> Selling Rubis or trading items for real-world monetary value is prohibited.</li>
                <li><strong>Multiple Accounts:</strong> Using two or more accounts to gain advantages (Daily/Work) is prohibited.</li>
                <li><strong>Exploits:</strong> Abusing bot bugs for personal gain is prohibited! Report them to the team.</li>
                <li><strong>Punishments:</strong> Evading or circumventing applied punishments is prohibited.</li>
                <li><strong>Attacks:</strong> Attempts to attack, harm or take down Crystal result in an immediate ban.</li>
                <li><strong>Plagiarism:</strong> Copying Crystal in full is prohibited. Inspiration is allowed; copying is not.</li>
                <li><strong>Accomplices:</strong> Covering for ban evasion or failing to report violations results in a joint ban.</li>
                <li><strong>Impersonation:</strong> Pretending to be the team or Crystal, or spreading fake news, is prohibited.</li>
                <li><strong>Harassment:</strong> Pestering the team to unban other people will result in punishment.</li>
            </ol>
        `;
    T.es['termos.body'] = `
            <ol>
                <li><strong>Comercio real:</strong> Está prohibido vender Rubis o intercambiar objetos por dinero real.</li>
                <li><strong>Multicuentas:</strong> Está prohibido usar dos o más cuentas para obtener ventajas (Daily/Trabajar).</li>
                <li><strong>Abusos:</strong> ¡Está prohibido aprovechar errores del bot en beneficio propio! Repórtalos al equipo.</li>
                <li><strong>Sanciones:</strong> Está prohibido evadir o eludir las sanciones aplicadas.</li>
                <li><strong>Ataques:</strong> Los intentos de atacar, perjudicar o tumbar a Crystal se castigan con un baneo inmediato.</li>
                <li><strong>Plagio:</strong> Está prohibido copiar Crystal por completo. Inspirarse está permitido; copiar, no.</li>
                <li><strong>Cómplices:</strong> Encubrir la evasión de un baneo o no denunciar infracciones conlleva un baneo conjunto.</li>
                <li><strong>Suplantación de identidad:</strong> Está prohibido hacerse pasar por el equipo o por Crystal, o difundir noticias falsas.</li>
                <li><strong>Acoso:</strong> Insistir al equipo para que desbanee a terceros será sancionado.</li>
            </ol>
        `;

    T.en['privacidade.body'] = `
            <p><strong>Last updated:</strong> July 12, 2026</p>

            <h3>1. Introduction</h3>
            <p>Crystal Bot ("we", "our" or "Crystal") takes the privacy of our users very seriously. This Privacy Policy explains how we collect, use, disclose and protect your information when you use our Discord bot and website.</p>

            <h3>2. Discord User Data Collected</h3>
            <ul>
                <li><strong>User ID:</strong> Unique Discord identifier used to track user data</li>
                <li><strong>Username:</strong> Your Discord username</li>
                <li><strong>User Avatar:</strong> URL of your Discord profile picture</li>
                <li><strong>Display Name:</strong> Name shown in rankings and bot interactions</li>
                <li><strong>Discriminator:</strong> Discord numeric tag (legacy field)</li>
            </ul>

            <h3>3. Economy System - Data Collected</h3>
            <ul>
                <li><strong>Wallet Balance:</strong> Amount of Rubis (virtual currency) you own</li>
                <li><strong>Bank Balance:</strong> Rubis stored safely in the bot's bank</li>
                <li><strong>Transaction History:</strong> Payments between users, mining and transfers</li>
                <li><strong>Date/Time of Last Daily Claim (Last Daily):</strong> When you last claimed your daily</li>
                <li><strong>Daily Streak:</strong> Count of consecutive daily claims</li>
                <li><strong>Date/Time of Last Work:</strong> When you last worked/mined</li>
                <li><strong>Date/Time of Last Weekly Reward:</strong> Last claim of the weekly prize (Premium)</li>
                <li><strong>IP Logs:</strong> Your IP address is recorded when you claim your daily via the website, to detect and prevent the use of alternate accounts (multi-accounting)</li>
                <li><strong>Access Timestamps:</strong> Date and time of each access to the economy system</li>
            </ul>

            <h3>4. XP (Experience) System - Data Collected</h3>
            <ul>
                <li><strong>User ID:</strong> Your unique identifier</li>
                <li><strong>Server ID:</strong> Identifier of the Discord server you are in</li>
                <li><strong>Total XP:</strong> Experience points accumulated on the server</li>
                <li><strong>Calculated Level:</strong> Your level derived from total XP (1 level = 1000 XP)</li>
                <li><strong>XP Gain History:</strong> Record of points earned from messages on the server</li>
            </ul>

            <h3>5. Discord OAuth2 Authentication System</h3>
            <ul>
                <li><strong>Access Token:</strong> Authentication token stored in session to sign you in to the dashboard</li>
                <li><strong>List of Managed Servers:</strong> Servers where you have administrator permissions</li>
                <li><strong>User Permissions:</strong> Your permissions in each server (required for dashboard access)</li>
                <li><strong>Server ID (Guild ID):</strong> Identifiers of the servers you manage</li>
            </ul>

            <h3>6. Server Settings - Data Collected</h3>
            <ul>
                <li><strong>Server ID (Guild ID):</strong> Unique identifier of the Discord server</li>
                <li><strong>Custom Prefix:</strong> Custom prefix set by administrators</li>
                <li><strong>Configured Channels:</strong> IDs of log, welcome, leave, XP channels, etc.</li>
                <li><strong>Custom Messages:</strong> Welcome, leave and level-up announcement messages</li>
                <li><strong>Custom Embeds:</strong> Message appearance settings (colors, images, footers)</li>
                <li><strong>Level Roles:</strong> Roles automatically assigned when reaching certain levels</li>
                <li><strong>Reaction Roles:</strong> Roles automatically given through reactions to messages</li>
                <li><strong>Auto Role:</strong> Role automatically given to new members</li>
                <li><strong>Ticket Settings:</strong> Channels, staff roles and ticket panel types</li>
            </ul>

            <h3>7. Moderation System - Data Collected</h3>
            <ul>
                <li><strong>Banned User IDs:</strong> Identifiers of accounts banned from the bot</li>
                <li><strong>Warnings/Warns:</strong> Warning history (user, server, reason, date)</li>
                <li><strong>Moderation Logs:</strong> Moderation actions taken (kicks, bans, mutes)</li>
                <li><strong>AI Moderation Data:</strong> AI-assisted moderation settings, AI warns and traps</li>
            </ul>

            <h3>8. Bingo System - Data Collected</h3>
            <ul>
                <li><strong>Server and Channel ID:</strong> Where the game is taking place</li>
                <li><strong>Host ID:</strong> Who started the game</li>
                <li><strong>Player IDs:</strong> Game participants</li>
                <li><strong>Drawn Numbers:</strong> Which numbers were called</li>
                <li><strong>Winners:</strong> Users who won the match</li>
            </ul>

            <h3>9. Transaction and Event Data</h3>
            <ul>
                <li><strong>Payment History:</strong> Who paid, how much, and to whom</li>
                <li><strong>Mining History:</strong> Date, time and amount of Rubis mined</li>
                <li><strong>Daily Claim History:</strong> Date, time, amount and streak when claimed</li>
                <li><strong>Casino Transactions:</strong> Bets placed and results</li>
            </ul>

            <h3>10. Profile and Relationship Data</h3>
            <ul>
                <li><strong>Titles Acquired:</strong> Special titles purchased or unlocked</li>
                <li><strong>Marriage Data:</strong> Virtual relationships between users (virtual couple)</li>
                <li><strong>Premium Status:</strong> Whether your account has premium status (Premium User)</li>
            </ul>

            <h3>11. IP Address and Security</h3>
            <ul>
                <li><strong>IP Address:</strong> Your IP is collected when you use the daily claim feature via the website</li>
                <li><strong>Purpose:</strong> Detect and prevent the use of multiple accounts (multi-accounting) and abuse</li>
                <li><strong>Storage:</strong> IPs are stored in logs with an access timestamp</li>
                <li><strong>Cloudflare Turnstile Verification:</strong> CAPTCHA verified through Cloudflare for anti-bot security</li>
            </ul>

            <h3>12. System and Session Data</h3>
            <ul>
                <li><strong>Flask Session Cookie:</strong> Keeps you signed in on the website</li>
                <li><strong>Captcha Verification Token:</strong> Temporary token for Turnstile validation</li>
                <li><strong>Request History:</strong> Logs of requests made to the server (for debugging and security purposes)</li>
            </ul>

            <h3>13. How We Use Your Data</h3>
            <p>We collect and use your data for the following purposes:</p>
            <ul>
                <li><i class="fi fi-rr-check"></i> Provide gamification features (XP, economy, rankings)</li>
                <li><i class="fi fi-rr-check"></i> Maintain and improve Crystal Bot's services</li>
                <li><i class="fi fi-rr-check"></i> Prevent fraud, abuse and the use of alternate accounts (multi-accounting)</li>
                <li><i class="fi fi-rr-check"></i> Personalize your experience in the bot and dashboard</li>
                <li><i class="fi fi-rr-check"></i> Store your settings and preferences</li>
                <li><i class="fi fi-rr-check"></i> Carry out server moderation and maintenance</li>
                <li><i class="fi fi-rr-check"></i> Generate global/local rankings and leaderboards</li>
                <li><i class="fi fi-rr-check"></i> Usage analysis to improve the bot</li>
                <li><i class="fi fi-rr-check"></i> Security and protection against attacks</li>
            </ul>

            <h3>14. Sharing Data with Third Parties</h3>
            <ul>
                <li><strong>Discord API:</strong> Your data is shared with Discord via OAuth2 for authentication</li>
                <li><strong>Cloudflare Turnstile:</strong> The CAPTCHA token is sent to Cloudflare for security verification</li>
                <li><strong>MongoDB (Database):</strong> All data is stored in MongoDB for persistence</li>
                <li><strong>We do not sell data:</strong> We never sell, rent or share your personal data with third parties for commercial purposes</li>
            </ul>

            <h3>15. Data Retention</h3>
            <ul>
                <li><strong>Economy and XP Data:</strong> Kept indefinitely while your account exists</li>
                <li><strong>IP Logs:</strong> Kept with each daily claim (no specific retention limit)</li>
                <li><strong>Transaction History:</strong> Kept indefinitely for reference</li>
                <li><strong>Moderation Data:</strong> Retained as long as needed to maintain order</li>
                <li><strong>Sessions (Cookies):</strong> Expire according to the Flask configuration (default: 24-31 days)</li>
                <li><strong>Account Deletion:</strong> You can request deletion of your data by contacting the team</li>
            </ul>

            <h3>16. Data Security</h3>
            <ul>
                <li><i class="fi fi-rr-check"></i> Your data is protected in a secure MongoDB database</li>
                <li><i class="fi fi-rr-check"></i> Connections are made over HTTPS/SSL whenever possible</li>
                <li><i class="fi fi-rr-check"></i> Authentication tokens are protected and not exposed</li>
                <li><i class="fi fi-rr-check"></i> Only team members have access to the database</li>
                <li><i class="fi fi-rr-check"></i> Passwords are never stored (we use Discord OAuth2)</li>
            </ul>

            <h3>17. Anti-Alt Detection (Multi-Account Prevention)</h3>
            <p>To ensure the integrity of the daily system and prevent abuse:</p>
            <ul>
                <li>Your IP address is recorded when you claim your daily via the website</li>
                <li>Multiple accounts from the same IP may be detected and punished with a ban</li>
                <li>This system exists to protect the bot's economy and keep things fair for everyone</li>
            </ul>

            <h3>18. Your Rights</h3>
            <p>You have the right to:</p>
            <ul>
                <li><i class="fi fi-rr-list-check"></i> Access the personal data Crystal has collected about you</li>
                <li><i class="fi fi-rr-edit"></i> Request correction of incorrect data</li>
                <li><i class="fi fi-rr-trash"></i> Request deletion of your data (right to be forgotten)</li>
                <li><i class="fi fi-rr-download"></i> Receive your data in a portable format</li>
                <li><i class="fi fi-rr-bell-slash"></i> Opt out of notifications (such as disabling daily notifications)</li>
            </ul>
            <p>To exercise any of these rights, contact us through the support server on Discord.</p>

            <h3>19. Changes to this Policy</h3>
            <p>We reserve the right to change this Privacy Policy at any time. Significant changes will be announced through the Discord support server. Your continued use of the bot after changes constitutes your acceptance of the new terms.</p>

            <h3>20. Contact</h3>
            <p>If you have questions about this Privacy Policy or how we handle your data, contact us:</p>
            <ul>
                <li><i class="fi fi-rr-envelope"></i> Email: <a href="mailto:crystal.arcane.angelo@gmail.com">admin@crystalbot.xyz</a></li>
                <li><i class="fi fi-rr-link"></i> Discord: Visit our <a href="https://discord.gg/jDnAzZhtDx">official support server</a></li>
                <li><i class="fi fi-rr-globe"></i> Website: <a href="https://site.crystalbot.xyz" target="_blank">https://site.crystalbot.xyz</a></li>
            </ul>

            <h3>21. Legal Compliance</h3>
            <p>This Privacy Policy complies with:</p>
            <ul>
                <li><i class="fi fi-rr-check"></i> General Data Protection Law (LGPD) - Brazil</li>
                <li><i class="fi fi-rr-check"></i> Discord Terms of Service</li>
                <li><i class="fi fi-rr-check"></i> International privacy best practices</li>
            </ul>

            <p style="margin-top: 30px; font-style: italic; color: var(--text-muted);">
                <strong>By using Crystal Bot, you agree to the terms of this Privacy Policy.</strong><br>
                Last updated: July 12, 2026
            </p>
        `;

    T.es['privacidade.body'] = `
            <p><strong>Última actualización:</strong> 12 de julio de 2026</p>

            <h3>1. Introducción</h3>
            <p>Crystal Bot ("nosotros", "nuestro" o "Crystal") se toma muy en serio la privacidad de sus usuarios. Esta Política de Privacidad explica cómo recopilamos, usamos, divulgamos y protegemos tu información cuando usas nuestro bot de Discord y nuestro sitio web.</p>

            <h3>2. Datos de usuarios de Discord recopilados</h3>
            <ul>
                <li><strong>ID de usuario:</strong> Identificador único de Discord para el seguimiento de los datos del usuario</li>
                <li><strong>Nombre de usuario (Username):</strong> Tu nombre de usuario en Discord</li>
                <li><strong>Avatar del usuario:</strong> URL de tu foto de perfil de Discord</li>
                <li><strong>Nombre para mostrar (Display Name):</strong> Nombre que aparece en los rankings y en las interacciones del bot</li>
                <li><strong>Discriminador:</strong> Etiqueta numérica de Discord (campo heredado)</li>
            </ul>

            <h3>3. Sistema de economía - Datos recopilados</h3>
            <ul>
                <li><strong>Saldo en cartera:</strong> Cantidad de Rubis (moneda virtual) que posees</li>
                <li><strong>Saldo en banco:</strong> Rubis guardados de forma segura en el banco del bot</li>
                <li><strong>Historial de transacciones:</strong> Pagos entre usuarios, minería y transferencias</li>
                <li><strong>Fecha/hora del último daily (Last Daily):</strong> Cuándo reclamaste tu daily por última vez</li>
                <li><strong>Racha de daily:</strong> Recuento de días consecutivos de reclamo del daily</li>
                <li><strong>Fecha/hora del último trabajo:</strong> Cuándo trabajaste/minaste por última vez</li>
                <li><strong>Fecha/hora de la última recompensa semanal:</strong> Último reclamo del premio semanal (Premium)</li>
                <li><strong>Registros de IP:</strong> Tu dirección IP se registra cuando reclamas el daily desde la web, para detectar y prevenir el uso de cuentas alternativas (multicuentas)</li>
                <li><strong>Marcas de tiempo de acceso:</strong> Fecha y hora de cada acceso al sistema de economía</li>
            </ul>

            <h3>4. Sistema de XP (experiencia) - Datos recopilados</h3>
            <ul>
                <li><strong>ID de usuario:</strong> Tu identificador único</li>
                <li><strong>ID del servidor:</strong> Identificador del servidor de Discord en el que estás</li>
                <li><strong>XP total:</strong> Puntos de experiencia acumulados en el servidor</li>
                <li><strong>Nivel calculado:</strong> Tu nivel derivado del XP total (1 nivel = 1000 XP)</li>
                <li><strong>Historial de ganancia de XP:</strong> Registro de puntos obtenidos por mensajes en el servidor</li>
            </ul>

            <h3>5. Sistema de autenticación OAuth2 de Discord</h3>
            <ul>
                <li><strong>Access Token:</strong> Token de autenticación almacenado en la sesión para identificarte en el panel</li>
                <li><strong>Lista de servidores administrados:</strong> Servidores en los que tienes permisos de administrador</li>
                <li><strong>Permisos del usuario:</strong> Tus permisos en cada servidor (necesarios para acceder al panel)</li>
                <li><strong>ID del servidor (Guild ID):</strong> Identificadores de los servidores que administras</li>
            </ul>

            <h3>6. Configuración de servidores - Datos recopilados</h3>
            <ul>
                <li><strong>ID del servidor (Guild ID):</strong> Identificador único del servidor de Discord</li>
                <li><strong>Prefijo personalizado:</strong> Prefijo personalizado definido por los administradores</li>
                <li><strong>Canales configurados:</strong> IDs de canales de registros, bienvenida, salida, XP, etc.</li>
                <li><strong>Mensajes personalizados:</strong> Mensajes de bienvenida, salida y anuncios de subida de nivel</li>
                <li><strong>Embeds personalizados:</strong> Ajustes de apariencia de los mensajes (colores, imágenes, pies de página)</li>
                <li><strong>Roles de nivel:</strong> Roles asignados automáticamente al alcanzar ciertos niveles</li>
                <li><strong>Roles por reacción:</strong> Roles otorgados automáticamente mediante reacciones a mensajes</li>
                <li><strong>Rol automático (Auto Role):</strong> Rol otorgado automáticamente a los nuevos miembros</li>
                <li><strong>Configuración de tickets:</strong> Canales, roles del staff y tipos de panel de tickets</li>
            </ul>

            <h3>7. Sistema de moderación - Datos recopilados</h3>
            <ul>
                <li><strong>IDs de usuarios baneados:</strong> Identificadores de cuentas baneadas del bot</li>
                <li><strong>Avisos/Warns:</strong> Historial de advertencias (usuario, servidor, motivo, fecha)</li>
                <li><strong>Registros de moderación:</strong> Acciones de moderación realizadas (kicks, bans, mutes)</li>
                <li><strong>Datos de moderación por IA:</strong> Ajustes de la moderación asistida por IA, warns de la IA y trampas (traps)</li>
            </ul>

            <h3>8. Sistema de bingo - Datos recopilados</h3>
            <ul>
                <li><strong>ID del servidor y del canal:</strong> Lugar donde se desarrolla el juego</li>
                <li><strong>ID del anfitrión:</strong> Quién inició el juego</li>
                <li><strong>IDs de los jugadores:</strong> Participantes del juego</li>
                <li><strong>Números sorteados:</strong> Qué números fueron cantados</li>
                <li><strong>Ganadores:</strong> Usuarios que ganaron la partida</li>
            </ul>

            <h3>9. Datos de transacciones y eventos</h3>
            <ul>
                <li><strong>Historial de pagos:</strong> Quién pagó, cuánto pagó y a quién</li>
                <li><strong>Historial de minería:</strong> Fecha, hora y cantidad de Rubis minados</li>
                <li><strong>Historial de reclamos del daily:</strong> Fecha, hora, cantidad y racha al reclamar</li>
                <li><strong>Transacciones en el casino:</strong> Apuestas realizadas y resultados</li>
            </ul>

            <h3>10. Datos de perfil y relaciones</h3>
            <ul>
                <li><strong>Títulos adquiridos:</strong> Títulos especiales comprados o desbloqueados</li>
                <li><strong>Datos de matrimonio:</strong> Relaciones virtuales entre usuarios (pareja virtual)</li>
                <li><strong>Estado Premium:</strong> Si tu cuenta tiene estado premium (Premium User)</li>
            </ul>

            <h3>11. Dirección IP y seguridad</h3>
            <ul>
                <li><strong>Dirección IP:</strong> Tu IP se recopila cuando usas la función de reclamar el daily desde la web</li>
                <li><strong>Finalidad:</strong> Detectar y prevenir el uso de múltiples cuentas (multicuentas) y abusos</li>
                <li><strong>Almacenamiento:</strong> Las IP se almacenan en registros con la marca de tiempo del acceso</li>
                <li><strong>Verificación Cloudflare Turnstile:</strong> CAPTCHA verificado mediante Cloudflare para la seguridad anti-bots</li>
            </ul>

            <h3>12. Datos de sistema y sesión</h3>
            <ul>
                <li><strong>Cookie de sesión de Flask:</strong> Te mantiene autenticado en el sitio web</li>
                <li><strong>Token de verificación del captcha:</strong> Token temporal para la validación de Turnstile</li>
                <li><strong>Historial de solicitudes:</strong> Registros de las solicitudes hechas al servidor (con fines de depuración y seguridad)</li>
            </ul>

            <h3>13. Cómo usamos tus datos</h3>
            <p>Recopilamos y usamos tus datos para los siguientes fines:</p>
            <ul>
                <li><i class="fi fi-rr-check"></i> Ofrecer funciones de gamificación (XP, economía, rankings)</li>
                <li><i class="fi fi-rr-check"></i> Mantener y mejorar los servicios de Crystal Bot</li>
                <li><i class="fi fi-rr-check"></i> Prevenir fraudes, abusos y el uso de cuentas alternativas (multicuentas)</li>
                <li><i class="fi fi-rr-check"></i> Personalizar tu experiencia en el bot y en el panel</li>
                <li><i class="fi fi-rr-check"></i> Almacenar tus ajustes y preferencias</li>
                <li><i class="fi fi-rr-check"></i> Llevar a cabo la moderación y el mantenimiento del servidor</li>
                <li><i class="fi fi-rr-check"></i> Generar rankings y tablas de clasificación globales/locales</li>
                <li><i class="fi fi-rr-check"></i> Análisis de uso para mejorar el bot</li>
                <li><i class="fi fi-rr-check"></i> Seguridad y protección contra ataques</li>
            </ul>

            <h3>14. Compartición de datos con terceros</h3>
            <ul>
                <li><strong>API de Discord:</strong> Tus datos se comparten con Discord mediante OAuth2 para la autenticación</li>
                <li><strong>Cloudflare Turnstile:</strong> El token del CAPTCHA se envía a Cloudflare para la verificación de seguridad</li>
                <li><strong>MongoDB (base de datos):</strong> Todos los datos se almacenan en MongoDB para su persistencia</li>
                <li><strong>No vendemos datos:</strong> Nunca vendemos, alquilamos ni compartimos tus datos personales con terceros con fines comerciales</li>
            </ul>

            <h3>15. Conservación de datos</h3>
            <ul>
                <li><strong>Datos de economía y XP:</strong> Se conservan indefinidamente mientras exista tu cuenta</li>
                <li><strong>Registros de IP:</strong> Se conservan con cada reclamo del daily (sin un límite de conservación específico)</li>
                <li><strong>Historial de transacciones:</strong> Se conserva indefinidamente como referencia</li>
                <li><strong>Datos de moderación:</strong> Se conservan mientras sea necesario para mantener el orden</li>
                <li><strong>Sesiones (cookies):</strong> Caducan según la configuración de Flask (por defecto: 24-31 días)</li>
                <li><strong>Eliminación de la cuenta:</strong> Puedes solicitar la eliminación de tus datos poniéndote en contacto con el equipo</li>
            </ul>

            <h3>16. Seguridad de los datos</h3>
            <ul>
                <li><i class="fi fi-rr-check"></i> Tus datos están protegidos en una base de datos MongoDB segura</li>
                <li><i class="fi fi-rr-check"></i> Las conexiones se realizan mediante HTTPS/SSL siempre que es posible</li>
                <li><i class="fi fi-rr-check"></i> Los tokens de autenticación están protegidos y no se exponen</li>
                <li><i class="fi fi-rr-check"></i> Solo los miembros del equipo tienen acceso a la base de datos</li>
                <li><i class="fi fi-rr-check"></i> Las contraseñas nunca se almacenan (usamos OAuth2 de Discord)</li>
            </ul>

            <h3>17. Detección de cuentas alternativas (prevención de multicuentas)</h3>
            <p>Para garantizar la integridad del sistema de daily y prevenir abusos:</p>
            <ul>
                <li>Tu dirección IP se registra cuando reclamas el daily desde la web</li>
                <li>Las múltiples cuentas desde la misma IP pueden ser detectadas y sancionadas con un baneo</li>
                <li>Este sistema existe para proteger la economía del bot y mantener la justicia para todos</li>
            </ul>

            <h3>18. Tus derechos</h3>
            <p>Tienes derecho a:</p>
            <ul>
                <li><i class="fi fi-rr-list-check"></i> Acceder a los datos personales que Crystal ha recopilado sobre ti</li>
                <li><i class="fi fi-rr-edit"></i> Solicitar la corrección de datos incorrectos</li>
                <li><i class="fi fi-rr-trash"></i> Solicitar la eliminación de tus datos (derecho al olvido)</li>
                <li><i class="fi fi-rr-download"></i> Recibir tus datos en un formato portable</li>
                <li><i class="fi fi-rr-bell-slash"></i> Optar por no recibir notificaciones (como desactivar las notificaciones del daily)</li>
            </ul>
            <p>Para ejercer cualquiera de estos derechos, ponte en contacto con nosotros a través del servidor de soporte en Discord.</p>

            <h3>19. Cambios en esta política</h3>
            <p>Nos reservamos el derecho de modificar esta Política de Privacidad en cualquier momento. Los cambios significativos se comunicarán a través del servidor de soporte de Discord. Tu uso continuado del bot después de los cambios constituye tu aceptación de los nuevos términos.</p>

            <h3>20. Contacto</h3>
            <p>Si tienes dudas sobre esta Política de Privacidad o sobre cómo tratamos tus datos, ponte en contacto con nosotros:</p>
            <ul>
                <li><i class="fi fi-rr-envelope"></i> Correo: <a href="mailto:crystal.arcane.angelo@gmail.com">admin@crystalbot.xyz</a></li>
                <li><i class="fi fi-rr-link"></i> Discord: Visita nuestro <a href="https://discord.gg/jDnAzZhtDx">servidor de soporte oficial</a></li>
                <li><i class="fi fi-rr-globe"></i> Sitio web: <a href="https://site.crystalbot.xyz" target="_blank">https://site.crystalbot.xyz</a></li>
            </ul>

            <h3>21. Cumplimiento de la ley</h3>
            <p>Esta Política de Privacidad cumple con:</p>
            <ul>
                <li><i class="fi fi-rr-check"></i> Ley General de Protección de Datos (LGPD) - Brasil</li>
                <li><i class="fi fi-rr-check"></i> Términos de Servicio de Discord</li>
                <li><i class="fi fi-rr-check"></i> Buenas prácticas internacionales de privacidad</li>
            </ul>

            <p style="margin-top: 30px; font-style: italic; color: var(--text-muted);">
                <strong>Al usar Crystal Bot, aceptas los términos de esta Política de Privacidad.</strong><br>
                Última actualización: 12 de julio de 2026
            </p>
        `;

    /* — Títulos das abas (parte antes de " | ") — */
    var TITLES = {
        en: { 'Crystal Bot': 'Crystal Bot', 'Contato': 'Contact', 'Loja': 'Store', 'Termos de Uso': 'Terms of Service', 'Política de Privacidade': 'Privacy Policy', 'Comandos': 'Commands' },
        es: { 'Crystal Bot': 'Crystal Bot', 'Contato': 'Contacto', 'Loja': 'Tienda', 'Termos de Uso': 'Términos de Servicio', 'Política de Privacidade': 'Política de Privacidad', 'Comandos': 'Comandos' }
    };

    /* ───────────────────────── MOTOR ───────────────────────── */
    var STORAGE_KEY = 'crystal-lang';
    var ATTRS = [
        ['data-i18n', 'i18n', function (el, v) { el.innerHTML = v; }, function (el) { return el.innerHTML; }],
        ['data-i18n-ph', 'i18nPh', function (el, v) { el.setAttribute('placeholder', v); }, function (el) { return el.getAttribute('placeholder') || ''; }],
        ['data-i18n-alt', 'i18nAlt', function (el, v) { el.setAttribute('alt', v); }, function (el) { return el.getAttribute('alt') || ''; }],
        ['data-i18n-aria', 'i18nAria', function (el, v) { el.setAttribute('aria-label', v); }, function (el) { return el.getAttribute('aria-label') || ''; }]
    ];

    function stored() {
        try { var v = localStorage.getItem(STORAGE_KEY); return LANGS[v] ? v : null; } catch (e) { return null; }
    }
    function detect() {
        var s = stored();
        if (s) return s;
        var n = ((navigator.languages && navigator.languages[0]) || navigator.language || 'pt').toLowerCase();
        if (n.indexOf('en') === 0) return 'en';
        if (n.indexOf('es') === 0) return 'es';
        return 'pt';
    }

    var originalTitle = document.title;
    var current = 'pt';

    function apply(lang) {
        current = lang;
        document.documentElement.setAttribute('lang', LANGS[lang].html);
        try { document.dispatchEvent(new CustomEvent('crystal-lang', { detail: lang })); } catch (e) {}

        ATTRS.forEach(function (a) {
            var attr = a[0], key = a[1], set = a[2], get = a[3];
            document.querySelectorAll('[' + attr + ']').forEach(function (el) {
                if (!(('pt_' + key) in el)) el['pt_' + key] = get(el);       // guarda o original em português
                if (lang === 'pt') { set(el, el['pt_' + key]); return; }
                var v = T[lang][el.getAttribute(attr)];
                set(el, v !== undefined ? v : el['pt_' + key]);              // sem tradução → mantém português
            });
        });

        // título da aba: "Pagina | Crystal Bot"
        if (lang === 'pt') {
            document.title = originalTitle;
        } else {
            var parts = originalTitle.split(' | ');
            var map = TITLES[lang];
            document.title = parts.map(function (p) { return map[p] || p; }).join(' | ');
        }

        // botão de bandeira
        var flag = document.getElementById('langFlag');
        if (flag) { flag.src = LANGS[lang].flag; flag.alt = LANGS[lang].name; }
        var toggle = document.getElementById('langToggle');
        if (toggle) toggle.setAttribute('title', LANGS[lang].name);
        document.querySelectorAll('#langMenu [data-lang]').forEach(function (b) {
            b.classList.toggle('active', b.getAttribute('data-lang') === lang);
        });
    }

    function setLang(lang) {
        if (!LANGS[lang]) return;
        try { localStorage.setItem(STORAGE_KEY, lang); } catch (e) {}
        apply(lang);
    }

    // menu (abre/fecha)
    var wrap = document.getElementById('langWrap');
    var toggle = document.getElementById('langToggle');
    var menu = document.getElementById('langMenu');
    function closeMenu() {
        if (!menu) return;
        menu.classList.remove('open');
        toggle.setAttribute('aria-expanded', 'false');
    }
    if (toggle && menu) {
        toggle.addEventListener('click', function (e) {
            e.stopPropagation();
            var open = !menu.classList.contains('open');
            menu.classList.toggle('open', open);
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
        menu.addEventListener('click', function (e) {
            var b = e.target.closest('[data-lang]');
            if (!b) return;
            setLang(b.getAttribute('data-lang'));
            closeMenu();
        });
        document.addEventListener('click', function (e) { if (wrap && !wrap.contains(e.target)) closeMenu(); });
        document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeMenu(); });
    }

    // API p/ páginas com conteúdo dinâmico: window.crystalI18n.apply() re-traduz o que foi inserido depois
    window.crystalI18n = { apply: function () { apply(current); }, set: setLang, get: function () { return current; } };

    apply(detect());
})();
