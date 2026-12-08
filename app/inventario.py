"""Documentos privados e vínculos de evidência por organização."""

from datetime import date
from hashlib import sha256
from itertools import groupby

from . import db

CATEGORIES = ('Política', 'Procedimento', 'Ata', 'Planilha', 'Relatório', 'Registro', 'Outro')


def validate_metadata(values):
    if not values['title']:
        raise ValueError('Informe o nome do documento.')
    if values['category'] not in CATEGORIES:
        raise ValueError('Selecione um tipo de documento.')
    if values['review_due']:
        try:
            review = date.fromisoformat(values['review_due'])
            if review.isoformat() != values['review_due']:
                raise ValueError()
        except ValueError:
            raise ValueError('Informe uma data válida para a próxima revisão.') from None


def gaps(document, today):
    pending = []
    if not document['version']:
        pending.append('Versão não informada')
    if not document['owner']:
        pending.append('Responsável não informado')
    if not document['review_due']:
        pending.append('Próxima revisão não informada')
    elif document['review_due'] < today:
        pending.append('Revisão vencida')
    return pending


def list_documents(conn, oid, *, archived=False):
    return conn.execute('''
        SELECT d.*,a.archived_at,v.revision,r.reviewed_at,
        (SELECT COUNT(*) FROM inventory_links l WHERE l.org_id=d.org_id AND l.document_id=d.id) AS link_count
        FROM inventory_documents d JOIN inventory_current_versions v ON v.org_id=d.org_id AND v.document_id=d.id
        LEFT JOIN inventory_version_reviews r ON r.org_id=v.org_id AND r.version_id=v.id
        LEFT JOIN inventory_archives a ON a.org_id=d.org_id AND a.document_id=d.id
        WHERE d.org_id=? AND (a.document_id IS NOT NULL)=? ORDER BY d.title COLLATE NOCASE,d.id
    ''', (oid, archived)).fetchall()


def linked_documents(conn, oid, assessment_id=None):
    query = '''
        SELECT d.id,d.title,d.version,d.owner,d.review_due,d.original_name,l.assessment_id,
               v.id AS version_id,v.revision
        FROM inventory_links l JOIN inventory_documents d ON d.org_id=l.org_id AND d.id=l.document_id
        JOIN inventory_current_versions v ON v.org_id=l.org_id AND v.document_id=l.document_id
        WHERE l.org_id=?
    '''
    params = (oid,)
    if assessment_id is not None:
        query += ' AND l.assessment_id=?'
        params += (assessment_id,)
    return conn.execute(query + ' ORDER BY d.title COLLATE NOCASE,d.id', params).fetchall()


def linked_assessments(conn, oid, document_id):
    return conn.execute('''
        SELECT a.id,a.item_kind,a.item_code,a.status,a.applicable
        FROM inventory_links l JOIN assessments a ON a.org_id=l.org_id AND a.id=l.assessment_id
        WHERE l.org_id=? AND l.document_id=? ORDER BY a.id
    ''', (oid, document_id)).fetchall()


def available_documents(conn, oid, assessment_id):
    return conn.execute('''
        SELECT d.id,d.title,d.version FROM inventory_documents d WHERE d.org_id=? AND NOT EXISTS (
            SELECT 1 FROM inventory_links l WHERE l.org_id=d.org_id AND l.document_id=d.id AND l.assessment_id=?
        ) AND NOT EXISTS (
            SELECT 1 FROM inventory_archives a WHERE a.org_id=d.org_id AND a.document_id=d.id
        ) ORDER BY d.title COLLATE NOCASE,d.id
    ''', (oid, assessment_id)).fetchall()


def available_assessments(conn, oid, document_id):
    return conn.execute('''
        SELECT a.id,a.item_kind,a.item_code FROM assessments a WHERE a.org_id=? AND NOT EXISTS (
            SELECT 1 FROM inventory_links l WHERE l.org_id=a.org_id AND l.assessment_id=a.id AND l.document_id=?
        ) ORDER BY a.id
    ''', (oid, document_id)).fetchall()


def link(conn, oid, user_id, document_id, assessment_id):
    result = conn.execute('''
        INSERT INTO inventory_links (org_id,document_id,assessment_id,created_at) VALUES (?,?,?,?)
        ON CONFLICT (org_id,document_id,assessment_id) DO NOTHING
    ''', (oid, document_id, assessment_id, db.timestamp()))
    if result.rowcount:
        db.audit(conn, oid, user_id, 'inventario.vinculado', f'documento:{document_id}', f'item:{assessment_id}')


