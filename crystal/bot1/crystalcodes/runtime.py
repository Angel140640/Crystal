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

    def __str__(self):
        return self.guild.name


class TicketObj:
    def __init__(self, doc: dict, guild: discord.Guild):
        self._doc = doc
        self._guild = guild

    def get(self, campo: str):
        d = self._doc
        if campo == "numero":
            return float(d.get("numero", 0))
        if campo == "assunto":
            return d.get("assunto") or d.get("motivo") or ""
        if campo == "aberto":
            return d.get("status", "aberto") == "aberto"
        if campo == "autor":
            member = self._guild.get_member(d.get("user_id")) if self._guild else None
            return MembroObj(member) if member else None
        if campo == "canal":
            channel = self._guild.get_channel(d.get("channel_id")) if self._guild else None
            return CanalObj(channel) if channel else None
        raise CrystalCodesRuntimeError(f"ticket não tem o campo '{campo}'")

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
