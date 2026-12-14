"""End-to-end smoke tests with tenant boundaries and generated evidence."""
import os,io,re,pytest
import sqlite3
from pathlib import Path
from docx import Document
from fastapi.testclient import TestClient

@pytest.fixture(scope='module')
def ctx(tmp_path_factory):
    tmp=tmp_path_factory.mktemp('sgsi_tests')
    os.environ['DATABASE_PATH']=str(tmp/'sgsi.sqlite3')
    os.environ['STORAGE_DIR']=str(tmp/'uploads')
    os.environ['ADMIN_EMAIL']='platform@test.local'
    os.environ['ADMIN_PASSWORD']='platform-long-test-password-2026'
    os.environ['SESSION_SECRET']='testing-signing-key-super-long-2026'
    from app.main import app
    from app import db
    with TestClient(app) as cli:
        yield cli,db,tmp

def token(html):
    m=re.search(r'name="csrf_field" value="([^"]+)"',html)
    assert m,html[:600]
    return m.group(1)

def login(c,email='platform@test.local',password='platform-long-test-password-2026'):
    t=token(c.get('/login').text)
    return c.post('/login',data={'email':email,'password':password,'csrf_field':t},follow_redirects=False)

def create_client(c,csrf,name):
    return c.post('/clientes',data={'name':name,'sector':'Tecnologia','scope':'Processamento de dados na sede','owner':'Gestor SGSI','approver':'Diretoria','csrf_field':csrf},follow_redirects=False)

def test_full_flow(ctx):
    c,db,tmp=ctx
    assert c.get('/painel',follow_redirects=False).status_code==303
    assert login(c).headers['location']=='/'
    t=token(c.get('/clientes').text)
    assert create_client(c,t,'Cliente Alfa').headers['location']=='/painel'
    p=c.get('/painel');assert p.status_code==200 and 'Visão geral' in p.text
    assert 'Cliente Alfa' in p.text
    assert 'Controles do Anexo A' in c.get('/itens/controle').text
    assert 'Requisitos normativos' in c.get('/itens/requisito').text
    with db.connect() as s:
        oid=s.execute('SELECT id FROM organizations WHERE name=?',('Cliente Alfa',)).fetchone()['id']
        assert s.execute('SELECT COUNT(*) FROM assessments WHERE org_id=?',(oid,)).fetchone()[0]==116
        item=s.execute("SELECT id FROM assessments WHERE org_id=? AND item_kind='controle' AND item_code='A.5.1'",(oid,)).fetchone()['id']
    detail=c.get(f'/item/{item}')
    assert 'Políticas de segurança da informação' in detail.text
    t=token(detail.text)
    # Without evidence completion is not allowed for an applicable control.
    data={'csrf_field':t,'status':'concluido','applicable':'sim','implementation':'Política aprovada','owner':'TI','applicability_reason':'Relevante para os riscos','due_date':''}
    assert c.post(f'/item/{item}',data=data,follow_redirects=False).status_code==303
    with db.connect() as s:
        assert s.execute('SELECT status FROM assessments WHERE id=?',(item,)).fetchone()[0]=='nao_iniciado'
    # Evidence upload; ensure it downloads only for the current client.
    png=b'\x89PNG\r\n\x1a\n'+b'fake-image-evidence-content'
    response=c.post(f'/item/{item}/evidencias',data={'csrf_field':t,'note':'Ata da direção'},files={'arquivo':('evidence.png',png,'image/png')},follow_redirects=False)
    assert response.status_code==303
    c.post(f'/item/{item}',data=data,follow_redirects=False)
    with db.connect() as s:
        assert s.execute('SELECT status FROM assessments WHERE id=?',(item,)).fetchone()[0]=='concluido'
        evid=s.execute('SELECT id FROM evidences WHERE org_id=?',(oid,)).fetchone()['id']
    assert c.get(f'/evidencias/{evid}/baixar').content==png
    # Generate Word based on original policy and check tenant personalization.
    from app.db import DOCS
    model=next(x for x in DOCS if x['code']=='POL-01')
    model_page=c.get('/modelos/'+model['id']);assert model_page.status_code==200
    t=token(model_page.text)
    fields={'csrf_field':t,'version':'1.0','classification':'Uso Interno',
      'implementation':'A empresa utiliza aprovação da diretoria em reuniões trimestrais.'}
    for i,ph in enumerate(model['placeholders']):
        if ph!='[ ]':fields['field_'+str(i)]='Cliente Alfa' if 'ORGANIZA' in ph else 'Responsável SGSI'
    res=c.post('/modelos/'+model['id']+'/gerar',data=fields,follow_redirects=False)
    assert res.status_code==303 and res.headers['location']=='/documentos'
    with db.connect() as s:
        doc=s.execute('SELECT * FROM generated_documents WHERE org_id=? ORDER BY id DESC LIMIT 1',(oid,)).fetchone()
    assert doc['title']=='Política de Segurança da Informação'
    word=c.get('/documentos/'+str(doc['id'])+'/baixar')
    assert word.status_code==200 and len(word.content)>10000
    obj=Document(io.BytesIO(word.content))
    text=' '.join(p.text for p in obj.paragraphs)
    assert 'Cliente Alfa' in text
    assert 'reuniões trimestrais' in text
    assert 'ORIENTAÇÃO DE PREENCHIMENTO' not in ' '.join(cell.text for t in obj.tables for row in t.rows for cell in row.cells)
    assert any('MINUTA |' in par.text for par in obj.paragraphs)
    # Register manual administrative approval and confirm Word reflects it.
    assert doc['unfilled']==0
    approval_csrf=token(c.get('/documentos').text)
    assert c.post(f'/documentos/{doc["id"]}/aprovar',data={'csrf_field':approval_csrf},follow_redirects=False).status_code==303
    with db.connect() as s:
        assert s.execute('SELECT status FROM generated_documents WHERE id=?',(doc['id'],)).fetchone()[0]=='aprovado'
    approved=Document(io.BytesIO(c.get('/documentos/'+str(doc['id'])+'/baixar').content))
    assert any('APROVACAO ADMINISTRATIVA REGISTRADA' in p.text for p in approved.paragraphs)
    # SoA generated from actual tenant assessments.
    st=token(c.get('/relatorio').text)
    r=c.post('/exportar/soa',data={'csrf_field':st},follow_redirects=False)
    assert r.status_code==303
    with db.connect() as s:
        soa=s.execute("SELECT id FROM generated_documents WHERE org_id=? AND template_id='SOA'",(oid,)).fetchone()['id']
    word=c.get('/documentos/'+str(soa)+'/baixar')
    assert word.status_code==200
    soa_obj=Document(io.BytesIO(word.content))
    content=' '.join(cell.text for t in soa_obj.tables for row in t.rows for cell in row.cells)
    assert 'Políticas de segurança da informação' in content
    assert c.get('/riscos').status_code==200
    csrf_r=token(c.get('/riscos').text)
    assert c.post('/riscos',data={'csrf_field':csrf_r,'title':'Indisponibilidade','probability':'4','impact':'5','treatment':'mitigar'},follow_redirects=False).status_code==303
    # Cross-tenant isolation: admin switches to Beta; Alpha's evidence, item and Word must not resolve.
    t=token(c.get('/clientes').text)
    create_client(c,t,'Cliente Beta')
    assert c.get(f'/item/{item}').status_code==404
    assert c.get(f'/evidencias/{evid}/baixar').status_code==404
    assert c.get('/documentos/'+str(doc['id'])+'/baixar').status_code==404
    assert c.get('/documentos/'+str(soa)+'/baixar').status_code==404


def test_permissions_and_csrf(ctx):
    c,db,tmp=ctx
    # Still signed in as platform admin on Beta.
    org=c.get('/configuracoes')
    assert org.status_code==200
    t=token(org.text)
    assert c.post('/configuracoes',data={'name':'Malicious','csrf_field':'invalid-csrf-token'},follow_redirects=False).status_code==403
    r=c.post('/usuarios',data={'name':'Visualizador Demo','email':'viewer@test.local','password':'viewer-sufficient-password','role':'viewer','csrf_field':t},follow_redirects=False)
    assert r.status_code==303
    c.post('/logout',data={'csrf_field':t},follow_redirects=False)
    assert login(c,'viewer@test.local','viewer-sufficient-password').status_code==303
    assert c.get('/usuarios').status_code==403
    assert c.get('/clientes').status_code==403
    assert c.get('/painel').status_code==200
    with db.connect() as s:
        beta=s.execute("SELECT id FROM organizations WHERE name='Cliente Beta'").fetchone()['id']
        item=s.execute("SELECT id FROM assessments WHERE org_id=? LIMIT 1",(beta,)).fetchone()['id']
    t=token(c.get(f'/item/{item}').text)
    r=c.post(f'/item/{item}',data={'csrf_field':t,'status':'em_andamento'},follow_redirects=False)
    assert r.status_code==403


def field_value(html, name):
    match = re.search(rf'name="{name}" value="([^"]*)"', html)
    assert match, name
    return match.group(1)


def test_add_users_shortcuts_keep_accounts_in_selected_organization(ctx):
    from app.main import app

    _, db, _ = ctx
    form_url = '/usuarios?novo=1'
    password = 'senha-para-cadastro-de-teste'
    admin_email = 'admin-atalho@test.local'
    collaborator_email = 'colaborador-atalho@test.local'
    with TestClient(app) as platform, TestClient(app) as admin:
        login(platform)
        csrf = token(platform.get('/clientes').text)
        create_client(platform, csrf, 'Empresa do cadastro')
        org_id = int(field_value(platform.get('/usuarios').text, 'form_org'))
        created_admin = platform.post('/usuarios', data={
            'csrf_field': csrf, 'form_org': org_id, 'name': 'Administrador',
            'email': admin_email, 'password': password, 'role': 'admin',
        })
        assert admin_email in created_admin.text
        create_client(platform, csrf, 'Outro ambiente do cadastro')
        other_org_id = field_value(platform.get('/usuarios').text, 'form_org')
        assert 'Adicionar usuários em Empresa do cadastro' in platform.get('/clientes').text

        select_url = f'/clientes/{org_id}/selecionar'
        denied = platform.post(select_url, data={'csrf_field': 'inválido', 'adicionar': '1'})
        assert denied.status_code == 403
        selected = platform.post(select_url, data={'csrf_field': csrf, 'adicionar': '1'}, follow_redirects=False)
        assert selected.headers['location'] == form_url
        form = platform.get(form_url)
        assert 'id="user-form" hidden' not in form.text
        assert 'Contas vinculadas a Empresa do cadastro.' in form.text
        assert int(field_value(form.text, 'form_org')) == org_id
        assert f'href="{form_url}"' in platform.get('/painel').text
        assert 'id="user-form" hidden' in platform.get('/usuarios').text

        switched = platform.post(f'/clientes/{other_org_id}/selecionar', data={'csrf_field': csrf},
                                 follow_redirects=False)
        assert switched.headers['location'] == '/painel'
        data = {'csrf_field': csrf, 'form_org': org_id, 'name': 'Colaborador adicional',
                'email': collaborator_email, 'password': password, 'role': 'editor'}
        rejected = platform.post('/usuarios', data=data)
        assert 'O ambiente ativo mudou' in rejected.text
        with db.connect() as conn:
            assert conn.execute('SELECT id FROM users WHERE email=?', (collaborator_email,)).fetchone() is None

        assert login(admin, admin_email, password).headers['location'] == '/'
        assert f'href="{form_url}"' in admin.get('/painel').text
        admin_form = admin.get(form_url)
        assert int(field_value(admin_form.text, 'form_org')) == org_id
        assert 'id="user-form" hidden' not in admin_form.text
        added = admin.post('/usuarios', data={**data, 'csrf_field': token(admin_form.text)})
        assert collaborator_email in added.text and admin_email in added.text
        with db.connect() as conn:
            user = conn.execute('SELECT org_id, role FROM users WHERE email=?', (collaborator_email,)).fetchone()
            assert (user['org_id'], user['role']) == (org_id, 'editor')


def test_password_change_and_reactivation_require_new_sessions(ctx):
    from app.main import app

    _, db, _ = ctx
    email = 'sessao-revisada@test.local'
    password = 'senha-inicial-teste-sessao'
    new_password = 'senha-alterada-teste-sessao'
    with TestClient(app) as admin, TestClient(app) as first, TestClient(app) as second:
        login(admin)
        csrf = token(admin.get('/clientes').text)
        create_client(admin, csrf, 'Empresa com sessões revisadas')
        admin.post('/usuarios', data={'csrf_field': csrf, 'name': 'Colaborador de teste',
                                     'email': email, 'password': password})
        for browser in (first, second):
            login(browser, email, password)
            assert browser.get('/conta').status_code == 200

        changed = first.post('/conta/senha', data={'csrf_field': token(first.get('/conta').text),
                                                  'old_password': password, 'new_password': new_password},
                             follow_redirects=False)
        assert changed.headers['location'] == '/login'
        assert second.get('/conta', follow_redirects=False).headers['location'] == '/login'
        login(second, email, new_password)
        assert second.get('/conta').status_code == 200

        with db.connect() as conn:
            user_id = conn.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()['id']
        toggle = f'/usuarios/{user_id}/alternar'
        for _ in range(2):
            assert admin.post(toggle, data={'csrf_field': csrf}, follow_redirects=False).status_code == 303
        assert second.get('/conta', follow_redirects=False).headers['location'] == '/login'
        login(second, email, new_password)
        assert second.get('/conta').status_code == 200


