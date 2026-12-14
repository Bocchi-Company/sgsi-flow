"""Lista de verificação baseada nos registros de cada organização."""

from collections import defaultdict
from dataclasses import dataclass

from . import evidence_analysis, governanca, inventario, pendencias, revisao_evidencias
from .db import CATALOG_BY_KEY
from .orientacao import requirement_help


@dataclass(frozen=True)
class Check:
    title: str
    detail: str
    href: str
    action: str
    pending: bool = True
    owner: str = ''
    due_date: str = ''


def assessment_checks(item, can_edit, evidence_reviews):
    url = f"/item/{item['id']}"
    guidance, examples, _models = requirement_help(item)
    practice = bool(item['implementation'].strip())
    evidence = item['evidence_count']
    concluded = item['status'] == 'concluido'

    yield Check('Prática descrita' if practice else 'Descrever a prática da empresa',
                'A avaliação contém uma descrição registrada.' if practice else guidance,
                f'{url}?etapa=resposta', 'Registrar prática' if can_edit and not practice else 'Consultar resposta',
                pending=not practice)
    if evidence:
        label = 'registro vinculado' if evidence == 1 else 'registros vinculados'
        yield Check('Evidência vinculada à avaliação', f'{evidence} {label} neste requisito.',
                    f'{url}?etapa=evidencias', 'Ver evidências', pending=False)
    else:
        yield Check('Vincular evidência à avaliação',
                    f'Anexe um registro ou selecione um documento do inventário. Exemplos — {examples}',
                    f'{url}?etapa=evidencias', 'Vincular evidência' if can_edit else 'Ver evidências')
    yield from evidence_reviews
    yield Check('Avaliação concluída' if concluded else 'Revisar e concluir a avaliação',
                'A situação registrada é Concluído.' if concluded else
                'Na etapa Responder, selecione Concluído quando o trabalho estiver pronto. '
                'Em Revisar, confira a resposta e as evidências e confirme.',
                f"{url}?etapa={'revisao' if can_edit and concluded else 'resposta'}",
                'Abrir avaliação' if can_edit else 'Consultar avaliação', pending=not concluded)


def profile_checks(org, role):
    fields = (
        ('4.3', 'scope', 'Escopo no perfil da organização', 'Preencher o escopo no perfil',
         'Informe quais operações, unidades e sistemas estão abrangidos.'),
        ('5.3', 'owner', 'Responsável pelo SGSI no perfil', 'Definir quem coordena o SGSI',
         'Informe a pessoa ou a área que coordena o SGSI.'),
    )
    admin = role in ('admin', 'platform')
    for code, field, registered_title, pending_title, instruction in fields:
        recorded = bool(org[field].strip())
        detail = 'Informação registrada em Dados da organização.' if recorded else instruction
        if not recorded and not admin:
            detail += ' Peça a um administrador para atualizar os dados da organização.'
        yield code, Check(registered_title if recorded else pending_title, detail, '/configuracoes',
                          'Abrir dados da organização', pending=not recorded)


def inventory_checks(conn, oid, today, can_edit):
    for document in inventario.linked_documents(conn, oid):
        gaps = inventario.gaps(document, today)
        if gaps:
            detail = ' · '.join(gaps) + '. Atualize os dados do documento no inventário.'
            if document['review_due'] and document['review_due'] < today:
                detail += ' Confira o arquivo antes de registrar a próxima revisão.'
            url = f"/inventario/{document['id']}"
            yield document['assessment_id'], Check(f"Revisar dados de {document['title']}", detail,
                                                  url + '#dados-do-documento' if can_edit else url,
                                                  'Abrir documento', owner=document['owner'],
                                                  due_date=document['review_due'])


def analysis_checks(conn, oid):
    records = conn.execute('''SELECT r.* FROM assessment_evidence_analyses r
        JOIN assessments a ON a.org_id=r.org_id AND a.id=r.assessment_id
        WHERE r.org_id=? AND a.item_kind='requisito' ''', (oid,)).fetchall()
    if not records:
        return
    by_item = defaultdict(list)
    for source in evidence_analysis.sources(conn, oid):
        by_item[source['assessment_id']].append(source)
    for record in records:
        item_id = record['assessment_id']
        url = evidence_analysis.item_url(item_id) + '#resultado'
        report = evidence_analysis.current_report(record, by_item[item_id])
        if report['outdated']:
            yield item_id, Check('Atualizar análise de evidências', 'Os arquivos anexados ou vinculados mudaram.',
                                 url, 'Conferir análise')
            continue
        gaps = [point for point in report['findings'] if point['estado'] != 'localizado']
        if not gaps:
            yield item_id, Check('Análise assistida registrada', 'Confira os trechos e registre o parecer da equipe.',
                                 url, 'Ver análise', pending=False)
        for point in gaps:
            yield item_id, Check(f"Sugestão de IA · {point['titulo']}", point['acao'], url, 'Ver análise')


