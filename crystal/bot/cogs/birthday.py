"""
birthday.py - Aniversários  (MongoDB)

Requer: discord.py >= 2.3, motor  |  Intent "members" ligada (Server Members Intent)
Fusos horários: no Termux/Windows instale o pacote de dados com `pip install tzdata`
Permissões do bot no canal de parabéns: Ver Canal, Enviar Mensagens, Incorporar Links
Carregar: await bot.load_extension("cogs.birthday")

Collections usadas (utils/db.py):
  aniversarios          um documento por usuário (_id = user_id)
  aniversarios_config   config por servidor (_id = guild_id, channel_id)
"""
import calendar
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from zoneinfo import ZoneInfo, available_timezones

import discord
from discord import app_commands
from discord.ext import commands, tasks
from utils.ban_decorator import not_banned

COR = discord.Color(0xE11D2E)

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
         "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]

# fusos que aparecem primeiro quando a pessoa ainda não digitou nada
POPULARES = [
    "America/Sao_Paulo", "America/Manaus", "America/Fortaleza", "America/Recife", "America/Belem",
    "America/Cuiaba", "America/Rio_Branco", "America/Noronha", "Europe/Lisbon", "America/New_York",
    "America/Argentina/Buenos_Aires", "Europe/London", "Asia/Tokyo", "UTC",
]

# apelidos úteis na busca
APELIDOS = {
    "brasil": "America/Sao_Paulo",
    "brasilia": "America/Sao_Paulo",
    "portugal": "Europe/Lisbon",
    "japao": "Asia/Tokyo",
    "eua": "America/New_York",
}

MENSAGENS = [
    "Hoje é o dia de {u}! Parabéns! 🎉",
    "Feliz aniversário, {u}! Que seu dia seja incrível! 🥳",
    "Atenção, atenção: {u} está de aniversário! 🎈",
    "Parabéns, {u}! Muita saúde, paz e felicidade! 🎂",
    "{u} ficou mais experiente hoje! Parabéns! ✨",
]


def get_col(nome: str):
    """Pega a collection em utils/db.py.
    Aceita tanto `nome = db["nome"]` declarado lá quanto um objeto database (db / database / get_db())."""
    import utils.db as m

    col = getattr(m, nome, None)
    if col is not None and hasattr(col, "find_one"):
        return col
    for attr in ("db", "database", "mongo_db", "DB"):
        obj = getattr(m, attr, None)
        if obj is None:
            continue
        if hasattr(obj, "get_collection"):
            return obj[nome]
        col = getattr(obj, nome, None)
        if col is not None and hasattr(col, "find_one"):
            return col
    for fn in ("get_db", "get_database"):
        f = getattr(m, fn, None)
        if callable(f):
            d = f()
            if hasattr(d, "get_collection"):
                return d[nome]
    raise RuntimeError(f"utils/db.py: não achei a collection '{nome}' nem um objeto database (db).")


def norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", texto.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[_/\-]+", " ", s).strip()


def offset_str(tz: str) -> str:
    try:
        z = datetime.now(ZoneInfo(tz)).strftime("%z")  # -0300
    except Exception:
        return ""
    return f"UTC{z[:3]}:{z[3:]}"


async def erro(interaction: discord.Interaction, texto: str):
    msg = f"❌ {texto}"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