def test_settings_require_the_organization_shown_in_the_form(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Empresa que abriu configurações')
        form_org = field_value(client.get('/configuracoes').text, 'form_org')
        create_client(client, csrf, 'Empresa selecionada depois')
        settings = client.get('/configuracoes')
        active_id = field_value(settings.text, 'form_org')
        data = {'csrf_field': csrf, 'form_org': form_org}
        assert 'O ambiente ativo mudou' in client.post('/configuracoes', data={**data, 'name': 'Nome enviado'}).text
        logo = ('logo.png', b'\x89PNG\r\n\x1a\nlogo-do-teste', 'image/png')
        assert 'O ambiente ativo mudou' in client.post('/configuracoes/logo', data=data, files={'arquivo': logo}).text
        with db.connect() as conn:
            active = conn.execute('SELECT name,logo_path FROM organizations WHERE id=?', (active_id,)).fetchone()
            assert (active['name'], active['logo_path']) == ('Empresa selecionada depois', '')
        assert 'Logo atualizado' in client.post('/configuracoes/logo', data={**data, 'form_org': active_id},
                                                 files={'arquivo': logo}).text
        assert client.get('/configuracoes/logo').content == logo[1]


def test_ai_pilot_is_scoped_and_leaves_the_assessment_untouched(ctx, monkeypatch):
    from app import ai_pilot
    from app.main import app

    _, db, _ = ctx
    password = 'senha-perfil-ia-piloto'
    monkeypatch.setenv('SGSI_IA_LOCAL_URL', 'http://ollama:11434/v1')
    monkeypatch.setenv('SGSI_IA_LOCAL_MODELO', 'modelo-de-teste')
    used = []

    def local_response(provider, headers, payload):
        assert provider.name == 'local'
        used.append(payload)
        assert payload['messages'][-1]['content'] == '\n'.join(ai_pilot.SCENARIO)
        return {'choices': [{'message': {'content': ai_pilot.DEMO_DRAFT.model_dump_json()}}]}

    monkeypatch.setattr(ai_pilot, '_post_json', local_response)
    with TestClient(app) as platform, TestClient(app) as collaborator, TestClient(app) as viewer:
        assert platform.get(ai_pilot.PATH, follow_redirects=False).headers['location'] == '/login'
        login(platform)
        csrf = token(platform.get('/clientes').text)
        create_client(platform, csrf, 'Empresa teste privada da IA')
        with db.connect() as conn:
            item = conn.execute("SELECT * FROM assessments WHERE item_code='5.2' AND org_id=("
                                "SELECT id FROM organizations WHERE name=?)", ('Empresa teste privada da IA',)).fetchone()
            item_id, org_id = item['id'], item['org_id']
        assert 'Experimentar piloto de IA' in platform.get(f'/item/{item_id}').text
        for role in ('editor', 'viewer'):
            platform.post('/usuarios', data={'csrf_field': csrf, 'name': f'Piloto {role}', 'role': role,
                                             'email': f'piloto-{role}@test.local', 'password': password})
        login(viewer, 'piloto-viewer@test.local', password)
        assert 'Experimentar piloto de IA' not in viewer.get(f'/item/{item_id}').text
        assert viewer.get(ai_pilot.PATH).status_code == 403
        login(collaborator, 'piloto-editor@test.local', password)
        page = collaborator.get(ai_pilot.PATH)
        assert 'Cenário fictício' in page.text and 'Modelo local' in page.text
        data = {'csrf_field': token(page.text), 'form_org': org_id}
        assert collaborator.post(ai_pilot.PATH, data={**data, 'provider': 'local', 'csrf_field': 'inválido'}).status_code == 403
        assert 'O ambiente ativo mudou' in collaborator.post(ai_pilot.PATH, data={**data, 'form_org': org_id + 1,
                                                                                'provider': 'local'}).text
        assert 'Escolha um dos provedores' in collaborator.post(ai_pilot.PATH, data={**data, 'provider': 'outro'}).text
        demo = collaborator.post(ai_pilot.PATH, data={**data, 'provider': 'demo'})
        assert 'Minuta do processo' in demo.text and 'Evidências a reunir' in demo.text and not used
        result = collaborator.post(ai_pilot.PATH, data={**data, 'provider': 'local'})
        assert 'Minuta do processo' in result.text and 'Registro da divulgação' in result.text and len(used) == 1
        assert 'Empresa teste privada da IA' not in str(used)
        with db.connect() as conn:
            assert conn.execute('SELECT * FROM assessments WHERE id=?', (item_id,)).fetchone() == item
            assert conn.execute('SELECT COUNT(*) FROM assessment_drafts WHERE org_id=?', (org_id,)).fetchone()[0] == 0
            assert conn.execute('SELECT COUNT(*) FROM inventory_documents WHERE org_id=?', (org_id,)).fetchone()[0] == 0


def test_policy_process_edits_the_existing_draft_with_explicit_save(ctx, monkeypatch):
    import json

    from app import ai_pilot, assistencia
    from app.main import app

    _, db, _ = ctx
    monkeypatch.setenv('SGSI_IA_LOCAL_URL', 'http://ollama:11434/v1')
    monkeypatch.setenv('SGSI_IA_LOCAL_MODELO', 'modelo-teste-politica')
    requests = []

    def rewrite(provider, headers, payload):
        requests.append(json.loads(payload['messages'][-1]['content']))
        result = dict(preparacao='Texto reorganizado', aprovacao='Resposta automática a descartar',
                      divulgacao='Resposta automática a descartar', revisao='Resposta automática a descartar')
        return {'choices': [{'message': {'content': json.dumps(result)}}]}

    monkeypatch.setattr(ai_pilot, '_post_json', rewrite)
    with TestClient(app) as client, TestClient(app) as viewer:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Empresa do fluxo de política')
        route = assistencia.LEGACY_PATH
        page = client.get(route)
        org = int(field_value(page.text, 'form_org'))
        with db.connect() as conn:
            item = conn.execute("SELECT * FROM assessments WHERE org_id=? AND item_code='5.2'", (org,)).fetchone()
        item_url = f"/item/{item['id']}"
        assert 'Assistente de IA' in client.get(item_url).text
        client.post(item_url + '/rascunho', data={'csrf_field': csrf, 'status': 'em_andamento',
                                                'owner': 'Pessoa responsável', 'notes': 'Acompanhar revisão',
                                                'assessment_updated_at': item['updated_at'], 'implementation': 'Texto original'})
        page = client.get(route)
        form = {name: field_value(page.text, name) for name in ('form_org', 'revision', 'assessment_updated_at')}
        form.update(csrf_field=csrf, preparacao='A equipe de teste prepara a política', provider='local')
        assert client.post(route, data={**form, 'csrf_field': 'inválido'}).status_code == 403
        assert not requests
        generated = client.post(route, data=form)
        assert 'Texto reorganizado' in generated.text and 'A confirmar' in generated.text
        assert 'Resposta automática a descartar' not in generated.text
        assert requests == [dict(preparacao=form['preparacao'], aprovacao='', divulgacao='', revisao='')]
        with db.connect() as conn:
            assert json.loads(conn.execute('SELECT answers FROM assessment_drafts WHERE org_id=?', (org,)).fetchone()[0])['implementation'] == 'Texto original'
        client.post(route + '/rascunho', data={**form, 'implementation': 'Processo da equipe após edição'})
        denied = client.post(route + '/rascunho', data={**form, 'implementation': 'Tentativa de salvar revisão antiga'})
        assert 'Outra alteração foi salva' in denied.text
        with db.connect() as conn:
            saved = json.loads(conn.execute('SELECT answers FROM assessment_drafts WHERE org_id=?', (org,)).fetchone()[0])
            assert (saved['implementation'], saved['owner'], saved['notes'], saved['status']) == (
                'Processo da equipe após edição', 'Pessoa responsável', 'Acompanhar revisão', 'em_andamento')
            assert conn.execute('SELECT * FROM assessments WHERE id=?', (item['id'],)).fetchone() == item
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitura da política', 'role': 'viewer',
                                       'email': 'ver-politica@test.local', 'password': 'senha-leitura-politica'})
        login(viewer, 'ver-politica@test.local', 'senha-leitura-politica')
        assert viewer.get(route).status_code == 403
        assert viewer.post(route + '/rascunho', data={**form, 'implementation': 'Texto'}).status_code == 403


def test_policy_evidence_suggestions_use_current_inventory_metadata(ctx, monkeypatch):
    from app import assistencia, inventario
    from app.main import app

    _, db, _ = ctx
    route = assistencia.LEGACY_PATH
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Outra empresa das evidências 5.2')
        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Política de segurança da outra empresa', 'category': 'Política'},
                    files={'arquivo': ('outra.txt', b'Exemplo ficticio')})
        create_client(client, csrf, 'Empresa das evidências 5.2')
        title = 'Política de segurança da informação'
        fields = {'csrf_field': csrf, 'title': title, 'category': 'Política', 'version': '1.0'}
        uploaded = client.post('/inventario', data=fields, files={'arquivo': ('politica.txt', b'CONTEUDO-INTERNO-FICTICIO')},
                               follow_redirects=False)
        document_url = uploaded.headers['location']
        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Aprovação da política de férias', 'category': 'Ata'},
                    files={'arquivo': ('ferias.txt', b'Registro ficticio')})
        monkeypatch.setattr(inventario, 'storage_path', lambda *args: pytest.fail('Sugestão tentou abrir um arquivo'))
        page = client.get(route)
        assert title in page.text and 'Versão 1.0' in page.text
        assert 'CONTEUDO-INTERNO-FICTICIO' not in page.text
        assert 'política de férias' not in page.text and 'política de segurança da outra empresa' not in page.text
        names = ('document_id', 'assessment_id', 'version_id', 'document_updated_at', 'origem')
        old = {name: field_value(page.text, name) for name in names}
        assert client.post('/inventario/vinculos', data={**old, 'csrf_field': 'inválido'}).status_code == 403
        client.post(document_url, data={**fields, 'version': '2.0', 'updated_at': old['document_updated_at']})
        stale = client.post('/inventario/vinculos', data={**old, 'csrf_field': csrf})
        assert 'O documento mudou' in stale.text and 'Versão 2.0' in stale.text
        current = {name: field_value(stale.text, name) for name in names}
        linked = client.post('/inventario/vinculos', data={**current, 'csrf_field': csrf})
        assert 'Documento vinculado como evidência' in linked.text and 'Aguardando revisão' in linked.text
        assert title not in client.get(route).text
        with db.connect() as conn:
            assert conn.execute('SELECT COUNT(*) FROM inventory_links WHERE document_id=? AND assessment_id=?',
                                (current['document_id'], current['assessment_id'])).fetchone()[0] == 1


def test_assistance_opens_with_the_context_of_all_requirements_and_controls(ctx):
    from app import assistencia
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Ambiente da assistência completa')
        with db.connect() as conn:
            items = conn.execute('''SELECT a.* FROM assessments a JOIN organizations o ON o.id=a.org_id
                                    WHERE o.name=?''', ('Ambiente da assistência completa',)).fetchall()
        assert len(items) == 116
        for item in items:
            ass_url = assistencia.item_url(item['id'])
            assert f'href="{ass_url}">Assistente de IA' in client.get(f"/item/{item['id']}").text
            result = client.get(ass_url)
            assert result.status_code == 200
            assert result.context['item']['code'] == item['item_code']
            assert result.context['item']['kind'] == item['item_kind']
            assert result.context['questions'] and result.context['suggestion_groups']


def test_assistance_links_inventory_metadata_and_saves_for_other_items(ctx, monkeypatch):
    import json

    from app import ai_pilot, assistencia
    from app.main import app

    _, db, _ = ctx
    monkeypatch.setenv('OPENAI_API_KEY', 'openai-chave-ficticia-do-teste')
    monkeypatch.setenv('SGSI_IA_OPENAI_MODELO', 'modelo-de-teste')
    calls = []

    def model(provider, headers, payload):
        assert provider.name == 'openai'
        assert 'A.8.13' in payload['messages'][0]['content']
        answers = json.loads(payload['messages'][1]['content'])
        calls.append(answers)
        return {'choices': [{'message': {'content': json.dumps(dict.fromkeys(answers, 'Texto revisado pelo modelo'))}}]}

    monkeypatch.setattr(ai_pilot, '_post_json', model)
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Ambiente de backup e competência')
        with db.connect() as conn:
            oid = conn.execute('SELECT id FROM organizations WHERE name=?', ('Ambiente de backup e competência',)).fetchone()[0]
            selected = dict(conn.execute("SELECT item_code,id FROM assessments WHERE org_id=? AND item_code IN ('7.2','A.8.13')",
                                         (oid,)).fetchall())
        for title, category in (('Plano de capacitação', 'Procedimento'), ('Registro A.8.13', 'Registro'),
                                ('Relatório de backup semanal', 'Relatório'), ('Registro A.8.130', 'Registro'),
                                ('Política de classificação das informações', 'Política')):
            client.post('/inventario', data={'csrf_field': csrf, 'title': title, 'category': category},
                        files={'arquivo': ('dados.txt', b'ARQUIVO-PRIVADO-DE-TESTE')})
        competency = client.get(assistencia.item_url(selected['7.2'])).text
        assert 'Plano de capacitação' in competency and 'Relatório de backup semanal' not in competency
        backup_url = assistencia.item_url(selected['A.8.13'])
        backup = client.get(backup_url).text
        assert 'Registro A.8.13</a>' in backup and 'Relatório de backup semanal' in backup
        assert 'Registro A.8.130' not in backup and 'ARQUIVO-PRIVADO-DE-TESTE' not in backup
        assert 'Política de classificação das informações' not in backup
        form = {name: field_value(backup, name) for name in ('form_org', 'revision', 'assessment_updated_at')}
        form.update(csrf_field=csrf, preparacao='Uma descrição do teste de backup', provider='openai')
        generate = client.post(backup_url, data=form)
        assert 'Texto revisado pelo modelo' in generate.text
        assert calls == [dict(preparacao=form['preparacao'], aprovacao='', divulgacao='', revisao='')]
        save_url = assistencia.item_url(selected['A.8.13'], '/rascunho')
        saved = client.post(save_url, data={**form, 'implementation': 'Prática editada pela equipe'})
        assert 'Minuta salva no rascunho da avaliação A.8.13' in saved.text
        names = ('document_id', 'assessment_id', 'version_id', 'document_updated_at', 'origem')
        link = {name: field_value(saved.text, name) for name in names}
        linked = client.post('/inventario/vinculos', data={**link, 'csrf_field': csrf})
        assert 'Documento vinculado como evidência' in linked.text
        assert 'Aguardando revisão' in linked.text
        with db.connect() as conn:
            row = conn.execute('SELECT * FROM assessments WHERE org_id=? AND id=?', (oid, selected['A.8.13'])).fetchone()
            assert row['status'] == 'nao_iniciado' and row['applicable'] == 'a_definir'
        create_client(client, csrf, 'Ambiente sem acesso ao item anterior')
        assert client.get(backup_url).status_code == 404
        assert client.get('/assistencia').status_code == 404


def test_evidence_report_validates_citation_text_and_gaps(ctx):
    from app import ai_pilot, evidence_analysis

    preview = [{'ref': 'T1', 'text': 'Decisão registrada na ata de teste.', 'location': 'Página 1', 'source': 'anexo:1'}]
    citation = {'ref': 'T1', 'trecho': 'Decisão registrada'}
    located = dict(titulo='Registro da decisão', estado='localizado', explicacao='Texto no recorte.',
                   acao='', citacoes=[citation])
    report = evidence_analysis.Report.model_validate({'pontos': [located]})
    assert evidence_analysis.validate_report(report, preview)[0]['citacoes'][0]['location'] == 'Página 1'
    incorrect = {**located, 'citacoes': [{**citation, 'trecho': 'Texto de exemplo ausente do recorte.'}]}
    with pytest.raises(ai_pilot.PilotError, match='citação'):
        evidence_analysis.validate_report(evidence_analysis.Report.model_validate({'pontos': [incorrect]}), preview)
    gap = {**located, 'estado': 'nao_localizado', 'citacoes': []}
    with pytest.raises(ai_pilot.PilotError, match='incompleto'):
        evidence_analysis.validate_report(evidence_analysis.Report.model_validate({'pontos': [gap]}), preview)


