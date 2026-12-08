"""Orientação inicial baseada nos dados atuais de cada organização."""

from dataclasses import replace
from hashlib import sha256
import json

from . import inventario
from .orientacao import Task, build_journey, requirement_help

STEPS = {'organizacao': 'Dados da empresa', 'documentos': 'Documentos existentes',
         'proximos-passos': 'Próximos passos'}
ADMIN_ROLES = ('platform', 'admin')

PROFILE_FIELDS = {
    'scope': ('Escopo do SGSI', 'Quais serviços, equipes, locais e sistemas o SGSI abrange?', 3000),
    'owner': ('Responsável pelo SGSI', 'Qual pessoa ou área coordena o trabalho no dia a dia?', 120),
    'approver': ('Aprovador da alta direção', 'Quem da direção aprova as políticas e decisões do SGSI?', 120),
}

DOCUMENT_TYPES = (
    ('escopo', '4.3', 'Documento de escopo'),
    ('responsabilidades', '5.3', 'Matriz de responsabilidades'),
    ('politica', '5.2', 'Política de segurança'),
    ('avaliacao-riscos', '8.2', 'Avaliação de riscos'),
    ('tratamento-riscos', '8.3', 'Plano de tratamento de riscos'),
    ('auditoria', '9.2', 'Relatório de auditoria interna'),
    ('ata-direcao', '9.3', 'Ata de análise da direção'),
)


def missing_profile(org):
    return [label for key, (label, _, _) in PROFILE_FIELDS.items() if not org[key].strip()]


def profile_version(org):
    fields = [org['id'], *(org[key] for key in PROFILE_FIELDS)]
    return sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def inventory_status(conn, oid, today):
    documents = inventario.list_documents(conn, oid)
    pending = []
    for record in documents:
        gaps = inventario.gaps(record, today)
        if not record['link_count']:
            gaps.insert(0, 'Sem vínculo a um requisito ou controle')
        if gaps:
            pending.append(dict(record, gaps=gaps))
    pending.sort(key=lambda document: bool(document['link_count']))
    return len(documents), pending


def document_options(conn, oid):
    assessments = {row['item_code']: row for row in conn.execute('''
        SELECT item_code,item_kind,id FROM assessments
        WHERE org_id=? AND item_kind='requisito'
    ''', (oid,))}
    return {
        key: dict(code=code, label=label, item_id=assessments[code]['id'],
                  examples=requirement_help(assessments[code])[1])
        for key, code, label in DOCUMENT_TYPES if code in assessments
    }


def starting_step(missing_fields, document_count, pending_documents, role):
    if missing_fields and role in ADMIN_ROLES:
        return 'organizacao'
    if not document_count or pending_documents:
        return 'documentos'
    return 'proximos-passos'


def next_task(conn, org, role, missing_fields, pending_documents):
    if missing_fields and role in ADMIN_ROLES:
        return Task('Completar os dados da empresa', 'Ainda falta informar ' + ', '.join(missing_fields) + '.',
                    '/primeiros-passos?etapa=organizacao', 'Ver dados da empresa')
    if pending_documents:
        document = pending_documents[0]
        href = f"/inventario/{document['id']}"
        if not document['link_count']:
            return Task(f"Identificar onde usar {document['title']}",
                        'Confira qual requisito ou controle o arquivo ajuda a demonstrar e registre o vínculo.',
                        href + '#vinculos', 'Abrir vínculos do documento')
        return Task(f"Completar os dados de {document['title']}", ' · '.join(document['gaps']) + '.',
                    href + ('#dados-do-documento' if role != 'viewer' else ''), 'Abrir documento')

    stages = build_journey(conn, org, role, include_inventory_links=False)
    tasks = [task for stage in stages for task in stage.tasks if task.href != '/configuracoes']
    with_evidence = {row[0] for row in conn.execute('''
        SELECT DISTINCT a.item_code FROM assessments a
        JOIN assessment_evidence e ON e.org_id=a.org_id AND e.assessment_id=a.id
        WHERE a.org_id=? AND a.item_kind='requisito'
    ''', (org['id'],))}
    existing = next((task for task in tasks if task.ref in with_evidence), None)
    if existing:
        return replace(existing, detail='Este requisito já tem evidência vinculada. Abra a avaliação e use o arquivo '
                                        'para descrever ou conferir a prática da empresa.')
    return next(iter(tasks), None)
