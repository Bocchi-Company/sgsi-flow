"""Registros de auditoria interna e acompanhamento das decisões do SGSI."""

from datetime import date

AUDIT_STATUS = {'planejada': 'Planejada', 'em_execucao': 'Em execução', 'concluida': 'Concluída'}
FINDING_KINDS = {'nao_conformidade': 'Não conformidade', 'observacao': 'Observação',
                 'oportunidade': 'Oportunidade de melhoria'}
ACTION_STATUS = {'aberta': 'Aberta', 'em_andamento': 'Em andamento',
                 'em_verificacao': 'Aguardando verificação', 'encerrada': 'Encerrada'}


def is_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def versions_for_link(conn, oid):
    return conn.execute('''
        SELECT v.id,v.document_id,v.revision,v.version,v.original_name,d.title
        FROM inventory_versions v
        JOIN inventory_documents d ON d.org_id=v.org_id AND d.id=v.document_id
        WHERE v.org_id=? ORDER BY d.title COLLATE NOCASE,v.revision DESC
    ''', (oid,)).fetchall()


def selected_version(versions, version_id):
    return next((version for version in versions if version['id'] == version_id), None)


def audit_list(conn, oid):
    return conn.execute('''
        SELECT a.*,(SELECT COUNT(*) FROM audit_findings f WHERE f.org_id=a.org_id AND f.audit_id=a.id) AS finding_count
        FROM internal_audits a WHERE a.org_id=? ORDER BY a.scheduled_on DESC,a.id DESC
    ''', (oid,)).fetchall()


def audit_findings(conn, oid, audit_id):
    return conn.execute('''
        SELECT f.*,a.item_code AS ref FROM audit_findings f
        LEFT JOIN assessments a ON a.org_id=f.org_id AND a.id=f.assessment_id
        WHERE f.org_id=? AND f.audit_id=? ORDER BY f.id
    ''', (oid, audit_id)).fetchall()


def review_list(conn, oid):
    return conn.execute('''
        SELECT m.*,a.title AS audit_title,
            (SELECT COUNT(*) FROM governance_actions g
             WHERE g.org_id=m.org_id AND g.review_id=m.id AND g.status!='encerrada') AS open_action_count
        FROM management_reviews m LEFT JOIN internal_audits a ON a.org_id=m.org_id AND a.id=m.audit_id
        WHERE m.org_id=? ORDER BY m.held_on DESC,m.id DESC
    ''', (oid,)).fetchall()


def audit_actions(conn, oid, audit_id):
    return conn.execute('''
        SELECT g.*,u.name AS closed_by_name FROM governance_actions g
        JOIN audit_findings f ON f.org_id=g.org_id AND f.id=g.finding_id
        LEFT JOIN users u ON u.id=g.closed_by AND (u.org_id=g.org_id OR u.role='platform')
        WHERE g.org_id=? AND f.audit_id=? ORDER BY g.id
    ''', (oid, audit_id)).fetchall()


def review_actions(conn, oid, review_id):
    return conn.execute('''
        SELECT g.*,u.name AS closed_by_name FROM governance_actions g
        LEFT JOIN users u ON u.id=g.closed_by AND (u.org_id=g.org_id OR u.role='platform')
        WHERE g.org_id=? AND g.review_id=? ORDER BY g.id
    ''', (oid, review_id)).fetchall()


def open_actions(conn, oid):
    return conn.execute('''
        SELECT g.*,f.audit_id,f.title AS finding_title,f.kind,m.title AS review_title,s.item_code AS ref
        FROM governance_actions g
        LEFT JOIN audit_findings f ON f.org_id=g.org_id AND f.id=g.finding_id
        LEFT JOIN assessments s ON s.org_id=f.org_id AND s.id=f.assessment_id
        LEFT JOIN management_reviews m ON m.org_id=g.org_id AND m.id=g.review_id
        WHERE g.org_id=? AND g.status!='encerrada' ORDER BY g.id
    ''', (oid,)).fetchall()


def findings_without_action(conn, oid):
    return conn.execute('''
        SELECT f.id,f.title,f.audit_id,s.item_code AS ref
        FROM audit_findings f LEFT JOIN assessments s ON s.org_id=f.org_id AND s.id=f.assessment_id
        WHERE f.org_id=? AND f.kind='nao_conformidade' AND NOT EXISTS (
            SELECT 1 FROM governance_actions g WHERE g.org_id=f.org_id AND g.finding_id=f.id
        ) ORDER BY f.id
    ''', (oid,)).fetchall()