def test_evidence_analysis_previews_then_records_gaps_and_expires_by_version(ctx, monkeypatch):
    import json

    from app import ai_pilot, evidence_analysis
    from app.main import app
    from test_evidence_analysis import sample_pdf

    _, db, _ = ctx
    monkeypatch.setenv('OPENAI_API_KEY', 'chave-ficticia-evidencias')
    monkeypatch.setenv('SGSI_IA_OPENAI_MODELO', 'modelo-teste-evidencias')
    sent = []

    def provider_response(provider, headers, payload):
        assert provider.name == 'openai'
        context = json.loads(payload['messages'][1]['content'])
        sent.append(context)
        assert context['item'] == '5.2'
        assert 'Empresa privada de evidências' not in str(context)
        assert 'Título confidencial' not in str(context)
        excerpts = {entry['ref']: entry['texto'] for entry in context['recortes']}
        assert len(excerpts) >= 2
        pdf_ref = next(ref for ref, text in excerpts.items() if 'Decisao registrada' in text)
        assert any('Texto de política' in text for text in excerpts.values())
        result = {'pontos': [
            dict(titulo='Aprovação', estado='localizado', explicacao='A decisão aparece entre os trechos.',
                 acao='', citacoes=[dict(ref=pdf_ref, trecho='Decisao registrada')]),
            dict(titulo='Divulgação', estado='nao_localizado', explicacao='O comunicado ainda precisa ser localizado.',
                 acao='Reúna o registro de publicação da política vigente.', citacoes=[]),
        ]}
        return {'choices': [{'message': {'content': json.dumps(result)}}]}

    monkeypatch.setattr(ai_pilot, '_post_json', provider_response)
    with TestClient(app) as client, TestClient(app) as viewer:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Empresa privada de evidências')
        with db.connect() as conn:
            item = conn.execute("""SELECT a.* FROM assessments a JOIN organizations o ON o.id=a.org_id
                                   WHERE o.name=? AND a.item_code='5.2'""", ('Empresa privada de evidências',)).fetchone()
        item_id, oid = item['id'], item['org_id']
        route = evidence_analysis.item_url(item_id)
        preview_route = evidence_analysis.item_url(item_id, evidence_analysis.PREVIEW_PATH)
        client.post(f'/item/{item_id}/evidencias', data={'csrf_field': csrf},
                    files={'arquivo': ('ata.pdf', sample_pdf('Decisao registrada na ata de teste.'))})
        doc = Document()
        doc.add_paragraph('Texto de política preparado pela equipe.')
        out = io.BytesIO()
        doc.save(out)
        metadata = {'csrf_field': csrf, 'title': 'Título confidencial', 'category': 'Política', 'version': '1.0'}
        client.post('/inventario', data={**metadata, 'assessment_id': item_id},
                    files={'arquivo': ('politica.docx', out.getvalue())})
        screen = client.get(route)
        keys = re.findall(r'name="sources" value="([^"]+)"', screen.text)
        form = {'csrf_field': csrf, 'form_org': oid, 'provider': 'openai', 'sources': keys}
        assert len(keys) == 2
        assert client.post(preview_route, data={**form, 'csrf_field': 'inválido'}).status_code == 403
        preview = client.post(preview_route, data=form)
        assert 'Prévia do envio' in preview.text and 'Página 1' in preview.text
        assert 'Texto de política preparado pela equipe.' in preview.text and not sent
        confirmation = field_value(preview.text, 'confirmation')
        submit = {'csrf_field': csrf, 'form_org': oid, 'confirmation': confirmation}
        assert 'A prévia expirou ou é inválida' in client.post(route, data={**submit, 'confirmation': 'inválida'}).text
        assert not sent
        analyzed = client.post(route, data=submit)
        assert 'Análise registrada' in analyzed.text and 'Reúna o registro de publicação' in analyzed.text and len(sent) == 1
        assert 'Reúna o registro de publicação' in client.get('/verificacao?q=5.2').text
        assert 'Os arquivos anexados ou vinculados mudaram' not in client.get('/verificacao?q=5.2').text
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitor evidências IA', 'role': 'viewer',
                                       'email': 'leitor-evidencias-ia@test.local', 'password': 'senha-evidencias-leitura'})
        login(viewer, 'leitor-evidencias-ia@test.local', 'senha-evidencias-leitura')
        view = viewer.get(route)
        assert 'Reúna o registro de publicação' in view.text and 'Preparar prévia dos trechos' not in view.text
        assert viewer.post(preview_route, data=form).status_code == 403
        with db.connect() as conn:
            document = conn.execute('SELECT id,updated_at FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()
            assert conn.execute('SELECT COUNT(*) FROM assessment_evidence_reviews WHERE org_id=?', (oid,)).fetchone()[0] == 0
        client.post(f"/inventario/{document['id']}", data={**metadata, 'version': '2.0', 'updated_at': document['updated_at']})
        assert 'As evidências do item mudaram' in client.get(route).text
        checklist = client.get('/verificacao?q=5.2').text
        assert 'Atualizar análise de evidências' in checklist and 'Reúna o registro de publicação' not in checklist
        assert 'As evidências, a análise ou o provedor mudaram' in client.post(route, data=submit).text
        assert len(sent) == 1
        create_client(client, csrf, 'Empresa sem acesso às evidências analisadas')
        assert client.get(route).status_code == 404


def test_guided_assessment(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as platform:
        login(platform)
        csrf = token(platform.get('/clientes').text)
        create_client(platform, csrf, 'Jornada Alfa')
        with db.connect() as conn:
            oid = conn.execute('SELECT id FROM organizations WHERE name=?', ('Jornada Alfa',)).fetchone()['id']
            item = conn.execute('SELECT id FROM assessments WHERE org_id=? AND item_code=?', (oid, 'A.5.1')).fetchone()['id']
        url = f'/item/{item}'
        for role in ('editor', 'viewer'):
            result = platform.post('/usuarios', data={
                'csrf_field': csrf, 'name': role.title(), 'email': f'{role}-jornada@test.local',
                'password': f'password-for-{role}-jornada', 'role': role,
            }, follow_redirects=False)
            assert result.status_code == 303

        platform.get(f'{url}?etapa=resposta')
        with TestClient(app) as editor, TestClient(app) as viewer:
            login(editor, 'editor-jornada@test.local', 'password-for-editor-jornada')
            login(viewer, 'viewer-jornada@test.local', 'password-for-viewer-jornada')
            form = editor.get(url).text
            editor_csrf = token(form)
            data = {
                'csrf_field': editor_csrf, 'revision': field_value(form, 'revision'),
                'assessment_updated_at': field_value(form, 'assessment_updated_at'),
                'status': 'concluido', 'applicable': 'sim', 'owner': 'Equipe SGSI',
                'implementation': 'Política revisada a cada trimestre e registrada em ata.',
                'next_step': 'evidencias',
            }
            assert editor.post(f'{url}/rascunho', data={**data, 'csrf_field': 'invalid'}).status_code == 403
            saved = editor.post(f'{url}/rascunho', data=data, follow_redirects=False)
            assert saved.headers['location'] == f'{url}?etapa=evidencias'
            stale = editor.post(f'{url}/rascunho', data={**data, 'implementation': 'Texto obsoleto'})
            assert 'Outra alteração foi salva' in stale.text
            assert data['implementation'] in stale.text
            assert 'Texto obsoleto' not in stale.text

            assert 'Retomar rascunho A.5.1' in editor.get('/itens/controle').text
            assert 'Retomar rascunho A.5.1' not in viewer.get('/itens/controle').text
            assert data['implementation'] not in viewer.get(url).text
            viewer_csrf = token(viewer.get(url).text)
            assert viewer.post(f'{url}/rascunho', data={**data, 'csrf_field': viewer_csrf}).status_code == 403
            assert viewer.post(f'{url}/confirmar', data={'csrf_field': viewer_csrf, 'revision': 'x'}).status_code == 403

            editor.post('/logout', data={'csrf_field': editor_csrf})
            login(editor, 'editor-jornada@test.local', 'password-for-editor-jornada')
            resumed = editor.get(url).text
            assert 'Evidências deste item' in resumed and 'Rascunho salvo em' in resumed
            review = editor.get(f'{url}?etapa=revisao').text
            assert 'Anexe pelo menos uma evidência' in review and 'Justifique a inclusão' in review
            response = editor.get(f'{url}?etapa=resposta').text
            editor_csrf = token(response)
            first_revision = field_value(response, 'revision')
            updated = {**data, 'csrf_field': editor_csrf, 'revision': first_revision,
                       'applicability_reason': 'A diretriz se aplica a todos os processos no escopo.'}
            assert editor.post(f'{url}/rascunho', data=updated, follow_redirects=False).status_code == 303
            response = editor.get(f'{url}?etapa=resposta').text
            revision = field_value(response, 'revision')
            assert revision != first_revision
            confirmation = {'revision': revision, 'csrf_field': editor_csrf}
            assert 'Anexe pelo menos uma evidência' in editor.post(f'{url}/confirmar', data=confirmation).text

            invalid = editor.post(f'{url}/evidencias', data={'csrf_field': editor_csrf},
                                  files={'arquivo': ('arquivo.pdf', b'invalid', 'application/pdf')})
            assert 'PDF inválido' in invalid.text
            attachment = b'Ata da revisao da politica'
            valid = editor.post(f'{url}/evidencias', data={'csrf_field': editor_csrf, 'note': 'Ata da revisão'},
                                files={'arquivo': ('ata.txt', attachment, 'text/plain')})
            assert 'ata.txt' in valid.text and 'Ver SHA-256' in valid.text and 'Editor' in valid.text
            review = editor.get(url).text
            assert 'Revise a avaliação' in review and 'Confirmar avaliação' in review
            assert 'A avaliação ou o rascunho mudou' in editor.post(
                f'{url}/confirmar', data={**confirmation, 'revision': first_revision}).text

            create_client(platform, csrf, 'Jornada Beta')
            for path in (url, f'{url}?etapa=revisao', f'{url}?etapa=evidencias'):
                assert platform.get(path).status_code == 404
            assert platform.post(f'{url}/rascunho', data={**updated, 'csrf_field': csrf}).status_code == 404
            assert platform.post(f'{url}/confirmar', data={**confirmation, 'csrf_field': csrf}).status_code == 404
            assert platform.post(f'{url}/evidencias', data={'csrf_field': csrf},
                                 files={'arquivo': ('ata.txt', attachment, 'text/plain')}).status_code == 404
            assert 'Política revisada a cada trimestre' not in platform.get('/relatorio/exportar.csv').text

            assert editor.post(f'{url}/confirmar', data={**confirmation, 'csrf_field': 'invalid'}).status_code == 403
            assert 'Avaliação atualizada com sucesso' in editor.post(f'{url}/confirmar', data=confirmation).text
            assert data['implementation'] in viewer.get(url).text
            with db.connect() as conn:
                assert conn.execute('SELECT status FROM assessments WHERE id=?', (item,)).fetchone()['status'] == 'concluido'
                assert not conn.execute('SELECT 1 FROM assessment_drafts WHERE org_id=? AND assessment_id=?', (oid, item)).fetchone()
                evidence = conn.execute('SELECT id FROM evidences WHERE org_id=? AND assessment_id=?', (oid, item)).fetchone()['id']
            download = f'/evidencias/{evidence}/baixar'
            remove = f'/evidencias/{evidence}/excluir'
            assert viewer.get(download).content == attachment
            assert platform.get(download).status_code == 404
            assert platform.post(remove, data={'csrf_field': csrf}).status_code == 404
            assert viewer.post(remove, data={'csrf_field': viewer_csrf}).status_code == 403
            assert 'evidência substituta' in editor.post(remove, data={'csrf_field': editor_csrf}).text
            assert editor.get(download).content == attachment
            with db.connect() as conn:
                assert conn.execute("SELECT 1 FROM audit_log WHERE org_id=? AND action='evidencia.baixada'", (oid,)).fetchone()


def test_draft_migration_preserves_legacy_assessments(ctx, monkeypatch, tmp_path):
    _, db, _ = ctx
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'legacy.sqlite3')
    monkeypatch.setattr(db, 'STORAGE_PATH', tmp_path / 'uploads')
    with db.connect() as conn:
        conn.executescript(db.DDL)
        oid = db.create_org(conn, 'Cliente legado', 'cliente-legado')
        conn.execute("UPDATE assessments SET implementation='Registro pré-existente' WHERE org_id=? AND item_code='4.1'", (oid,))
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 8
        assert conn.execute("SELECT implementation FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()[0] == 'Registro pré-existente'
        assert conn.execute('SELECT COUNT(*) FROM assessments WHERE org_id=?', (oid,)).fetchone()[0] == 116
        assert conn.execute('SELECT COUNT(*) FROM assessment_drafts').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM inventory_documents').fetchone()[0] == 0
        item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()['id']
        another_org = db.create_org(conn, 'Cliente errado', 'cliente-errado')
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute('INSERT INTO assessment_drafts VALUES (?,?,?,?,?,?)',
                         (another_org, item, '{}', 'revision', 'legacy-date', 'current-date'))


def test_document_provenance_uses_registered_tenant_answers(ctx):
    _, db, _ = ctx
    from app.main import app
    from app.documentos import paragraphs

    model = next(doc for doc in db.DOCS if doc['code'] == 'POL-01')
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Organização do Word')
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Organização do Word'").fetchone()['id']
            item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='A.5.1'", (oid,)).fetchone()['id']
        answer = {'csrf_field': csrf, 'status': 'em_andamento', 'applicable': 'sim',
                  'applicability_reason': 'Controle pertinente ao escopo.', 'implementation': 'Resposta registrada no SGSI.'}
        assert client.post(f'/item/{item}', data=answer, follow_redirects=False).status_code == 303
        form = client.get(f'/item/{item}?etapa=resposta').text
        assert client.post(f'/item/{item}/rascunho', data={
            **answer, 'assessment_updated_at': field_value(form, 'assessment_updated_at'),
            'implementation': 'Resposta confidencial ainda em rascunho.',
        }, follow_redirects=False).status_code == 303
        route = f'/modelos/{model["id"]}'
        model_page = client.get(route)
        assert 'Cadastro da organização · Nome' in model_page.text
        field = model['placeholders'].index('[CARGO]')
        data = {'csrf_field': csrf, 'version': '2.0', 'include_answers': 'sim', f'field_{field}': 'Cargo informado'}
        assert client.post(route + '/gerar', data=data, follow_redirects=False).headers['location'] == '/documentos'
        with db.connect() as conn:
            document = conn.execute('SELECT * FROM generated_documents WHERE org_id=?', (oid,)).fetchone()
        assert document['unfilled'] > 0
        download = f'/documentos/{document["id"]}/baixar'
        word = Document(io.BytesIO(client.get(download).content))
        content = '\n'.join(paragraph.text for paragraph in paragraphs(word))
        assert 'Organização do Word' in content and 'Cadastro da organização · Nome' in content
        assert 'Resposta registrada no SGSI.' in content and 'Resposta confidencial ainda em rascunho.' not in content
        assert 'Cargo informado' in content and 'Resposta informada no formulário' in content
        assert '[DD/MM/AAAA]' in content and 'Pendente de revisão' in content
        assert 'MINUTA |' in content
        approval = f'/documentos/{document["id"]}/aprovar'
        assert 'ainda possui campos não preenchidos' in client.post(approval, data={'csrf_field': csrf}).text
        create_client(client, csrf, 'Outro Cliente Word')
        assert client.get(download).status_code == 404
        assert client.post(approval, data={'csrf_field': csrf}).status_code == 404


def test_word_replacement_preserves_surrounding_runs():
    from app.documentos import replace_runwise

    paragraph = Document().add_paragraph()
    first = paragraph.add_run('Antes [NOME')
    first.bold = True
    second = paragraph.add_run('] depois [CARGO]')
    second.italic = True
    filled = replace_runwise(paragraph, {'[NOME]': 'Equipe [CARGO]', '[CARGO]': 'TI'})
    assert filled == {'[NOME]', '[CARGO]'}
    assert first.text == 'Antes Equipe [CARGO]' and first.bold
    assert second.text == ' depois TI' and second.italic


def test_journey_updates_after_recording_context(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client:
        assert client.get('/jornada', follow_redirects=False).headers['location'] == '/login'
        login(client)
        csrf = token(client.get('/clientes').text)
        client.post('/clientes', data={'csrf_field': csrf, 'name': 'Guia Primeiros Passos'})
        initial = client.get('/jornada').text
        assert 'Completar os dados da organização' in initial
        assert 'Liste os serviços, locais, sistemas e equipes' in initial
        assert 'Identifique a pessoa ou a área que coordena' in initial
        assert '93 pendências' in initial
        assert 'Já tenho documentos da empresa. Como usar?' in initial
        assert 'Completar os dados da organização' in client.get('/painel').text

        saved_profile = {'csrf_field': csrf, 'name': 'Guia Primeiros Passos',
                         'scope': 'Serviços prestados na sede', 'owner': 'Gerência de TI'}
        client.post('/configuracoes', data=saved_profile)
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Guia Primeiros Passos'").fetchone()['id']
            ids = {row['item_code']: row['id'] for row in conn.execute(
                "SELECT item_code,id FROM assessments WHERE org_id=?", (oid,))}
        first = f'/item/{ids["4.1"]}'
        second = f'/item/{ids["4.2"]}'
        guide = client.get('/jornada').text
        assert 'Completar os dados da organização' not in guide
        assert f'<a class="btn btn-primary" href="{first}?etapa=resposta">' in guide
        question = client.get(first).text
        assert 'O que reunir' in question and 'Análise de contexto datada' in question
        assert 'Contexto, Requisitos e Escopo do SGSI' in question
        model = next(doc for doc in db.DOCS if doc['code'] == 'MAN-01')
        assert '/modelos/' + model['id'] in question

        client.post(first, data={'csrf_field': csrf, 'status': 'em_andamento', 'implementation': 'Contexto discutido com a direção.'})
        guide = client.get('/jornada').text
        assert f'<a class="btn btn-primary" href="{first}?etapa=evidencias">' in guide
        client.post(first + '/evidencias', data={'csrf_field': csrf},
                    files={'arquivo': ('ata.txt', b'Ata de contexto', 'text/plain')})
        client.post(first, data={'csrf_field': csrf, 'status': 'concluido', 'implementation': 'Contexto discutido com a direção.'})
        guide = client.get('/jornada').text
        assert f'<a class="btn btn-primary" href="{second}?etapa=resposta">' in guide

        control = f'/item/{ids["A.5.1"]}'
        client.post(control, data={'csrf_field': csrf, 'status': 'em_andamento', 'applicable': 'sim'})
        assert 'Justificar inclusão · A.5.1' in client.get('/jornada').text
        assert 'Explique como o controle se relaciona aos riscos' in client.get(control).text
        client.post(control, data={'csrf_field': csrf, 'status': 'concluido', 'applicable': 'nao',
                                   'applicability_reason': 'Fora do escopo demonstrativo.'})
        assert 'Justificar inclusão · A.5.1' not in client.get('/jornada').text
        assert 'Vincular evidência · A.5.1' not in client.get('/jornada').text
        assert '92 pendências' in client.get('/jornada').text


def test_journey_documents_and_drafts_are_scoped(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        client.post('/clientes', data={'csrf_field': csrf, 'name': 'Jornada Organizacao A'})
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitor Guia',
                                      'email': 'viewer-guide@test.local', 'password': 'viewer-test-guide-password',
                                      'role': 'viewer'})
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Jornada Organizacao A'").fetchone()['id']
            item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()['id']
            conn.executemany('''INSERT INTO generated_documents
                (org_id,template_id,title,file_name,storage_name,doc_version,unfilled,status,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)''', [
                    (oid, 'modelo-de-teste', 'Minuta obsoleta da organização A', 'test.docx', 'old.docx', '1', 3, 'rascunho', db.timestamp()),
                    (oid, 'modelo-de-teste', 'Última minuta da organização A', 'test.docx', 'latest.docx', '2', 1, 'rascunho', db.timestamp()),
                ])
        url = f'/item/{item}'
        response = client.get(url).text
        client.post(url + '/rascunho', data={
            'csrf_field': csrf, 'status': 'em_andamento',
            'assessment_updated_at': field_value(response, 'assessment_updated_at'),
        })
        guide = client.get('/jornada').text
        assert 'Última minuta da organização A' in guide and 'Minuta obsoleta' not in guide
        assert 'Rascunho disponível' in guide
        with TestClient(app) as viewer:
            login(viewer, 'viewer-guide@test.local', 'viewer-test-guide-password')
            read_only = viewer.get('/jornada').text
            assert 'Rascunho disponível' not in read_only
            assert 'Peça ao administrador da organização' in read_only
            assert 'Preencher dados' not in read_only
        create_client(client, csrf, 'Jornada Organizacao B')
        other = client.get('/jornada').text
        assert 'Última minuta da organização A' not in other
        assert 'Rascunho disponível' not in other
        assert f'{url}?etapa=' not in other


def test_inventory_drives_requirement_gaps_and_evidence(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Inventário Guia')
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Inventário Guia'").fetchone()['id']
            ids = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)).fetchall())
        first = f'/item/{ids["4.1"]}'
        second = f'/item/{ids["4.2"]}'
        client.post(first, data={'csrf_field': csrf, 'status': 'em_andamento', 'implementation': 'Contexto avaliado pela direção.'})
        assert f'<a class="btn btn-primary" href="{first}?etapa=evidencias">' in client.get('/jornada').text
        form = client.get(f'/inventario/novo?item={ids["4.1"]}').text
        assert 'O arquivo será vinculado a 4.1' in form
        fields = {'csrf_field': csrf, 'title': 'Ata da avaliação de contexto', 'category': 'Ata',
                  'assessment_id': ids['4.1'], 'review_due': '2000-01-01'}
        rejected = client.post('/inventario', data=fields, files={'arquivo': ('ata.exe', b'Arquivo invalido')})
        assert 'Formato não permitido' in rejected.text
        assert 'Ata da avaliação de contexto' in rejected.text

        original = b'Ata interna para servir de exemplo.'
        uploaded = client.post('/inventario', data=fields, files={'arquivo': ('ata.txt', original)}, follow_redirects=False)
        assert uploaded.headers['location'] == first + '?etapa=evidencias#documentos-vinculados'
        with db.connect() as conn:
            document = conn.execute('SELECT * FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()
            assert conn.execute('SELECT COUNT(*) FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()[0] == 1
        detail = f'/inventario/{document["id"]}'
        assert client.get(detail + '/baixar').content == original

        link = {'csrf_field': csrf, 'document_id': document['id'], 'assessment_id': ids['4.2'], 'origem': 'item'}
        for _ in range(2):
            ret = client.post('/inventario/vinculos', data=link, follow_redirects=False)
            assert ret.headers['location'] == second + '?etapa=evidencias#documentos-vinculados'
        with db.connect() as conn:
            assert conn.execute('SELECT COUNT(*) FROM inventory_links WHERE org_id=?', (oid,)).fetchone()[0] == 2

        for url in (first, second):
            body = client.get(url + '?etapa=evidencias').text
            assert 'Ata da avaliação de contexto' in body
            assert 'Versão não informada' in body and 'Revisão vencida' in body
        guide = client.get('/jornada').text
        assert 'Consultar documentos vinculados · 4.1' in guide
        assert 'Consultar documentos vinculados · 4.2' in guide
        assert 'Versão não informada, Responsável não informado, Revisão vencida' in guide
        assert f'<a class="btn btn-primary" href="{first}?etapa=resposta">' in guide

        # A linked file supplies evidence, while administrative gaps remain visible.
        form = client.get(first + '?etapa=resposta').text
        client.post(first + '/rascunho', data={
            'csrf_field': csrf, 'assessment_updated_at': field_value(form, 'assessment_updated_at'),
            'status': 'concluido', 'implementation': 'Contexto avaliado pela direção.',
        })
        review = client.get(first + '?etapa=revisao').text
        assert 'Confirmar avaliação' in review
        result = client.post(first + '/confirmar', data={'csrf_field': csrf, 'revision': field_value(review, 'revision')})
        assert 'Avaliação atualizada com sucesso' in result.text
        assert 'ou atualize a situação' in client.post(detail + '/desvincular',
                                                        data={'csrf_field': csrf, 'assessment_id': ids['4.1']}).text
        assert 'depende deste arquivo' in client.post(detail + '/excluir', data={'csrf_field': csrf}).text

        edited = {'csrf_field': csrf, 'title': fields['title'], 'category': 'Ata', 'version': '2.0',
                  'owner': 'Equipe SGSI', 'review_due': '2099-04-01', 'updated_at': document['updated_at']}
        replacement = b'Ata atualizada revisada pela equipe.'
        assert 'Documento atualizado' in client.post(detail, data=edited, files={'arquivo': ('ata-revisada.txt', replacement)}).text
        assert 'mudou em outra sessão' in client.post(detail, data={**edited, 'version': 'obsoleta'}).text
        assert client.get(detail + '/baixar').content == replacement
        assert 'Consultar documentos vinculados · 4.1' not in client.get('/jornada').text
        assert 'ata-revisada.txt' in client.get(second + '?etapa=evidencias').text
        assert 'Ata da avaliação de contexto' not in client.get('/inventario?pendentes=true').text

        client.post(first + '/evidencias', data={'csrf_field': csrf}, files={'arquivo': ('evidencia.txt', b'Outro registro')})
        assert 'Documento arquivado' in client.post(detail + '/excluir', data={'csrf_field': csrf}).text
        assert client.get(detail + '/baixar').status_code == 404
        assert 'Outro registro' not in client.get(second + '?etapa=evidencias').text
        history = client.get(first + '?etapa=evidencias').text
        assert 'Versões registradas nas avaliações' in history
        with db.connect() as conn:
            v1 = conn.execute('SELECT id FROM inventory_versions WHERE org_id=? AND document_id=? AND revision=1',
                              (oid, document['id'])).fetchone()['id']
        assert f'{detail}/versoes/{v1}/baixar' in history
        assert client.get(f'{detail}/versoes/{v1}/baixar').content == original
        assert 'Ata da avaliação de contexto' in client.get('/inventario?arquivados=true').text


def test_inventory_isolated_by_organization_and_role(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client, TestClient(app) as reader:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Inventário Restrito')
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Inventário Restrito'").fetchone()['id']
            item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()['id']
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitor do inventário', 'role': 'viewer',
                                       'email': 'inventario-viewer@test.local', 'password': 'viewer-inventory-password'})
        fields = {'csrf_field': csrf, 'title': 'Ata de acesso restrito', 'category': 'Ata', 'assessment_id': item}
        payload = b'Somente para o cliente autorizado.'
        assert client.post('/inventario', data={**fields, 'csrf_field': 'errado'}, files={'arquivo': ('ata.txt', payload)}).status_code == 403
        client.post('/inventario', data=fields, files={'arquivo': ('ata.txt', payload)})
        with db.connect() as conn:
            did = conn.execute('SELECT id FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()[0]
        url = f'/inventario/{did}'
        login(reader, 'inventario-viewer@test.local', 'viewer-inventory-password')
        reader_csrf = token(reader.get(url).text)
        assert reader.get(url + '/baixar').content == payload
        assert reader.get('/inventario/novo').status_code == 403
        assert reader.post('/inventario/vinculos', data={'csrf_field': reader_csrf, 'document_id': did, 'assessment_id': item}).status_code == 403
        assert reader.post(url + '/excluir', data={'csrf_field': reader_csrf}).status_code == 403

        create_client(client, csrf, 'Inventário Outro Cliente')
        assert 'Ata de acesso restrito' not in client.get('/inventario').text
        assert 'Ata de acesso restrito' not in client.get('/jornada').text
        assert client.get(url).status_code == 404
        assert client.get(url + '/baixar').status_code == 404
        assert client.post('/inventario/vinculos', data={'csrf_field': csrf, 'document_id': did, 'assessment_id': item}).status_code == 404
        assert client.post('/inventario', data=fields, files={'arquivo': ('ata.txt', payload)}).status_code == 404
        with TestClient(app) as anonymous:
            assert anonymous.get(url + '/baixar', follow_redirects=False).headers['location'] == '/login'


def test_pending_queue_filters_deadlines_owner_and_organization(ctx):
    from datetime import timedelta
    from app.main import app

    _, db, _ = ctx
    today = db.local_date()
    with TestClient(app) as client:
        assert client.get('/pendencias', follow_redirects=False).headers['location'] == '/login'
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Equipe da Fila')
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Equipe da Fila'").fetchone()['id']
            ids = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)).fetchall())

        for code, offset in [('4.1', -1), ('4.2', 7), ('4.3', 8), ('5.3', 0)]:
            result = client.post(f'/item/{ids[code]}', data={
                'csrf_field': csrf, 'status': 'em_andamento', 'owner': 'Equipe de Segurança',
                'due_date': (today + timedelta(days=offset)).isoformat(),
            }, follow_redirects=False)
            assert result.status_code == 303
        client.post(f'/item/{ids["6.1"]}', data={'csrf_field': csrf, 'status': 'em_andamento',
                                                'owner': 'Equipe de Segurança'})
        client.post('/riscos', data={'csrf_field': csrf, 'title': 'Falha de comunicação interna',
                                     'probability': 2, 'impact': 4, 'treatment': 'mitigar', 'owner': 'Equipe de Segurança',
                                     'due_date': (today + timedelta(days=2)).isoformat()})
        owner_filter = {'responsavel': 'nome:equipe de segurança'}
        filtered = client.get('/pendencias', params=owner_filter).text
        assert 'Exibindo 1 a 6 de 6 pendências' in filtered
        hrefs = [f'/item/{ids[code]}?etapa=resposta' for code in ('4.1', '5.3', '4.2', '6.1', '4.3')]
        assert [filtered.index(href) for href in hrefs] == sorted(filtered.index(href) for href in hrefs)
        assert 'Vence hoje' in filtered
        assert client.get('/pendencias', params={**owner_filter, 'prazo': 'atrasadas'}).text.count('queue-row') == 1
        imminent = client.get('/pendencias', params={**owner_filter, 'prazo': 'proximas'}).text
        assert imminent.count('queue-row') == 3
        assert 'Falha de comunicação interna' in imminent and 'Em tratamento' not in imminent
        assert client.get('/pendencias', params={**owner_filter, 'prazo': 'futuras'}).text.count('queue-row') == 1
        assert client.get('/pendencias', params={**owner_filter, 'prazo': 'sem-prazo'}).text.count('queue-row') == 1
        assert 'Falha de comunicação interna' in client.get('/pendencias?q=comunicacao+interna').text

        with db.connect() as conn:
            risk = conn.execute('SELECT id FROM risks WHERE org_id=?', (oid,)).fetchone()['id']
        assert f'href="/riscos#risco-{risk}"' in imminent
        client.post(f'/riscos/{risk}/status', data={'csrf_field': csrf, 'status': 'tratado'})
        assert 'Falha de comunicação interna' not in client.get('/pendencias').text

        first = f'/item/{ids["4.1"]}'
        client.post(first + '/evidencias', data={'csrf_field': csrf}, files={'arquivo': ('ata.txt', b'Registro de exemplo')})
        client.post(first, data={'csrf_field': csrf, 'status': 'concluido', 'owner': 'Equipe de Segurança',
                                 'due_date': (today - timedelta(days=1)).isoformat(), 'implementation': 'Contexto analisado.'})
        assert 'Nenhuma pendência encontrada' in client.get('/pendencias', params={**owner_filter, 'prazo': 'atrasadas'}).text

        second_page = client.get('/pendencias?prazo=sem-prazo&pagina=2').text
        assert 'Exibindo 21 a 40' in second_page and 'prazo=sem-prazo&amp;pagina=3' in second_page
        create_client(client, csrf, 'Equipe Separada da Fila')
        other = client.get('/pendencias', params=owner_filter).text
        assert 'Equipe de Segurança' not in other
        assert f'/item/{ids["4.2"]}' not in other


