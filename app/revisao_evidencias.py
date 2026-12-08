"""Pareceres sobre uma evidência específica em uma avaliação."""

from . import db, inventario
from .orientacao import Task

DECISIONS = {'aceita': 'Aceita', 'complementar': 'Precisa de complemento'}
AWAITING = 'Aguardando revisão'

CURRENT = '''
    SELECT s.*,a.item_code,a.owner,a.due_date,r.id AS review_id,r.status,r.note,
           r.reviewed_at,u.name AS reviewer_name
    FROM assessment_review_sources s
    JOIN assessments a ON a.org_id=s.org_id AND a.id=s.assessment_id
    LEFT JOIN assessment_evidence_reviews r ON r.id=(
        SELECT last.id FROM assessment_evidence_reviews last
        WHERE last.org_id=s.org_id AND last.assessment_id=s.assessment_id
            AND last.evidence_id IS s.evidence_id AND last.version_id IS s.version_id
        ORDER BY last.id DESC LIMIT 1
    )
    LEFT JOIN users u ON u.id=r.reviewed_by AND (u.org_id=s.org_id OR u.role='platform')
    WHERE s.org_id=?
'''


def current_source(conn, oid, assessment_id, source, source_id):
    return conn.execute(CURRENT + ' AND s.assessment_id=? AND s.source=? AND s.source_id=?',
                        (oid, assessment_id, source, source_id)).fetchone()


def linked_document_for_version(conn, oid, assessment_id, version_id):
    return conn.execute('''
        SELECT v.document_id FROM inventory_versions v
        JOIN inventory_links l ON l.org_id=v.org_id AND l.document_id=v.document_id
        WHERE v.org_id=? AND l.assessment_id=? AND v.id=?
    ''', (oid, assessment_id, version_id)).fetchone()


def requirements(conn, oid):
    return conn.execute(CURRENT + '''
        AND a.item_kind='requisito'
        ORDER BY a.id, CASE r.status WHEN 'complementar' THEN 0 WHEN 'aceita' THEN 2 ELSE 1 END, s.source,s.source_id
    ''', (oid,))


def complements(conn, oid):
    return conn.execute(CURRENT + " AND r.status='complementar' AND a.applicable!='nao' ORDER BY a.id,s.source,s.source_id",
                        (oid,))


def accepted(conn, oid):
    return conn.execute(CURRENT + " AND r.status='aceita' AND a.applicable!='nao' ORDER BY a.id,s.source,s.source_id",
                        (oid,))


def history(conn, oid, assessment_id):
    return conn.execute('''
        SELECT r.*,v.document_id,v.revision,v.version,
               COALESCE(v.title,e.original_name) AS title,u.name AS reviewer_name
        FROM assessment_evidence_reviews r
        LEFT JOIN evidences e ON e.org_id=r.org_id AND e.assessment_id=r.assessment_id AND e.id=r.evidence_id
        LEFT JOIN inventory_versions v ON v.org_id=r.org_id AND v.id=r.version_id
        LEFT JOIN users u ON u.id=r.reviewed_by AND (u.org_id=r.org_id OR u.role='platform')
        WHERE r.org_id=? AND r.assessment_id=? ORDER BY r.id DESC
    ''', (oid, assessment_id)).fetchall()


def return_url(item_id, source, evidence_id):
    return f'/item/{item_id}?etapa=evidencias#evidencia-{source}-{evidence_id}'


def task_for(source):
    status = source['status']
    label = DECISIONS.get(status, AWAITING)
    anchor_id = source['document_id'] or source['evidence_id']
    detail = source['note'] or ('Parecer registrado para este arquivo neste item.' if status
                               else 'Peça a um administrador para conferir o arquivo e registrar o parecer.')
    return Task(source['title'], detail, return_url(source['assessment_id'], source['source'], anchor_id),
                'Abrir evidência', ref=source['item_code'], owner=source['owner'], due_date=source['due_date'], status=label)


def file_path(source):
    if source['version_id'] is not None:
        return inventario.storage_path(source['org_id'], source['storage_name'])
    return db.STORAGE_PATH / f"org-{source['org_id']}" / 'evidence' / source['storage_name']


def save(conn, source, reviewer, status, note):
    oid, item_id = source['org_id'], source['assessment_id']
    conn.execute('''
        INSERT INTO assessment_evidence_reviews
            (org_id,assessment_id,evidence_id,version_id,status,note,reviewed_by,reviewed_at)
        VALUES (?,?,?,?,?,?,?,?)
    ''', (oid, item_id, source['evidence_id'], source['version_id'], status, note, reviewer, db.timestamp('microseconds')))
    db.audit(conn, oid, reviewer, 'evidencia.parecer_registrado', f'item:{item_id}',
             f"{source['source']}:{source['source_id']} status:{status}")