class Birthday(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.col_users = get_col("aniversarios")
        self.col_cfg = get_col("aniversarios_config")

        self.tzs = sorted(
            t for t in available_timezones()
            if not t.startswith(("posix/", "right/", "SystemV/"))
        )
        self.tz_lower = {t.lower(): t for t in self.tzs}
        self.tz_norm = [(t, norm(t)) for t in self.tzs]

    async def cog_load(self):
        try:
            await self.col_users.create_index([("month", 1), ("day", 1)])
        except Exception as e:
            print(f"[birthday] não consegui criar o índice: {e!r}")
        self.checar.start()

    async def cog_unload(self):
        self.checar.cancel()

    # ───────────── fusos ─────────────

    def resolver_fuso(self, texto: str) -> Optional[str]:
        t = re.sub(r"\s*\(UTC.*\)\s*$", "", texto.strip())  # "America/Sao_Paulo (UTC-03:00)"
        if t.lower() in self.tz_lower:
            return self.tz_lower[t.lower()]
        q = norm(t)
        if q in APELIDOS and APELIDOS[q] in self.tz_lower.values():
            return APELIDOS[q]
        achados = [tz for tz, n in self.tz_norm if q and q in n]
        return achados[0] if len(achados) == 1 else None

    def buscar_fusos(self, atual: str) -> List[str]:
        q = norm(atual)
        if not q:
            return [t for t in POPULARES if t in self.tz_lower.values()][:25]
        resultado = []
        for apelido, tz in APELIDOS.items():
            if apelido.startswith(q) and tz not in resultado:
                resultado.append(tz)
        # primeiro quem começa com o texto (ou o nome da cidade), depois quem contém
        for tz, n in self.tz_norm:
            if n.split(" ")[-1].startswith(q) or n.startswith(q):
                if tz not in resultado:
                    resultado.append(tz)
        for tz, n in self.tz_norm:
            if q in n and tz not in resultado:
                resultado.append(tz)
        return resultado[:25]

    # ───────────── comandos ─────────────

    aniv = app_commands.Group(name="aniversário", description="Aniversários", guild_only=True)

    @aniv.command(name="cadastrar", description="Registra o seu aniversário")
    @app_commands.describe(
        dia="Dia do seu aniversário",
        mes="Mês do seu aniversário",
        fuso="Seu fuso horário (digite a cidade, ex: São Paulo)",
        mencao="Marcar você na mensagem de parabéns? (padrão: sim)",
    )
    @app_commands.rename(mes="mês", mencao="menção")
    @app_commands.choices(mes=[app_commands.Choice(name=n, value=i + 1) for i, n in enumerate(MESES)])
    @not_banned()
    async def cadastrar(self, interaction: discord.Interaction, dia: app_commands.Range[int, 1, 31],
                        mes: app_commands.Choice[int], fuso: str, mencao: bool = True):
        try:
            datetime(2000, mes.value, dia)  # 2000 foi bissexto: aceita 29/02
        except ValueError:
            return await erro(interaction, f"{MESES[mes.value - 1]} não tem dia {dia}.")
        tz = self.resolver_fuso(fuso)
        if tz is None:
            return await erro(interaction, "Fuso horário não encontrado. Comece a digitar o nome da cidade e escolha uma das opções (ex: `America/Sao_Paulo`).")

        uid = interaction.user.id
        antigo = await self.col_users.find_one({"_id": uid})
        mudou = antigo is not None and (antigo["day"], antigo["month"]) != (dia, mes.value)
        update = {"$set": {"day": dia, "month": mes.value, "tz": tz, "mention": mencao}}
        if mudou:
            update["$unset"] = {"sent": ""}  # data nova: vale parabenizar de novo neste ano
        await self.col_users.update_one({"_id": uid}, update, upsert=True)

        agora = datetime.now(ZoneInfo(tz))
        e = discord.Embed(title="🎂 Aniversário registrado", color=COR)
        e.add_field(name="Data", value=f"{dia:02d} de {MESES[mes.value - 1]}")
        e.add_field(name="Fuso", value=f"{tz}\n({offset_str(tz)})")
        e.add_field(name="Menção", value="Sim" if mencao else "Não")
        e.set_footer(text=f"Agora nesse fuso: {agora:%d/%m %H:%M}")
        extra = None
        if await self.col_cfg.find_one({"_id": interaction.guild_id}) is None:
            extra = "⚠️ Este servidor ainda não tem canal de parabéns. Um admin precisa usar `/aniversário canal`."
        await interaction.response.send_message(content=extra, embed=e, ephemeral=True)

    @cadastrar.autocomplete("fuso")
    async def fuso_ac(self, interaction: discord.Interaction, atual: str) -> List[app_commands.Choice[str]]:
        return [app_commands.Choice(name=f"{tz} ({offset_str(tz)})"[:100], value=tz)
                for tz in self.buscar_fusos(atual)]

    @aniv.command(name="remover", description="Remove o seu aniversário")
    @not_banned()
    async def remover(self, interaction: discord.Interaction):
        res = await self.col_users.delete_one({"_id": interaction.user.id})
        if not res.deleted_count:
            return await erro(interaction, "Você não tem aniversário registrado.")
        await interaction.response.send_message("🗑 Seu aniversário foi removido.", ephemeral=True)

    @aniv.command(name="canal", description="Define o canal das mensagens de feliz aniversário")
    @app_commands.describe(canal="Canal onde os parabéns serão enviados")
    @not_banned()
    async def canal(self, interaction: discord.Interaction, canal: discord.TextChannel):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        p = canal.permissions_for(interaction.guild.me)
        if not (p.view_channel and p.send_messages and p.embed_links):
            return await erro(interaction, f"Eu preciso das permissões **Ver Canal, Enviar Mensagens e Incorporar Links** em {canal.mention}.")
        await self.col_cfg.update_one({"_id": interaction.guild_id}, {"$set": {"channel_id": canal.id}}, upsert=True)
        await interaction.response.send_message(f"✅ Os parabéns serão enviados em {canal.mention}.")

    # ───────────── envio automático ─────────────

    @staticmethod
    def eh_hoje(info: dict, agora: datetime) -> bool:
        if (agora.month, agora.day) == (info["month"], info["day"]):
            return True
        # 29/02 em ano não bissexto: comemora em 28/02
        return (info["month"], info["day"]) == (2, 29) and not calendar.isleap(agora.year) \
            and (agora.month, agora.day) == (2, 28)

    @staticmethod
    def datas_candidatas() -> list:
        """Filtro do Mongo: só quem faz aniversário em ontem/hoje/amanhã (UTC) pode estar
        fazendo hoje em algum fuso. Assim não varre todos os usuários a cada minuto."""
        hoje = datetime.now(timezone.utc)
        ds = {((hoje + timedelta(days=d)).month, (hoje + timedelta(days=d)).day) for d in (-1, 0, 1)}
        if (2, 28) in ds and not calendar.isleap(hoje.year):
            ds.add((2, 29))
        return [{"month": m, "day": d} for m, d in ds]

    @tasks.loop(minutes=1)
    async def checar(self):
        # só os servidores deste processo (crystal e arcane dividem o mesmo banco)
        gids = [g.id for g in self.bot.guilds]
        if not gids:
            return
        try:
            candidatos = await self.col_users.find({"$or": self.datas_candidatas()}).to_list(2000)
            if not candidatos:
                return
            cfgs = {d["_id"]: d.get("channel_id")
                    async for d in self.col_cfg.find({"_id": {"$in": gids}})}
        except Exception as e:
            print(f"[birthday] erro ao consultar o banco: {e!r}")
            return
        cfgs = {g: c for g, c in cfgs.items() if c}
        if not cfgs:
            return
        for info in candidatos:
            try:
                agora = datetime.now(ZoneInfo(info["tz"]))
            except Exception:
                continue
            if not self.eh_hoje(info, agora):
                continue
            try:
                await self.parabenizar(info, agora.year, cfgs)
            except Exception as e:  # nunca deixa o loop morrer
                print(f"[birthday] erro ao parabenizar {info.get('_id')}: {e!r}")

    @checar.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    async def parabenizar(self, info: dict, ano: int, cfgs: dict):
        uid = info["_id"]
        enviados = info.get("sent") or {}
        for guild in self.bot.guilds:
            cid = cfgs.get(guild.id)
            if cid is None or enviados.get(str(guild.id)) == ano:
                continue
            canal = guild.get_channel(cid)
            membro = guild.get_member(uid)
            if canal is None or membro is None:
                continue
            nome = membro.mention if info.get("mention", True) else f"**{membro.display_name}**"
            e = discord.Embed(title="🎂 Feliz aniversário!", description=random.choice(MENSAGENS).format(u=nome), color=COR)
            e.set_thumbnail(url=membro.display_avatar.url)
            marcar = info.get("mention", True)
            try:
                await canal.send(
                    content=membro.mention if marcar else None,
                    embed=e,
                    allowed_mentions=discord.AllowedMentions(users=[membro]) if marcar else discord.AllowedMentions.none(),
                )
            except discord.HTTPException as ex:
                print(f"[birthday] não consegui enviar em {guild.id}: {ex!r}")
                continue
            # marca por servidor: assim cada servidor recebe uma vez por ano
            await self.col_users.update_one({"_id": uid}, {"$set": {f"sent.{guild.id}": ano}})


async def setup(bot: commands.Bot):
    await bot.add_cog(Birthday(bot))