def test_queue_shows_shared_document_once(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Documentos da Fila')
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Documentos da Fila'").fetchone()['id']
            ids = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)).fetchall())

        fields = {'csrf_field': csrf, 'title': 'Política de acesso da equipe', 'category': 'Política',
                  'owner': 'Comitê SGSI', 'review_due': '2000-01-01', 'assessment_id': ids['5.2']}
        client.post('/inventario', data=fields, files={'arquivo': ('politica.txt', b'Arquivo de politica ilustrativo.')})
        with db.connect() as conn:
            doc = conn.execute('SELECT id,updated_at FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()
        client.post('/inventario/vinculos', data={'csrf_field': csrf, 'document_id': doc['id'],
                                                 'assessment_id': ids['A.5.1']})
        params = {'q': 'politica de acesso da equipe', 'prazo': 'atrasadas'}
        queue = client.get('/pendencias', params=params).text
        assert queue.count('queue-row') == 1
        assert '5.2 · A.5.1' in queue and 'Comitê SGSI' in queue
        assert 'Versão não informada, Revisão vencida.' in queue
        assert f'href="/inventario/{doc["id"]}"' in queue

        client.post(f'/inventario/{doc["id"]}', data={
            **fields, 'updated_at': doc['updated_at'], 'version': '1.0', 'review_due': '2099-01-01',
        })
        assert 'Nenhuma pendência encontrada' in client.get('/pendencias', params=params).text
        upcoming = client.get('/pendencias', params={**params, 'prazo': 'futuras'}).text
        assert upcoming.count('queue-row') == 1 and 'Revisão programada' in upcoming


def test_inventory_migration_imports_existing_copy_without_adding_confirmations(ctx, monkeypatch, tmp_path):
    _, db, _ = ctx
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'legacy.sqlite3')
    monkeypatch.setattr(db, 'STORAGE_PATH', tmp_path / 'uploads')
    with db.connect() as conn:
        conn.executescript(db.DDL + db.MIGRATIONS[1] + db.MIGRATIONS[2] + 'PRAGMA user_version=2;')
        oid = db.create_org(conn, 'Cliente com inventário anterior', 'cliente-inventario-anterior')
        item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()['id']
        did = conn.execute('''INSERT INTO inventory_documents
            (org_id,title,category,version,original_name,storage_name,file_size,sha256,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)''',
            (oid,'Ata legada','Ata','2.0','ata.txt','legado.txt',14,'integridade legada',db.timestamp(),db.timestamp())).lastrowid
        conn.execute('INSERT INTO inventory_links VALUES (?,?,?,?)', (oid, did, item, db.timestamp()))
    path = db.STORAGE_PATH / f'org-{oid}' / 'inventory' / 'legado.txt'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'Arquivo legado')
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 8
        revision = conn.execute('SELECT * FROM inventory_versions WHERE org_id=? AND document_id=?', (oid, did)).fetchone()
        assert revision['revision'] == 1 and revision['version'] == '2.0'
        assert revision['created_by'] is None and revision['storage_name'] == 'legado.txt'
        assert conn.execute('SELECT COUNT(*) FROM inventory_versions').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM assessment_inventory_history').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM assessment_evidence').fetchone()[0] == 1
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert path.read_bytes() == b'Arquivo legado'


