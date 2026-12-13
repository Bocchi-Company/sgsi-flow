"""Geração de minutas de demonstração a partir de um cenário fixo do requisito 5.2."""

import json
import os
from dataclasses import dataclass, field
from http.client import HTTPException as TransportError
from threading import BoundedSemaphore
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, field_validator


PATH = '/piloto-ia/5.2'
REQUIREMENT = '5.2'
SCENARIO = (
    'A Organização Demonstrativa mantém uma política fictícia de segurança, versão 1.0.',
    'No cenário, a equipe do SGSI prepara a política e a direção analisa a aprovação prevista.',
    'A revisão anual é uma proposta do cenário; responsável pela convocação e data seguem a confirmar.',
    'A política é a única peça disponível no inventário simulado. Os registros de aprovação e de divulgação estão pendentes.',
)
EVIDENCE = (
    ('politica', 'Política vigente', 'Disponível no inventário simulado · versão 1.0'),
    ('registro_aprovacao', 'Registro da aprovação', 'Pendente no cenário'),
    ('registro_divulgacao', 'Registro da divulgação', 'Pendente no cenário'),
)
SECTIONS = (
    ('objetivo', 'Objetivo'),
    ('escopo', 'Escopo'),
    ('preparacao', '1. Preparar a política'),
    ('aprovacao', '2. Solicitar a aprovação'),
    ('divulgacao', '3. Comunicar a política'),
    ('revisao', '4. Programar a revisão'),
)
INSTRUCTIONS = (
    'Escreva em português brasileiro uma minuta de demonstração do processo de gestão da política '
    'de segurança no requisito 5.2. Use apenas o cenário fictício fornecido. Descreva as etapas como '
    'ações planejadas. Marque em aberto com "A confirmar". Para cada evidência, explique o que '
    'procurar e como conferir a versão e a relação com a etapa. Use o termo "pendente" para '
    'registros que ainda precisam ser localizados. Evite criar nomes de pessoas, datas, assinaturas, '
    'registros ou decisões já executadas. Devolva JSON com texto conciso em cada campo e '
    'uma pergunta prática no campo pergunta_pendente.'
)
MAX_RESPONSE_BYTES = 128 * 1024
TIMEOUT = 25
_provider_slots = BoundedSemaphore(2)


class StructuredText(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    @field_validator('*')
    @classmethod
    def validate_text(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 1000:
            raise ValueError('Cada campo deve conter entre 1 e 1000 caracteres.')
        return value


class Draft(StructuredText):
    objetivo: str
    escopo: str
    preparacao: str
    aprovacao: str
    divulgacao: str
    revisao: str
    politica: str
    registro_aprovacao: str
    registro_divulgacao: str
    pergunta_pendente: str

DEMO_DRAFT = Draft(
    objetivo='Organizar a preparação, a aprovação, a divulgação e a revisão da política de segurança.',
    escopo='Política fictícia de segurança da Organização Demonstrativa.',
    preparacao='A equipe do SGSI prepara a minuta, confere seus dados e identifica a versão que seguirá para a direção.',
    aprovacao='Apresente a versão à direção e peça que a decisão seja registrada. Neste cenário, o comprovante está pendente.',
    divulgacao='Depois da aprovação, combine o público e o canal de divulgação. Guarde o registro do envio ou da publicação.',
    revisao='Considere a proposta de revisão anual. A confirmar quem convoca a revisão e a data de referência.',
    politica='Selecione a política 1.0 no inventário simulado. Confira a versão e o título no arquivo antes de vincular.',
    registro_aprovacao='Procure uma ata ou um registro de aprovação. Confira se a decisão identifica a versão da política.',
    registro_divulgacao='Procure o comunicado ou histórico de publicação. Confira se indica qual política foi divulgada e para quem.',
    pergunta_pendente='Qual canal será usado para divulgar a política e onde o registro de publicação ficará guardado?',
)


class PilotError(Exception):
    """Falha apresentada ao usuário sem expor detalhes do provedor."""


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    model: str = ''
    url: str = ''
    key: str = field(default='', repr=False)


def _local_endpoint(base: str) -> str:
    try:
        parts = urlsplit(base)
        port = parts.port  # Valida a porta mesmo quando a URL só é usada mais tarde.
    except ValueError:
        return ''
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or port == 0):
        return ''
    return base.rstrip('/') + '/chat/completions'


def providers() -> dict[str, Provider]:
    choices = {'demo': Provider('demo', 'Demonstração pronta')}
    for name, label, model_var, key_var, url in (
        ('openai', 'OpenAI', 'SGSI_IA_OPENAI_MODELO', 'OPENAI_API_KEY', 'https://api.openai.com/v1/chat/completions'),
        ('anthropic', 'Anthropic', 'SGSI_IA_ANTHROPIC_MODELO', 'ANTHROPIC_API_KEY', 'https://api.anthropic.com/v1/messages'),
    ):
        model, key = os.getenv(model_var, '').strip(), os.getenv(key_var, '').strip()
        if model and key:
            choices[name] = Provider(name, label, model, url, key)
    model = os.getenv('SGSI_IA_LOCAL_MODELO', '').strip()
    url = _local_endpoint(os.getenv('SGSI_IA_LOCAL_URL', '').strip())
    if model and url:
        choices['local'] = Provider('local', 'Modelo local', model, url, os.getenv('SGSI_IA_LOCAL_API_KEY', '').strip())
    return choices


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _post_json(provider, headers, payload):
    request = Request(provider.url, data=json.dumps(payload, ensure_ascii=False).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'Accept': 'application/json', **headers})
    handlers = [_NoRedirect()]
    if provider.name == 'local':
        handlers.append(ProxyHandler({}))
    with build_opener(*handlers).open(request, timeout=TIMEOUT) as response:
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise PilotError('A resposta do modelo excedeu o limite do piloto.')
    return json.loads(data)