def storage_path(oid, storage_name):
    return db.STORAGE_PATH / f'org-{oid}' / 'inventory' / storage_name


def add_version(conn, oid, document_id, user_id, document, created_at):
    params = {**document, 'oid': oid, 'did': document_id, 'uid': user_id, 'now': created_at}
    return conn.execute('''
        INSERT INTO inventory_versions (org_id,document_id,revision,title,version,original_name,storage_name,
                                        file_size,sha256,created_by,created_at)
        VALUES (:oid,:did, (SELECT COALESCE(MAX(revision),0)+1 FROM inventory_versions
                           WHERE org_id=:oid AND document_id=:did),
                :title,:version,:original_name,:storage_name,:file_size,:sha256,:uid,:now)
    ''', params).lastrowid


def versions(conn, oid, document_id):
    return conn.execute('''
        SELECT v.*, author.name AS author_name, r.reviewed_at,r.note AS review_note, reviewer.name AS reviewer_name
        FROM inventory_versions v
        LEFT JOIN inventory_version_reviews r ON r.org_id=v.org_id AND r.version_id=v.id
        LEFT JOIN users author ON author.id=v.created_by AND (author.org_id=v.org_id OR author.role='platform')
        LEFT JOIN users reviewer ON reviewer.id=r.reviewed_by AND (reviewer.org_id=v.org_id OR reviewer.role='platform')
        WHERE v.org_id=? AND v.document_id=? ORDER BY v.revision DESC
    ''', (oid, document_id)).fetchall()


def has_history(conn, oid, document_id):
    return conn.execute('''
        SELECT COUNT(v.id)>1 OR MAX(r.version_id IS NOT NULL) OR MAX(EXISTS (
            SELECT 1 FROM assessment_inventory_history h WHERE h.org_id=v.org_id AND h.version_id=v.id
            UNION ALL
            SELECT 1 FROM assessment_evidence_reviews r WHERE r.org_id=v.org_id AND r.version_id=v.id
            UNION ALL
            SELECT 1 FROM risk_reviews r WHERE r.org_id=v.org_id AND r.evidence_version_id=v.id
            UNION ALL
            SELECT 1 FROM internal_audits a WHERE a.org_id=v.org_id AND a.report_version_id=v.id
            UNION ALL
            SELECT 1 FROM audit_findings f WHERE f.org_id=v.org_id AND f.evidence_version_id=v.id
            UNION ALL
            SELECT 1 FROM management_reviews m WHERE m.org_id=v.org_id AND m.minutes_version_id=v.id
            UNION ALL
            SELECT 1 FROM governance_actions g WHERE g.org_id=v.org_id AND g.verification_version_id=v.id
        ))
        FROM inventory_versions v
        LEFT JOIN inventory_version_reviews r ON r.org_id=v.org_id AND r.version_id=v.id
        WHERE v.org_id=? AND v.document_id=?
    ''', (oid, document_id)).fetchone()[0]


def evidence_revision(documents):
    versions = ','.join(str(version) for version in sorted(row['version_id'] for row in documents))
    return sha256(versions.encode()).hexdigest()


def record_assessment_versions(conn, oid, assessment_id, user_id, status, recorded_at):
    conn.execute('''
        INSERT INTO assessment_inventory_history
            (org_id,assessment_id,version_id,recorded_at,recorded_by,assessment_status)
        SELECT l.org_id,l.assessment_id,v.id,?,?,?
        FROM inventory_links l JOIN inventory_current_versions v ON v.org_id=l.org_id AND v.document_id=l.document_id
        WHERE l.org_id=? AND l.assessment_id=?
    ''', (recorded_at, user_id, status, oid, assessment_id))


def assessment_history(conn, oid, assessment_id):
    rows = conn.execute('''
        SELECT h.recorded_at,h.assessment_status,u.name AS recorded_by_name,v.*
        FROM assessment_inventory_history h JOIN inventory_versions v ON v.org_id=h.org_id AND v.id=h.version_id
        LEFT JOIN users u ON u.id=h.recorded_by AND (u.org_id=h.org_id OR u.role='platform')
        WHERE h.org_id=? AND h.assessment_id=? ORDER BY h.recorded_at DESC,v.title COLLATE NOCASE,v.id
    ''', (oid, assessment_id))
    return [(recorded_at, list(documents)) for recorded_at, documents in groupby(rows, lambda row: row['recorded_at'])]