def test_inventory_reviews_and_assessments_retain_exact_version(ctx):
    _, db, _ = ctx
    from app.main import app

    with TestClient(app) as client, TestClient(app) as editor:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Versões e revisão')
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Editor das versões', 'role': 'editor',
                                       'email': 'version-editor@test.local', 'password': 'version-editor-password'})
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Versões e revisão'").fetchone()['id']
            iid = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='4.1'", (oid,)).fetchone()['id']
        fields = {'csrf_field': csrf, 'title': 'Ata com versões', 'category': 'Ata', 'version': '1.0'}
        original = b'Arquivo apresentado inicialmente.'
        result = client.post('/inventario', data={**fields, 'assessment_id': iid},
                             files={'arquivo': ('ata.txt', original)})
        assert 'Documento cadastrado e vinculado' in result.text
        with db.connect() as conn:
            did = conn.execute('SELECT id FROM inventory_documents WHERE org_id=?', (oid,)).fetchone()['id']
            v1 = conn.execute('SELECT id FROM inventory_versions WHERE org_id=? AND document_id=?',
                              (oid, did)).fetchone()['id']
        url = f'/inventario/{did}'
        review_url = f'{url}/versoes/{v1}/revisar'
        login(editor, 'version-editor@test.local', 'version-editor-password')
        page = editor.get(url).text
        assert 'Histórico de versões' in page and 'Registrar revisão' not in page
        assert editor.post(review_url, data={'csrf_field': token(page), 'note': 'Revisão proibida'}).status_code == 403
        assert client.post(review_url, data={'csrf_field': 'errado', 'note': 'Token incorreto'}).status_code == 403
        ok = client.post(review_url, data={'csrf_field': csrf, 'note': 'Conferida com a ata da direção.'})
        assert 'Revisão registrada para esta versão' in ok.text
        repeat = client.post(review_url, data={'csrf_field': csrf, 'note': 'Tentativa de substituir a revisão.'})
        assert 'Esta versão já tem uma revisão registrada' in repeat.text
        assert 'Conferida com a ata da direção.' in repeat.text and 'Tentativa de substituir a revisão.' not in repeat.text

        item = f'/item/{iid}'
        form = client.get(item + '?etapa=resposta').text
        client.post(item + '/rascunho', data={'csrf_field': csrf, 'status': 'concluido',
                    'implementation': 'Ata conferida com a direção.',
                    'assessment_updated_at': field_value(form, 'assessment_updated_at')})
        first_review = client.get(item + '?etapa=revisao').text
        params = {'csrf_field': csrf, 'revision': field_value(first_review, 'revision'),
                  'inventory_revision': field_value(first_review, 'inventory_revision')}
        client.post(item + '/confirmar', data=params)
        assert f'{url}/versoes/{v1}/baixar' in client.get(item + '?etapa=evidencias').text

        form = client.get(item + '?etapa=resposta').text
        client.post(item + '/rascunho', data={'csrf_field': csrf, 'status': 'concluido',
                    'implementation': 'Ata conferida e atualizada.',
                    'assessment_updated_at': field_value(form, 'assessment_updated_at')})
        stale_review = client.get(item + '?etapa=revisao').text
        params = {'csrf_field': csrf, 'revision': field_value(stale_review, 'revision'),
                  'inventory_revision': field_value(stale_review, 'inventory_revision')}
        updated_at = field_value(client.get(url).text, 'updated_at')
        replacement = b'Arquivo atualizado em outra sessao.'
        edit = {**fields, 'version': '2.0', 'updated_at': updated_at}
        client.post(url, data=edit, files={'arquivo': ('atualizada.txt', replacement)})
        assert client.get(f'{url}/versoes/{v1}/baixar').content == original
        stale = client.post(item + '/confirmar', data=params)
        assert 'Os documentos vinculados mudaram' in stale.text

        latest = client.get(item + '?etapa=revisao').text
        assert 'Cópia 2 · Versão 2.0' in latest
        client.post(item + '/confirmar', data={**params, 'inventory_revision': field_value(latest, 'inventory_revision')})
        with db.connect() as conn:
            versions = conn.execute('SELECT id FROM inventory_versions WHERE org_id=? AND document_id=? ORDER BY revision',
                                    (oid, did)).fetchall()
            v2 = versions[1]['id']
            rows = conn.execute('SELECT version_id FROM assessment_inventory_history WHERE org_id=? ORDER BY recorded_at',
                                (oid,)).fetchall()
            assert [row['version_id'] for row in rows] == [v1, v2]
            assert conn.execute('SELECT COUNT(*) FROM inventory_version_reviews WHERE org_id=?', (oid,)).fetchone()[0] == 1
        assert client.get(url + '/baixar').content == replacement
        assert 'Revisão pendente' in client.get(url).text

        fields = {**edit, 'updated_at': field_value(client.get(url).text, 'updated_at'), 'owner': 'Segurança'}
        client.post(url, data=fields)
        with db.connect() as conn:
            assert conn.execute('SELECT COUNT(*) FROM inventory_versions WHERE org_id=?', (oid,)).fetchone()[0] == 2

        create_client(client, csrf, 'Versões de outro cliente')
        assert client.get(f'{url}/versoes/{v1}/baixar').status_code == 404
        assert client.post(review_url, data={'csrf_field': csrf, 'note': 'Outra organização'}).status_code == 404


