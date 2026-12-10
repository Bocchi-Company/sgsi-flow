"""Proteções de entrada HTTP, sessão e exportação do SGSI Flow."""

import hmac
import unicodedata

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


WRITE_METHODS = frozenset(('POST', 'PUT', 'PATCH', 'DELETE'))
BODY_TOO_LARGE = 'O tamanho da solicitação excede o limite permitido.'


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: int, path_limits: dict[str, int]):
        self.app = app
        self.max_bytes = max_bytes
        self.path_limits = path_limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope['type'] != 'http' or scope['method'] not in WRITE_METHODS:
            await self.app(scope, receive, send)
            return

        limit = self.path_limits.get(scope['path'], self.max_bytes)
        declared = Headers(scope=scope).get('content-length', '')
        if declared.isascii() and declared.isdecimal() and (len(declared) > 18 or int(declared) > limit):
            await JSONResponse({'detail': BODY_TOO_LARGE}, status_code=413)(scope, receive, send)
            return

        consumed = 0

        async def limited_receive() -> Message:
            nonlocal consumed
            message = await receive()
            if message['type'] == 'http.request':
                consumed += len(message.get('body', b''))
                if consumed > limit:
                    raise HTTPException(413, detail=BODY_TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)


def session_proof(secret: str, user) -> str:
    # Vincula o cookie à credencial e à versão de sessão atuais da conta.
    value = f"session:{user['id']}:{user['session_version']}:{user['password_hash']}"
    return hmac.digest(secret.encode(), value.encode(), 'sha256').hex()


def csv_cell(value) -> str:
    text = '' if value is None else str(value)
    normalized = unicodedata.normalize('NFKC', text)
    if normalized.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')):
        return "'" + text
    return text
