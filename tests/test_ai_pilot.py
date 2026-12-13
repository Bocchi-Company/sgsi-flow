import io
import json
from urllib.error import HTTPError
from urllib.request import ProxyHandler

import pytest

from app import ai_pilot


@pytest.mark.parametrize('name,expected_url', [
    ('openai', 'https://api.openai.com/v1/chat/completions'),
    ('anthropic', 'https://api.anthropic.com/v1/messages'),
    ('local', 'http://ollama:11434/v1/chat/completions'),
])
def test_pilot_provider_formats(monkeypatch, name, expected_url):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-openai-key')
    monkeypatch.setenv('SGSI_IA_OPENAI_MODELO', 'openai-test-model')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-anthropic-key')
    monkeypatch.setenv('SGSI_IA_ANTHROPIC_MODELO', 'anthropic-test-model')
    monkeypatch.setenv('SGSI_IA_LOCAL_URL', 'http://ollama:11434/v1/')
    monkeypatch.setenv('SGSI_IA_LOCAL_MODELO', 'local-test-model')
    monkeypatch.setenv('SGSI_IA_LOCAL_API_KEY', 'test-local-key')

    provider = ai_pilot.providers()[name]
    calls = []

    class Stub:
        def open(self, req, timeout):
            calls.append(req.full_url)
            payload = json.loads(req.data)
            assert req.full_url == expected_url
            assert timeout == ai_pilot.TIMEOUT
            assert payload['model'] == f'{name}-test-model'
            assert payload['messages'][-1]['content'] == '\n'.join(ai_pilot.SCENARIO)
            if name == 'anthropic':
                assert req.get_header('X-api-key') == 'test-anthropic-key'
                assert req.get_header('Authorization') is None
                assert payload['tool_choice']['name'] == 'entregar_minuta'
                assert payload['tools'][0]['input_schema']['additionalProperties'] is False
                result = {'content': [{'type': 'tool_use', 'name': 'entregar_minuta',
                                       'input': ai_pilot.DEMO_DRAFT.model_dump()}]}
            else:
                assert req.get_header('Authorization') == f'Bearer test-{name}-key'
                if name == 'openai':
                    assert payload['store'] is False
                    assert payload['response_format']['json_schema']['strict'] is True
                else:
                    assert payload['response_format']['type'] == 'json_object'
                result = {'choices': [{'message': {'content': ai_pilot.DEMO_DRAFT.model_dump_json()}}]}
            return io.BytesIO(json.dumps(result).encode())

    def build_stub(*handlers):
        proxy_handlers = [handler for handler in handlers if isinstance(handler, ProxyHandler)]
        assert len(proxy_handlers) == int(name == 'local')
        if proxy_handlers:
            assert proxy_handlers[0].proxies == {}
        return Stub()

    monkeypatch.setattr(ai_pilot, 'build_opener', build_stub)
    assert ai_pilot.generate(provider) == ai_pilot.DEMO_DRAFT
    assert calls == [expected_url]


def test_local_endpoint_accepts_an_optional_key(monkeypatch):
    monkeypatch.setenv('SGSI_IA_LOCAL_URL', 'http://ollama:11434/v1')
    monkeypatch.setenv('SGSI_IA_LOCAL_MODELO', 'local-model')
    monkeypatch.delenv('SGSI_IA_LOCAL_API_KEY', raising=False)
    assert ai_pilot.providers()['local'].key == ''
    monkeypatch.setenv('SGSI_IA_LOCAL_URL', 'https://host.invalid:invalid/v1')
    assert 'local' not in ai_pilot.providers()


def test_provider_rejection_is_reported_without_response_details(monkeypatch):
    provider = ai_pilot.Provider('openai', 'OpenAI', 'modelo', 'https://api.openai.com/v1/chat/completions', 'test-key')

    def reject(*_):
        raise HTTPError(provider.url, 401, 'detalhe interno do provedor', None, io.BytesIO(b'credencial de teste'))

    monkeypatch.setattr(ai_pilot, '_post_json', reject)
    with pytest.raises(ai_pilot.PilotError, match='recusou a autenticação') as fail:
        ai_pilot.generate(provider)
    assert 'detalhe interno' not in str(fail.value)
    assert 'test-key' not in str(fail.value)

    monkeypatch.setattr(ai_pilot, '_post_json', lambda *_: {'choices': [{'message': {'content': '{"objetivo":"Parcial"}'}}]})
    with pytest.raises(ai_pilot.PilotError, match='fora do formato'):
        ai_pilot.generate(provider)
