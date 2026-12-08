"""Registro de avaliação residual e rastreabilidade de tratamento."""

from collections import defaultdict
import re

from . import db

TREATMENTS = {'mitigar': 'Mitigar', 'aceitar': 'Aceitar', 'evitar': 'Evitar', 'transferir': 'Compartilhar ou transferir'}
STATUSES = {'aberto': 'Aberto', 'em_tratamento': 'Em tratamento', 'tratado': 'Tratado'}
DECISIONS = {'aceito': 'Risco residual aceito', 'reavaliar': 'Tratamento a reavaliar'}


def control_codes(text):
    codes = (f'A.{code}' if re.fullmatch(r'\d+\.\d+', code) else code
             for code in re.split(r'[\s,;]+', text.strip().upper()) if code)
    return list(dict.fromkeys(codes))


def known_controls(codes):
    return [code for code in codes if ('controle', code) in db.CATALOG_BY_KEY]


def linked_controls(conn, oid, text):
    codes = set(control_codes(text))
    return [dict(row, title=db.CATALOG_BY_KEY[('controle', row['item_code'])]['title'])
            for row in conn.execute('''
                SELECT id,item_code,applicable FROM assessments
                WHERE org_id=? AND item_kind='controle' ORDER BY id
            ''', (oid,)) if row['item_code'] in codes]


def list_risks(conn, oid):
    return conn.execute('''
        SELECT r.*, r.probability*r.impact AS score,
            v.id AS evaluation_id, v.probability*v.impact AS residual_score,
            v.decision,v.decision_owner,v.decision_on
        FROM risks r
        LEFT JOIN risk_reviews v ON v.id=(
            SELECT e.id FROM risk_reviews e WHERE e.org_id=r.org_id AND e.risk_id=r.id
                AND e.treatment_revision=r.treatment_revision ORDER BY e.id DESC LIMIT 1
        )
        WHERE r.org_id=? ORDER BY score DESC,r.id DESC
    ''', (oid,)).fetchall()


def reviews(conn, oid, risk_id):
    return conn.execute('''
        SELECT v.*, a.name AS evaluator, b.name AS recorder
        FROM risk_reviews v
        LEFT JOIN users a ON a.id=v.evaluated_by AND (a.org_id=v.org_id OR a.role='platform')
        LEFT JOIN users b ON b.id=v.recorded_by AND (b.org_id=v.org_id OR b.role='platform')
        WHERE v.org_id=? AND v.risk_id=? ORDER BY v.id DESC
    ''', (oid, risk_id)).fetchall()


def current_review(history, risk):
    return next((row for row in history if row['treatment_revision'] == risk['treatment_revision']), None)


def open_work(conn, oid):
    for risk in list_risks(conn, oid):
        if risk['evaluation_id'] and risk['decision'] != 'aceito':
            if risk['decision'] == 'reavaliar':
                detail = 'Revise o tratamento e registre uma nova avaliação do risco residual.'
                label = DECISIONS['reavaliar']
            else:
                detail = 'Registre a decisão do proprietário sobre o plano de tratamento e o risco residual.'
                label = 'Aguardando decisão'
            yield risk, detail, f"/riscos/{risk['id']}#decisao", label
        elif risk['status'] != 'tratado':
            detail = risk['action_plan'].strip() or 'Confira o plano de tratamento e registre o risco residual.'
            yield risk, detail, f"/riscos#risco-{risk['id']}", STATUSES[risk['status']]


def soa_links(conn, oid):
    links = defaultdict(list)
    for risk in list_risks(conn, oid):
        for code in known_controls(control_codes(risk['control_codes'])):
            links[code].append(dict(title=risk['title'], status=STATUSES[risk['status']],
                                    residual_score=risk['residual_score'],
                                    decision=DECISIONS.get(risk['decision'], 'Aguardando decisão') if risk['evaluation_id'] else '',
                                    decision_owner=risk['decision_owner'], decision_on=risk['decision_on']))
    return links