def governance_checks(conn, oid, items, can_edit):
    audits = governanca.audit_list(conn, oid)
    if audits:
        completed = next((audit for audit in audits if audit['status'] == 'concluida'), None)
        audit = completed or audits[0]
        yield '9.2', Check('Resultado da auditoria registrado' if completed else 'Registrar o resultado da auditoria',
                           audit['title'] if completed else
                           f"{audit['title']}. Conduza a auditoria conforme o plano e registre o resultado.",
                           f"/auditorias/{audit['id']}", 'Abrir auditoria', pending=not completed,
                           owner=audit['auditor'], due_date=audit['scheduled_on'] if not completed else '')
    elif '9.2' in items and not items['9.2']['evidence_count']:
        yield '9.2', Check('Localizar ou planejar a auditoria interna',
                           'Se a auditoria já ocorreu, vincule o registro existente à avaliação. '
                           'Se ainda vai ocorrer, planeje com data, escopo, critérios e auditor.',
                           '/auditorias/nova' if can_edit else '/auditorias#programa',
                           'Planejar auditoria' if can_edit else 'Ver programa de auditoria')

    reviews = governanca.review_list(conn, oid)
    if reviews:
        review = reviews[0]
        url = f"/auditorias/direcao/{review['id']}"
        yield '9.3', Check('Reunião da direção registrada', review['title'], url, 'Ver reunião', pending=False)
        if not review['minutes_version_id']:
            yield '9.3', Check('Vincular o arquivo das decisões',
                               'Se houver uma ata ou outro arquivo com as decisões, cadastre-o no inventário. '
                               'Em Editar análise, selecione a cópia no campo Ata da reunião.',
                               url + '#editar-analise' if can_edit else url,
                               'Editar análise' if can_edit else 'Ver reunião')
        else:
            yield '9.3', Check('Arquivo das decisões vinculado', 'A reunião tem uma cópia do inventário associada.',
                               url, 'Ver reunião', pending=False)
    elif '9.3' in items and not items['9.3']['evidence_count']:
        yield '9.3', Check('Localizar ou registrar a análise da direção',
                           'Se a análise já ocorreu fora da ferramenta, vincule a ata ou outro registro das decisões '
                           'à avaliação. Em Auditoria e direção você também pode registrar a reunião.',
                           '/auditorias/direcao/nova' if can_edit else '/auditorias#analises',
                           'Registrar análise' if can_edit else 'Ver análises da direção')

    for task in pendencias.governance_followups(conn, oid):
        for code in task.ref.split(' · '):
            if code in items:
                yield code, Check(f'{task.status} · {task.title}', task.detail, task.href, task.action,
                                  owner=task.owner, due_date=task.due_date)


def build_checklist(conn, org, role, today):
    oid = org['id']
    can_edit = role != 'viewer'
    items = {
        row['item_code']: row for row in conn.execute('''
            SELECT a.id,a.item_code,a.item_kind,a.implementation,a.status,a.owner,a.due_date,
                (SELECT COUNT(*) FROM assessment_evidence e
                 WHERE e.org_id=a.org_id AND e.assessment_id=a.id) AS evidence_count,
                (? AND EXISTS (SELECT 1 FROM assessment_drafts d
                 WHERE d.org_id=a.org_id AND d.assessment_id=a.id)) AS has_draft
            FROM assessments a WHERE a.org_id=? AND a.item_kind='requisito' ORDER BY a.id
        ''', (can_edit, oid))
    }
    by_item = defaultdict(list)
    for code, check in profile_checks(org, role):
        by_item[code].append(check)
    for code, check in governance_checks(conn, oid, items, can_edit):
        by_item[code].append(check)
    reviews_by_assessment = defaultdict(list)
    for source in revisao_evidencias.requirements(conn, oid):
        task = revisao_evidencias.task_for(source)
        reviews_by_assessment[source['assessment_id']].append(
            Check(f'{task.status} · {task.title}', task.detail, task.href, task.action,
                  pending=source['status'] != 'aceita', owner=task.owner, due_date=task.due_date)
        )
    by_assessment = defaultdict(list)
    for assessment_id, check in inventory_checks(conn, oid, today, can_edit):
        by_assessment[assessment_id].append(check)
    for assessment_id, check in analysis_checks(conn, oid):
        by_assessment[assessment_id].append(check)

    requirements = []
    for code, row in items.items():
        assessment_id = row['id']
        checks = (list(assessment_checks(row, can_edit, reviews_by_assessment[assessment_id]))
                  + by_item[code] + by_assessment[assessment_id])
        pending = [check for check in checks if check.pending]
        requirements.append(dict(row, title=CATALOG_BY_KEY[('requisito', code)]['title'],
                                 checks=checks, pending_count=len(pending),
                                 next_check=pending[0] if pending else None))
    return requirements
