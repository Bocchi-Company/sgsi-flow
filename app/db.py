"""Persistent local DB with organization-scoped records and audit events."""
import os, json, sqlite3, hashlib, hmac, secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
DB_PATH=Path(os.environ.get('DATABASE_PATH',str(ROOT/'data'/'sgsi.sqlite3')))
STORAGE_PATH=Path(os.environ.get('STORAGE_DIR',str(ROOT/'data'/'uploads')))
LOCAL_TIMEZONE=ZoneInfo(os.environ.get('SGSI_TIMEZONE','America/Sao_Paulo'))
CATALOG=json.loads((ROOT/'app'/'data'/'catalog.json').read_text(encoding='utf8'))
CATALOG_BY_KEY={(d['kind'],d['code']):d for d in CATALOG}
DOCS=json.loads((ROOT/'app'/'data'/'documents.json').read_text(encoding='utf8'))
DOCS_BY_ID={x['id']:x for x in DOCS}


def timestamp(timespec='seconds'):
    return datetime.now(timezone.utc).isoformat(timespec=timespec)


def local_date():
    return datetime.now(LOCAL_TIMEZONE).date()


def storage_lock_path():
    return DB_PATH.parent / '.storage-snapshot.lock'


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(DB_PATH),timeout=20)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA busy_timeout=20000')
    try:
        yield c
        c.commit()
    except:
        c.rollback()
        raise
    finally:
        c.close()


def hash_password(password):
    salt=secrets.token_bytes(16)
    value=hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,600000)
    return f'pbkdf2_sha256$600000${salt.hex()}${value.hex()}'


def verify_password(password,encoded):
    try:
        algorithm, count, salt, val=encoded.split('$')
        if algorithm!='pbkdf2_sha256':return False
        derived=hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),bytes.fromhex(salt),int(count))
        return hmac.compare_digest(derived,bytes.fromhex(val))
    except (ValueError,TypeError):return False


def audit(c,org_id,user_id,event,resource,detail=''):
    c.execute('INSERT INTO audit_log (org_id, user_id, action, resource, detail, created_at) VALUES (?,?,?,?,?,?)',
              (org_id,user_id,event,resource,str(detail)[:2000],timestamp()))


def create_org(c,name,slug,sector='',cnpj='',scope='',owner='',approver='',color='#3f6ff5'):
    cur=c.execute('''INSERT INTO organizations (name,slug,sector,cnpj,scope,owner,approver,primary_color,created_at)
          VALUES (?,?,?,?,?,?,?,?,?)''',(name,slug,sector,cnpj,scope,owner,approver,color,timestamp()))
    oid=cur.lastrowid
    c.executemany('''INSERT INTO assessments (org_id,item_kind,item_code,status,applicable,updated_at)
        VALUES (?,?,?,?,?,?)''',[(oid,x['kind'],x['code'],'nao_iniciado','a_definir',timestamp()) for x in CATALOG])
    return oid


