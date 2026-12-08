"""Creates private fictional QA artifacts; do not ship these as customer data."""
import os,sys,json,subprocess
from pathlib import Path
from datetime import date
ROOT=Path(__file__).resolve().parents[1]
os.environ['DATABASE_PATH']=str(ROOT/'data'/'qa.sqlite3')
os.environ['STORAGE_DIR']=str(ROOT/'data'/'qa_uploads')
os.environ['ADMIN_EMAIL']='qa@localhost.test'
os.environ['ADMIN_PASSWORD']='qa-password-local-only'
os.environ['SESSION_SECRET']='qa-test-only-not-production-signed-2026'
sys.path.insert(0,str(ROOT))
from app import db
from app.documentos import generate,generate_soa
db.init_db()
with db.connect() as c:
    r=c.execute("SELECT id FROM organizations WHERE name='Empresa Exemplo'").fetchone()
    if r:oid=r['id']
    else:oid=db.create_org(c,'Empresa Exemplo','empresa-exemplo','Tecnologia','00.000.000/0001-00','Serviços digitais e infraestrutura de TI da unidade de demonstração','Responsável pelo SGSI','Diretoria')
    c.execute("UPDATE assessments SET status='em_andamento',applicable='sim',owner='Área de Segurança' WHERE org_id=? AND item_kind='controle' AND item_code IN ('A.5.1','A.5.2','A.8.1','A.8.2','A.8.7','A.8.13','A.5.23')",(oid,))
    c.execute("UPDATE assessments SET status='concluido',applicable='sim',owner='Área de Segurança',applicability_reason='Aplicável ao escopo do SGSI após avaliação preliminar.' WHERE org_id=? AND item_kind='controle' AND item_code IN ('A.5.3','A.5.4','A.5.5','A.5.6','A.5.7','A.5.8')",(oid,))
    c.execute("UPDATE assessments SET status='em_andamento' WHERE org_id=? AND item_kind='requisito' AND item_code IN ('4.1','4.2','4.3')",(oid,))
    c.execute('UPDATE organizations SET owner=?, approver=? WHERE id=?',('Carolina Dias','Diretoria',oid))
    org=dict(c.execute('SELECT * FROM organizations WHERE id=?',(oid,)).fetchone())
    items=[]
    for r in c.execute("SELECT * FROM assessments WHERE org_id=? AND item_kind='controle' ORDER BY id",(oid,)).fetchall():
        data=dict(r);meta=db.CATALOG_BY_KEY[('controle',data['item_code'])]
        data.update(code=data['item_code'],title=meta['title'],group=meta['group'],applicable_label={'a_definir':'A definir','sim':'Aplicável','nao':'Não aplicável'}[data['applicable']],
            status_label={'nao_iniciado':'Não iniciado','em_andamento':'Em andamento','concluido':'Concluído'}[data['status']],evidence_count=0)
        items.append(data)
qa=ROOT/'data'/'qa_docs';qa.mkdir(parents=True,exist_ok=True)
model=next(x for x in db.DOCS if x['code']=='POL-01')
fields={'version':'1.0','classification':'Uso Interno'}
remaining=generate(model,org,'Consultoria SGSI',fields,'A organização mantém o programa de treinamento anual e revisões de acesso semestrais.\nA política será comunicada pelo portal corporativo.',[{'code':'A.5.1','title':'Políticas de segurança da informação','status_label':'Em andamento','evidence_names':['Ata da Diretoria.pdf']}],qa/'Politica-Exemplo.docx')
print('POLICY',str(qa/'Politica-Exemplo.docx'),'fields_remaining',remaining)
generate_soa(org,items,qa/'SoA-Exemplo.docx')
print('SOA',str(qa/'SoA-Exemplo.docx'))
