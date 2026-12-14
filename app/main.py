"""SGSI Flow: web MVP for multi-organization ISO 27001 journeys."""
import asyncio, csv, fcntl, hashlib, hmac, io, json, os, re, secrets, shutil, uuid
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlencode
from fastapi import FastAPI,Request,Form,UploadFile,File,Depends,HTTPException
from fastapi.responses import RedirectResponse,FileResponse,HTMLResponse,StreamingResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadData, URLSafeTimedSerializer
from starlette.middleware.sessions import SessionMiddleware
from starlette.background import BackgroundTask
from . import ai_pilot, assistencia, db, dossie, evidence_analysis, governanca, inicio, inventario, pendencias, revisao_evidencias, riscos, security, verificacao
from .documentos import generate,generate_soa,document_fields,approve_file
from .orientacao import applicability_task, build_journey, item_task, requirement_help, suggested_models

ROOT=Path(__file__).resolve().parents[1]
STATUSES={'nao_iniciado':'Não iniciado','em_andamento':'Em andamento','aguardando_evidencia':'Aguardando evidência','em_revisao':'Em revisão','concluido':'Concluído'}
APPLICABLE={'a_definir':'A definir','sim':'Aplicável','nao':'Não aplicável'}
GROUPS=['Organizacionais','Pessoas','Físicos','Tecnológicos']
ALLOWED_EXT={'.pdf','image/png','.png','.jpg','.jpeg','.docx','.xlsx','.csv','.txt'}
FILE_MAX=12*1024*1024
LOGO_MAX=2*1024*1024
VERSION = '0.17.0'
ITEM_STEPS = {'resposta': 'Responder', 'evidencias': 'Anexar evidências', 'revisao': 'Revisar'}
ADD_USER_URL = '/usuarios?novo=1'
ASSESSMENT_FIELDS = ('status', 'applicable', 'applicability_reason', 'implementation', 'owner', 'due_date', 'notes')

@asynccontextmanager
async def lifespan(app:FastAPI):
    db.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db.storage_lock_path().open('ab') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        db.init_db()
    yield

app=FastAPI(title='SGSI Flow • ISO 27001',version=VERSION,docs_url=None,redoc_url=None,lifespan=lifespan)
secret=os.getenv('SESSION_SECRET') or secrets.token_urlsafe(48)
evidence_preview = URLSafeTimedSerializer(secret, salt='sgsi-previa-evidencias-v1')
if not os.getenv('SESSION_SECRET'):
    print('[SEGURANÇA] SESSION_SECRET ausente: segredo temporário; configure para uso persistente.')
app.add_middleware(SessionMiddleware,secret_key=secret,session_cookie='sgsi_session',max_age=28800,
    https_only=os.getenv('COOKIE_SECURE','false').lower()=='true',same_site='lax')
app.add_middleware(security.RequestBodyLimitMiddleware, max_bytes=FILE_MAX+1024*1024,
                   path_limits={'/configuracoes/logo': LOGO_MAX+1024*1024, ai_pilot.PATH: 8*1024,
                                assistencia.PATH: 200*1024, assistencia.PATH+'/rascunho': 200*1024,
                                assistencia.LEGACY_PATH: 200*1024, assistencia.LEGACY_PATH+'/rascunho': 200*1024,
                                evidence_analysis.PATH: 8*1024, evidence_analysis.PREVIEW_PATH: 8*1024})
app.mount('/static',StaticFiles(directory=ROOT/'app'/'static'),name='static')
views=Jinja2Templates(directory=str(ROOT/'app'/'templates'))
views.env.filters['status_name']=lambda x:STATUSES.get(x,x)
views.env.filters['app_name']=lambda x:APPLICABLE.get(x,x)
views.env.filters['date_br']=lambda x:('-' if not x else (x[8:10]+'/'+x[5:7]+'/'+x[:4] if len(x)>=10 and x[4]=='-' else x))
views.env.filters['datetime_br'] = lambda value: datetime.fromisoformat(value).astimezone(db.LOCAL_TIMEZONE).strftime('%d/%m/%Y às %H:%M:%S')

@app.middleware('http')
async def security_headers(request,call_next):
    unlocked = (ai_pilot.PATH, assistencia.PATH, assistencia.LEGACY_PATH, evidence_analysis.PREVIEW_PATH, evidence_analysis.PATH)
    if request.method in security.WRITE_METHODS and request.scope['path'] not in unlocked:
        # Snapshot reads must see a consistent set of database rows and upload files.
        with db.storage_lock_path().open('rb') as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    await asyncio.sleep(0.1)
            response = await call_next(request)
    else:
        response = await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    response.headers['Cache-Control']='no-store'
    return response

def redirect(path):return RedirectResponse(url=path,status_code=303)

def flash(req,text,level='info'):
    req.session['flash']={'text':str(text),'level':level}

def csrf_token(req):
    if 'csrf' not in req.session:req.session['csrf']=secrets.token_urlsafe(30)
    return req.session['csrf']

def csrf(req,given):
    token=req.session.get('csrf','')
    if not token or not hmac.compare_digest(token.encode(), str(given or '').encode()):
        raise HTTPException(status_code=403,detail='Formulário expirado. Atualize a página e tente novamente.')

def logged(req):
    uid=req.session.get('uid')
    if not uid: return None
    with db.connect() as c:
        u=c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
    proof = req.session.get('proof')
    if u and isinstance(proof, str) and hmac.compare_digest(proof.encode(), security.session_proof(secret, u).encode()):
        return dict(u)
    req.session.clear()
    return None

def must_login(req):
    u=logged(req)
    if not u:raise HTTPException(status_code=401,detail='Sessão expirada. Acesse /login.')
    return u

def must_write(u):
    if u['role']=='viewer':raise HTTPException(403,detail='Acesso somente leitura')

def must_admin(u):
    if u['role'] not in ('platform','admin'):raise HTTPException(403,detail='Acesso exclusivo de administrador')

def tenant_id(req,user):
    if user['role']=='platform':
        oid=req.session.get('org_id')
        if not oid:return None
        with db.connect() as c:
            ok=c.execute('SELECT id FROM organizations WHERE id=?',(oid,)).fetchone()
            return int(oid) if ok else None
    return user['org_id']

def must_org(req,user):
    oid=tenant_id(req,user)
    if not oid:raise HTTPException(400,detail='Selecione um cliente em /clientes.')
    return oid

def form_matches_organization(req, oid, form_org):
    if form_org is None or form_org == oid:
        return True
    flash(req, 'O ambiente ativo mudou. Confira a empresa e envie o formulário novamente.', 'error')
    return False

def org_row(oid):
    with db.connect() as c:
        o=c.execute('SELECT * FROM organizations WHERE id=?',(oid,)).fetchone()
        return dict(o) if o else None

def page(req,name,user=None,**ctx):
    u=user or logged(req)
    oid=tenant_id(req,u) if u else None
    org=org_row(oid) if oid else None
    alert=req.session.pop('flash',None)
    context=dict(request=req,user=u,org=org,csrf=csrf_token(req),alert=alert,
       page=name,nav=ctx.pop('nav',''),status_options=STATUSES,app_options=APPLICABLE,
       current_year=date.today().year)
    context.update(ctx)
    return views.TemplateResponse(req,name,context)

def check_item(c,oid,item_id):
    row=c.execute('SELECT * FROM assessments WHERE id=? AND org_id=?',(item_id,oid)).fetchone()
    if not row:raise HTTPException(404,detail='Requisito não encontrado neste cliente')
    return dict(row)

def enrich(item):
    d=db.CATALOG_BY_KEY.get((item['item_kind'],item['item_code']),{})
    item.update(code=item['item_code'],kind=item['item_kind'],title=d.get('title',''),
        description=d.get('description',''),evidence_examples=d.get('evidence_examples',''),
        justification_hint=d.get('justification_hint',''),group=d.get('group',''),question=d.get('question',''))
    return item

def summary(c,oid):
    rows=c.execute('SELECT item_kind,status,COUNT(*) AS n FROM assessments WHERE org_id=? GROUP BY item_kind,status',(oid,)).fetchall()
    out={k:{'total':(93 if k=='controle' else 23),'done':0,'started':0,'pending':0} for k in ['controle','requisito']}
    for r in rows:
        kind=r['item_kind'];status=r['status'];n=r['n']
        if status=='concluido':out[kind]['done']+=n
        elif status=='nao_iniciado':out[kind]['pending']+=n
        else:out[kind]['started']+=n
    for obj in out.values():obj['percent']=round(100*obj['done']/obj['total'])
    return out

def slugify(x):
    import unicodedata
    base=unicodedata.normalize('NFKD',x).encode('ascii','ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]+','-',base).strip('-')[:60]

def valid_color(color):return color if re.fullmatch(r'#[0-9a-fA-F]{6}',color or '') else '#3f6ff5'

def file_check(name,data,is_logo=False):
    ext=Path(name).suffix.lower()
    if ext not in ({'.png','.jpg','.jpeg'} if is_logo else ALLOWED_EXT):
        raise ValueError('Formato não permitido. Use PDF, PNG, JPG, DOCX, XLSX, CSV ou TXT.')
    if len(data)>(LOGO_MAX if is_logo else FILE_MAX):raise ValueError('Arquivo excede o tamanho máximo.')
    if not data:raise ValueError('Arquivo vazio.')
    if ext=='.pdf' and not data.startswith(b'%PDF'):raise ValueError('PDF inválido.')
    if ext=='.png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('PNG inválido.')
    if ext in ('.jpg','.jpeg') and not data.startswith(b'\xff\xd8\xff'):raise ValueError('JPG inválido.')
    if ext in ('.docx','.xlsx'):
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                check='word/document.xml' if ext=='.docx' else 'xl/workbook.xml'
                if check not in z.namelist():raise ValueError('Arquivo Office inválido.')
        except zipfile.BadZipFile:raise ValueError('Arquivo Office inválido.')
    return ext

def safe_filename(name):
    # Never trust uploaded file paths and control chars.
    return (Path(str(name or 'anexo').replace('\\','/')).name.replace('\x00','')[:180] or 'anexo')

@app.get('/health')
def health():return {'status':'ok','version':VERSION}

@app.get('/')
def index(req:Request):
    u=logged(req)
    if not u:return redirect('/login')
    if u['role']=='platform' and not tenant_id(req,u):return redirect('/clientes')
    return redirect('/painel')

@app.get('/login')
def login_page(req:Request):
    if logged(req):return redirect('/')
    return page(req,'login.html')

@app.post('/login')
def login(req:Request,email:str=Form(...),password:str=Form(...),csrf_field:str=Form(...)):
    csrf(req,csrf_field)
    email=email.lower().strip()
    since=(datetime.now(timezone.utc)-timedelta(minutes=15)).isoformat(timespec='seconds')
    with db.connect() as c:
        c.execute('DELETE FROM login_failures WHERE happened_at<?',(since,))
        attempts=c.execute('SELECT count(*) FROM login_failures WHERE identity=? AND happened_at>=?',(email,since)).fetchone()[0]
        if attempts>=8:
            flash(req,'Tentativas excedidas. Tente novamente após 15 minutos.','error')
            return redirect('/login')
        u=c.execute('SELECT * FROM users WHERE email=? AND active=1',(email,)).fetchone()
        if not u or not db.verify_password(password,u['password_hash']):
            c.execute('INSERT INTO login_failures(identity,happened_at) VALUES (?,?)',(email,db.timestamp()))
            flash(req,'E-mail ou senha incorretos.','error')
            return redirect('/login')
        c.execute('DELETE FROM login_failures WHERE identity=?',(email,))
        req.session.clear()
        req.session['uid']=u['id']
        req.session['proof'] = security.session_proof(secret, u)
        req.session['csrf']=secrets.token_urlsafe(30)
        db.audit(c,u['org_id'],u['id'],'login','sessao')
    return redirect('/')

@app.post('/logout')
def logout(req:Request,csrf_field:str=Form(...)):
    csrf(req,csrf_field)
    req.session.clear()
    return redirect('/login')

@app.get('/clientes')
def clients(req:Request):
    u=must_login(req)
    if u['role']!='platform':raise HTTPException(403)
    with db.connect() as c:
        rows=[dict(r) for r in c.execute('''SELECT o.*,(SELECT COUNT(*) FROM users u WHERE u.org_id=o.id) users_count,
          (SELECT COUNT(*) FROM assessments a WHERE a.org_id=o.id AND a.status='concluido') done
          FROM organizations o ORDER BY o.created_at DESC''').fetchall()]
    return page(req,'clients.html',u,clients=rows,nav='clients')

@app.post('/clientes')
def add_client(req:Request,name:str=Form(...),sector:str=Form(''),cnpj:str=Form(''),scope:str=Form(''),
    owner:str=Form(''),approver:str=Form(''),primary_color:str=Form('#3f6ff5'),csrf_field:str=Form(...)):
    u=must_login(req)
    if u['role']!='platform':raise HTTPException(403)
    csrf(req,csrf_field)
    if len(name.strip())<3:flash(req,'Informe um nome de cliente válido.','error');return redirect('/clientes')
    with db.connect() as c:
        slug=slugify(name)+'-'+secrets.token_hex(3)
        oid=db.create_org(c,name.strip()[:150],slug,sector[:100],cnpj[:30],scope[:2000],owner[:120],approver[:120],valid_color(primary_color))
        db.audit(c,oid,u['id'],'cliente.criado','organizacao',name.strip())
    req.session['org_id']=oid
    flash(req,f'Cliente {name.strip()} criado com 116 itens de acompanhamento.','success')
    return redirect('/painel')