DDL='''
CREATE TABLE IF NOT EXISTS organizations (
 id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
 sector TEXT NOT NULL DEFAULT '', cnpj TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT '',
 owner TEXT NOT NULL DEFAULT '', approver TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
 contact_email TEXT NOT NULL DEFAULT '', review_cycle TEXT NOT NULL DEFAULT 'Anual',
 primary_color TEXT NOT NULL DEFAULT '#3f6ff5', logo_path TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER REFERENCES organizations(id),
 email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('platform','admin','editor','viewer')),
 active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
 item_kind TEXT NOT NULL CHECK(item_kind IN ('controle','requisito')),
 item_code TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'nao_iniciado',
 applicable TEXT NOT NULL DEFAULT 'a_definir', applicability_reason TEXT NOT NULL DEFAULT '',
 implementation TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '',
 due_date TEXT NOT NULL DEFAULT '', completed_at TEXT NOT NULL DEFAULT '',
 notes TEXT NOT NULL DEFAULT '', updated_by INTEGER, updated_at TEXT NOT NULL,
 UNIQUE(org_id,item_kind,item_code)
);
CREATE TABLE IF NOT EXISTS evidences (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
 assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
 original_name TEXT NOT NULL, storage_name TEXT NOT NULL, mime TEXT NOT NULL,
 file_size INTEGER NOT NULL, sha256 TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', uploaded_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risks (
 id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
 title TEXT NOT NULL, asset TEXT NOT NULL DEFAULT '', threat TEXT NOT NULL DEFAULT '',
 probability INTEGER NOT NULL, impact INTEGER NOT NULL, treatment TEXT NOT NULL,
 control_codes TEXT NOT NULL DEFAULT '', action_plan TEXT NOT NULL DEFAULT '',
 owner TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'aberto', due_date TEXT NOT NULL DEFAULT '',
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generated_documents (
 id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
 template_id TEXT NOT NULL, title TEXT NOT NULL, file_name TEXT NOT NULL,
 storage_name TEXT NOT NULL, doc_version TEXT NOT NULL, unfilled INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'rascunho', approved_by INTEGER REFERENCES users(id),
 approved_at TEXT NOT NULL DEFAULT '', created_by INTEGER REFERENCES users(id),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
 id INTEGER PRIMARY KEY AUTOINCREMENT,org_id INTEGER REFERENCES organizations(id),
 user_id INTEGER REFERENCES users(id),action TEXT NOT NULL,resource TEXT NOT NULL,
 detail TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_failures (
 id INTEGER PRIMARY KEY AUTOINCREMENT, identity TEXT NOT NULL, happened_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assessments_org ON assessments(org_id,item_kind,status);
CREATE INDEX IF NOT EXISTS idx_evidence_org ON evidences(org_id,assessment_id);
CREATE INDEX IF NOT EXISTS idx_document_org ON generated_documents(org_id);
CREATE INDEX IF NOT EXISTS idx_audit_org ON audit_log(org_id,created_at);
CREATE INDEX IF NOT EXISTS idx_risk_org ON risks(org_id);
CREATE INDEX IF NOT EXISTS idx_failures_identity ON login_failures(identity,happened_at);
'''

