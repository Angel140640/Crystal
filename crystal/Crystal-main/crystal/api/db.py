"""
Camada de banco de dados do serviço API.
Usa pymongo (síncrono) porque o Flask desta API roda de forma síncrona —
diferente do bot, que usa motor (assíncrono) por rodar sobre asyncio.
Aponta para as MESMAS collections do MongoDB usadas pelo bot.
"""
import os
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")

client = MongoClient(MONGO_URI)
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
xp_users          = db["xp_users"]
xp_level_roles    = db["xp_level_roles"]
giveaways         = db["giveaways"]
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

parcerias_col = db["parcerias_col"]
logs_parcerias_col = db["logs_parcerias_col"]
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
crystal_keys = db["crystal_keys"]
xp_users = db["xp_users"]
starboard_config = db["starboard_config"]
server_backups_col = db["server_backups_col"]
dashboard_jobs = db["dashboard_jobs"]
config_servidores = db["config_servidores"]

# Crystal Codes — linguagem de scripting em português pra automações do bot
crystal_codes_tokens = db["crystal_codes_tokens"]
crystal_codes_files = db["crystal_codes_files"]
crystal_codes_globals = db["crystal_codes_globals"]
crystal_codes_console = db["crystal_codes_console"]

# Crystal Flow — projetos visuais (blocos), variáveis e console
crystal_flow_projects = db["crystal_flow_projects"]
crystal_flow_vars = db["crystal_flow_vars"]
crystal_flow_console = db["crystal_flow_console"]

# Marketplace — templates instaláveis e o registro do que cada servidor instalou
marketplace_templates = db["marketplace_templates"]
marketplace_installs = db["marketplace_installs"]

# Notificações de vídeos novos do YouTube (dashboard + /youtube no bot)
youtube_config = db["youtube_config"]

# Sistema de verificação (cogs/verificacao.py + dashboard + /verify)
verificacao = db["verificacao"]

# NOVO: painel admin — votos do top.gg (gravados pelo bot) e status dos serviços
topgg_votes = db["topgg_votes"]
topgg_vote_log = db["topgg_vote_log"]
status_services = db["status_services"]
status_events = db["status_events"]