@app.post('/clientes/{oid}/selecionar')
def choose_client(req:Request,oid:int,csrf_field:str=Form(...),adicionar:bool=Form(False)):
    u=must_login(req)
    if u['role']!='platform':raise HTTPException(403)
    csrf(req,csrf_field)
    if not org_row(oid):raise HTTPException(404)
    req.session['org_id']=oid
    return redirect(ADD_USER_URL if adicionar else '/painel')

@app.get('/painel')
def dashboard(req:Request):
    u=must_login(req);oid=tenant_id(req,u)
    if not oid:return redirect('/clientes')
    with db.connect() as c:
        metrics=summary(c,oid)
        domain=c.execute('''SELECT substr(item_code,1,3) domain,COUNT(*) total,
          SUM(CASE WHEN status='concluido' THEN 1 ELSE 0 END) done,
          SUM(CASE WHEN status='nao_iniciado' THEN 1 ELSE 0 END) pending
          FROM assessments WHERE org_id=? AND item_kind='controle' GROUP BY domain ORDER BY domain''',(oid,)).fetchall()
        domain=[dict(x) for x in domain]
        for d in domain:
            d['title']={'A.5':'Organizacionais','A.6':'Pessoas','A.7':'Físicos','A.8':'Tecnológicos'}.get(d['domain'],'')
            d['percent']=round(d['done']/d['total']*100) if d['total'] else 0
        todo=[enrich(dict(x)) for x in c.execute('''SELECT * FROM assessments WHERE org_id=? AND status!='concluido' AND due_date!='' ORDER BY due_date LIMIT 6''',(oid,)).fetchall()]
        logs=[dict(x) for x in c.execute('''SELECT a.*,u.name user_name FROM audit_log a LEFT JOIN users u ON a.user_id=u.id
             WHERE a.org_id=? ORDER BY a.id DESC LIMIT 7''',(oid,)).fetchall()]
        evidence_count=c.execute('SELECT COUNT(*) FROM assessment_evidence WHERE org_id=?',(oid,)).fetchone()[0]
        doc_count=c.execute('SELECT COUNT(*) FROM generated_documents WHERE org_id=?',(oid,)).fetchone()[0]
        risk_count=c.execute('SELECT COUNT(*) FROM risks WHERE org_id=? AND status!=?',(oid,'tratado')).fetchone()[0]
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        stages = build_journey(c, org, u['role'])
    next_task = next((stage.tasks[0] for stage in stages if stage.tasks), None)
    return page(req,'dashboard.html',u,nav='dashboard',metrics=metrics,domains=domain,todo=todo,logs=logs,evidence_count=evidence_count,doc_count=doc_count,risk_count=risk_count,next_task=next_task)


@app.get('/primeiros-passos')
def getting_started(req: Request, etapa: str = '', documento: str = ''):
    u = must_login(req)
    oid = tenant_id(req, u)
    if oid is None:
        return redirect('/clientes')
    if etapa and etapa not in inicio.STEPS:
        raise HTTPException(404, detail='Etapa não encontrada.')
    with db.connect() as c:
        c.execute('BEGIN')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        missing_fields = inicio.missing_profile(org)
        document_count, pending = inicio.inventory_status(c, oid, db.local_date().isoformat())
        step = etapa or inicio.starting_step(missing_fields, document_count, pending, u['role'])
        options = inicio.document_options(c, oid) if step == 'documentos' else {}
        selected = options.get(documento)
        linked = inventario.linked_documents(c, oid, selected['item_id']) if selected else ()
        suggested_task = inicio.next_task(c, org, u['role'], missing_fields, pending) if step == 'proximos-passos' else None
    if documento and documento not in options:
        raise HTTPException(404, detail='Tipo de documento não encontrado.')
    return page(req, 'getting_started.html', u, nav='inicio', step=step, steps=inicio.STEPS,
                profile_fields=inicio.PROFILE_FIELDS, missing_fields=missing_fields,
                profile_version=inicio.profile_version(org), profile=org, document_count=document_count,
                pending_documents=pending[:6], pending_document_count=len(pending),
                document_options=options, doc_type=documento, selected_document=selected,
                linked_documents=linked[:3], linked_count=len(linked),
                suggested_task=suggested_task)


