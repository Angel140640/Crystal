"""Exceções compatíveis com discord.py (mesmos nomes/atributos usados pelas cogs)."""
from __future__ import annotations


class DiscordException(Exception):
    pass


class HTTPException(DiscordException):
    def __init__(self, response=None, message=None, *, status: int = 0, code: int = 0, text: str = ""):
        self.response = response
        self.status = getattr(response, "status", status) or status
        self.code = code
        self.text = text if isinstance(message, (dict, type(None))) else str(message)
        if isinstance(message, dict):
            self.code = message.get("code", code)
            self.text = message.get("message", text)
        detalhe = self._achatar(message.get("errors")) if isinstance(message, dict) else ""
        if detalhe: self.text = f"{self.text}\n{detalhe}"
        super().__init__(f"{self.status} (código {self.code}): {self.text}")

    @staticmethod
    def _achatar(erros, caminho="") -> str:
        """Como o discord.py: 'In permission_overwrites.0.id: mensagem' (diz QUAL campo o Discord recusou)."""
        linhas = []
        if isinstance(erros, dict):
            if "_errors" in erros:
                for e in erros["_errors"]:
                    linhas.append(f"In {caminho or 'body'}: {e.get('message', e)}")
            for k, v in erros.items():
                if k != "_errors": 
                    sub = HTTPException._achatar(v, f"{caminho}.{k}" if caminho else str(k))
                    if sub: linhas.append(sub)
        return "\n".join(linhas)


class Forbidden(HTTPException):
    pass


class NotFound(HTTPException):
    pass


class RateLimited(DiscordException):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f"rate limit; tente em {retry_after:.2f}s")


def de_resterror(e) -> HTTPException:
    """Converte o RESTError do CrystalREST na exceção que as cogs já tratam (`except discord.Forbidden`...)."""
    cls = {403: Forbidden, 404: NotFound}.get(getattr(e, "status", 0), HTTPException)
    erros = getattr(e, "erros", None)
    if erros:   # mostra QUAL campo o Discord recusou (ex.: "In permission_overwrites.0.id: ...")
        return cls(None, {"code": getattr(e, "codigo", 0), "message": str(getattr(e, "mensagem", "")), "errors": erros}, status=e.status)
    return cls(status=e.status, code=getattr(e, "codigo", 0), text=str(getattr(e, "mensagem", "")))