def test_audit_and_management_review_drive_action_queue(ctx):
    from datetime import timedelta
    from app.main import app

    _, db, _ = ctx
    today = db.local_date().isoformat()
    due = (db.local_date() - timedelta(days=1)).isoformat()
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Organização de auditoria')
        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Evidência da auditoria', 'category': 'Ata',
                                         'version': '1.0'}, files={'arquivo': ('ata.txt', b'Registro para auditoria.')})
        with db.connect() as conn:
            oid = conn.execute("SELECT id FROM organizations WHERE name='Organização de auditoria'").fetchone()['id']
            document = conn.execute('SELECT id,document_id FROM inventory_versions WHERE org_id=?', (oid,)).fetchone()
            item = conn.execute("SELECT id FROM assessments WHERE org_id=? AND item_code='A.5.1'", (oid,)).fetchone()['id']

        audit_form = {'csrf_field': csrf, 'title': 'Auditoria interna de segurança', 'scope': 'Políticas da sede.',
                      'criteria': 'Política interna vigente e requisitos selecionados.', 'auditor': 'Equipe auditora',
                      'scheduled_on': today, 'status': 'planejada', 'report_version_id': document['id']}
        created = client.post('/auditorias/salvar', data=audit_form, follow_redirects=False)
        audit = created.headers['location']
        aid = int(audit.rsplit('/', 1)[1])
        assert 'Auditoria interna de segurança' in client.get('/auditorias').text
        assert 'Abrir auditoria · Auditoria interna de segurança' in client.get('/pendencias?q=auditoria+interna+de+seguranca').text
        draft = client.get(audit).text
        assert 'Baixar relatório' in draft
        invalid = client.post('/auditorias/salvar', data={**audit_form, 'audit_id': aid, 'status': 'concluida',
                                                          'updated_at': field_value(draft, 'updated_at')})
        assert 'Registre o resultado da auditoria' in invalid.text

        finding = client.post(audit + '/achados', data={
            'csrf_field': csrf, 'title': 'Comunicação da política sem registro',
            'kind': 'nao_conformidade', 'description': 'A amostra não apresentou registro de comunicação.',
            'assessment_id': item, 'evidence_version_id': document['id'],
        }, follow_redirects=False)
        fid = int(finding.headers['location'].rsplit('-', 1)[1])
        assert 'Defina a ação corretiva' in client.get('/pendencias?q=comunicacao+da+politica+sem+registro').text
        checklist = client.get('/verificacao?q=10.2').text
        assert 'Ação a definir · Comunicação da política sem registro' in checklist
        assert f'{audit}#achado-{fid}' in checklist

        action = {'csrf_field': csrf, 'finding_id': fid, 'description': 'Registrar a divulgação no portal interno.',
                  'owner': 'Gestão SGSI', 'due_date': due, 'status': 'aberta', 'correction': 'Aviso distribuído.'}
        saved = client.post('/auditorias/acoes/salvar', data=action, follow_redirects=False)
        gid = int(saved.headers['location'].rsplit('-', 1)[1])
        task = client.get('/pendencias', params={'responsavel': 'nome:gestão sgsi', 'prazo': 'atrasadas'}).text
        assert 'Registrar a divulgação no portal interno.' in task and f'{audit}#acao-{gid}' in task
        with db.connect() as conn:
            proof_stamp = conn.execute('SELECT updated_at FROM governance_actions WHERE org_id=? AND id=?',
                                       (oid, gid)).fetchone()[0]
        update = {**action, 'action_id': gid, 'updated_at': proof_stamp, 'status': 'encerrada'}
        assert 'Registre o resultado da verificação' in client.post('/auditorias/acoes/salvar', data=update).text
        closed = client.post('/auditorias/acoes/salvar', data={
            **update, 'cause': 'O fluxo de publicação não previa registro.', 'verification': 'Amostra conferida no portal.',
            'verification_version_id': document['id'],
        })
        assert 'Amostra conferida no portal.' in closed.text and 'Encerrada em' in closed.text
        assert 'Baixar evidência da verificação' in closed.text
        assert 'O plano mudou em outra sessão' in client.post('/auditorias/salvar', data={
            **audit_form, 'audit_id': aid, 'updated_at': 'obsoleto',
        }).text
        assert 'Registrar a divulgação no portal interno.' not in client.get('/pendencias?q=registrar+a+divulgacao').text
        assert f'{audit}#acao-{gid}' not in client.get('/verificacao?q=10.2').text

        concluded = client.post('/auditorias/salvar', data={
            **audit_form, 'audit_id': aid, 'status': 'concluida', 'result': 'Amostra examinada e achado acompanhado.',
            'updated_at': field_value(client.get(audit).text, 'updated_at'),
        })
        assert 'Amostra examinada e achado acompanhado.' in concluded.text
        assert 'Abrir auditoria · Auditoria interna de segurança' not in client.get('/pendencias?q=auditoria+interna+de+seguranca').text

        review = client.post('/auditorias/direcao/salvar', data={
            'csrf_field': csrf, 'title': 'Reunião da direção', 'held_on': today, 'participants': 'Direção e SGSI',
            'inputs': 'Resultado da auditoria e riscos.', 'conclusions': 'Acompanhar a divulgação trimestral.',
            'audit_id': aid, 'minutes_version_id': document['id'],
        }, follow_redirects=False)
        review_url = review.headers['location']
        review_id = int(review_url.rsplit('/', 1)[1])
        assert 'Acompanhar a divulgação trimestral.' in client.get(review_url).text
        client.post('/auditorias/acoes/salvar', data={
            'csrf_field': csrf, 'review_id': review_id, 'description': 'Programar a comunicação trimestral.',
            'status': 'aberta', 'owner': 'Direção', 'due_date': today,
        })
        queue = client.get('/pendencias', params={'responsavel': 'nome:direção', 'prazo': 'proximas'}).text
        assert 'Programar a comunicação trimestral.' in queue and review_url in queue

        archive = client.post(f'/inventario/{document["document_id"]}/excluir', data={'csrf_field': csrf})
        assert 'Documento arquivado' in archive.text
        link = f'/inventario/{document["document_id"]}/versoes/{document["id"]}/baixar'
        assert link in client.get(audit).text and link in client.get(review_url).text
        assert client.get(link).content == b'Registro para auditoria.'


def test_governance_separates_organizations_and_blocks_viewer_writes(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client, TestClient(app) as viewer:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Auditoria restrita')
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitor de auditoria', 'role': 'viewer',
                                       'email': 'auditoria-viewer@test.local', 'password': 'auditoria-viewer-password'})
        audit_form = {'csrf_field': csrf, 'title': 'Auditoria reservada', 'scope': 'Sede', 'criteria': 'Política',
                      'scheduled_on': db.local_date().isoformat(), 'auditor': 'Equipe interna'}
        assert client.post('/auditorias/salvar', data={**audit_form, 'csrf_field': 'errado'}).status_code == 403
        created = client.post('/auditorias/salvar', data=audit_form, follow_redirects=False)
        audit = created.headers['location']
        aid = int(audit.rsplit('/', 1)[1])
        finding_form = {'csrf_field': csrf, 'title': 'Achado reservado', 'kind': 'observacao',
                        'description': 'Observação restrita.'}
        result = client.post(audit + '/achados', data=finding_form, follow_redirects=False)
        fid = int(result.headers['location'].rsplit('-', 1)[1])
        login(viewer, 'auditoria-viewer@test.local', 'auditoria-viewer-password')
        readable = viewer.get(audit).text
        assert 'Achado reservado' in readable and 'Adicionar achado' not in readable
        assert viewer.post('/auditorias/acoes/salvar', data={'csrf_field': token(readable), 'finding_id': fid,
                                                            'description': 'Ação proibida'}).status_code == 403

        create_client(client, csrf, 'Auditoria de outra organização')
        assert client.get(audit).status_code == 404
        assert client.post(audit + '/achados', data=finding_form).status_code == 404
        assert client.post('/auditorias/acoes/salvar', data={'csrf_field': csrf, 'finding_id': fid,
                                                           'description': 'Ação indevida'}).status_code == 404
        assert client.post('/auditorias/direcao/salvar', data={'csrf_field': csrf, 'title': 'Análise indevida',
                    'held_on': db.local_date().isoformat(), 'participants': 'Direção', 'conclusions': 'Decisões',
                    'audit_id': aid}).status_code == 404
        assert 'Auditoria reservada' not in client.get('/pendencias?q=auditoria+reservada').text
        with db.connect() as conn:
            assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_requirement_checklist_tracks_confirmed_assessment_and_inventory(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client:
        assert client.get('/verificacao', follow_redirects=False).headers['location'] == '/login'
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Organização da lista de verificação')

        page = client.get('/verificacao')
        assert page.status_code == 200 and '23 de 23 requisitos exibidos' in page.text
        assert page.context['pending'] == 23
        assert all(item['item_kind'] == 'requisito' for item in page.context['requirements'])
        assert '/verificacao' in client.get('/jornada').text
        assert not client.get('/verificacao?q=A.5.1').context['requirements']

        checklist_url = '/verificacao?q=politica'
        pending = client.get(checklist_url)
        item, = pending.context['requirements']
        assert item['item_code'] == '5.2' and item['pending_count'] == 3
        assert 'Política vigente, registro de aprovação' in pending.text
        url = f"/item/{item['id']}"
        assert f'{url}?etapa=resposta' in pending.text and f'{url}?etapa=evidencias' in pending.text

        response = client.get(url + '?etapa=resposta').text
        client.post(url + '/rascunho', data={
            'csrf_field': csrf, 'status': 'concluido', 'owner': 'Equipe de Segurança',
            'implementation': 'A direção publicou a política vigente no portal.',
            'assessment_updated_at': field_value(response, 'assessment_updated_at'),
        })
        draft = client.get(checklist_url)
        assert 'Retomar rascunho' in draft.text and draft.context['requirements'][0]['pending_count'] == 3
        assert 'Equipe de Segurança' not in draft.text
        created = client.post('/inventario', data={
            'csrf_field': csrf, 'title': 'Política vigente da organização', 'category': 'Política',
            'assessment_id': item['id'],
        }, files={'arquivo': ('politica.txt', b'Registro de teste.')}, follow_redirects=False)
        assert created.status_code == 303
        with db.connect() as conn:
            doc = conn.execute('SELECT d.id FROM inventory_documents d JOIN assessments a ON a.org_id=d.org_id '
                               'WHERE a.id=? AND d.title=?', (item['id'], 'Política vigente da organização')).fetchone()
        doc_url = f"/inventario/{doc['id']}"
        review = client.get(url + '?etapa=revisao').text
        client.post(url + '/confirmar', data={
            'csrf_field': csrf, 'revision': field_value(review, 'revision'),
            'inventory_revision': field_value(review, 'inventory_revision'),
        })
        checklist = client.get(checklist_url + '&situacao=pendentes')
        assert checklist.context['requirements'][0]['pending_count'] == 2
        assert 'Avaliação concluída' in checklist.text and 'Equipe de Segurança' in checklist.text
        assert f'{doc_url}#dados-do-documento' in checklist.text and 'Versão não informada' in checklist.text
        assert not client.get(checklist_url + '&situacao=em-dia').context['requirements']

        document = client.get(doc_url)
        client.post(doc_url, data={
            'csrf_field': csrf, 'updated_at': field_value(document.text, 'updated_at'),
            'title': 'Política vigente da organização', 'category': 'Política',
            'version': '1.0', 'owner': 'Equipe de Segurança', 'review_due': db.local_date().isoformat(),
        })
        with db.connect() as conn:
            current = conn.execute('SELECT id FROM inventory_current_versions WHERE document_id=?', (doc['id'],)).fetchone()
        client.post(f"{url}/evidencias/inventario/{current['id']}/revisar", data={
            'csrf_field': csrf, 'status': 'aceita', 'previous_review_id': 0,
        })
        up_to_date = client.get(checklist_url + '&situacao=em-dia')
        assert up_to_date.context['requirements'][0]['pending_count'] == 0
        assert 'Sem pendências' in up_to_date.text
        assert not client.get(checklist_url + '&situacao=pendentes').context['requirements']


def test_requirement_checklist_management_review_and_tenant_access(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client, TestClient(app) as reader:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Verificação com análise restrita')
        client.post('/usuarios', data={
            'csrf_field': csrf, 'name': 'Leitor da lista', 'role': 'viewer',
            'email': 'verificacao-leitor@test.local', 'password': 'verificacao-leitor-password',
        })

        checklist_url = '/verificacao?q=9.3'
        initial = client.get(checklist_url)
        assert '/auditorias/direcao/nova' in initial.text
        fields = {'csrf_field': csrf, 'title': 'Análise exclusiva da direção',
                  'held_on': db.local_date().isoformat(), 'participants': 'Diretoria',
                  'conclusions': 'Acompanhar os indicadores de segurança.'}
        response = client.post('/auditorias/direcao/salvar', data=fields, follow_redirects=False)
        url = response.headers['location']
        before = client.get(checklist_url)
        assert 'Reunião da direção registrada' in before.text and 'Vincular o arquivo das decisões' in before.text
        assert url + '#editar-analise' in before.text
        assert 'id="editar-analise"' in client.get(url).text

        login(reader, 'verificacao-leitor@test.local', 'verificacao-leitor-password')
        viewer_page = reader.get(checklist_url)
        assert viewer_page.status_code == 200 and 'Análise exclusiva da direção' in viewer_page.text
        assert url in viewer_page.text and '#editar-analise' not in viewer_page.text
        assert '/auditorias/nova' not in reader.get('/verificacao?q=9.2').text
        assert 'Registrar prática' not in viewer_page.text

        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Ata exclusiva', 'category': 'Ata'},
                    files={'arquivo': ('decisoes.txt', b'Decisoes da direcao.')})
        with db.connect() as conn:
            version = conn.execute('SELECT id FROM inventory_versions WHERE title=?', ('Ata exclusiva',)).fetchone()[0]
        client.post('/auditorias/direcao/salvar', data={
            **fields, 'review_id': url.rsplit('/', 1)[1], 'minutes_version_id': version,
            'updated_at': field_value(client.get(url).text, 'updated_at'),
        })
        updated = client.get(checklist_url)
        assert 'Arquivo das decisões vinculado' in updated.text and 'Vincular o arquivo das decisões' not in updated.text
        assert updated.context['requirements'][0]['pending_count'] == before.context['requirements'][0]['pending_count'] - 1

        create_client(client, csrf, 'Lista de outra organização')
        other = client.get(checklist_url)
        assert 'Análise exclusiva da direção' not in other.text and url not in other.text
        assert client.get(url).status_code == 404


def test_inventory_evidence_reviews_are_per_item_and_version(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Revisão de documentos vinculados')
        with db.connect() as conn:
            oid = conn.execute('SELECT id FROM organizations WHERE name=?', ('Revisão de documentos vinculados',)).fetchone()[0]
            ids = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)).fetchall())
        item, other = f"/item/{ids['5.2']}", f"/item/{ids['A.5.1']}"
        client.post(item, data={'csrf_field': csrf, 'status': 'em_andamento', 'owner': 'Equipe de Segurança',
                                'implementation': 'A política foi distribuída no portal da organização.'})

        original = b'Politica vigente para revisao.'
        fields = {'csrf_field': csrf, 'title': 'Política revisada por requisito', 'category': 'Política',
                  'version': '1.0', 'assessment_id': ids['5.2']}
        created = client.post('/inventario', data=fields, files={'arquivo': ('politica.txt', original)},
                              follow_redirects=False)
        assert created.status_code == 303
        with db.connect() as conn:
            doc = conn.execute('SELECT * FROM inventory_current_versions WHERE org_id=?', (oid,)).fetchone()
        doc_url = f"/inventario/{doc['document_id']}"
        client.post('/inventario/vinculos', data={'csrf_field': csrf, 'document_id': doc['document_id'],
                                                 'assessment_id': ids['A.5.1']})

        form = {'csrf_field': csrf, 'previous_review_id': 0, 'status': 'complementar'}
        review_url = f"{item}/evidencias/inventario/{doc['id']}/revisar"
        before = client.get('/verificacao?q=5.2').text
        assert 'Aguardando revisão · Política revisada por requisito' in before
        missing_note = client.post(review_url, data={**form, 'note': '   '})
        assert 'Informe qual documento ou informação' in missing_note.text
        instruction = 'Vincular o registro de aprovação desta versão.'
        saved = client.post(review_url, data={**form, 'note': instruction}, follow_redirects=False)
        anchor = f"{item}?etapa=evidencias#evidencia-inventario-{doc['document_id']}"
        assert saved.headers['location'] == anchor
        checklist = client.get('/verificacao?q=5.2')
        assert instruction in checklist.text
        assert checklist.context['requirements'][0]['next_check'].detail == instruction
        queue = client.get('/pendencias', params={'q': 'registro de aprovacao desta versao',
                                                  'responsavel': 'nome:equipe de segurança'})
        assert queue.text.count('queue-row') == 1 and anchor in queue.text
        assert 'Precisa de complemento' in queue.text and 'Equipe de Segurança' in queue.text
        unreviewed_control = client.get(other + '?etapa=evidencias')
        assert 'Aguardando revisão' in unreviewed_control.text and instruction not in unreviewed_control.text
        client.post(f"{other}/evidencias/inventario/{doc['id']}/revisar", data={**form, 'status': 'aceita'})
        assert instruction in client.get('/verificacao?q=5.2').text

        client.post(doc_url, data={**fields, 'version': '2.0',
                                  'updated_at': field_value(client.get(doc_url).text, 'updated_at')},
                    files={'arquivo': ('politica-atualizada.txt', b'Nova versao.')})
        stale_version = client.post(review_url, data={**form, 'status': 'aceita'})
        assert 'O documento mudou de versão' in stale_version.text
        current = client.get('/verificacao?q=5.2').text
        assert 'Aguardando revisão · Política revisada por requisito' in current and instruction not in current
        assert instruction not in client.get('/pendencias?q=registro+de+aprovacao+desta+versao').text
        evidence = client.get(item + '?etapa=evidencias').text
        prior_file = f"{doc_url}/versoes/{doc['id']}/baixar"
        assert 'Histórico de pareceres' in evidence and instruction in evidence and prior_file in evidence
        assert client.get(prior_file).content == original

        single_fields = {key: value for key, value in fields.items() if key != 'assessment_id'}
        single = client.post('/inventario', data={**single_fields, 'title': 'Documento com um parecer'},
                             files={'arquivo': ('single.txt', b'Evidencia preservada.')}, follow_redirects=False)
        single_url = single.headers['location']
        single_id = single_url.rsplit('/', 1)[1]
        client.post('/inventario/vinculos', data={'csrf_field': csrf, 'document_id': single_id,
                                                 'assessment_id': ids['5.2']})
        with db.connect() as conn:
            version = conn.execute('SELECT id FROM inventory_current_versions WHERE org_id=? AND document_id=?',
                                   (oid, single_id)).fetchone()[0]
        client.post(f'{item}/evidencias/inventario/{version}/revisar', data={**form, 'status': 'aceita'})
        archived = client.post(f'{single_url}/excluir', data={'csrf_field': csrf})
        assert 'Documento arquivado' in archived.text
        assert client.get(f'{single_url}/versoes/{version}/baixar').content == b'Evidencia preservada.'


