"""
Crystal Codes — objetos "de runtime".
Envolvem objetos do discord.py (ou dados internos, como um ticket) e expõem
só os campos documentados em /docs/crystal-codes/variaveis, com nomes em
português. É nisso que vira `membro`, `servidor`, `canal`, `ticket` e `ctx`
dentro de um script .cc.
"""
from __future__ import annotations

import discord


class CrystalCodesRuntimeError(Exception):
    def __init__(self, message: str, line: int = 0):
        super().__init__(message)
        self.message = message
        self.line = line


def cc_str(value) -> str:
    """Converte um valor runtime pro texto que aparece nas mensagens."""
    if value is None:
        return "nulo"
    if isinstance(value, bool):
        return "verdadeiro" if value else "falso"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return ", ".join(cc_str(v) for v in value)
    return str(value)


class CargoObj:
    def __init__(self, role: discord.Role):
        self.role = role

    def get(self, campo: str):
        r = self.role
        if campo == "nome":
            return r.name
        if campo == "mencao":
            return r.mention
        if campo == "id":
            return str(r.id)
        raise CrystalCodesRuntimeError(f"cargo não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, CargoObj) and self.role.id == other.role.id

    def __hash__(self):
        return hash(('CargoObj', self.role.id))

    def __str__(self):
        return self.role.name


class CanalObj:
    def __init__(self, channel):
        self.channel = channel

    def get(self, campo: str):
        c = self.channel
        if campo == "nome":
            return getattr(c, "name", str(c))
        if campo == "mencao":
            return getattr(c, "mention", f"#{getattr(c, 'name', c)}")
        if campo == "id":
            return str(c.id)
        raise CrystalCodesRuntimeError(f"canal não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, CanalObj) and self.channel.id == other.channel.id

    def __hash__(self):
        return hash(('CanalObj', self.channel.id))

    def __str__(self):
        return getattr(self.channel, "mention", str(self.channel))


class MembroObj:
    def __init__(self, member: discord.Member | discord.User):
        self.member = member

    def get(self, campo: str):
        m = self.member
        if campo == "mencao":
            return m.mention
        if campo == "nome":
            return getattr(m, "display_name", m.name)
        if campo == "tag":
            return str(m)
        if campo == "id":
            return str(m.id)
        if campo == "avatar":
            return str(m.display_avatar.url)
        if campo == "cargos":
            roles = getattr(m, "roles", [])
            return [CargoObj(r) for r in roles if not r.is_default()]
        raise CrystalCodesRuntimeError(f"membro não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, MembroObj) and self.member.id == other.member.id

    def __hash__(self):
        return hash(('MembroObj', self.member.id))

    def __str__(self):
        return getattr(self.member, "display_name", self.member.name)


class ServidorObj:
    def __init__(self, guild: discord.Guild):
        self.guild = guild

    def get(self, campo: str):
        g = self.guild
        if campo == "nome":
            return g.name
        if campo == "membros":
            return float(g.member_count or 0)
        if campo == "dono":
            return g.owner.mention if g.owner else "desconhecido"
        if campo == "icone":
            return str(g.icon.url) if g.icon else ""
        if campo == "id":
            return str(g.id)
        raise CrystalCodesRuntimeError(f"servidor não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, ServidorObj) and self.guild.id == other.guild.id

    def __hash__(self):
        return hash(('ServidorObj', self.guild.id))

    def __str__(self):
        return self.guild.name


class MensagemObj:
    """Mensagem do Discord (evento `mensagem_enviada`, `mensagem_apagada`...).
    Guarda a mensagem real, então `apagar_mensagem(mensagem)` e
    `fixar_mensagem(mensagem)` conseguem agir nela."""

    def __init__(self, message: discord.Message):
        self.message = message

    def get(self, campo: str):
        m = self.message
        if campo == "texto":
            return m.content or ""
        if campo == "autor":
            return MembroObj(m.author) if m.author else None
        if campo == "canal":
            return CanalObj(m.channel)
        if campo == "id":
            return str(m.id)
        if campo == "link":
            return m.jump_url
        raise CrystalCodesRuntimeError(f"mensagem não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, MensagemObj) and self.message.id == other.message.id

    def __hash__(self):
        return hash(("MensagemObj", self.message.id))

    def __str__(self):
        return self.message.content or ""


class TicketObj:
    """
    O `ticket` que chega nos eventos `ticket_aberto`, `ticket_reivindicado` e
    `ticket_fechado` (e nos itens de `tickets_abertos()`).

    Campos:
      ticket.numero   número sequencial do ticket no servidor
      ticket.assunto  assunto/motivo escolhido na abertura (ticket.motivo é igual)
      ticket.aberto   verdadeiro enquanto o ticket não foi fechado
      ticket.autor    membro que abriu
      ticket.canal    canal do ticket (use em enviar(canal: ticket.canal, ...)
                      ou {ticket.canal.mencao} dentro de um texto)
      ticket.staff    membro da staff que assumiu (nulo se ninguém assumiu)
      ticket.id       id do canal do ticket
    """

    def __init__(self, doc: dict, guild: discord.Guild, autor=None, staff=None):
        self._doc = doc
        self._guild = guild
        # membros já resolvidos pelo engine (get_member pode vir vazio se o
        # membro não estiver no cache — o engine tenta fetch_member antes)
        self._autor = autor
        self._staff = staff

    @property
    def channel(self):
        """Canal do Discord (discord.TextChannel) ou None se já foi apagado."""
        if not self._guild:
            return None
        return self._guild.get_channel(self._doc.get("channel_id"))

    def get(self, campo: str):
        d = self._doc
        if campo == "numero":
            return float(d.get("numero", 0))
        if campo in ("assunto", "motivo"):
            return d.get("assunto") or d.get("motivo") or ""
        if campo == "aberto":
            return d.get("status", "aberto") == "aberto"
        if campo == "autor":
            if self._autor is not None:
                return MembroObj(self._autor)
            member = self._guild.get_member(d.get("user_id")) if self._guild else None
            return MembroObj(member) if member else None
        if campo == "staff":
            if self._staff is not None:
                return MembroObj(self._staff)
            claimed = d.get("claimed_by")
            member = self._guild.get_member(claimed) if (self._guild and claimed) else None
            return MembroObj(member) if member else None
        if campo == "canal":
            channel = self.channel
            return CanalObj(channel) if channel else None
        if campo == "id":
            return str(d.get("channel_id", ""))
        raise CrystalCodesRuntimeError(f"ticket não tem o campo '{campo}'")

    def __eq__(self, other):
        return isinstance(other, TicketObj) and self._doc.get("channel_id") == other._doc.get("channel_id")

    def __hash__(self):
        return hash(("TicketObj", self._doc.get("channel_id")))

    def __str__(self):
        return f"ticket #{self._doc.get('numero', '?')}"


class CtxObj:
    """Contexto de execução de um `comando` — não confundir com o evento cru."""

    def __init__(self, autor: MembroObj, canal: CanalObj, servidor: ServidorObj):
        self.autor = autor
        self.canal = canal
        self.servidor = servidor

    def get(self, campo: str):
        if campo == "autor":
            return self.autor
        if campo == "canal":
            return self.canal
        if campo == "servidor":
            return self.servidor
        raise CrystalCodesRuntimeError(f"ctx não tem o campo '{campo}'")

    def __str__(self):
        return "ctx"


def get_field(value, campo: str, line: int = 0):
    """Ponto único de acesso a `.campo`, usado pelo interpreter no MemberAccess."""
    if hasattr(value, "get") and callable(getattr(value, "get")) and not isinstance(value, dict):
        return value.get(campo)
    if isinstance(value, dict):
        if campo in value:
            return value[campo]
        raise CrystalCodesRuntimeError(f"objeto não tem o campo '{campo}'", line)
    raise CrystalCodesRuntimeError(
        f"não é possível acessar '.{campo}' em um valor do tipo {type(value).__name__}", line,
    )