def _generate(provider, instructions, context, result_type):
    schema = result_type.model_json_schema()
    if provider.name == 'anthropic':
        # A chamada de ferramenta fornece o JSON. O SGSI Flow lê a entrada como dados.
        reply = _post_json(provider, {'x-api-key': provider.key, 'anthropic-version': '2023-06-01'}, {
            'model': provider.model, 'max_tokens': 2300, 'system': instructions,
            'messages': [{'role': 'user', 'content': context}],
            'tools': [{'name': 'entregar_minuta', 'description': 'Devolve os campos da minuta.', 'input_schema': schema}],
            'tool_choice': {'type': 'tool', 'name': 'entregar_minuta'},
        })
        for block in reply['content']:
            if block['type'] == 'tool_use' and block['name'] == 'entregar_minuta':
                return result_type.model_validate(block['input'])
        raise PilotError('O modelo não entregou os campos da minuta.')

    headers = {'Authorization': f'Bearer {provider.key}'} if provider.key else {}
    payload = {
        'model': provider.model,
        'messages': [{'role': 'system', 'content': instructions}, {'role': 'user', 'content': context}],
    }
    if provider.name == 'openai':
        payload.update(store=False, max_completion_tokens=2300, response_format={
            'type': 'json_schema', 'json_schema': {'name': 'minuta_sgsi', 'strict': True, 'schema': schema},
        })
    else:
        payload['messages'][0]['content'] += ' Campos esperados: ' + ', '.join(result_type.model_fields) + '.'
        payload.update(max_tokens=2300, response_format={'type': 'json_object'})
    reply = _post_json(provider, headers, payload)
    return result_type.model_validate_json(reply['choices'][0]['message']['content'])


def generate(provider: Provider) -> Draft:
    if provider.name == 'demo':
        return DEMO_DRAFT
    return generate_structured(provider, INSTRUCTIONS, '\n'.join(SCENARIO), Draft)


def generate_structured(provider, instructions, context, result_type):
    if not _provider_slots.acquire(blocking=False):
        raise PilotError('Há gerações em andamento. Aguarde um momento e tente novamente.')
    try:
        return _generate(provider, instructions, context, result_type)
    except HTTPError as error:
        error.close()
        if error.code in (401, 403):
            raise PilotError('O provedor recusou a autenticação. Confira a chave e o acesso ao modelo.') from None
        if error.code == 429:
            raise PilotError('O provedor atingiu um limite de chamadas ou crédito. Tente novamente depois.') from None
        raise PilotError('O provedor recusou a solicitação. Confira o modelo configurado e a disponibilidade.') from None
    except (URLError, OSError, TransportError):
        raise PilotError('A conexão com o modelo falhou ou excedeu o tempo limite.') from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise PilotError('O modelo devolveu uma resposta fora do formato do piloto.') from None
    finally:
        _provider_slots.release()