def test_direct_evidence_reviews_validate_role_scope_and_stale_forms(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client, TestClient(app) as editor, TestClient(app) as viewer:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Pareceres de anexos reservados')
        for role in ('editor', 'viewer'):
            client.post('/usuarios', data={'csrf_field': csrf, 'name': f'Usuário {role}', 'role': role,
                                           'email': f'parecer-{role}@test.local', 'password': 'senha-teste-evidencia'})
        with db.connect() as conn:
            oid = conn.execute('SELECT id FROM organizations WHERE name=?', ('Pareceres de anexos reservados',)).fetchone()[0]
            ids = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)).fetchall())
        item = f"/item/{ids['7.2']}"
        client.post(item + '/evidencias', data={'csrf_field': csrf},
                    files={'arquivo': ('registro.txt', b'Capacitacao de exemplo.')})
        with db.connect() as conn:
            evidence_id = conn.execute('SELECT id FROM evidences WHERE org_id=?', (oid,)).fetchone()[0]
        target = f'/evidencias/anexo/{evidence_id}/revisar'
        form = {'csrf_field': csrf, 'previous_review_id': 0, 'status': 'aceita', 'note': '<b>Anexo conferido.</b>'}
        assert client.post(item + target, data={**form, 'csrf_field': 'errado'}).status_code == 403
        assert client.post(f"/item/{ids['7.3']}" + target, data=form).status_code == 404
        saved = client.post(item + target, data=form)
        assert 'Parecer registrado' in saved.text and '&lt;b&gt;Anexo conferido.&lt;/b&gt;' in saved.text
        stale = client.post(item + target, data={**form, 'status': 'complementar', 'note': 'Parecer obsoleto.'})
        assert 'O parecer mudou em outra sessão' in stale.text and 'Parecer obsoleto.' not in stale.text
        with db.connect() as conn:
            current, = conn.execute('SELECT id,status FROM assessment_evidence_reviews WHERE org_id=?', (oid,)).fetchall()
        assert current['status'] == 'aceita'
        assert 'Aceita · registro.txt' in client.get('/verificacao?q=7.2').text

        for user, role in ((editor, 'editor'), (viewer, 'viewer')):
            login(user, f'parecer-{role}@test.local', 'senha-teste-evidencia')
            readable = user.get(item + '?etapa=evidencias')
            assert 'Anexo conferido.' in readable.text and 'Salvar parecer' not in readable.text
            assert user.post(item + target, data={**form, 'csrf_field': token(readable.text),
                                                 'previous_review_id': current['id']}).status_code == 403

        update = client.post(item + target, data={**form, 'previous_review_id': current['id'],
                                                 'status': 'complementar', 'note': 'Indique a data do treinamento.'})
        assert 'Histórico de pareceres' in update.text and 'Indique a data do treinamento.' in update.text
        create_client(client, csrf, 'Outra organização para pareceres')
        assert client.post(item + target, data=form).status_code == 404
        assert 'Indique a data do treinamento.' not in client.get('/verificacao?q=7.2').text
        with db.connect() as conn:
            assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_dossier_exports_confirmed_evidence_and_governance_for_active_tenant(ctx):
    from zipfile import ZipFile
    from app.main import app

    _, db, _ = ctx
    today = db.local_date().isoformat()
    with TestClient(app) as client, TestClient(app) as reader:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Empresa do dossiê')
        client.post('/usuarios', data={'csrf_field': csrf, 'name': 'Leitor do dossiê', 'role': 'viewer',
                                       'email': 'dossie-leitor@test.local', 'password': 'senha-teste-do-dossie'})
        with db.connect() as conn:
            oid = conn.execute('SELECT id FROM organizations WHERE name=?', ('Empresa do dossiê',)).fetchone()[0]
            items = dict(conn.execute('SELECT item_code,id FROM assessments WHERE org_id=?', (oid,)))

        for code, name, payload, status in (
            ('5.2', 'politica-aceita.txt', b'Politica aceita.', 'aceita'),
            ('7.2', 'registro-pendente.txt', b'Registro incompleto.', 'complementar'),
            ('7.3', 'registro-sem-parecer.txt', b'Sem parecer.', ''),
        ):
            item_id = items[code]
            client.post(f'/item/{item_id}/evidencias', data={'csrf_field': csrf},
                        files={'arquivo': (name, payload)})
            if status:
                with db.connect() as conn:
                    evidence_id = conn.execute('SELECT id FROM evidences WHERE org_id=? AND assessment_id=?',
                                               (oid, item_id)).fetchone()[0]
                client.post(f'/item/{item_id}/evidencias/anexo/{evidence_id}/revisar', data={
                    'csrf_field': csrf, 'status': status, 'previous_review_id': 0, 'note': 'Parecer do requisito.',
                })
                if status == 'aceita':
                    accepted_id = evidence_id

        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Registro de auditoria', 'category': 'Relatório'},
                    files={'arquivo': ('relatorio.txt', b'Relatorio privado.')})
        with db.connect() as conn:
            report = conn.execute('SELECT id FROM inventory_versions WHERE org_id=?', (oid,)).fetchone()[0]
        audit = client.post('/auditorias/salvar', data={
            'csrf_field': csrf, 'title': 'Auditoria de acesso', 'scope': 'Acessos da sede',
            'criteria': 'Política vigente', 'auditor': 'Equipe auditora', 'scheduled_on': today,
            'status': 'concluida', 'result': 'Amostras de acesso conferidas.', 'report_version_id': report,
        }, follow_redirects=False).headers['location']
        finding = client.post(audit + '/achados', data={
            'csrf_field': csrf, 'title': 'Registro de revogação faltante', 'kind': 'nao_conformidade',
            'description': 'Faltou registrar a revogação de um acesso.', 'assessment_id': items['A.5.1'],
        }, follow_redirects=False).headers['location']
        client.post('/auditorias/acoes/salvar', data={
            'csrf_field': csrf, 'finding_id': finding.rsplit('-', 1)[1], 'owner': 'Segurança',
            'description': 'Formalizar revogação de acessos.', 'status': 'aberta', 'due_date': today,
        })
        client.post('/auditorias/direcao/salvar', data={
            'csrf_field': csrf, 'title': 'Reunião de análise crítica', 'held_on': today,
            'participants': 'Direção', 'conclusions': 'Reavaliar indicadores trimestralmente.',
            'audit_id': audit.rsplit('/', 1)[1], 'minutes_version_id': report,
        })

        url = '/relatorio/dossie'
        assert 'Baixar dossiê' in client.get('/relatorio').text
        assert client.post(url, data={'csrf_field': 'inválido'}).status_code == 403
        login(reader, 'dossie-leitor@test.local', 'senha-teste-do-dossie')
        reader_report = reader.get('/relatorio')
        assert 'Baixar dossiê' not in reader_report.text
        assert reader.post(url, data={'csrf_field': token(reader_report.text)}).status_code == 403

        result = client.post(url, data={'csrf_field': csrf})
        assert result.status_code == 200 and result.headers['content-type'] == 'application/zip'
        assert result.headers['cache-control'] == 'no-store'
        with ZipFile(io.BytesIO(result.content)) as bundle:
            index = bundle.read('indice.html').decode()
            for title in ('Empresa do dossiê', 'politica-aceita.txt', 'Auditoria de acesso',
                          'Registro de revogação faltante', 'Formalizar revogação de acessos.',
                          'Reavaliar indicadores trimestralmente.'):
                assert title in index
            assert 'registro-pendente.txt' not in index and 'registro-sem-parecer.txt' not in index
            assert bundle.read(f'arquivos/anexo-{accepted_id}.txt') == b'Politica aceita.'
            assert bundle.read(f'arquivos/versao-{report}.txt') == b'Relatorio privado.'
            assert len(bundle.namelist()) == 4
            soa = Document(io.BytesIO(bundle.read('soa.docx')))
            assert sum(len(table.rows)-1 for table in soa.tables) == 93
        with db.connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE org_id=? AND action='dossie.exportado'", (oid,)).fetchone()[0] == 1
        create_client(client, csrf, 'Outra empresa do dossiê')
        separated = client.post(url, data={'csrf_field': csrf})
        with ZipFile(io.BytesIO(separated.content)) as bundle:
            assert set(bundle.namelist()) == {'indice.html', 'soa.docx'}
            assert 'Empresa do dossiê' not in bundle.read('indice.html').decode()


def test_backup_restores_an_empty_volume_and_rejects_invalid_archives(ctx, monkeypatch, tmp_path):
    from hashlib import sha256
    from zipfile import ZipFile
    from app import backup

    _, db, _ = ctx
    source = tmp_path / 'source'
    target = tmp_path / 'target'
    source.mkdir()
    target.mkdir()
    monkeypatch.setattr(db, 'DB_PATH', source / 'sgsi.sqlite3')
    monkeypatch.setattr(db, 'STORAGE_PATH', source / 'uploads')
    db.init_db()
    payload = b'Evidencia da instalacao de teste.'
    with db.connect() as conn:
        oid = db.create_org(conn, 'Empresa restaurada', 'empresa-restaurada')
        item = conn.execute('SELECT id FROM assessments WHERE org_id=? LIMIT 1', (oid,)).fetchone()[0]
        conn.execute('''INSERT INTO evidences (org_id,assessment_id,original_name,storage_name,mime,file_size,sha256,created_at)
                        VALUES (?,?,?,?,?,?,?,?)''',
                     (oid, item, 'evidencia.txt', 'teste.txt', 'text/plain', len(payload),
                      sha256(payload).hexdigest(), db.timestamp()))
    relative = Path(f'org-{oid}/evidence/teste.txt')
    stored = db.STORAGE_PATH / relative
    stored.parent.mkdir(parents=True)
    stored.write_bytes(payload)
    data = io.BytesIO()
    backup.create(data)
    contents = data.getvalue()

    traversal = io.BytesIO(contents)
    with ZipFile(traversal, 'a') as archive:
        archive.writestr('../escape.txt', b'Arquivo fora do volume.')
    corrupt = io.BytesIO()
    with ZipFile(io.BytesIO(contents)) as valid, ZipFile(corrupt, 'w') as archive:
        for name in valid.namelist():
            archive.writestr(name, b'Arquivo modificado' if name.endswith('teste.txt') else valid.read(name))

    monkeypatch.setattr(db, 'DB_PATH', target / 'sgsi.sqlite3')
    monkeypatch.setattr(db, 'STORAGE_PATH', target / 'uploads')
    with pytest.raises(ValueError, match='caminho ou tipo'):
        backup.restore(io.BytesIO(traversal.getvalue()))
    with pytest.raises(ValueError, match='Falha na verificação'):
        backup.restore(io.BytesIO(corrupt.getvalue()))
    assert list(target.iterdir()) == []
    backup.restore(io.BytesIO(contents))
    with pytest.raises(ValueError, match='volume já contém dados'):
        backup.restore(io.BytesIO(contents))
    assert (db.STORAGE_PATH / relative).read_bytes() == payload
    with db.connect() as conn:
        assert conn.execute('SELECT name FROM organizations WHERE id=?', (oid,)).fetchone()[0] == 'Empresa restaurada'
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_getting_started_guides_profile_document_upload_and_next_step(ctx):
    from app.main import app

    _, db, _ = ctx
    start = '/primeiros-passos'
    with TestClient(app) as client:
        assert client.get(start, follow_redirects=False).headers['location'] == '/login'
        login(client)
        assert client.get(start, follow_redirects=False).headers['location'] == '/clientes'
        csrf = token(client.get('/clientes').text)
        client.post('/clientes', data={'csrf_field': csrf, 'name': 'Empresa no primeiro acesso', 'sector': 'Tecnologia'})
        assert f'href="{start}"' in client.get('/painel').text
        initial = client.get(start)
        assert initial.status_code == 200 and initial.context['step'] == 'organizacao'
        assert initial.text.count('Falta informar') == 3
        form = {'csrf_field': csrf, 'scope': 'Serviços e sistemas da sede.', 'owner': 'Equipe SGSI',
                'profile_version': field_value(initial.text, 'profile_version')}
        assert client.post(start + '/organizacao', data={**form, 'csrf_field': 'inválido'}).status_code == 403
        advance = client.post(start + '/organizacao', data=form, follow_redirects=False)
        assert advance.headers['location'] == start + '?etapa=documentos'

        partial = client.get(start)
        assert partial.context['missing_fields'] == ['Aprovador da alta direção']
        assert form['scope'] in partial.text
        stale = client.post(start + '/organizacao', data={**form, 'scope': 'Escopo obsoleto.'})
        assert 'Os dados ou o cliente ativo mudaram' in stale.text and 'Escopo obsoleto.' not in stale.text
        client.post(start + '/organizacao', data={**form, 'approver': 'Direção',
                    'profile_version': field_value(partial.text, 'profile_version')})
        assert client.get(start).context['step'] == 'documentos'
        org = client.get(start).context['profile']
        assert org['sector'] == 'Tecnologia'

        guide_url = start + '?etapa=documentos&documento=politica'
        guide = client.get(guide_url)
        selected = guide.context['selected_document']
        assert selected['code'] == '5.2' and 'Política vigente, registro de aprovação' in guide.text
        assert client.get(start + '?etapa=documentos&documento=desconhecido').status_code == 404
        upload = client.get(f"/inventario/novo?item={selected['item_id']}&origem=primeiros-passos")
        assert field_value(upload.text, 'origem') == 'primeiros-passos'
        fields = {'csrf_field': csrf, 'title': 'Política já usada pela equipe', 'category': 'Política',
                  'origem': 'primeiros-passos', 'starting_org': field_value(upload.text, 'starting_org'),
                  'assessment_id': selected['item_id']}
        invalid_file = client.post('/inventario', data=fields, files={'arquivo': ('politica.txt', b'')})
        assert 'Arquivo vazio' in invalid_file.text and field_value(invalid_file.text, 'origem') == fields['origem']
        registered = client.post('/inventario', data=fields, files={'arquivo': ('politica.txt', b'Politica de exemplo.')},
                                 follow_redirects=False)
        assert registered.headers['location'] == start + '?etapa=documentos#inventario-inicial'
        documents = client.get(guide_url)
        assert 'Já vinculado a 5.2' in documents.text and 'Política já usada pela equipe' in documents.text
        assert 'Versão não informada' in documents.text and 'Próxima revisão não informada' in documents.text
        doc, = documents.context['pending_documents']
        assert doc['link_count'] == 1

        next_url = start + '?etapa=proximos-passos'
        assert 'Completar os dados de Política já usada pela equipe' in client.get(next_url).text
        doc_url = f"/inventario/{doc['id']}"
        client.post(doc_url, data={**fields, 'version': '1.0', 'owner': 'Segurança',
                    'review_due': db.local_date().isoformat(), 'updated_at': field_value(client.get(doc_url).text, 'updated_at')})
        next_page = client.get(start)
        assert next_page.context['step'] == 'proximos-passos'
        assert next_page.context['suggested_task'].ref == '5.2'
        assert 'Este requisito já tem evidência vinculada.' in next_page.text
        assert 'Dados iniciais conferidos' in next_page.text
        assert next_page.context['pending_document_count'] == 0


