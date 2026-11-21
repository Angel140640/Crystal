import os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")

client = AsyncIOMotorClient(MONGO_URI)
db = client["crystal"]

banned_users      = db["banned_users"]
banned_servers    = db["banned_servers"]
devs              = db["devs"]
logs              = db["logs"]
known_users       = db["known_users"]
economy           = db["economy"]
prefixes          = db["prefixes"]
mod_config        = db["mod_config"]
warns             = db["warns"]
punicoes_log      = db["punicoes_log"]
agente_admin_log  = db["agente_admin_log"]
xp_users          = db["xp_users"]
xp_level_roles    = db["xp_level_roles"]
giveaways         = db["giveaways"]  # legado — não usado pela cog de sorteios (/sorteio)
# Sistema de sorteios novo (/sorteio): collection própria pra não misturar com a legada acima.
giveaway_configs    = db["giveaway_configs"]
giveaway_entradas   = db["giveaway_entradas"]
giveaway_vencedores = db["giveaway_vencedores"]
giveaway_templates  = db["giveaway_templates"]
giveaway_counters   = db["giveaway_counters"]
perfil            = db["perfil"]
titulos_loja      = db["titulos_loja"]
users             = db["users"]
afk_users         = db["afk_users"]
config            = db["config"]
ticket_config     = db["ticket_config"]
tickets_db        = db["tickets"]
welcome_db        = db["welcome"]
leave_db          = db["leave"]
xp_config         = db["xp_config"]
get_ship_rate     = db["ship_rates"]
config_servidores = db["config_servidores"]
reaction_roles    = db["reaction_roles"]
counting_collection = db["counting_collection"]
cartinhas         = db["cartinhas"]
casamentos        = db["casamentos"]
mensagens_auto    = db["mensagens_auto"]
snippets          = db["snippets"]
publicacao_auto   = db["publicacao_auto"]  # canais de anúncios com publicação automática
idiomas_usuarios  = db["idiomas_usuarios"]  # idioma escolhido por usuário (/linguagem)
traducoes_cache   = db["traducoes_cache"]   # cache das traduções automáticas (cogs/lang.py)
sapinhos          = db["sapinhos"]
verificacao       = db["verificacao"]  # sistema de verificação (cogs/verificacao.py + dashboard)

class MensagemRepository:
    @staticmethod
    async def listar(guild_id):
        cursor = mensagens_auto.find({"guild_id": guild_id})
        return await cursor.to_list(length=100)

    @staticmethod
    async def listar_ativas():
        cursor = mensagens_auto.find({"ativo": True})
        return await cursor.to_list(length=1000)

    @staticmethod
    async def buscar(guild_id, nome):
        return await mensagens_auto.find_one({"guild_id": guild_id, "nome": nome})

    @staticmethod
    async def criar(guild_id, data):
        data["guild_id"] = guild_id
        await mensagens_auto.insert_one(data)

    @staticmethod
    async def atualizar(guild_id, nome, data):
        await mensagens_auto.update_one({"guild_id": guild_id, "nome": nome}, {"$set": data})

    @staticmethod
    async def deletar(guild_id, nome):
        await mensagens_auto.delete_one({"guild_id": guild_id, "nome": nome})


parcerias_col = db["parcerias_col"]
logs_parcerias_col = db ["logs_parcerias_col"]
cards_col = db["cards_col"]
games_col = db["games_col"]
ia_mod_config = db["ia_mod_config"]
ia_mod_warns = db["ia_mod_warns"]
ia_mod_traps = db["ia_mod_traps"]
cassino_stats = db["cassino_stats"]

# Estado publicado pelo processo do bot e consumido pela API/site
bot_status = db["bot_status"]
# Comandos personalizados criados pela dashboard (executados pelo bot)
custom_commands = db["custom_commands"]
shards = db["shards"]

# Crystal Codes — arquivos .cc por servidor (mesma coleção que o serviço `api`
# usa pra atender o dashboard) e as variáveis `var global` persistidas.
crystal_codes_files = db["crystal_codes_files"]
crystal_codes_globals = db["crystal_codes_globals"]
crystal_codes_console = db["crystal_codes_console"]

# Crystal Flow — projetos visuais (blocos), variáveis e console por servidor
crystal_flow_projects = db["crystal_flow_projects"]
crystal_flow_vars = db["crystal_flow_vars"]
crystal_flow_member_vars = db["crystal_flow_member_vars"]
crystal_flow_console = db["crystal_flow_console"]
server_backups_col = db["server_backups_col"]
# Jobs pedidos pela dashboard e executados pelo bot (cogs/dashboard_jobs.py)
dashboard_jobs = db["dashboard_jobs"]
# Embeds e Containers salvos (/criar embed | /criar container) — compartilhado com a dashboard
embeds_col = db["embeds_col"]
containers_col = db["containers_col"]
polls_col = db["polls"]
poll_votes_col = db["poll_votes"]
forms_col = db["forms"]
form_respostas_col = db["form_respostas"]
form_drafts_col = db["form_drafts"]  # rascunhos em andamento do preenchimento
reputacao = db["reputacao"]

# Notificações de vídeos novos do YouTube (/youtube configurar|ativar|desativar|excluir)
youtube_config = db["youtube_config"]

temp_roles = db["temp_roles"]
salas = db["salas"]
salas_config = db["salas_config"]
tempvoice = db["tempvoice"]
tempvoice_config = db["tempvoice_config"]
aniversarios = db["aniversarios"]
aniversarios_config = db["aniversarios_config"]
starboard_config = db["starboard_config"]
starboard_posts = db["starboard_posts"]

# CrystalCoin (/crystalcoin) — cripto simulada cotada em Rubis
crystalcoin_mercado    = db["crystalcoin_mercado"]      # 1 doc: estado do mercado (_id "crystalcoin")
crystalcoin_historico  = db["crystalcoin_historico"]    # preço a cada tick (TTL de 90 dias)
crystalcoin_transacoes = db["crystalcoin_transacoes"]   # compras, vendas e envios (auditoria)

# Bolsa de Valores (simulada)
bolsa_empresas    = db["bolsa_empresas"]
bolsa_estado      = db["bolsa_estado"]
bolsa_historico   = db["bolsa_historico"]
bolsa_transacoes  = db["bolsa_transacoes"]
bolsa_noticias    = db["bolsa_noticias"]
bolsa_dividendos  = db["bolsa_dividendos"]

# Empresas
empresas_logs = db["empresas_logs"]
empresas = db["empresas"]

# Bolsa Jegue
drops_state = db["drops_state"]
cidade_dorme_config = db["cidade_dorme_config"]