MIGRATIONS = {
    1: '''
        CREATE UNIQUE INDEX IF NOT EXISTS idx_assessments_org_id ON assessments(org_id,id);
        CREATE TABLE IF NOT EXISTS assessment_drafts (
            org_id INTEGER NOT NULL,
            assessment_id INTEGER NOT NULL,
            answers TEXT NOT NULL,
            revision TEXT NOT NULL,
            assessment_updated_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (org_id,assessment_id),
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE CASCADE
        );
    ''',
    2: '''
        CREATE TABLE IF NOT EXISTS inventory_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            review_due TEXT NOT NULL DEFAULT '',
            original_name TEXT NOT NULL,
            storage_name TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (org_id,id)
        );
        CREATE TABLE IF NOT EXISTS inventory_links (
            org_id INTEGER NOT NULL,
            document_id INTEGER NOT NULL,
            assessment_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (org_id,document_id,assessment_id),
            FOREIGN KEY (org_id,document_id) REFERENCES inventory_documents(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_inventory_links_assessment ON inventory_links(org_id,assessment_id);
        CREATE VIEW IF NOT EXISTS assessment_evidence AS
            SELECT e.org_id,e.assessment_id,e.original_name,e.created_at FROM evidences e
            UNION ALL
            SELECT l.org_id,l.assessment_id,d.original_name,l.created_at FROM inventory_links l
            JOIN inventory_documents d ON d.org_id=l.org_id AND d.id=l.document_id;
    ''',
    3: '''
        CREATE TABLE IF NOT EXISTS inventory_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            document_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            title TEXT NOT NULL,
            version TEXT NOT NULL,
            original_name TEXT NOT NULL,
            storage_name TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            UNIQUE (org_id,id),
            UNIQUE (org_id,document_id,revision),
            FOREIGN KEY (org_id,document_id) REFERENCES inventory_documents(org_id,id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS inventory_version_reviews (
            org_id INTEGER NOT NULL,
            version_id INTEGER NOT NULL,
            reviewed_by INTEGER NOT NULL REFERENCES users(id),
            reviewed_at TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (org_id,version_id),
            FOREIGN KEY (org_id,version_id) REFERENCES inventory_versions(org_id,id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS inventory_archives (
            org_id INTEGER NOT NULL,
            document_id INTEGER NOT NULL,
            archived_by INTEGER NOT NULL REFERENCES users(id),
            archived_at TEXT NOT NULL,
            PRIMARY KEY (org_id,document_id),
            FOREIGN KEY (org_id,document_id) REFERENCES inventory_documents(org_id,id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS assessment_inventory_history (
            org_id INTEGER NOT NULL,
            assessment_id INTEGER NOT NULL,
            version_id INTEGER NOT NULL,
            recorded_at TEXT NOT NULL,
            recorded_by INTEGER NOT NULL REFERENCES users(id),
            assessment_status TEXT NOT NULL,
            PRIMARY KEY (org_id,assessment_id,recorded_at,version_id),
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_assessment_history_version ON assessment_inventory_history(org_id,version_id);
        CREATE VIEW IF NOT EXISTS inventory_current_versions AS
            SELECT v.* FROM inventory_versions v WHERE v.revision=(
                SELECT MAX(latest.revision) FROM inventory_versions latest
                WHERE latest.org_id=v.org_id AND latest.document_id=v.document_id
            );
        INSERT OR IGNORE INTO inventory_versions
            (org_id,document_id,revision,title,version,original_name,storage_name,file_size,sha256,created_at)
            SELECT org_id,id,1,title,version,original_name,storage_name,file_size,sha256,
                strftime('%Y-%m-%dT%H:%M:%f+00:00','now')
            FROM inventory_documents;
    ''',
    4: '''
        CREATE TABLE IF NOT EXISTS internal_audits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            scope TEXT NOT NULL,
            criteria TEXT NOT NULL,
            auditor TEXT NOT NULL,
            scheduled_on TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('planejada','em_execucao','concluida')),
            result TEXT NOT NULL DEFAULT '',
            report_version_id INTEGER,
            completed_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (org_id,id),
            FOREIGN KEY (org_id,report_version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE TABLE IF NOT EXISTS audit_findings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            audit_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('nao_conformidade','observacao','oportunidade')),
            description TEXT NOT NULL,
            assessment_id INTEGER,
            evidence_version_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (org_id,id),
            FOREIGN KEY (org_id,audit_id) REFERENCES internal_audits(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE RESTRICT,
            FOREIGN KEY (org_id,evidence_version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE TABLE IF NOT EXISTS management_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            audit_id INTEGER,
            title TEXT NOT NULL,
            held_on TEXT NOT NULL,
            participants TEXT NOT NULL,
            inputs TEXT NOT NULL,
            conclusions TEXT NOT NULL,
            minutes_version_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (org_id,id),
            FOREIGN KEY (org_id,audit_id) REFERENCES internal_audits(org_id,id) ON DELETE RESTRICT,
            FOREIGN KEY (org_id,minutes_version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE TABLE IF NOT EXISTS governance_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            finding_id INTEGER,
            review_id INTEGER,
            description TEXT NOT NULL,
            cause TEXT NOT NULL DEFAULT '',
            correction TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            due_date TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK (status IN ('aberta','em_andamento','em_verificacao','encerrada')),
            verification TEXT NOT NULL DEFAULT '',
            verification_version_id INTEGER,
            closed_by INTEGER REFERENCES users(id),
            closed_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((finding_id IS NULL) <> (review_id IS NULL)),
            FOREIGN KEY (org_id,finding_id) REFERENCES audit_findings(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,review_id) REFERENCES management_reviews(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,verification_version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_audit_findings ON audit_findings(org_id,audit_id);
        CREATE INDEX IF NOT EXISTS idx_internal_audits_inventory ON internal_audits(org_id,report_version_id);
        CREATE INDEX IF NOT EXISTS idx_audit_findings_inventory ON audit_findings(org_id,evidence_version_id);
        CREATE INDEX IF NOT EXISTS idx_management_reviews_inventory ON management_reviews(org_id,minutes_version_id);
        CREATE INDEX IF NOT EXISTS idx_governance_actions_status ON governance_actions(org_id,status);
        CREATE INDEX IF NOT EXISTS idx_governance_actions_finding ON governance_actions(org_id,finding_id);
        CREATE INDEX IF NOT EXISTS idx_governance_actions_review ON governance_actions(org_id,review_id);
        CREATE INDEX IF NOT EXISTS idx_governance_actions_inventory ON governance_actions(org_id,verification_version_id);
    ''',
    5: '''
        CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_review_target ON evidences(org_id,assessment_id,id);
        CREATE TABLE IF NOT EXISTS assessment_evidence_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            assessment_id INTEGER NOT NULL,
            evidence_id INTEGER,
            version_id INTEGER,
            status TEXT NOT NULL CHECK (status IN ('aceita','complementar')),
            note TEXT NOT NULL CHECK (status!='complementar' OR length(trim(note))>0),
            reviewed_by INTEGER NOT NULL REFERENCES users(id),
            reviewed_at TEXT NOT NULL,
            CHECK ((evidence_id IS NULL) <> (version_id IS NULL)),
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,assessment_id,evidence_id)
                REFERENCES evidences(org_id,assessment_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_evidence_reviews_latest
            ON assessment_evidence_reviews(org_id,assessment_id,evidence_id,version_id,id);
        CREATE INDEX IF NOT EXISTS idx_evidence_reviews_version ON assessment_evidence_reviews(org_id,version_id);
        CREATE VIEW IF NOT EXISTS assessment_review_sources AS
            SELECT e.org_id,e.assessment_id,e.id AS evidence_id,NULL AS version_id,NULL AS document_id,
                   e.id AS source_id,'anexo' AS source,e.original_name AS title,e.storage_name
            FROM evidences e
            UNION ALL
            SELECT l.org_id,l.assessment_id,NULL,v.id,d.id,v.id,'inventario',d.title,v.storage_name
            FROM inventory_links l
            JOIN inventory_documents d ON d.org_id=l.org_id AND d.id=l.document_id
            JOIN inventory_current_versions v ON v.org_id=l.org_id AND v.document_id=l.document_id;
    ''',
    6: '''
        ALTER TABLE risks ADD COLUMN treatment_revision INTEGER NOT NULL DEFAULT 1;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_risks_org_id ON risks(org_id,id);
        CREATE TABLE IF NOT EXISTS risk_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            risk_id INTEGER NOT NULL,
            treatment_revision INTEGER NOT NULL,
            probability INTEGER NOT NULL CHECK (probability BETWEEN 1 AND 5),
            impact INTEGER NOT NULL CHECK (impact BETWEEN 1 AND 5),
            verification TEXT NOT NULL,
            evidence_version_id INTEGER,
            treatment TEXT NOT NULL,
            control_codes TEXT NOT NULL,
            action_plan TEXT NOT NULL,
            owner TEXT NOT NULL,
            evaluated_at TEXT NOT NULL,
            evaluated_by INTEGER NOT NULL REFERENCES users(id),
            decision TEXT NOT NULL DEFAULT '' CHECK (decision IN ('','aceito','reavaliar')),
            decision_owner TEXT NOT NULL DEFAULT '',
            decision_on TEXT NOT NULL DEFAULT '',
            justification TEXT NOT NULL DEFAULT '',
            recorded_at TEXT NOT NULL DEFAULT '',
            recorded_by INTEGER REFERENCES users(id),
            FOREIGN KEY (org_id,risk_id) REFERENCES risks(org_id,id) ON DELETE CASCADE,
            FOREIGN KEY (org_id,evidence_version_id) REFERENCES inventory_versions(org_id,id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_risk_reviews_risk ON risk_reviews(org_id,risk_id,treatment_revision,id);
        CREATE INDEX IF NOT EXISTS idx_risk_reviews_evidence ON risk_reviews(org_id,evidence_version_id);
    ''',
    7: '''
        ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0;
    ''',
    8: '''
        CREATE TABLE IF NOT EXISTS assessment_evidence_analyses (
            org_id INTEGER NOT NULL,
            assessment_id INTEGER NOT NULL,
            evidence_signature TEXT NOT NULL,
            report TEXT NOT NULL,
            provider TEXT NOT NULL,
            created_by INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL,
            PRIMARY KEY (org_id,assessment_id),
            FOREIGN KEY (org_id,assessment_id) REFERENCES assessments(org_id,id) ON DELETE CASCADE
        );
    ''',
}


def init_db():
    STORAGE_PATH.mkdir(parents=True,exist_ok=True)
    with connect() as c:
        c.executescript(DDL)
        for version, migration in MIGRATIONS.items():
            if c.execute('PRAGMA user_version').fetchone()[0] < version:
                c.executescript(f'BEGIN IMMEDIATE; {migration} PRAGMA user_version={version}; COMMIT;')
        email=os.environ.get('ADMIN_EMAIL','').lower().strip()
        password=os.environ.get('ADMIN_PASSWORD','')
        if email and password and len(password)>=12:
            exist=c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()
            if not exist:
                c.execute('INSERT INTO users(org_id,email,name,password_hash,role,created_at) VALUES (NULL,?,?,?,?,?)',
                          (email,'Administrador da plataforma',hash_password(password),'platform',timestamp()))
                print(f'[SETUP] Conta de administrador criada: {email}')
        elif c.execute("SELECT COUNT(*) FROM users WHERE role='platform'").fetchone()[0]==0:
            print('[SETUP] Sem administrador: configure ADMIN_EMAIL e ADMIN_PASSWORD (mínimo 12 caracteres), reinicie.')