def test_getting_started_uses_active_organization_and_existing_roles(ctx):
    from app.main import app

    _, db, _ = ctx
    url = '/primeiros-passos'
    with TestClient(app) as client, TestClient(app) as member:
        login(client)
        csrf = token(client.get('/clientes').text)
        client.post('/clientes', data={'csrf_field': csrf, 'name': 'Organização inicial restrita',
                                       'scope': 'Serviços da sede.', 'owner': 'Equipe SGSI'})
        profile = client.get(url + '?etapa=organizacao')
        version = field_value(profile.text, 'profile_version')
        first_id = profile.context['profile']['id']
        created = client.post('/inventario', data={'csrf_field': csrf, 'title': 'Documento externo da organização',
                                                  'category': 'Registro', 'version': '1.0', 'owner': 'Equipe'},
                              files={'arquivo': ('existente.txt', b'Documento existente.')}, follow_redirects=False)
        assert created.status_code == 303
        doc_url = created.headers['location']
        assert doc_url + '#vinculos' in client.get(url + '?etapa=documentos').text
        for role in ('editor', 'viewer'):
            client.post('/usuarios', data={'csrf_field': csrf, 'name': f'Papel inicial {role}', 'role': role,
                                           'email': f'inicio-{role}@test.local', 'password': 'senha-primeiro-acesso'})
            login(member, f'inicio-{role}@test.local', 'senha-primeiro-acesso')
            assert member.get(url).context['step'] == 'documentos'
            readable = member.get(url + '?etapa=organizacao')
            assert readable.status_code == 200 and 'Salvar e continuar' not in readable.text
            assert member.post(url + '/organizacao', data={'csrf_field': token(readable.text),
                                                           'profile_version': version}).status_code == 403
            example = member.get(url + '?etapa=documentos&documento=escopo').text
            assert ('Cadastrar arquivo e vincular' in example) == (role == 'editor')
            assert 'Há dados da empresa a completar' in example
            member.post('/logout', data={'csrf_field': token(readable.text)})

        create_client(client, csrf, 'Segunda organização para início')
        other = client.get(url + '?etapa=documentos')
        assert 'Documento externo da organização' not in other.text and doc_url not in other.text
        replay = client.post(url + '/organizacao', data={'csrf_field': csrf, 'profile_version': version,
                                                        'scope': 'Escopo do primeiro cliente.'})
        assert 'Os dados ou o cliente ativo mudaram' in replay.text
        stale_upload = client.post('/inventario', data={'csrf_field': csrf, 'origem': 'primeiros-passos',
                                                       'starting_org': first_id, 'title': 'Arquivo de outro cliente',
                                                       'category': 'Registro'}, files={'arquivo': ('existente.txt', b'Arquivo.')})
        assert 'O cliente ativo mudou' in stale_upload.text
        with db.connect() as conn:
            assert conn.execute('SELECT COUNT(*) FROM inventory_documents WHERE title=?',
                                ('Arquivo de outro cliente',)).fetchone()[0] == 0


def test_risk_residual_decision_soa_and_history(ctx):
    from app.main import app

    _, db, _ = ctx
    today = db.local_date().isoformat()
    with TestClient(app) as client:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Organização de tratamento de riscos')
        result = client.post('/riscos', data={
            'csrf_field': csrf, 'title': 'Conta ativa após desligamento', 'asset': 'Diretório corporativo',
            'probability': 4, 'impact': 5, 'treatment': 'mitigar',
        }, follow_redirects=False)
        url = result.headers['location']
        detail = client.get(url)
        assert detail.status_code == 200 and '20/25' in detail.text
        incomplete = {'csrf_field': csrf, 'revision': 1, 'previous_review': 0, 'probability': 2, 'impact': 3,
                      'verification': 'Registros de desligamento verificados.'}
        assert 'Informe o plano, o responsável pelo risco' in client.post(url + '/risco-residual', data=incomplete).text
        plan = {'csrf_field': csrf, 'revision': 1, 'treatment': 'mitigar', 'codes': 'A.5.18',
                'action_plan': 'Conferir a revogação de contas na lista de desligamentos.',
                'owner': 'Responsável de acessos', 'due_date': today}
        assert 'Use códigos existentes' in client.post(url + '/plano', data={**plan, 'codes': 'A.99.99'}).text
        saved_plan = client.post(url + '/plano', data=plan)
        assert 'Plano de tratamento salvo' in saved_plan.text and 'A.5.18' in saved_plan.text
        assert 'O plano foi atualizado' in client.post(url + '/plano', data=plan).text

        payload = b'Comprovacao de revogacao da conta.'
        evidence = client.post('/inventario', data={'csrf_field': csrf, 'title': 'Amostra de revogação',
                                                   'category': 'Registro', 'version': '1.0'},
                               files={'arquivo': ('revogacao.txt', payload)}, follow_redirects=False)
        doc_path = evidence.headers['location']
        with db.connect() as conn:
            version = conn.execute('SELECT id FROM inventory_versions WHERE document_id=?',
                                   (doc_path.rsplit('/', 1)[1],)).fetchone()[0]
        evaluation = {**incomplete, 'revision': 2, 'evidence_version_id': version}
        evaluated = client.post(url + '/risco-residual', data=evaluation)
        assert '6/25' in evaluated.text and 'Risco residual avaliado' in evaluated.text
        assert 'O plano ou a avaliação foi atualizado' in client.post(url + '/risco-residual', data=evaluation).text
        review_id = field_value(evaluated.text, 'review_id')
        proof = f'{doc_path}/versoes/{version}/baixar'
        assert proof in evaluated.text and client.get(proof).content == payload
        assert 'Aguardando decisão' in client.get('/pendencias?q=conta+ativa').text
        assert 'Registre a decisão do proprietário' in client.post(url + '/status', data={
            'csrf_field': csrf, 'status': 'tratado',
        }).text

        decision = {'csrf_field': csrf, 'review_id': review_id, 'decision': 'aceito',
                    'decision_owner': 'Marina da Segurança', 'decision_on': today,
                    'justification': 'A equipe confere as revogações e registra as exceções.'}
        assert client.post(url + '/decisao', data={**decision, 'csrf_field': 'inválido'}).status_code == 403
        invalid = client.post(url + '/decisao', data={**decision, 'decision_on': '2099-01-01'})
        assert 'Informe a decisão, o nome de quem decidiu' in invalid.text
        accepted = client.post(url + '/decisao', data=decision)
        assert 'Risco residual aceito' in accepted.text and decision['decision_owner'] in accepted.text
        assert 'Nenhuma pendência encontrada' in client.get('/pendencias?q=conta+ativa').text
        assert 'já recebeu uma decisão' in client.post(url + '/decisao', data=decision).text
        assert 'O plano ou a avaliação foi atualizado' in client.post(url + '/risco-residual', data={
            **evaluation, 'previous_review': review_id,
        }).text
        assert 'Conta ativa após desligamento' in client.get('/riscos?controle=A.5.18').text
        assert 'Conta ativa após desligamento' not in client.get('/riscos?controle=A.5.1').text

        client.post('/exportar/soa', data={'csrf_field': csrf})
        with db.connect() as conn:
            doc_id = conn.execute("SELECT id FROM generated_documents WHERE template_id='SOA' ORDER BY id DESC LIMIT 1").fetchone()[0]
        soa = Document(io.BytesIO(client.get(f'/documentos/{doc_id}/baixar').content))
        report = '\n'.join(p.text for p in soa.paragraphs)
        assert 'Riscos relacionados aos controles' in report and 'A.5.18' in report and 'Risco residual 6/25' in report
        assert decision['decision_owner'] in report

        archived = client.post(doc_path + '/excluir', data={'csrf_field': csrf})
        assert 'Documento arquivado' in archived.text
        assert client.get(proof).content == payload
        reopened = client.post(url + '/plano', data={**plan, 'revision': 2, 'action_plan': 'Aumentar a amostra verificada.'})
        assert 'Registre a avaliação para o plano atual.' in reopened.text
        assert 'Histórico de avaliações e decisões' in reopened.text and decision['justification'] in reopened.text
        assert proof in reopened.text and 'Em tratamento' in client.get('/pendencias?q=conta+ativa').text
        new_review = client.post(url + '/risco-residual', data={**incomplete, 'revision': 3})
        assert field_value(new_review.text, 'review_id') != review_id
        rework = client.post(url + '/decisao', data={
            **decision, 'review_id': field_value(new_review.text, 'review_id'), 'decision': 'reavaliar',
            'justification': 'Amplie a amostra antes de decidir.',
        })
        assert 'Tratamento a reavaliar' in rework.text and 'Tratamento a reavaliar' in client.get('/pendencias?q=conta+ativa').text


def test_risk_reviews_enforce_tenant_and_role(ctx):
    from app.main import app

    _, db, _ = ctx
    with TestClient(app) as client, TestClient(app) as editor, TestClient(app) as viewer:
        login(client)
        csrf = token(client.get('/clientes').text)
        create_client(client, csrf, 'Riscos privados de um cliente')
        for role in ('editor', 'viewer'):
            client.post('/usuarios', data={'csrf_field': csrf, 'name': f'Perfil de risco {role}', 'role': role,
                                           'email': f'risco-{role}@test.local', 'password': 'senha-perfil-de-riscos'})
        risk_form = {'csrf_field': csrf, 'title': 'Risco restrito de operação', 'probability': 3, 'impact': 5,
                     'treatment': 'mitigar', 'action_plan': 'Conferir a execução do plano.', 'owner': 'Gestão de TI'}
        url = client.post('/riscos', data=risk_form, follow_redirects=False).headers['location']
        fields = {'csrf_field': csrf, 'revision': 1, 'previous_review': 0, 'probability': 2, 'impact': 3,
                  'verification': 'Executamos as verificações.'}

        login(editor, 'risco-editor@test.local', 'senha-perfil-de-riscos')
        editor_page = editor.get(url)
        editor_csrf = token(editor_page.text)
        assert editor_page.status_code == 200 and 'Salvar avaliação residual' in editor_page.text
        evaluated = editor.post(url + '/risco-residual', data={**fields, 'csrf_field': editor_csrf})
        assert '6/25' in evaluated.text and 'Registrar decisão' not in evaluated.text
        decision = {'csrf_field': editor_csrf, 'review_id': field_value(client.get(url).text, 'review_id'),
                    'decision': 'aceito', 'decision_owner': 'Gestão de TI', 'decision_on': db.local_date().isoformat(),
                    'justification': 'Aceite registrado pela equipe.'}
        assert editor.post(url + '/decisao', data=decision).status_code == 403

        login(viewer, 'risco-viewer@test.local', 'senha-perfil-de-riscos')
        viewer_page = viewer.get(url)
        assert viewer_page.status_code == 200 and 'Salvar avaliação residual' not in viewer_page.text
        assert viewer.post(url + '/risco-residual', data={**fields, 'csrf_field': token(viewer_page.text)}).status_code == 403

        create_client(client, csrf, 'Riscos de outro cliente')
        assert client.get(url).status_code == 404
        assert client.post(url + '/risco-residual', data=fields).status_code == 404
        assert client.post(url + '/decisao', data={**decision, 'csrf_field': csrf}).status_code == 404
        client.post('/inventario', data={'csrf_field': csrf, 'title': 'Evidência de outro cliente', 'category': 'Registro'},
                    files={'arquivo': ('restrito.txt', b'Sem permissao cruzada.')})
        with db.connect() as conn:
            foreign_version = conn.execute("SELECT id FROM inventory_versions WHERE title='Evidência de outro cliente'").fetchone()[0]
        new_url = client.post('/riscos', data={**risk_form, 'title': 'Outro risco'}, follow_redirects=False).headers['location']
        wrong_review = client.post(new_url + '/decisao', data={**decision, 'csrf_field': csrf})
        assert 'A avaliação mudou ou já recebeu uma decisão' in wrong_review.text
        only_org = editor.post(url + '/risco-residual', data={**fields, 'csrf_field': editor_csrf,
                                                             'previous_review': decision['review_id'],
                                                             'evidence_version_id': foreign_version})
        assert only_org.status_code == 404
        assert 'Evidência de outro cliente' not in editor.get(url).text
        with db.connect() as conn:
            assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
