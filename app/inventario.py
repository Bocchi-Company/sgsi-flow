"""Documentos privados e vínculos de evidência por organização."""

from datetime import date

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


def list_documents(conn, oid):
    return conn.execute('''
        SELECT d.*,
        (SELECT COUNT(*) FROM inventory_links l WHERE l.org_id=d.org_id AND l.document_id=d.id) AS link_count
        FROM inventory_documents d WHERE d.org_id=? ORDER BY d.title COLLATE NOCASE,d.id
    ''', (oid,)).fetchall()


def linked_documents(conn, oid, assessment_id=None):
    query = '''
        SELECT d.id,d.title,d.version,d.owner,d.review_due,d.original_name,l.assessment_id
        FROM inventory_links l JOIN inventory_documents d ON d.org_id=l.org_id AND d.id=l.document_id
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