@app.post('/primeiros-passos/organizacao')
def save_starting_profile(req: Request, csrf_field: str = Form(...), profile_version: str = Form(..., max_length=64),
                          scope: str = Form('', max_length=3000), owner: str = Form('', max_length=120),
                          approver: str = Form('', max_length=120)):
    u = must_login(req)
    must_admin(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        if inicio.profile_version(org) != profile_version:
            flash(req, 'Os dados ou o cliente ativo mudaram desde que você abriu a página. Confira o cadastro e tente novamente.', 'error')
            return redirect('/primeiros-passos?etapa=organizacao')
        values = (scope.strip(), owner.strip(), approver.strip())
        if values != (org['scope'], org['owner'], org['approver']):
            c.execute('UPDATE organizations SET scope=?,owner=?,approver=? WHERE id=?', (*values, oid))
            db.audit(c, oid, u['id'], 'cliente.configuracao_inicial_salva', 'organizacao')
    flash(req, 'Dados da empresa salvos.', 'success')
    return redirect('/primeiros-passos?etapa=documentos')


@app.get('/jornada')
def journey(req: Request):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        stages = build_journey(c, org, u['role'])
    next_stage = next((stage for stage in stages if stage.tasks), None)
    return page(req, 'journey.html', u, nav='jornada', stages=stages, next_stage=next_stage)


@app.get('/verificacao')
def requirement_checklist(req: Request, q: str = '', situacao: str = ''):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        c.execute('BEGIN')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        requirements = verificacao.build_checklist(c, org, u['role'], db.local_date().isoformat())

    q = q.strip()[:150]
    search = pendencias.search_key(q)
    situations = {'pendentes': 'Com pendências', 'em-dia': 'Sem pendências'}
    situacao = situacao if situacao in situations else ''
    filtered = [
        item for item in requirements
        if (not search or search in pendencias.search_key(f"{item['item_code']} {item['title']}"))
        and (not situacao or bool(item['pending_count']) == (situacao == 'pendentes'))
    ]
    return page(req, 'checklist.html', u, nav='verificacao', requirements=filtered,
                total=len(requirements), pending=sum(bool(item['pending_count']) for item in requirements),
                q=q, selected_status=situacao, situations=situations)


@app.get('/pendencias')
def pending_work(req: Request, responsavel: str = '', prazo: str = '', q: str = '', pagina: int = 1):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        c.execute('BEGIN')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        queue = pendencias.build_queue(c, org, u['role'], db.local_date())

    owners = {}
    for entry in queue:
        if entry.task.owner.strip():
            owners.setdefault(entry.owner_key, entry.task.owner.strip())
    owner_choices = sorted(owners.items(), key=lambda choice: pendencias.search_key(choice[1]))
    q = q.strip()[:150]
    search = pendencias.search_key(q)
    matches = [
        entry for entry in queue
        if (not responsavel or entry.owner_key == responsavel)
        and (not search or search in pendencias.search_key(
            f'{entry.task.ref} {entry.task.title} {entry.task.action} {entry.task.detail} {entry.task.owner}'))
    ]
    counts = Counter(entry.period for entry in matches)
    prazo = prazo if prazo in pendencias.PERIODS else ''
    filtered = [entry for entry in matches if not prazo or prazo == entry.period]
    page_size = 20
    last_page = max(1, (len(filtered) + page_size - 1) // page_size)
    pagina = min(max(pagina, 1), last_page)
    start = (pagina - 1) * page_size

    def queue_url(period=prazo, number=1):
        params = dict(responsavel=responsavel, prazo=period, q=q, pagina=number if number > 1 else '')
        query = urlencode({key: value for key, value in params.items() if value})
        return '/pendencias?' + query if query else '/pendencias'

    quick_filters = [(period, pendencias.PERIODS[period], counts[period], queue_url(period))
                     for period in ('atrasadas', 'proximas', 'sem-prazo')]
    return page(req, 'pending.html', u, nav='pendencias', entries=filtered[start:start + page_size],
                shown=len(filtered), total=len(queue), start=start, pagina=pagina, last_page=last_page,
                previous_url=queue_url(number=pagina - 1) if pagina > 1 else None,
                next_url=queue_url(number=pagina + 1) if pagina < last_page else None,
                q=q, selected_owner=responsavel, selected_period=prazo, owner_choices=owner_choices,
                unset_owner=pendencias.OWNER_UNSET, periods=pendencias.PERIODS, quick_filters=quick_filters)


@app.get('/itens/{kind}')
def item_list(req:Request,kind:str,q:str='',group:str='',status:str=''):
    u=must_login(req);oid=must_org(req,u)
    if kind not in ('controle','requisito'):raise HTTPException(404)
    with db.connect() as c:
        items=[enrich(dict(x)) for x in c.execute('''SELECT a.*,
          (SELECT COUNT(*) FROM assessment_evidence e WHERE e.assessment_id=a.id AND e.org_id=a.org_id) evidence_count,
          (? AND EXISTS (SELECT 1 FROM assessment_drafts d WHERE d.org_id=a.org_id AND d.assessment_id=a.id)) has_draft
          FROM assessments a WHERE a.org_id=? AND a.item_kind=? ORDER BY a.id''',(u['role'] != 'viewer',oid,kind)).fetchall()]
    if q:
        needle=q.lower().strip()
        items=[x for x in items if needle in (x['title']+' '+x['code']+' '+x['evidence_examples']).lower()]
    if group:items=[x for x in items if x['group']==group]
    if status:items=[x for x in items if x['status']==status]
    return page(req,'catalog.html',u,nav='controles' if kind=='controle' else 'requisitos',items=items,kind=kind,q=q,selected_group=group,selected_status=status,groups=GROUPS)

@app.get('/item/{item_id}')
def item_detail(req:Request,item_id:int,etapa:str=''):
    u=must_login(req);oid=must_org(req,u)
    can_edit = u['role'] != 'viewer'
    today = db.local_date().isoformat()
    with db.connect() as c:
        c.execute('BEGIN')
        item=enrich(check_item(c,oid,item_id))
        evidence=[dict(x) for x in c.execute('''SELECT e.*,u.name uploaded_by_name FROM evidences e LEFT JOIN users u ON u.id=e.uploaded_by WHERE e.org_id=? AND e.assessment_id=? ORDER BY e.id DESC''',(oid,item_id)).fetchall()]
        linked = [dict(row, gaps=inventario.gaps(row, today)) for row in inventario.linked_documents(c, oid, item_id)]
        draft = get_assessment_draft(c, oid, item_id) if can_edit else None
        answers = json.loads(draft['answers']) if draft else item
        outdated = bool(draft and draft['assessment_updated_at'] != item['updated_at'])
        if etapa and etapa not in ITEM_STEPS:
            raise HTTPException(404, detail='Etapa não encontrada.')
        evidence_count = len(evidence) + len(linked)
        if not etapa:
            etapa = 'resposta'
            if draft and not outdated:
                etapa = 'revisao' if evidence_count or answers['applicable'] == 'nao' else 'evidencias'
        available = inventario.available_documents(c, oid, item_id) if can_edit and etapa == 'evidencias' else []
        inventory_history = inventario.assessment_history(c, oid, item_id) if etapa in ('evidencias', 'revisao') else []
        evidence_reviews = revisao_evidencias.history(c, oid, item_id) if etapa == 'evidencias' else []
    latest_reviews = {}
    for review in evidence_reviews:
        source_key = ('inventario', review['version_id']) if review['version_id'] else ('anexo', review['evidence_id'])
        latest_reviews.setdefault(source_key, review)
    recs=[x.strip(' -•\t') for x in re.split(r'\n\s*-\s*|\n(?=\w)|\s+\-\s+(?=[A-ZÁÉÍÓÚ])',item['evidence_examples']) if x.strip(' -•\t')][:15]
    issues = assessment_issues(item, answers, evidence_count, guided=True)
    gap = item_task(item, answers, evidence_count, can_edit=can_edit, draft=bool(draft))
    return page(req, 'item_detail.html', u, nav='controles' if item['kind']=='controle' else 'requisitos',
                item=item, answers=answers, draft=draft, outdated=outdated, step=etapa, steps=ITEM_STEPS,
                can_edit=can_edit, evidences=evidence, evidence_recs=recs, issues=issues, gap=gap,
                assistance_url=assistencia.item_url(item_id),
                evidence_analysis_url=evidence_analysis.item_url(item_id),
                practical_help=requirement_help(item), guide_models=suggested_models(item),
                inventory_documents=linked, available_inventory=available, evidence_count=evidence_count,
                inventory_history=inventory_history, inventory_review_key=inventario.evidence_revision(linked),
                evidence_reviews=evidence_reviews, latest_reviews=latest_reviews,
                evidence_decisions=revisao_evidencias.DECISIONS, awaiting_review=revisao_evidencias.AWAITING)


def ai_pilot_context(req):
    user = must_login(req)
    must_write(user)
    org_id = must_org(req, user)
    with db.connect() as c:
        item = policy_item(c, org_id)
    return user, org_id, item['id']


def policy_item(c, org_id):
    item = c.execute("SELECT * FROM assessments WHERE org_id=? AND item_kind='requisito' AND item_code=?",
                     (org_id, ai_pilot.REQUIREMENT)).fetchone()
    if not item:
        raise HTTPException(404)
    return item


def render_ai_pilot(req, user, item_id, providers, *, selected='demo', draft=None, error=''):
    values = draft.model_dump() if draft else None
    return page(req, 'ai_pilot.html', user, nav='requisitos', item_id=item_id, scenario=ai_pilot.SCENARIO,
                provider_options=[(option.name, option.label) for option in providers.values()],
                selected=selected, draft=values, sections=ai_pilot.SECTIONS, evidence=ai_pilot.EVIDENCE, error=error)


@app.get(ai_pilot.PATH)
def ai_pilot_page(req: Request):
    user, _, item_id = ai_pilot_context(req)
    return render_ai_pilot(req, user, item_id, ai_pilot.providers())


@app.post(ai_pilot.PATH)
def ai_pilot_generate(req: Request, provider: str = Form(..., max_length=16), form_org: int = Form(...),
                      csrf_field: str = Form(...)):
    user, org_id, item_id = ai_pilot_context(req)
    csrf(req, csrf_field)
    if not form_matches_organization(req, org_id, form_org):
        return redirect(ai_pilot.PATH)
    providers = ai_pilot.providers()
    selected = providers.get(provider)
    if selected is None:
        return render_ai_pilot(req, user, item_id, providers, error='Escolha um dos provedores disponíveis.')
    # A requisição usa um cenário fixo. Nenhum contexto do cliente é entregue ao adaptador.
    try:
        draft = ai_pilot.generate(selected)
    except ai_pilot.PilotError as error:
        return render_ai_pilot(req, user, item_id, providers, selected=provider, error=str(error))
    return render_ai_pilot(req, user, item_id, providers, selected=provider, draft=draft)

def assessment_form(status: str = Form(...), applicable: str = Form('a_definir'),
                    applicability_reason: str = Form(''), implementation: str = Form(''),
                    owner: str = Form(''), due_date: str = Form('', max_length=10), notes: str = Form('')):
    return {
        'status': status,
        'applicable': applicable,
        'applicability_reason': applicability_reason.strip()[:3000],
        'implementation': implementation.strip()[:12000],
        'owner': owner.strip()[:150],
        'due_date': due_date,
        'notes': notes.strip()[:6000],
    }


def normalize_assessment(item, answers):
    if answers['status'] not in STATUSES or answers['applicable'] not in APPLICABLE:
        raise HTTPException(400, detail='Situação ou aplicabilidade inválida.')
    if item['item_kind'] == 'requisito':
        answers['applicable'] = 'sim'


def assessment_issues(item, answers, evidence_count, *, guided=False):
    issues = []
    applicable = answers['applicable']
    reason = answers['applicability_reason'].strip()
    control = item['item_kind'] == 'controle'
    if applicable == 'nao' and len(reason) < 12:
        issues.append('Ao marcar não aplicável, descreva uma justificativa (mínimo 12 caracteres).')
    if guided and control and applicable == 'sim' and not reason:
        issues.append('Justifique a inclusão do controle na Declaração de Aplicabilidade.')
    if answers['status'] == 'concluido':
        if guided and control and applicable == 'a_definir':
            issues.append('Defina a aplicabilidade do controle antes de concluir.')
        if applicable != 'nao':
            if guided and not answers['implementation'].strip():
                issues.append('Descreva como a organização implementa este item antes de concluir.')
            if not evidence_count:
                issues.append('Anexe pelo menos uma evidência antes de marcar como concluído.')
    try:
        if answers['due_date']:
            date.fromisoformat(answers['due_date'])
    except ValueError:
        issues.append('Informe uma data de prazo válida.')
    return issues


def assessment_evidence_count(c, oid, item_id):
    return c.execute('SELECT COUNT(*) FROM assessment_evidence WHERE org_id=? AND assessment_id=?',
                     (oid, item_id)).fetchone()[0]


def is_last_required_evidence(c, oid, item):
    return (item['status'] == 'concluido' and item['applicable'] != 'nao'
            and assessment_evidence_count(c, oid, item['id']) == 1)


def write_assessment(c, oid, uid, item, answers):
    now = db.timestamp('microseconds')
    values = {**answers, 'oid': oid, 'item_id': item['id'], 'uid': uid, 'now': now,
              'completed_at': (item['completed_at'] or now) if answers['status'] == 'concluido' else ''}
    c.execute('''UPDATE assessments SET status=:status, applicable=:applicable,
        applicability_reason=:applicability_reason, implementation=:implementation, owner=:owner,
        due_date=:due_date, notes=:notes, completed_at=:completed_at, updated_by=:uid, updated_at=:now
        WHERE id=:item_id AND org_id=:oid''', values)
    inventario.record_assessment_versions(c, oid, item['id'], uid, answers['status'], now)
    db.audit(c, oid, uid, 'item.atualizado', f"{item['item_kind']}:{item['item_code']}",
             f"status={answers['status']}; aplicabilidade={answers['applicable']}")


def get_assessment_draft(c, oid, item_id):
    return c.execute('SELECT * FROM assessment_drafts WHERE org_id=? AND assessment_id=?',
                     (oid, item_id)).fetchone()


def draft_matches(item, draft, revision, assessment_updated_at):
    return revision == (draft['revision'] if draft else '') and assessment_updated_at == item['updated_at']


def write_assessment_draft(c, oid, uid, item, answers):
    normalize_assessment(item, answers)
    c.execute('''INSERT INTO assessment_drafts
        (org_id, assessment_id, answers, revision, assessment_updated_at, updated_at)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT (org_id,assessment_id) DO UPDATE SET answers=excluded.answers, revision=excluded.revision,
            assessment_updated_at=excluded.assessment_updated_at, updated_at=excluded.updated_at''',
        (oid, item['id'], json.dumps(answers, ensure_ascii=False), uuid.uuid4().hex, item['updated_at'], db.timestamp()))
    db.audit(c, oid, uid, 'item.rascunho_salvo', f"{item['item_kind']}:{item['item_code']}")


def assistance_scope(req: Request, item_id: int | None = None):
    user = must_login(req)
    must_write(user)
    oid = must_org(req, user)
    if req.scope['path'] in (assistencia.LEGACY_PATH, assistencia.LEGACY_PATH+'/rascunho'):
        return user, oid, None
    if item_id is None:
        raise HTTPException(404, detail='Abra o assistente pelo requisito ou controle que deseja preparar.')
    return user, oid, item_id


def assistance_item(c, oid, item_id):
    return enrich(dict(policy_item(c, oid)) if item_id is None else check_item(c, oid, item_id))


def assistance_snapshot(oid, item_id):
    with db.connect() as c:
        c.execute('BEGIN')
        item = assistance_item(c, oid, item_id)
        draft = get_assessment_draft(c, oid, item['id'])
        suggestions = assistencia.evidence_suggestions(c, oid, item, db.local_date().isoformat())
    return item, draft, suggestions


def render_assistance(req, user, snapshot, *, inputs=None, provider='guiada', text=None, error=''):
    item, draft, suggestions = snapshot
    current = json.loads(draft['answers']) if draft else {}
    guide, examples = assistencia.guidance_for(item)
    return page(req, 'assessment_assistance.html', user, nav='requisitos' if item['kind']=='requisito' else 'controles',
                item=item, guide=guide, examples=examples,
                provider_options=[(option.name, option.label) for option in assistencia.providers().values()],
                provider=provider,
                questions=assistencia.questions_for(item), inputs=inputs or {}, error=error,
                text=current.get('implementation', item['implementation']) if text is None else text,
                suggestion_groups=suggestions,
                revision=draft['revision'] if draft else '',
                outdated=bool(draft and draft['assessment_updated_at'] != item['updated_at']),
                link_origin=assistencia.ORIGIN, generate_url=assistencia.item_url(item['id']),
                save_url=assistencia.item_url(item['id'], '/rascunho'))


@app.get(assistencia.LEGACY_PATH)
@app.get(assistencia.PATH)
def assessment_assistance(req: Request, scope=Depends(assistance_scope)):
    user, oid, item_id = scope
    return render_assistance(req, user, assistance_snapshot(oid, item_id))


@app.post(assistencia.LEGACY_PATH)
@app.post(assistencia.PATH)
def assistance_generate(req: Request, form_org: int = Form(...), csrf_field: str = Form(...),
                        revision: str = Form(''), assessment_updated_at: str = Form(...),
                        provider: str = Form('guiada', max_length=16), implementation: str = Form('', max_length=12000),
                        preparacao: str = Form('', max_length=1000), aprovacao: str = Form('', max_length=1000),
                        divulgacao: str = Form('', max_length=1000), revisao: str = Form('', max_length=1000),
                        scope=Depends(assistance_scope)):
    user, oid, item_id = scope
    csrf(req, csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/itens/requisito')
    snapshot = assistance_snapshot(oid, item_id)
    item, draft, _ = snapshot
    if not draft_matches(item, draft, revision, assessment_updated_at):
        flash(req, 'Outra alteração foi salva. Confira a versão atual antes de montar outra minuta.', 'error')
        return redirect(assistencia.item_url(item['id']))
    inputs = dict(preparacao=preparacao, aprovacao=aprovacao, divulgacao=divulgacao, revisao=revisao)
    selected = assistencia.providers().get(provider)
    try:
        if provider != 'guiada' and selected is None:
            raise ai_pilot.PilotError('Escolha um dos modos de montagem disponíveis.')
        text = assistencia.compose_draft(item, inputs, selected)
    except ai_pilot.PilotError as error:
        return render_assistance(req, user, snapshot, inputs=inputs, provider=provider, text=implementation, error=str(error))
    return render_assistance(req, user, snapshot, inputs=inputs, provider=provider, text=text)


@app.post(assistencia.LEGACY_PATH+'/rascunho')
@app.post(assistencia.PATH+'/rascunho')
def assistance_save_draft(req: Request, form_org: int = Form(...), csrf_field: str = Form(...),
                          revision: str = Form(''), assessment_updated_at: str = Form(...),
                          implementation: str = Form(..., max_length=12000), scope=Depends(assistance_scope)):
    user, oid, item_id = scope
    csrf(req, csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/itens/requisito')
    implementation = implementation.strip()
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        item = assistance_item(c, oid, item_id)
        url = assistencia.item_url(item['id'])
        if not implementation:
            flash(req, 'Informe o texto da minuta antes de salvar.', 'error')
            return redirect(url)
        draft = get_assessment_draft(c, oid, item['id'])
        if not draft_matches(item, draft, revision, assessment_updated_at):
            flash(req, 'Outra alteração foi salva. Confira a versão atual antes de editar novamente.', 'error')
            return redirect(url)
        current = json.loads(draft['answers']) if draft else {}
        answers = {name: current.get(name, item[name]) for name in ASSESSMENT_FIELDS}
        answers['implementation'] = implementation
        write_assessment_draft(c, oid, user['id'], item, answers)
    flash(req, f"Minuta salva no rascunho da avaliação {item['code']}.", 'success')
    return redirect(url + '#minuta')


@app.post('/item/{item_id}')
def save_item(req: Request, item_id: int, answers: dict = Depends(assessment_form), csrf_field: str = Form(...)):
    u = must_login(req);must_write(u);oid = must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        item = check_item(c, oid, item_id)
        normalize_assessment(item, answers)
        issues = assessment_issues(item, answers, assessment_evidence_count(c, oid, item_id))
        if issues:
            flash(req, issues[0], 'error')
            return redirect(f'/item/{item_id}')
        write_assessment(c, oid, u['id'], item, answers)
    flash(req,'Avaliação atualizada com sucesso.','success')
    return redirect(f'/item/{item_id}')


@app.post('/item/{item_id}/rascunho')
def save_item_draft(req: Request, item_id: int, answers: dict = Depends(assessment_form),
                    revision: str = Form(''), assessment_updated_at: str = Form(...),
                    next_step: str = Form('resposta'), csrf_field: str = Form(...)):
    u = must_login(req);must_write(u);oid = must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        item = check_item(c, oid, item_id)
        draft = get_assessment_draft(c, oid, item_id)
        if not draft_matches(item, draft, revision, assessment_updated_at):
            flash(req, 'Outra alteração foi salva. Confira a versão atual antes de editar novamente.', 'error')
            return redirect(f'/item/{item_id}?etapa=resposta')
        write_assessment_draft(c, oid, u['id'], item, answers)
    flash(req, 'Rascunho salvo. Você pode voltar a este item para continuar.', 'success')
    step = 'evidencias' if next_step == 'evidencias' else 'resposta'
    return redirect(f'/item/{item_id}?etapa={step}')


@app.post('/item/{item_id}/confirmar')
def confirm_item(req: Request, item_id: int, revision: str = Form(...), csrf_field: str = Form(...),
                 inventory_revision: str = Form('', max_length=64)):
    u = must_login(req);must_write(u);oid = must_org(req,u);csrf(req,csrf_field)
    review_url = f'/item/{item_id}?etapa=revisao'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        item = check_item(c, oid, item_id)
        draft = get_assessment_draft(c, oid, item_id)
        if not draft or revision != draft['revision'] or draft['assessment_updated_at'] != item['updated_at']:
            flash(req, 'A avaliação ou o rascunho mudou. Confira os dados antes de confirmar.', 'error')
            return redirect(review_url)
        if inventory_revision and inventory_revision != inventario.evidence_revision(inventario.linked_documents(c, oid, item_id)):
            flash(req, 'Os documentos vinculados mudaram. Confira as versões atuais antes de confirmar.', 'error')
            return redirect(review_url)
        answers = json.loads(draft['answers'])
        issues = assessment_issues(item, answers, assessment_evidence_count(c, oid, item_id), guided=True)
        if issues:
            flash(req, issues[0], 'error')
            return redirect(review_url)
        write_assessment(c, oid, u['id'], item, answers)
        c.execute('DELETE FROM assessment_drafts WHERE org_id=? AND assessment_id=?', (oid, item_id))
    flash(req, 'Avaliação atualizada com sucesso.', 'success')
    return redirect(review_url)


def analysis_snapshot(oid, item_id):
    with db.connect() as c:
        c.execute('BEGIN')
        item = enrich(check_item(c, oid, item_id))
        sources = evidence_analysis.sources(c, oid, item_id)
        record = c.execute('SELECT * FROM assessment_evidence_analyses WHERE org_id=? AND assessment_id=?',
                           (oid, item_id)).fetchone()
    return item, sources, record


def render_evidence_analysis(req, user, snapshot, *, selected=(), chosen='', excerpts=(),
                             warnings=(), confirmation='', error=''):
    item, sources, record = snapshot
    options = assistencia.providers()
    return page(req, 'evidence_analysis.html', user, nav='requisitos' if item['kind']=='requisito' else 'controles',
                item=item, sources_by_key={evidence_analysis.source_key(s): s for s in sources},
                supported={evidence_analysis.source_key(s) for s in sources
                           if evidence_analysis.extension(s) in evidence_analysis.FORMATS},
                can_edit=user['role'] != 'viewer',
                providers={name: option.label for name, option in options.items()}, selected=selected,
                chosen=chosen, excerpts=excerpts, warnings=warnings, confirmation=confirmation, error=error,
                report=evidence_analysis.current_report(record, sources), states=evidence_analysis.STATES,
                preview_url=evidence_analysis.item_url(item['id'], evidence_analysis.PREVIEW_PATH),
                analysis_url=evidence_analysis.item_url(item['id']))


def analysis_identity(user, oid, item_id, rows, record, provider):
    return {'user': user['id'], 'org': oid, 'item': item_id, 'sources': evidence_analysis.signature(rows),
            'previous': record['created_at'] if record else '',
            'destination': evidence_analysis.digest((provider.name, provider.url, provider.model))}


@app.get(evidence_analysis.PATH)
def evidence_analysis_page(req: Request, item_id: int):
    user = must_login(req)
    oid = must_org(req, user)
    return render_evidence_analysis(req, user, analysis_snapshot(oid, item_id))


@app.post(evidence_analysis.PREVIEW_PATH)
def evidence_analysis_preview(req: Request, item_id: int, form_org: int = Form(...),
                              csrf_field: str = Form(...), provider: str = Form(..., max_length=16),
                              sources: list[str] = Form(default=[])):
    user = must_login(req);must_write(user);oid = must_org(req, user);csrf(req, csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/itens/requisito')
    snapshot = analysis_snapshot(oid, item_id)
    item, rows, record = snapshot
    option = assistencia.providers().get(provider)
    if not option:
        return render_evidence_analysis(req, user, snapshot, selected=sources, error='Selecione um provedor configurado.')
    try:
        excerpts, warnings = evidence_analysis.prepare(item, rows, sources)
    except ai_pilot.PilotError as error:
        return render_evidence_analysis(req, user, snapshot, selected=sources, chosen=provider, error=str(error))
    confirmation = ''
    if excerpts:
        identity = analysis_identity(user, oid, item_id, rows, record, option)
        confirmation = evidence_preview.dumps({**identity, 'selection': sources, 'provider': provider,
                                                'content': evidence_analysis.digest(evidence_analysis.provider_payload(item, excerpts))})
    return render_evidence_analysis(req, user, snapshot, selected=sources, chosen=provider, excerpts=excerpts,
                                    warnings=warnings, confirmation=confirmation,
                                    error='' if excerpts else 'Escolha arquivos em que seja possível extrair texto para a análise.')


@app.post(evidence_analysis.PATH)
def evidence_analysis_run(req: Request, item_id: int, form_org: int = Form(...),
                          csrf_field: str = Form(...), confirmation: str = Form(..., max_length=3000)):
    user = must_login(req);must_write(user);oid = must_org(req, user);csrf(req, csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/itens/requisito')
    url = evidence_analysis.item_url(item_id)
    try:
        approved = evidence_preview.loads(confirmation, max_age=evidence_analysis.TOKEN_AGE)
    except BadData:
        flash(req, 'A prévia expirou ou é inválida. Prepare outra antes de enviar.', 'error')
        return redirect(url)
    item, rows, record = analysis_snapshot(oid, item_id)
    option = assistencia.providers().get(approved['provider'])
    if not option or any(approved[key] != value for key, value in analysis_identity(user, oid, item_id, rows, record, option).items()):
        flash(req, 'As evidências, a análise ou o provedor mudaram. Confira e prepare outra prévia.', 'error')
        return redirect(url)
    try:
        excerpts, _ = evidence_analysis.prepare(item, rows, approved['selection'])
        payload = evidence_analysis.provider_payload(item, excerpts)
        if not excerpts or evidence_analysis.digest(payload) != approved['content']:
            raise ai_pilot.PilotError('Os trechos disponíveis mudaram. Prepare outra prévia.')
        with db.connect() as c:
            current_rows = evidence_analysis.sources(c, oid, item_id)
        if evidence_analysis.signature(current_rows) != approved['sources']:
            raise ai_pilot.PilotError('As evidências mudaram. Confira os arquivos e prepare outra prévia.')
        report = ai_pilot.generate_structured(option, evidence_analysis.INSTRUCTIONS, json.dumps(payload, ensure_ascii=False),
                                              evidence_analysis.Report)
        findings = evidence_analysis.validate_report(report, excerpts)
    except ai_pilot.PilotError as error:
        flash(req, str(error), 'error')
        return redirect(url)

    # A extração e a chamada externa terminam antes da seção compartilhada com o backup.
    with db.storage_lock_path().open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        with db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            check_item(c, oid, item_id)
            current_rows = evidence_analysis.sources(c, oid, item_id)
            latest = c.execute('SELECT created_at FROM assessment_evidence_analyses WHERE org_id=? AND assessment_id=?',
                               (oid, item_id)).fetchone()
            if (evidence_analysis.signature(current_rows) != approved['sources']
                    or (latest['created_at'] if latest else '') != approved['previous']):
                flash(req, 'As evidências ou a análise mudaram. Confira os arquivos antes de analisar novamente.', 'error')
                return redirect(url)
            evidence_analysis.save(c, oid, item_id, user['id'], option.label, current_rows, findings,
                                   list(dict.fromkeys(excerpt['source'] for excerpt in excerpts)))
    flash(req, 'Análise registrada. Confira os trechos e as ações sugeridas.', 'success')
    return redirect(url + '#resultado')


@app.post('/item/{item_id}/evidencias')
async def add_evidence(req:Request,item_id:int,arquivo:UploadFile=File(...),note:str=Form(''),csrf_field:str=Form(...)):
    u=must_login(req);must_write(u);oid=must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:check_item(c,oid,item_id)
    name=safe_filename(arquivo.filename)
    data=await arquivo.read(FILE_MAX+1)
    try:ext=file_check(name,data)
    except ValueError as ex:flash(req,str(ex),'error');return redirect(f'/item/{item_id}?etapa=evidencias')
    h=hashlib.sha256(data).hexdigest()
    targetdir=db.STORAGE_PATH/f'org-{oid}'/'evidence'
    targetdir.mkdir(parents=True,exist_ok=True)
    stored=uuid.uuid4().hex+ext
    target=targetdir/stored
    target.write_bytes(data)
    try:
        with db.connect() as c:
            c.execute('''INSERT INTO evidences (org_id,assessment_id,original_name,storage_name,mime,file_size,sha256,note,uploaded_by,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)''',(oid,item_id,name,stored,'application/octet-stream',len(data),h,note.strip()[:500],u['id'],db.timestamp()))
            db.audit(c,oid,u['id'],'evidencia.enviada',f'item:{item_id}',f'{name} sha256={h}')
    except Exception:
        target.unlink(missing_ok=True)
        raise
    flash(req,'Evidência anexada e vinculada a este item.','success')
    return redirect(f'/item/{item_id}?etapa=evidencias')


@app.post('/item/{item_id}/evidencias/{source}/{source_id}/revisar')
def evidence_review(req: Request, item_id: int, source: str, source_id: int,
                    csrf_field: str = Form(...), status: str = Form(...),
                    previous_review_id: int = Form(..., ge=0), note: str = Form('', max_length=2000)):
    u = must_login(req)
    must_admin(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    if status not in revisao_evidencias.DECISIONS:
        raise HTTPException(400, detail='Selecione uma decisão válida para a evidência.')
    note = note.strip()
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        target = revisao_evidencias.current_source(c, oid, item_id, source, source_id)
        if not target:
            if source == 'inventario':
                previous = revisao_evidencias.linked_document_for_version(c, oid, item_id, source_id)
                if previous:
                    flash(req, 'O documento mudou de versão. Confira a cópia atual antes de registrar o parecer.', 'error')
                    return redirect(revisao_evidencias.return_url(item_id, source, previous['document_id']))
            raise HTTPException(404, detail='Arquivo indisponível nesta avaliação. Confira os vínculos e versões na etapa Evidências.')
        url = revisao_evidencias.return_url(item_id, source, target['document_id'] or target['evidence_id'])
        if previous_review_id != (target['review_id'] or 0):
            flash(req, 'O parecer mudou em outra sessão. Confira a decisão mais recente antes de revisar de novo.', 'error')
            return redirect(url)
        if status == 'complementar' and not note:
            flash(req, 'Informe qual documento ou informação é necessário para complementar a evidência.', 'error')
            return redirect(url)
        if not revisao_evidencias.file_path(target).is_file():
            raise HTTPException(404, detail='Arquivo indisponível para revisão.')
        revisao_evidencias.save(c, target, u['id'], status, note)
    flash(req, 'Parecer registrado para esta evidência.', 'success')
    return redirect(url)


@app.get('/evidencias/{evid_id}/baixar')
def get_evidence(req:Request,evid_id:int):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        e=c.execute('SELECT * FROM evidences WHERE id=? AND org_id=?',(evid_id,oid)).fetchone()
        if not e:raise HTTPException(404)
        path=db.STORAGE_PATH/f'org-{oid}'/'evidence'/e['storage_name']
        if not path.is_file():raise HTTPException(404)
        db.audit(c, oid, u['id'], 'evidencia.baixada', f'evidencia:{evid_id}')
    return FileResponse(path,media_type='application/octet-stream',filename=e['original_name'],content_disposition_type='attachment')

@app.post('/evidencias/{evid_id}/excluir')
def delete_evidence(req:Request,evid_id:int,csrf_field:str=Form(...)):
    u=must_login(req);must_write(u);oid=must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        e=c.execute('SELECT * FROM evidences WHERE id=? AND org_id=?',(evid_id,oid)).fetchone()
        if not e:raise HTTPException(404)
        item = check_item(c, oid, e['assessment_id'])
        ret = f'/item/{e["assessment_id"]}?etapa=evidencias'
        if is_last_required_evidence(c, oid, item):
            flash(req, 'Anexe uma evidência substituta ou atualize a situação da avaliação antes de remover este arquivo.', 'error')
            return redirect(ret)
        c.execute('DELETE FROM evidences WHERE id=? AND org_id=?',(evid_id,oid))
        db.audit(c,oid,u['id'],'evidencia.excluida',f'item:{e["assessment_id"]}',e['original_name'])
        target=db.STORAGE_PATH/f'org-{oid}'/'evidence'/e['storage_name']
    target.unlink(missing_ok=True)
    flash(req,'Evidência removida.','success')
    return redirect(ret)

def inventory_document_or_404(conn, oid, document_id, *, include_archived=False):
    row = conn.execute('''
        SELECT d.*,a.archived_at FROM inventory_documents d
        LEFT JOIN inventory_archives a ON a.org_id=d.org_id AND a.document_id=d.id
        WHERE d.org_id=? AND d.id=?
    ''', (oid, document_id)).fetchone()
    if not row or (row['archived_at'] and not include_archived):
        raise HTTPException(404, detail='Documento não encontrado neste cliente.')
    return dict(row)


def inventory_version_or_404(conn, oid, document_id, version_id):
    version = conn.execute('SELECT * FROM inventory_versions WHERE org_id=? AND document_id=? AND id=?',
                           (oid, document_id, version_id)).fetchone()
    if not version:
        raise HTTPException(404, detail='Versão não encontrada neste cliente.')
    return version


def inventory_form(title: str = Form(..., max_length=180), category: str = Form(...),
                   version: str = Form('', max_length=50), owner: str = Form('', max_length=150),
                   review_due: str = Form('', max_length=10)):
    return {'title': title.strip(), 'category': category, 'version': version.strip(),
            'owner': owner.strip(), 'review_due': review_due}


async def inventory_upload(arquivo):
    name = safe_filename(arquivo.filename)
    data = await arquivo.read(FILE_MAX + 1)
    extension = file_check(name, data)
    return {
        'original_name': name, 'storage_name': uuid.uuid4().hex + extension,
        'file_size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
    }, data


@app.get('/inventario')
def inventory_page(req: Request, q: str = '', pendentes: bool = False, arquivados: bool = False):
    u = must_login(req)
    oid = must_org(req, u)
    today = db.local_date().isoformat()
    with db.connect() as c:
        documents = [dict(doc, gaps=inventario.gaps(doc, today))
                     for doc in inventario.list_documents(c, oid, archived=arquivados)]
    query = q.strip().casefold()
    shown = [doc for doc in documents if (not pendentes or doc['gaps']) and
             (not query or query in f"{doc['title']} {doc['category']} {doc['owner']} {doc['original_name']}".casefold())]
    return page(req, 'inventory.html', u, nav='inventario', documents=shown, q=q,
                pendentes=pendentes, arquivados=arquivados)


@app.get('/inventario/novo')
def inventory_new(req: Request, item: int | None = None, origem: str = ''):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    with db.connect() as c:
        selected = enrich(check_item(c, oid, item)) if item is not None else None
    return page(req, 'inventory_new.html', u, nav='inventario', document={}, item=selected,
                categories=inventario.CATEGORIES, from_start=origem == 'primeiros-passos')


@app.post('/inventario')
async def inventory_create(req: Request, arquivo: UploadFile = File(...),
                           values: dict = Depends(inventory_form), assessment_id: int | None = Form(None),
                           csrf_field: str = Form(...), origem: str = Form(''),
                           starting_org: int | None = Form(None)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    from_start = origem == 'primeiros-passos'
    if from_start and starting_org != oid:
        flash(req, 'O cliente ativo mudou. Confira a empresa antes de cadastrar o documento.', 'error')
        return redirect('/primeiros-passos?etapa=documentos')
    with db.connect() as c:
        item = enrich(check_item(c, oid, assessment_id)) if assessment_id is not None else None
    try:
        inventario.validate_metadata(values)
        file_fields, data = await inventory_upload(arquivo)
    except ValueError as error:
        return page(req, 'inventory_new.html', u, nav='inventario', document=values, item=item,
                    categories=inventario.CATEGORIES, form_error=str(error), from_start=from_start)
    now = db.timestamp('microseconds')
    stored = None
    try:
        with db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if item:
                check_item(c, oid, assessment_id)
            target = inventario.storage_path(oid, file_fields['storage_name'])
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as output:
                stored = target
                output.write(data)
            row = c.execute('''INSERT INTO inventory_documents
                (org_id,title,category,version,owner,review_due,original_name,storage_name,file_size,sha256,
                 created_by,created_at,updated_at)
                VALUES (:oid,:title,:category,:version,:owner,:review_due,:original_name,:storage_name,
                        :file_size,:sha256,:uid,:now,:now)''',
                {**values, **file_fields, 'oid': oid, 'uid': u['id'], 'now': now})
            did = row.lastrowid
            inventario.add_version(c, oid, did, u['id'], {**values, **file_fields}, now)
            db.audit(c, oid, u['id'], 'inventario.cadastrado', f'documento:{did}')
            if item:
                inventario.link(c, oid, u['id'], did, assessment_id)
    except Exception:
        if stored:
            stored.unlink(missing_ok=True)
        raise
    flash(req, 'Documento cadastrado e vinculado como evidência.' if item else 'Documento cadastrado no inventário.', 'success')
    if from_start:
        return redirect('/primeiros-passos?etapa=documentos#inventario-inicial')
    if item:
        return redirect(f'/item/{assessment_id}?etapa=evidencias#documentos-vinculados')
    return redirect(f'/inventario/{did}')


@app.post('/inventario/vinculos')
def inventory_link(req: Request, document_id: int = Form(...), assessment_id: int = Form(...),
                   origem: str = Form(''), csrf_field: str = Form(...), version_id: int | None = Form(None),
                   document_updated_at: str = Form('')):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        document = inventory_document_or_404(c, oid, document_id)
        item = check_item(c, oid, assessment_id)
        if origem in (assistencia.ORIGIN, assistencia.LEGACY_ORIGIN):
            if origem == assistencia.LEGACY_ORIGIN and not assistencia.is_policy(item):
                raise HTTPException(404)
            current = c.execute('SELECT id FROM inventory_current_versions WHERE org_id=? AND document_id=?',
                                (oid, document_id)).fetchone()
            if not current or current['id'] != version_id or document['updated_at'] != document_updated_at:
                flash(req, 'O documento mudou. Confira a cópia atual antes de vincular.', 'error')
                return redirect(assistencia.item_url(assessment_id) + '#sugestoes')
        inventario.link(c, oid, u['id'], document_id, assessment_id)
    flash(req, 'Documento vinculado como evidência.', 'success')
    if origem == 'item':
        return redirect(f'/item/{assessment_id}?etapa=evidencias#documentos-vinculados')
    if origem in (assistencia.ORIGIN, assistencia.LEGACY_ORIGIN):
        return redirect(f'/item/{assessment_id}?etapa=evidencias#evidencia-inventario-{document_id}')
    return redirect(f'/inventario/{document_id}#vinculos')


@app.get('/inventario/{document_id}')
def inventory_detail(req: Request, document_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        document = inventory_document_or_404(c, oid, document_id, include_archived=True)
        can_edit = u['role'] != 'viewer' and not document['archived_at']
        links = [enrich(dict(row)) for row in inventario.linked_assessments(c, oid, document_id)]
        choices = [enrich(dict(row)) for row in inventario.available_assessments(c, oid, document_id)] if can_edit else []
        versions = inventario.versions(c, oid, document_id)
        has_history = inventario.has_history(c, oid, document_id)
    return page(req, 'inventory_detail.html', u, nav='inventario', document=document, links=links,
                choices=choices, categories=inventario.CATEGORIES, can_edit=can_edit,
                gaps=inventario.gaps(document, db.local_date().isoformat()), versions=versions,
                has_history=has_history, can_review=can_edit and u['role'] in ('platform', 'admin'))


@app.post('/inventario/{document_id}')
async def inventory_update(req: Request, document_id: int, values: dict = Depends(inventory_form),
                           arquivo: UploadFile | None = File(None), updated_at: str = Form(...),
                           csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        inventory_document_or_404(c, oid, document_id)
    url = f'/inventario/{document_id}'
    try:
        inventario.validate_metadata(values)
        new_file = await inventory_upload(arquivo) if arquivo and arquivo.filename else None
    except ValueError as error:
        flash(req, str(error), 'error')
        return redirect(url)
    stored = None
    try:
        with db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            document = inventory_document_or_404(c, oid, document_id)
            if document['updated_at'] != updated_at:
                flash(req, 'O documento mudou em outra sessão. Confira os dados antes de tentar novamente.', 'error')
                return redirect(url)
            file_fields = document
            if new_file:
                file_fields, data = new_file
                target = inventario.storage_path(oid, file_fields['storage_name'])
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as output:
                    stored = target
                    output.write(data)
            now = db.timestamp('microseconds')
            updated = {**file_fields, **values}
            c.execute('''UPDATE inventory_documents SET title=:title,category=:category,version=:version,owner=:owner,
                 review_due=:review_due,original_name=:original_name,storage_name=:storage_name,
                 file_size=:file_size,sha256=:sha256,updated_at=:now WHERE org_id=:oid AND id=:did''',
                 {**updated, 'now': now, 'oid': oid, 'did': document_id})
            action = 'inventario.atualizado'
            if new_file or document['version'] != values['version']:
                inventario.add_version(c, oid, document_id, u['id'], updated, now)
                action = 'inventario.versao_registrada'
            db.audit(c, oid, u['id'], action, f'documento:{document_id}', values['version'])
    except Exception:
        if stored:
            stored.unlink(missing_ok=True)
        raise
    flash(req, 'Documento atualizado.', 'success')
    return redirect(url)


@app.get('/inventario/{document_id}/baixar')
def inventory_download(req: Request, document_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        document = inventory_document_or_404(c, oid, document_id)
        path = inventario.storage_path(oid, document['storage_name'])
        if not path.is_file():
            raise HTTPException(404, detail='Arquivo indisponível.')
        db.audit(c, oid, u['id'], 'inventario.baixado', f'documento:{document_id}')
    return FileResponse(path, filename=document['original_name'], media_type='application/octet-stream',
                        content_disposition_type='attachment')


@app.get('/inventario/{document_id}/versoes/{version_id}/baixar')
def inventory_version_download(req: Request, document_id: int, version_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        version = inventory_version_or_404(c, oid, document_id, version_id)
        path = inventario.storage_path(oid, version['storage_name'])
        if not path.is_file():
            raise HTTPException(404, detail='Arquivo indisponível.')
        db.audit(c, oid, u['id'], 'inventario.versao_baixada', f'documento:{document_id}', f'versao:{version_id}')
    return FileResponse(path, filename=version['original_name'], media_type='application/octet-stream',
                        content_disposition_type='attachment')


@app.post('/inventario/{document_id}/versoes/{version_id}/revisar')
def inventory_version_review(req: Request, document_id: int, version_id: int,
                             csrf_field: str = Form(...), note: str = Form('', max_length=1000)):
    u = must_login(req)
    must_admin(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        inventory_document_or_404(c, oid, document_id)
        version = inventory_version_or_404(c, oid, document_id, version_id)
        if not inventario.storage_path(oid, version['storage_name']).is_file():
            raise HTTPException(404, detail='Arquivo indisponível para revisão.')
        saved = c.execute('''
            INSERT INTO inventory_version_reviews (org_id,version_id,reviewed_by,reviewed_at,note)
            VALUES (?,?,?,?,?) ON CONFLICT (org_id,version_id) DO NOTHING
        ''', (oid, version_id, u['id'], db.timestamp('microseconds'), note.strip()))
        if saved.rowcount:
            db.audit(c, oid, u['id'], 'inventario.versao_revisada', f'documento:{document_id}', f'versao:{version_id}')
            flash(req, 'Revisão registrada para esta versão.', 'success')
        else:
            flash(req, 'Esta versão já tem uma revisão registrada.')
    return redirect(f'/inventario/{document_id}#versao-{version_id}')


@app.post('/inventario/{document_id}/desvincular')
def inventory_unlink(req: Request, document_id: int, assessment_id: int = Form(...),
                     csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    url = f'/inventario/{document_id}#vinculos'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        inventory_document_or_404(c, oid, document_id)
        item = check_item(c, oid, assessment_id)
        params = (oid, document_id, assessment_id)
        linked = c.execute('SELECT 1 FROM inventory_links WHERE org_id=? AND document_id=? AND assessment_id=?',
                           params).fetchone()
        if linked and is_last_required_evidence(c, oid, item):
            flash(req, 'Vincule outra evidência ou atualize a situação da avaliação antes de remover este vínculo.', 'error')
            return redirect(url)
        if linked:
            c.execute('DELETE FROM inventory_links WHERE org_id=? AND document_id=? AND assessment_id=?', params)
            db.audit(c, oid, u['id'], 'inventario.desvinculado', f'documento:{document_id}', f'item:{assessment_id}')
    flash(req, 'Vínculo removido.', 'success')
    return redirect(url)


@app.post('/inventario/{document_id}/excluir')
def inventory_delete(req: Request, document_id: int, csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        document = inventory_document_or_404(c, oid, document_id)
        linked = inventario.linked_assessments(c, oid, document_id)
        if any(is_last_required_evidence(c, oid, item) for item in linked):
            flash(req, 'Há uma avaliação concluída que depende deste arquivo. Vincule outra evidência ou atualize a situação da avaliação.', 'error')
            return redirect(f'/inventario/{document_id}#vinculos')
        archived = inventario.has_history(c, oid, document_id)
        if archived:
            c.execute('INSERT INTO inventory_archives (org_id,document_id,archived_by,archived_at) VALUES (?,?,?,?)',
                      (oid, document_id, u['id'], db.timestamp('microseconds')))
            c.execute('DELETE FROM inventory_links WHERE org_id=? AND document_id=?', (oid, document_id))
            db.audit(c, oid, u['id'], 'inventario.arquivado', f'documento:{document_id}')
        else:
            c.execute('DELETE FROM inventory_documents WHERE org_id=? AND id=?', (oid, document_id))
            db.audit(c, oid, u['id'], 'inventario.excluido', f'documento:{document_id}')
    if archived:
        flash(req, 'Documento arquivado. O histórico permanece disponível.', 'success')
        return redirect(f'/inventario/{document_id}#historico')
    inventario.storage_path(oid, document['storage_name']).unlink(missing_ok=True)
    flash(req, 'Documento excluído do inventário.', 'success')
    return redirect('/inventario')


@app.get('/modelos')
def templates(req:Request,category:str='Políticas',q:str=''):
    u=must_login(req);must_org(req,u)
    def model_sort(d):
        m=re.search(r'\d+',d['code'])
        return (d['category'], int(m.group()) if m else 999, d['code'],d['title'])
    docs=sorted(db.DOCS,key=model_sort)
    if category!='Todos':docs=[x for x in docs if x['category']==category]
    if q:docs=[x for x in docs if q.lower() in (x['title']+' '+x['code']).lower()]
    categories=['Políticas','Manuais e Planos','Procedimentos','Processos','Operacionais','Registros','Guias','Todos']
    return page(req,'models.html',u,nav='modelos',models=docs,categories=categories,category=category,q=q)

@app.get('/modelos/{model_id}')
def template_detail(req:Request,model_id:str):
    u=must_login(req);oid=must_org(req,u)
    model=db.DOCS_BY_ID.get(model_id)
    if not model:raise HTTPException(404)
    org=org_row(oid)
    defaults = document_fields(model, org, {})
    with db.connect() as c:
        links=[]
        for code in model['controls']:
            item=c.execute('SELECT * FROM assessments WHERE org_id=? AND item_code=? ORDER BY item_kind',(oid,code)).fetchone()
            if item:links.append(enrich(dict(item)))
    fields = [{'tag': tag, 'suggestion': defaults.get(tag), 'key': i}
              for i, tag in enumerate(model['placeholders']) if tag != '[ ]']
    return page(req,'model_detail.html',u,nav='modelos',model=model,fields=fields,links=links)

@app.post('/modelos/{model_id}/gerar')
async def template_generate(req:Request,model_id:str):
    u=must_login(req);must_write(u);oid=must_org(req,u)
    model=db.DOCS_BY_ID.get(model_id)
    if not model:raise HTTPException(404)
    form=await req.form()
    csrf(req,form.get('csrf_field',''))
    version=str(form.get('version','1.0')).strip()[:30] or '1.0'
    classification=str(form.get('classification','Uso Interno')).strip()[:50]
    implementation=str(form.get('implementation',''))[:12000]
    include_answers = form.get('include_answers') == 'sim'
    fields={'version':version,'classification':classification}
    for i,tag in enumerate(model['placeholders']):
        if tag=='[ ]':continue
        typed=str(form.get(f'field_{i}','')).strip()
        if typed:fields[tag]=typed[:1000]
    org=org_row(oid)
    with db.connect() as c:
        linked=[]
        for code in model['controls']:
            r=c.execute('SELECT * FROM assessments WHERE org_id=? AND item_code=? ORDER BY item_kind',(oid,code)).fetchone()
            if not r:continue
            item=enrich(dict(r))
            ev=[x['original_name'] for x in c.execute('SELECT original_name FROM assessment_evidence WHERE org_id=? AND assessment_id=? ORDER BY created_at DESC LIMIT 3',(oid,r['id'])).fetchall()]
            item['evidence_names']=ev;item['status_label']=STATUSES.get(r['status'],r['status'])
            if include_answers:
                item['registered_answer'] = r['implementation']
            linked.append(item)
    outdir=db.STORAGE_PATH/f'org-{oid}'/'documents';outdir.mkdir(parents=True,exist_ok=True)
    storename=uuid.uuid4().hex+'.docx';outpath=outdir/storename
    name=(re.sub(r'[^A-Za-z0-9_-]+','-',model['code'])+'-'+db.timestamp()[:10]+'.docx')
    try:
        remaining=generate(model,org,u['name'],fields,implementation,linked,outpath,True)
        with db.connect() as c:
            cur=c.execute('''INSERT INTO generated_documents (org_id,template_id,title,file_name,storage_name,doc_version,unfilled,created_by,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?)''',(oid,model_id,model['title'],name,storename,version,len(remaining),u['id'],db.timestamp()))
            db.audit(c,oid,u['id'],'documento.gerado',f'documento:{cur.lastrowid}',f'{model["code"]}; campos_pendentes={len(remaining)}')
    except Exception:
        outpath.unlink(missing_ok=True)
        raise
    if remaining:flash(req,f'Documento gerado como rascunho: {len(remaining)} campos ainda precisam ser preenchidos/revistos.','info')
    else:flash(req,'Documento Word personalizado gerado. Revise e aprove antes de utilizar.','success')
    return redirect('/documentos')

@app.get('/documentos')
def docs_page(req:Request):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        docs=[dict(x) for x in c.execute('''SELECT d.*,u.name user_name FROM generated_documents d
           LEFT JOIN users u ON u.id=d.created_by WHERE d.org_id=? ORDER BY d.id DESC''',(oid,)).fetchall()]
    return page(req,'documents.html',u,nav='documentos',documents=docs)

@app.get('/documentos/{doc_id}/baixar')
def doc_download(req:Request,doc_id:int):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        row=c.execute('SELECT * FROM generated_documents WHERE org_id=? AND id=?',(oid,doc_id)).fetchone()
        if not row:raise HTTPException(404)
        path=db.STORAGE_PATH/f'org-{oid}'/'documents'/row['storage_name']
    if not path.is_file():raise HTTPException(404)
    return FileResponse(path,media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
       filename=row['file_name'],content_disposition_type='attachment')

@app.post('/documentos/{doc_id}/aprovar')
def approve_doc(req:Request,doc_id:int,csrf_field:str=Form(...)):
    u=must_login(req);must_admin(u);oid=must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:
        row=c.execute('SELECT * FROM generated_documents WHERE org_id=? AND id=?',(oid,doc_id)).fetchone()
        if not row:raise HTTPException(404)
        if row['unfilled']>0:
            flash(req,'Este documento ainda possui campos não preenchidos. Gere nova versão após a revisão.','error')
            return redirect('/documentos')
        path=db.STORAGE_PATH/f'org-{oid}'/'documents'/row['storage_name']
        if not path.is_file():raise HTTPException(404)
        approve_file(path,u['name'])
        c.execute('UPDATE generated_documents SET status=?,approved_by=?,approved_at=? WHERE org_id=? AND id=?',
                  ('aprovado',u['id'],db.timestamp(),oid,doc_id))
        db.audit(c,oid,u['id'],'documento.aprovado',f'documento:{doc_id}',row['title'])
    flash(req,'Aprovação administrativa registrada (não equivale a assinatura digital).','success')
    return redirect('/documentos')

def soa_controls(c, oid):
    rows = [enrich(dict(r)) for r in c.execute('''
        SELECT a.*,(SELECT COUNT(*) FROM assessment_evidence e
                    WHERE e.org_id=a.org_id AND e.assessment_id=a.id) evidence_count
        FROM assessments a WHERE a.org_id=? AND a.item_kind='controle' ORDER BY a.id
    ''', (oid,))]
    links = riscos.soa_links(c, oid)
    for r in rows:
        r['applicable_label']=APPLICABLE.get(r['applicable'],'-')
        r['status_label']=STATUSES.get(r['status'],'-')
        r['linked_risks'] = links[r['item_code']]
    return rows


@app.post('/exportar/soa')
def export_soa(req:Request,csrf_field:str=Form(...)):
    u=must_login(req);must_write(u);oid=must_org(req,u);csrf(req,csrf_field)
    with db.connect() as c:
        c.execute('BEGIN')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        rows = soa_controls(c, oid)
    count=sum(r['applicable']=='a_definir' or not r['applicability_reason'].strip() for r in rows)
    dest=db.STORAGE_PATH/f'org-{oid}'/'documents'
    dest.mkdir(parents=True,exist_ok=True)
    fn=uuid.uuid4().hex+'.docx'
    generate_soa(org,rows,dest/fn)
    with db.connect() as c:
        cur=c.execute('''INSERT INTO generated_documents(org_id,template_id,title,file_name,storage_name,doc_version,unfilled,created_by,created_at)
           VALUES (?,?,?,?,?,?,?,?,?)''',(oid,'SOA','Declaração de Aplicabilidade (SoA)','SoA-'+date.today().isoformat()+'.docx',fn,'1.0',count,u['id'],db.timestamp()))
        db.audit(c,oid,u['id'],'soa.gerada',f'documento:{cur.lastrowid}',f'pendencias={count}')
    flash(req,'Declaração de Aplicabilidade em Word gerada como minuta.','success')
    return redirect('/documentos')

@app.get('/riscos')
def risks_page(req: Request, controle: str = ''):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        risks = riscos.list_risks(c, oid)
    if controle:
        if not riscos.known_controls([controle]):
            raise HTTPException(404, detail='Controle não encontrado.')
        risks = [risk for risk in risks if controle in riscos.control_codes(risk['control_codes'])]
    return page(req, 'risks.html', u, nav='riscos', risks=risks, selected_control=controle,
                treatments=riscos.TREATMENTS, risk_statuses=riscos.STATUSES, decisions=riscos.DECISIONS)

@app.post('/riscos')
def add_risk(req:Request,title:str=Form(...),asset:str=Form(''),threat:str=Form(''),probability:int=Form(...),
    impact:int=Form(...),treatment:str=Form(...),control_codes:str=Form(''),action_plan:str=Form(''),owner:str=Form(''),
    due_date:str=Form(''),csrf_field:str=Form(...)):
    u=must_login(req);must_write(u);oid=must_org(req,u);csrf(req,csrf_field)
    if not title.strip() or probability not in range(1,6) or impact not in range(1,6) or treatment not in riscos.TREATMENTS:
        raise HTTPException(400)
    if due_date:
        try:date.fromisoformat(due_date)
        except ValueError:raise HTTPException(400)
    with db.connect() as c:
        cur=c.execute('''INSERT INTO risks(org_id,title,asset,threat,probability,impact,treatment,control_codes,action_plan,owner,due_date,updated_at)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',(oid,title.strip()[:200],asset[:300],threat[:500],probability,impact,treatment,
             control_codes[:500],action_plan[:3000],owner[:150],due_date,db.timestamp()))
        db.audit(c,oid,u['id'],'risco.criado',f'risco:{cur.lastrowid}',title[:200])
    flash(req, 'Risco registrado. Confira o plano de tratamento para seguir.', 'success')
    return redirect(f'/riscos/{cur.lastrowid}')


def risk_or_404(conn, oid, risk_id):
    risk = conn.execute('SELECT * FROM risks WHERE org_id=? AND id=?', (oid, risk_id)).fetchone()
    if not risk:
        raise HTTPException(404, detail='Risco não encontrado neste cliente.')
    return risk


@app.get('/riscos/{risk_id}')
def risk_detail(req: Request, risk_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        c.execute('BEGIN')
        risk = risk_or_404(c, oid, risk_id)
        history = riscos.reviews(c, oid, risk_id)
        current = riscos.current_review(history, risk)
        controls = riscos.linked_controls(c, oid, risk['control_codes'])
        versions = governanca.versions_for_link(c, oid)
    return page(req, 'risk_detail.html', u, nav='riscos', risk=risk, history=history, current=current,
                controls=controls, versions=versions, version_by_id={version['id']: version for version in versions},
                treatments=riscos.TREATMENTS, risk_statuses=riscos.STATUSES, decisions=riscos.DECISIONS,
                today=db.local_date().isoformat())


@app.post('/riscos/{risk_id}/plano')
def save_risk_plan(req: Request, risk_id: int, revision: int = Form(...), csrf_field: str = Form(...),
                   treatment: str = Form(...), codes: str = Form('', max_length=1000),
                   action_plan: str = Form('', max_length=3000), owner: str = Form('', max_length=150),
                   due_date: str = Form('', max_length=10)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    target = f'/riscos/{risk_id}#plano'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        risk = risk_or_404(c, oid, risk_id)
        if risk['treatment_revision'] != revision:
            flash(req, 'O plano foi atualizado em outra sessão. Confira o plano atual antes de salvar.', 'error')
            return redirect(target)
        parsed = riscos.control_codes(codes)
        if treatment not in riscos.TREATMENTS or (due_date and not governanca.is_date(due_date)):
            flash(req, 'Confira a decisão de tratamento e a data-alvo.', 'error')
            return redirect(target)
        if parsed != riscos.known_controls(parsed):
            flash(req, 'Use códigos existentes na lista de controles, como A.5.15, separados por vírgula.', 'error')
            return redirect(target)
        fields = (treatment, ', '.join(parsed), action_plan.strip(), owner.strip(), due_date)
        if fields != (risk['treatment'], ', '.join(riscos.control_codes(risk['control_codes'])),
                      risk['action_plan'], risk['owner'], risk['due_date']):
            c.execute('''UPDATE risks SET treatment=?,control_codes=?,action_plan=?,owner=?,due_date=?,
                         treatment_revision=treatment_revision+1,status='em_tratamento',updated_at=?
                         WHERE org_id=? AND id=?''', (*fields, db.timestamp(), oid, risk_id))
            db.audit(c, oid, u['id'], 'risco.plano_atualizado', f'risco:{risk_id}')
    flash(req, 'Plano de tratamento salvo.', 'success')
    return redirect(target)


@app.post('/riscos/{risk_id}/risco-residual')
def evaluate_residual_risk(req: Request, risk_id: int, revision: int = Form(...), previous_review: int = Form(...),
                           probability: int = Form(..., ge=1, le=5), impact: int = Form(..., ge=1, le=5),
                           verification: str = Form(..., max_length=4000),
                           evidence_version_id: int | None = Form(None), csrf_field: str = Form(...),
                           previous_decision: str = Form('')):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    target = f'/riscos/{risk_id}#residual'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        risk = risk_or_404(c, oid, risk_id)
        current = riscos.current_review(riscos.reviews(c, oid, risk_id), risk)
        if (risk['treatment_revision'] != revision or (current['id'] if current else 0) != previous_review
                or (current['decision'] if current else '') != previous_decision):
            flash(req, 'O plano ou a avaliação foi atualizado em outra sessão. Confira os dados atuais.', 'error')
            return redirect(target)
        if not risk['action_plan'].strip() or not risk['owner'].strip() or not verification.strip():
            flash(req, 'Informe o plano, o responsável pelo risco e o que foi verificado antes de avaliar o risco residual.', 'error')
            return redirect(target)
        check_governance_version(c, oid, evidence_version_id)
        review = c.execute('''
            INSERT INTO risk_reviews (org_id,risk_id,treatment_revision,probability,impact,verification,
                evidence_version_id,treatment,control_codes,action_plan,owner,evaluated_at,evaluated_by)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ''', (oid, risk_id, revision, probability, impact, verification.strip(), evidence_version_id,
              risk['treatment'], risk['control_codes'], risk['action_plan'], risk['owner'], db.timestamp(), u['id']))
        c.execute("UPDATE risks SET status='em_tratamento',updated_at=? WHERE org_id=? AND id=?",
                  (db.timestamp(), oid, risk_id))
        db.audit(c, oid, u['id'], 'risco.residual_avaliado', f'risco:{risk_id}', f'avaliacao:{review.lastrowid}')
    flash(req, 'Risco residual avaliado. Registre a decisão do proprietário do risco.', 'success')
    return redirect(f'/riscos/{risk_id}#decisao')


@app.post('/riscos/{risk_id}/decisao')
def save_risk_decision(req: Request, risk_id: int, review_id: int = Form(...), decision: str = Form(...),
                       decision_owner: str = Form(..., max_length=150), decision_on: str = Form(..., max_length=10),
                       justification: str = Form(..., max_length=4000), csrf_field: str = Form(...)):
    u = must_login(req)
    must_admin(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    target = f'/riscos/{risk_id}#decisao'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        risk = risk_or_404(c, oid, risk_id)
        current = riscos.current_review(riscos.reviews(c, oid, risk_id), risk)
        if not current or current['id'] != review_id or current['decision']:
            flash(req, 'A avaliação mudou ou já recebeu uma decisão. Confira o registro atual.', 'error')
            return redirect(target)
        if (decision not in riscos.DECISIONS or not decision_owner.strip() or not justification.strip()
                or not governanca.is_date(decision_on) or decision_on > db.local_date().isoformat()):
            flash(req, 'Informe a decisão, o nome de quem decidiu, a data e a justificativa.', 'error')
            return redirect(target)
        c.execute('''UPDATE risk_reviews SET decision=?,decision_owner=?,decision_on=?,justification=?,
                     recorded_at=?,recorded_by=? WHERE org_id=? AND risk_id=? AND id=?''',
                  (decision, decision_owner.strip(), decision_on, justification.strip(),
                   db.timestamp(), u['id'], oid, risk_id, review_id))
        c.execute('UPDATE risks SET status=?,updated_at=? WHERE org_id=? AND id=?',
                  ('tratado' if decision == 'aceito' else 'em_tratamento', db.timestamp(), oid, risk_id))
        db.audit(c, oid, u['id'], 'risco.decisao_registrada', f'risco:{risk_id}', f'avaliacao:{review_id} {decision}')
    flash(req, 'Decisão do proprietário registrada.', 'success')
    return redirect(target)


@app.post('/riscos/{risk_id}/status')
def risk_status(req:Request,risk_id:int,status:str=Form(...),csrf_field:str=Form(...)):
    u=must_login(req);must_write(u);oid=must_org(req,u);csrf(req,csrf_field)
    if status not in riscos.STATUSES:raise HTTPException(400)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        risk = risk_or_404(c, oid, risk_id)
        current = riscos.current_review(riscos.reviews(c, oid, risk_id), risk)
        if status == 'tratado' and current and current['decision'] != 'aceito':
            flash(req, 'Registre a decisão do proprietário para concluir este tratamento.', 'error')
            return redirect(f'/riscos/{risk_id}#decisao')
        reopen = int(status != 'tratado' and current is not None and current['decision'] == 'aceito')
        c.execute('UPDATE risks SET status=?,updated_at=?,treatment_revision=treatment_revision+? WHERE id=? AND org_id=?',
                  (status, db.timestamp(), reopen, risk_id, oid))
        db.audit(c,oid,u['id'],'risco.atualizado',f'risco:{risk_id}',status)
    return redirect('/riscos')

def governance_record(conn, oid, table, record_id):
    queries = {
        'internal_audits': 'SELECT * FROM internal_audits WHERE org_id=? AND id=?',
        'audit_findings': 'SELECT * FROM audit_findings WHERE org_id=? AND id=?',
        'management_reviews': 'SELECT * FROM management_reviews WHERE org_id=? AND id=?',
        'governance_actions': 'SELECT * FROM governance_actions WHERE org_id=? AND id=?',
    }
    if table not in queries:
        raise ValueError('Tipo de registro inválido.')
    row = conn.execute(queries[table], (oid, record_id)).fetchone()
    if not row:
        raise HTTPException(404, detail='Registro não encontrado neste cliente.')
    return row


def check_governance_version(conn, oid, version_id):
    if version_id is not None and not conn.execute(
        'SELECT 1 FROM inventory_versions WHERE org_id=? AND id=?', (oid, version_id)
    ).fetchone():
        raise HTTPException(404, detail='Versão do documento não encontrada neste cliente.')


@app.get('/auditorias')
def internal_audits_page(req: Request):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        audits = governanca.audit_list(c, oid)
        reviews = governanca.review_list(c, oid)
    return page(req, 'governance.html', u, nav='governanca', audits=audits, reviews=reviews,
                audit_status=governanca.AUDIT_STATUS)


@app.get('/auditorias/nova')
def internal_audit_new(req: Request):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    with db.connect() as c:
        versions = governanca.versions_for_link(c, oid)
    return page(req, 'audit_detail.html', u, nav='governanca', audit={}, versions=versions,
                audit_status=governanca.AUDIT_STATUS)


@app.post('/auditorias/salvar')
def internal_audit_save(req: Request, title: str = Form(..., max_length=180),
                        scope: str = Form(..., max_length=4000), criteria: str = Form(..., max_length=4000),
                        auditor: str = Form(..., max_length=150), scheduled_on: str = Form(..., max_length=10),
                        status: str = Form('planejada'), result: str = Form('', max_length=6000),
                        report_version_id: int | None = Form(None), audit_id: int | None = Form(None),
                        updated_at: str = Form(''), csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    title, scope, criteria, auditor, result = (value.strip() for value in (title, scope, criteria, auditor, result))
    url = f'/auditorias/{audit_id}' if audit_id is not None else '/auditorias/nova'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = governance_record(c, oid, 'internal_audits', audit_id) if audit_id is not None else None
        check_governance_version(c, oid, report_version_id)
        if old and old['updated_at'] != updated_at:
            flash(req, 'O plano mudou em outra sessão. Confira os dados antes de editar.', 'error')
            return redirect(url)
        if not all((title, scope, criteria, auditor)) or not governanca.is_date(scheduled_on) or status not in governanca.AUDIT_STATUS:
            flash(req, 'Confira o título, o escopo, os critérios, o auditor, a data e a situação.', 'error')
            return redirect(url)
        if status == 'concluida' and not result:
            flash(req, 'Registre o resultado da auditoria antes de concluir.', 'error')
            return redirect(url)
        now = db.timestamp('microseconds')
        completed_at = (old['completed_at'] if old and old['status'] == 'concluida' else now) if status == 'concluida' else ''
        data = dict(oid=oid, audit_id=audit_id, title=title, scope=scope, criteria=criteria, auditor=auditor,
                    scheduled_on=scheduled_on, status=status, result=result, version=report_version_id,
                    completed_at=completed_at, now=now)
        if old:
            c.execute('''UPDATE internal_audits SET title=:title,scope=:scope,criteria=:criteria,auditor=:auditor,
                scheduled_on=:scheduled_on,status=:status,result=:result,report_version_id=:version,
                completed_at=:completed_at,updated_at=:now WHERE org_id=:oid AND id=:audit_id''', data)
        else:
            audit_id = c.execute('''INSERT INTO internal_audits
                (org_id,title,scope,criteria,auditor,scheduled_on,status,result,report_version_id,completed_at,created_at,updated_at)
                VALUES (:oid,:title,:scope,:criteria,:auditor,:scheduled_on,:status,:result,:version,:completed_at,:now,:now)
            ''', data).lastrowid
        db.audit(c, oid, u['id'], 'auditoria_interna.atualizada' if old else 'auditoria_interna.criada',
                 f'auditoria:{audit_id}', status)
    flash(req, 'Auditoria registrada.', 'success')
    return redirect(f'/auditorias/{audit_id}')


@app.get('/auditorias/direcao/nova')
def management_review_new(req: Request, auditoria: int | None = None):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    with db.connect() as c:
        if auditoria is not None:
            governance_record(c, oid, 'internal_audits', auditoria)
        versions = governanca.versions_for_link(c, oid)
        audits = governanca.audit_list(c, oid)
    return page(req, 'management_review.html', u, nav='governanca', review={'audit_id': auditoria},
                audits=audits, versions=versions)


@app.get('/auditorias/direcao/{review_id}')
def management_review_detail(req: Request, review_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        review = governance_record(c, oid, 'management_reviews', review_id)
        versions = governanca.versions_for_link(c, oid)
        audits = governanca.audit_list(c, oid)
        actions = governanca.review_actions(c, oid, review_id)
    return page(req, 'management_review.html', u, nav='governanca', review=review, versions=versions,
                audits=audits, actions=actions, action_status=governanca.ACTION_STATUS,
                version_by_id={version['id']: version for version in versions},
                minutes=governanca.selected_version(versions, review['minutes_version_id']))


@app.post('/auditorias/direcao/salvar')
def management_review_save(req: Request, title: str = Form(..., max_length=180),
                           held_on: str = Form(..., max_length=10), participants: str = Form(..., max_length=2000),
                           inputs: str = Form('', max_length=6000), conclusions: str = Form(..., max_length=6000),
                           audit_id: int | None = Form(None), minutes_version_id: int | None = Form(None),
                           review_id: int | None = Form(None), updated_at: str = Form(''),
                           csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    title, participants, conclusions = title.strip(), participants.strip(), conclusions.strip()
    url = f'/auditorias/direcao/{review_id}' if review_id is not None else '/auditorias/direcao/nova'
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = governance_record(c, oid, 'management_reviews', review_id) if review_id is not None else None
        if audit_id is not None:
            governance_record(c, oid, 'internal_audits', audit_id)
        check_governance_version(c, oid, minutes_version_id)
        if old and old['updated_at'] != updated_at:
            flash(req, 'A análise mudou em outra sessão. Confira os dados antes de editar.', 'error')
            return redirect(url)
        if not all((title, participants, conclusions)) or not governanca.is_date(held_on):
            flash(req, 'Confira o título, a data, os participantes e as decisões registradas.', 'error')
            return redirect(url)
        data = dict(oid=oid, rid=review_id, aid=audit_id, title=title, held_on=held_on, participants=participants,
                    inputs=inputs.strip(), conclusions=conclusions, version=minutes_version_id,
                    now=db.timestamp('microseconds'))
        if old:
            c.execute('''UPDATE management_reviews SET audit_id=:aid,title=:title,held_on=:held_on,participants=:participants,
                inputs=:inputs,conclusions=:conclusions,minutes_version_id=:version,updated_at=:now
                WHERE org_id=:oid AND id=:rid''', data)
        else:
            review_id = c.execute('''INSERT INTO management_reviews
                (org_id,audit_id,title,held_on,participants,inputs,conclusions,minutes_version_id,created_at,updated_at)
                VALUES (:oid,:aid,:title,:held_on,:participants,:inputs,:conclusions,:version,:now,:now)
            ''', data).lastrowid
        db.audit(c, oid, u['id'], 'analise_direcao.atualizada' if old else 'analise_direcao.registrada', f'analise:{review_id}')
    flash(req, 'Análise da direção registrada.', 'success')
    return redirect(f'/auditorias/direcao/{review_id}')


@app.get('/auditorias/{audit_id}')
def internal_audit_detail(req: Request, audit_id: int):
    u = must_login(req)
    oid = must_org(req, u)
    with db.connect() as c:
        audit = governance_record(c, oid, 'internal_audits', audit_id)
        versions = governanca.versions_for_link(c, oid)
        items = [enrich(dict(row)) for row in c.execute(
            'SELECT id,item_code,item_kind FROM assessments WHERE org_id=? ORDER BY id', (oid,))]
        findings = governanca.audit_findings(c, oid, audit_id)
        actions = governanca.audit_actions(c, oid, audit_id)
        reviews = [review for review in governanca.review_list(c, oid) if review['audit_id'] == audit_id]
    version_by_id = {version['id']: version for version in versions}
    return page(req, 'audit_detail.html', u, nav='governanca', audit=audit, versions=versions, items=items,
                findings=findings, actions=actions, reviews=reviews, version_by_id=version_by_id,
                report=version_by_id.get(audit['report_version_id']), audit_status=governanca.AUDIT_STATUS,
                action_status=governanca.ACTION_STATUS, finding_kinds=governanca.FINDING_KINDS)


@app.post('/auditorias/{audit_id}/achados')
def audit_finding_save(req: Request, audit_id: int, title: str = Form(..., max_length=180),
                       kind: str = Form(...), description: str = Form(..., max_length=6000),
                       assessment_id: int | None = Form(None), evidence_version_id: int | None = Form(None),
                       finding_id: int | None = Form(None), updated_at: str = Form(''),
                       csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    url = f'/auditorias/{audit_id}'
    title, description = title.strip(), description.strip()
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        governance_record(c, oid, 'internal_audits', audit_id)
        old = governance_record(c, oid, 'audit_findings', finding_id) if finding_id is not None else None
        if old and old['audit_id'] != audit_id:
            raise HTTPException(404, detail='Achado não encontrado nesta auditoria.')
        if assessment_id is not None:
            check_item(c, oid, assessment_id)
        check_governance_version(c, oid, evidence_version_id)
        if old and old['updated_at'] != updated_at:
            flash(req, 'O achado mudou em outra sessão. Confira os dados antes de editar.', 'error')
            return redirect(f'{url}#achado-{finding_id}')
        if not title or not description or kind not in governanca.FINDING_KINDS:
            flash(req, 'Informe o título, o tipo e o que foi observado no achado.', 'error')
            return redirect(f'{url}#achados')
        if old and kind == 'nao_conformidade' and old['kind'] != kind and c.execute(
            "SELECT 1 FROM governance_actions WHERE org_id=? AND finding_id=? AND status='encerrada' AND cause=''",
            (oid, finding_id)
        ).fetchone():
            flash(req, 'Registre a causa nas ações encerradas antes de classificar o achado como não conformidade.', 'error')
            return redirect(f'{url}#achado-{finding_id}')
        data = dict(oid=oid, aid=audit_id, fid=finding_id, title=title, kind=kind, description=description,
                    assessment=assessment_id, version=evidence_version_id, now=db.timestamp('microseconds'))
        if old:
            c.execute('''UPDATE audit_findings SET title=:title,kind=:kind,description=:description,
                assessment_id=:assessment,evidence_version_id=:version,updated_at=:now
                WHERE org_id=:oid AND audit_id=:aid AND id=:fid''', data)
        else:
            finding_id = c.execute('''INSERT INTO audit_findings
                (org_id,audit_id,title,kind,description,assessment_id,evidence_version_id,created_at,updated_at)
                VALUES (:oid,:aid,:title,:kind,:description,:assessment,:version,:now,:now)
            ''', data).lastrowid
        db.audit(c, oid, u['id'], 'achado.atualizado' if old else 'achado.registrado', f'achado:{finding_id}', kind)
    flash(req, 'Achado registrado.', 'success')
    return redirect(f'{url}#achado-{finding_id}')


@app.post('/auditorias/acoes/salvar')
def governance_action_save(req: Request, description: str = Form(..., max_length=4000),
                           cause: str = Form('', max_length=4000), correction: str = Form('', max_length=4000),
                           owner: str = Form('', max_length=150), due_date: str = Form('', max_length=10),
                           status: str = Form('aberta'), verification: str = Form('', max_length=4000),
                           verification_version_id: int | None = Form(None),
                           finding_id: int | None = Form(None), review_id: int | None = Form(None),
                           action_id: int | None = Form(None), updated_at: str = Form(''),
                           csrf_field: str = Form(...)):
    u = must_login(req)
    must_write(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    description, cause, correction, verification = (value.strip() for value in (description, cause, correction, verification))
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = governance_record(c, oid, 'governance_actions', action_id) if action_id is not None else None
        check_governance_version(c, oid, verification_version_id)
        if old:
            finding_id, review_id = old['finding_id'], old['review_id']
        if (finding_id is None) == (review_id is None):
            raise HTTPException(400, detail='Selecione um achado ou uma análise da direção.')
        finding = governance_record(c, oid, 'audit_findings', finding_id) if finding_id is not None else None
        if finding:
            url = f"/auditorias/{finding['audit_id']}#achado-{finding_id}"
        else:
            governance_record(c, oid, 'management_reviews', review_id)
            url = f'/auditorias/direcao/{review_id}#acoes'
        if old and old['updated_at'] != updated_at:
            flash(req, 'A ação mudou em outra sessão. Confira os dados antes de editar.', 'error')
            return redirect(url)
        if not description or (due_date and not governanca.is_date(due_date)) or status not in governanca.ACTION_STATUS:
            flash(req, 'Confira a descrição, o prazo e a situação da ação.', 'error')
            return redirect(url)
        if status == 'encerrada' and (not verification or (finding and finding['kind'] == 'nao_conformidade' and not cause)):
            flash(req, 'Registre o resultado da verificação e, em não conformidades, a causa identificada.', 'error')
            return redirect(url)

        now = db.timestamp('microseconds')
        closed_by = None
        closed_at = ''
        if status == 'encerrada':
            unchanged = old and old['status'] == 'encerrada' and all(
                old[key] == value for key, value in (
                    ('description', description), ('cause', cause), ('correction', correction), ('verification', verification),
                    ('verification_version_id', verification_version_id)
                )
            )
            closed_by = old['closed_by'] if unchanged else u['id']
            closed_at = old['closed_at'] if unchanged else now
        data = dict(oid=oid, id=action_id, fid=finding_id, rid=review_id, description=description,
                    cause=cause, correction=correction, owner=owner.strip(), due=due_date, status=status,
                    verification=verification, version=verification_version_id, closed_by=closed_by, closed_at=closed_at, now=now)
        if old:
            c.execute('''UPDATE governance_actions SET description=:description,cause=:cause,correction=:correction,
                owner=:owner,due_date=:due,status=:status,verification=:verification,verification_version_id=:version,closed_by=:closed_by,
                closed_at=:closed_at,updated_at=:now WHERE org_id=:oid AND id=:id''', data)
        else:
            action_id = c.execute('''INSERT INTO governance_actions
                (org_id,finding_id,review_id,description,cause,correction,owner,due_date,status,verification,verification_version_id,
                 closed_by,closed_at,created_at,updated_at)
                VALUES (:oid,:fid,:rid,:description,:cause,:correction,:owner,:due,:status,:verification,:version,
                        :closed_by,:closed_at,:now,:now)''', data).lastrowid
        db.audit(c, oid, u['id'], 'governanca.acao_atualizada' if old else 'governanca.acao_registrada', f'acao:{action_id}', status)
    flash(req, 'Ação registrada.', 'success')
    return redirect(f'{url.split("#", 1)[0]}#acao-{action_id}')


@app.get('/relatorio')
def report(req:Request):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        records=[enrich(dict(x)) for x in c.execute('''SELECT a.*,(SELECT COUNT(*) FROM assessment_evidence e WHERE e.assessment_id=a.id AND e.org_id=a.org_id) evidence_count
           FROM assessments a WHERE a.org_id=? ORDER BY a.id''',(oid,)).fetchall()]
        metrics=summary(c,oid)
    pending=[r for r in records if r['status']!='concluido']
    missing_evidence=[r for r in records if r['status']!='nao_iniciado' and r['evidence_count']==0 and r['applicable']!='nao']
    soa_pending = [r for r in records if applicability_task(r)]
    return page(req,'report.html',u,nav='relatorio',metrics=metrics,pending=pending[:18],no_evidence=missing_evidence[:18],soa_pending=soa_pending[:18],pending_n=len(pending),missing_n=len(missing_evidence),soa_pending_n=len(soa_pending))


@app.post('/relatorio/dossie')
def export_dossier(req: Request, csrf_field: str = Form(...)):
    u = must_login(req)
    must_admin(u)
    oid = must_org(req, u)
    csrf(req, csrf_field)
    with db.connect() as c:
        c.execute('BEGIN')
        org = c.execute('SELECT * FROM organizations WHERE id=?', (oid,)).fetchone()
        controls = soa_controls(c, oid)
        records = dossie.collect(c, oid)
    scratch = TemporaryDirectory(prefix='sgsi-dossie-')
    try:
        package = dossie.build(Path(scratch.name), org, controls, records, views.env.get_template('dossier_index.html'))
        with db.connect() as c:
            db.audit(c, oid, u['id'], 'dossie.exportado', 'dossie:auditoria', str(len(records['evidence'])))
        return FileResponse(package, media_type='application/zip', filename=f"dossie-{org['slug']}-{db.local_date()}.zip",
                            background=BackgroundTask(scratch.cleanup))
    except (OSError, ValueError) as error:
        scratch.cleanup()
        message = str(error) if isinstance(error, ValueError) else 'Não foi possível gerar o dossiê. Confira o armazenamento e tente novamente.'
        flash(req, message, 'error')
        return redirect('/relatorio')
    except BaseException:
        scratch.cleanup()
        raise


@app.get('/relatorio/exportar.csv')
def report_csv(req:Request):
    u=must_login(req);oid=must_org(req,u)
    with db.connect() as c:
        records=[enrich(dict(x)) for x in c.execute('SELECT * FROM assessments WHERE org_id=? ORDER BY id',(oid,)).fetchall()]
    stream=io.StringIO();writer=csv.writer(stream,delimiter=';')
    writer.writerow(['Tipo','Código','Requisito/Controle','Situação','Aplicabilidade','Justificativa','Responsável','Prazo','Implementação'])
    for r in records:
        writer.writerow([security.csv_cell(v) for v in [r['kind'],r['code'],r['title'],STATUSES.get(r['status'],''),APPLICABLE.get(r['applicable'],''),
                           r['applicability_reason'],r['owner'],r['due_date'],r['implementation']]])
    output='\ufeff'+stream.getvalue()
    return StreamingResponse(iter([output.encode('utf-8')]),media_type='text/csv; charset=utf-8',
       headers={'Content-Disposition':'attachment; filename="relatorio_sgsi.csv"'})

@app.get('/configuracoes')
def settings(req:Request):
    u=must_login(req);must_org(req,u)
    return page(req,'settings.html',u,nav='settings')

@app.post('/configuracoes')
def settings_save(req:Request,name:str=Form(...),sector:str=Form(''),cnpj:str=Form(''),scope:str=Form(''),owner:str=Form(''),
   approver:str=Form(''),address:str=Form(''),contact_email:str=Form(''),review_cycle:str=Form('Anual'),
   primary_color:str=Form('#3f6ff5'),csrf_field:str=Form(...),form_org:int|None=Form(None)):
    u=must_login(req);must_admin(u);oid=must_org(req,u);csrf(req,csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/configuracoes')
    if len(name.strip())<3:raise HTTPException(400)
    with db.connect() as c:
        c.execute('''UPDATE organizations SET name=?,sector=?,cnpj=?,scope=?,owner=?,approver=?,address=?,contact_email=?,review_cycle=?,primary_color=?
          WHERE id=?''',(name.strip()[:150],sector[:100],cnpj[:30],scope[:3000],owner[:120],approver[:120],
                address[:350],contact_email[:200],review_cycle[:80],valid_color(primary_color),oid))
        db.audit(c,oid,u['id'],'cliente.configurado','organizacao',name[:150])
    flash(req,'Personalização e dados do cliente salvos.','success')
    return redirect('/configuracoes')

@app.post('/configuracoes/logo')
async def upload_logo(req:Request,arquivo:UploadFile=File(...),csrf_field:str=Form(...),form_org:int|None=Form(None)):
    u=must_login(req);must_admin(u);oid=must_org(req,u);csrf(req,csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect('/configuracoes')
    data=await arquivo.read(LOGO_MAX+1)
    try:ext=file_check(safe_filename(arquivo.filename),data,True)
    except ValueError as e:flash(req,str(e),'error');return redirect('/configuracoes')
    path=db.STORAGE_PATH/f'org-{oid}'/'branding';path.mkdir(parents=True,exist_ok=True)
    target = path / (uuid.uuid4().hex + ext)
    try:
        target.write_bytes(data)
        with db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT logo_path FROM organizations WHERE id=?',(oid,)).fetchone()['logo_path']
            c.execute('UPDATE organizations SET logo_path=? WHERE id=?',(target.name,oid))
            db.audit(c,oid,u['id'],'cliente.logo','organizacao')
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if old:
        (path/old).unlink(missing_ok=True)
    flash(req,'Logo atualizado.','success')
    return redirect('/configuracoes')

@app.get('/configuracoes/logo')
def view_logo(req:Request):
    u=must_login(req);oid=must_org(req,u)
    o=org_row(oid)
    if not o['logo_path']:raise HTTPException(404)
    p=db.STORAGE_PATH/f'org-{oid}'/'branding'/o['logo_path']
    if not p.is_file():raise HTTPException(404)
    return FileResponse(p,media_type='image/png' if p.suffix=='.png' else 'image/jpeg',headers={'Cache-Control':'private, max-age=60'})

@app.get('/usuarios')
def users_page(req:Request,novo:bool=False):
    u=must_login(req);must_admin(u);oid=must_org(req,u)
    with db.connect() as c:
        users=[dict(x) for x in c.execute('SELECT id,email,name,role,active,created_at FROM users WHERE org_id=? ORDER BY id',(oid,)).fetchall()]
    return page(req,'users.html',u,nav='usuarios',users=users,show_form=novo or not users)

@app.post('/usuarios')
def create_user(req:Request,name:str=Form(...),email:str=Form(...),password:str=Form(...),role:str=Form('editor'),
                csrf_field:str=Form(...),form_org:int|None=Form(None)):
    u=must_login(req);must_admin(u);oid=must_org(req,u);csrf(req,csrf_field)
    if not form_matches_organization(req, oid, form_org):
        return redirect(ADD_USER_URL)
    role=role.lower()
    if role not in ('admin','editor','viewer') or (u['role']=='admin' and role=='admin'):raise HTTPException(403)
    email=email.strip().lower()
    if len(password)<12 or '@' not in email or len(name.strip())<2:
        flash(req,'Informe e-mail, nome e senha de pelo menos 12 caracteres.','error')
        return redirect(ADD_USER_URL)
    with db.connect() as c:
        try:
            c.execute('INSERT INTO users(org_id,email,name,password_hash,role,created_at) VALUES (?,?,?,?,?,?)',
                      (oid,email,name.strip()[:150],db.hash_password(password),role,db.timestamp()))
        except db.sqlite3.IntegrityError:
            flash(req,'Já existe um usuário com esse e-mail.','error')
            return redirect(ADD_USER_URL)
        db.audit(c,oid,u['id'],'usuario.criado','usuario',email)
    flash(req,'Usuário criado e vinculado exclusivamente a este cliente.','success')
    return redirect('/usuarios')

@app.post('/usuarios/{target_id}/alternar')
def toggle_user(req:Request,target_id:int,csrf_field:str=Form(...)):
    u=must_login(req);must_admin(u);oid=must_org(req,u);csrf(req,csrf_field)
    if target_id==u['id']:raise HTTPException(400)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        target=c.execute('SELECT * FROM users WHERE id=? AND org_id=?',(target_id,oid)).fetchone()
        if not target:raise HTTPException(404)
        if u['role']=='admin' and target['role']=='admin':raise HTTPException(403)
        c.execute('UPDATE users SET active=?,session_version=session_version+1 WHERE id=? AND org_id=?',
                  (0 if target['active'] else 1,target_id,oid))
        db.audit(c,oid,u['id'],'usuario.alternado',f'usuario:{target_id}')
    return redirect('/usuarios')

@app.get('/conta')
def account_page(req:Request):
    u=must_login(req)
    return page(req,'account.html',u,nav='account')

@app.post('/conta/senha')
def change_password(req:Request,old_password:str=Form(...),new_password:str=Form(...),csrf_field:str=Form(...)):
    u=must_login(req);csrf(req,csrf_field)
    if not db.verify_password(old_password,u['password_hash']) or len(new_password)<12:
        flash(req,'Senha atual inválida ou nova senha com menos de 12 caracteres.','error');return redirect('/conta')
    new_hash = db.hash_password(new_password)
    with db.connect() as c:
        changed = c.execute('UPDATE users SET password_hash=? WHERE id=? AND active=1 AND password_hash=? AND session_version=?',
                            (new_hash,u['id'],u['password_hash'],u['session_version']))
        if changed.rowcount != 1:
            req.session.clear()
            flash(req,'A conta foi atualizada. Entre novamente para alterar a senha.','error')
            return redirect('/login')
        db.audit(c,u['org_id'],u['id'],'senha.trocada','usuario')
    req.session.clear()
    return redirect('/login')

@app.get('/auditoria')
def audit_page(req:Request):
    u=must_login(req);must_admin(u);oid=must_org(req,u)
    with db.connect() as c:
        events=[dict(x) for x in c.execute('''SELECT a.*,u.name user_name FROM audit_log a LEFT JOIN users u ON a.user_id=u.id
          WHERE a.org_id=? ORDER BY a.id DESC LIMIT 150''',(oid,)).fetchall()]
    return page(req,'audit.html',u,nav='audit',events=events)

@app.exception_handler(401)
async def unauthorized(request,exc):
    return redirect('/login')
