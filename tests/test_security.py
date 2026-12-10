import asyncio

import httpx
from fastapi import FastAPI, Request

from app.security import RequestBodyLimitMiddleware, csv_cell


def test_request_size_limit_applies_to_declared_and_streamed_bodies():
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=12, path_limits={'/logo': 6})

    @app.post('/documento')
    @app.post('/logo')
    async def upload(request: Request):
        return {'bytes': len(await request.body())}

    async def chunks():
        yield b'parte 1'
        yield b'parte 2'

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            assert (await client.post('/documento', content=b'arquivo')).json() == {'bytes': 7}
            assert (await client.post('/logo', content=b'arquivo')).status_code == 413
            assert (await client.post('/documento', content=chunks())).status_code == 413

    asyncio.run(check())


def test_csv_preserves_text_and_quotes_spreadsheet_prefixes():
    assert csv_cell('política; versão 1') == 'política; versão 1'
    assert csv_cell(' - Acompanhar revisão') == "' - Acompanhar revisão"
    assert csv_cell('\tRegistro') == "'\tRegistro"
    assert csv_cell('＋Versão') == "'＋Versão"
