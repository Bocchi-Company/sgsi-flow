"""Organiza registros do cliente e sugere ações para a próxima etapa do SGSI."""
from collections import defaultdict
from dataclasses import dataclass, field

from . import db, inventario
from .db import CATALOG_BY_KEY, DOCS

# Sugestões práticas baseadas nas perguntas do catálogo For-43 e nos títulos do toolkit.
# Os exemplos abaixo são preparativos para a avaliação, sujeitos à validação da empresa.
REQUIREMENT_HELP = {
    '4.1': ('Converse com a direção e liste fatores internos e externos que afetam a segurança. Registre como a empresa avaliou a relevância das mudanças climáticas.',
            'Análise de contexto datada, ata da discussão ou matriz com os fatores avaliados.', ('MAN-01',)),
    '4.2': ('Identifique quem depende da segurança das informações, o que cada parte espera e quais exigências se aplicam, inclusive climáticas, quando pertinentes.',
            'Lista de partes interessadas, requisitos contratuais ou registro da decisão sobre exigências aplicáveis.', ('MAN-01',)),
    '4.3': ('Liste os serviços, áreas, locais e sistemas abrangidos. Identifique dependências externas e explique os limites do escopo.',
            'Documento de escopo vigente, com limites, interfaces e serviços abrangidos.', ('MAN-01',)),
    '4.4': ('Descreva os processos do SGSI, seus responsáveis e como eles se conectam e são acompanhados.',
            'Mapa de processos, manual interno ou registro de acompanhamento do SGSI.', ('MAN-02',)),
    '5.1': ('Identifique decisões da direção sobre prioridades, recursos e acompanhamento da segurança.',
            'Atas, comunicações formais ou registros de decisões e alocação de recursos.', ()),
    '5.2': ('Localize a versão vigente da política e verifique quem a aprovou, quando e como ela foi divulgada.',
            'Política vigente, registro de aprovação e registro da comunicação ao público pertinente.', ('POL-01',)),
    '5.3': ('Identifique quem executa, decide e aprova as atividades de segurança. Registre como essas responsabilidades foram comunicadas.',
            'Matriz de responsabilidades, designações formais ou comunicados às pessoas envolvidas.', ('MAN-03',)),
    '6.1': ('Explique como a empresa identifica riscos e oportunidades, avalia sua importância e escolhe medidas de tratamento.',
            'Critérios de avaliação, inventário de riscos ou plano de tratamento.', ('PRC-01', 'MAN-05')),
    '6.2': ('Liste os objetivos de segurança, como cada objetivo será medido, quem o acompanha e em que prazo.',
            'Plano de objetivos com indicadores, responsáveis, prazos e registros de medição.', ('MAN-04',)),
    '6.3': ('Descreva como mudanças no SGSI são planejadas e quem analisa impactos e aprova sua execução.',
            'Registro de mudança com motivo, impactos, responsáveis e decisão.', ('PRC-12',)),
    '7.1': ('Levante quais pessoas, ferramentas e recursos financeiros sustentam o SGSI e quem decide sobre sua disponibilidade.',
            'Planejamento de recursos, contrato de serviço ou decisão de alocação.', ()),
    '7.2': ('Identifique as competências necessárias, avalie lacunas e registre como a empresa desenvolve e verifica essas competências.',
            'Matriz de competências, plano de capacitação ou registro da avaliação do treinamento.', ('PRO-16', 'REG-48')),
    '7.3': ('Identifique quem precisa conhecer suas responsabilidades de segurança e quais ações de conscientização já ocorreram.',
            'Comunicados, registros de presença, materiais usados ou resultados de avaliações.', ()),
    '7.4': ('Para cada comunicação importante, registre o que é comunicado, por quem, para quem, quando e por qual canal.',
            'Plano de comunicação ou registros de avisos e comunicações realizadas.', ('REG-57',)),
    '7.5': ('Descreva onde os documentos são mantidos e como a empresa controla versões, aprovação, acesso e descarte.',
            'Lista de documentos, histórico de versões ou fluxo de aprovação e permissões.', ()),
    '8.1': ('Identifique como as atividades de segurança são executadas, verificadas e mantidas quando há mudanças.',
            'Procedimento em uso, registros de execução ou registros de mudanças.', ()),
    '8.2': ('Reúna os critérios de avaliação e os resultados mais recentes, com os riscos, seus impactos e as decisões de priorização.',
            'Avaliação de riscos existente, com data, critérios e resultados.', ('REG-44',)),
    '8.3': ('Para cada risco tratado, registre as ações, responsáveis, prazos e a decisão adotada. Identifique quais controles contribuem.',
            'Plano de tratamento, registro de aprovação ou acompanhamento das ações.', ('MAN-05',)),
    '9.1': ('Identifique o que é medido, a fonte dos dados, quem acompanha o indicador e como os resultados são analisados.',
            'Relatórios de indicadores, séries históricas ou atas com análise dos resultados.', ()),
    '9.2': ('Reúna o programa de auditoria interna, quem realizou a avaliação, seu escopo e o tratamento das constatações.',
            'Programa, plano e relatório de auditoria interna, com registros das ações decorrentes.', ('REG-21', 'REG-46')),
    '9.3': ('Localize a análise do SGSI pela direção e registre as decisões, responsáveis e ações de acompanhamento.',
            'Ata, apresentação ou relatório da análise crítica, com decisões registradas.', ('REG-14',)),
    '10.1': ('Identifique melhorias já realizadas no SGSI e os resultados observados.',
             'Histórico de melhorias, indicadores comparativos ou registros de ações concluídas.', ()),
    '10.2': ('Registre o problema, a análise da causa, a correção, o responsável e como a eficácia da ação foi verificada.',
             'Registro de não conformidades e ações corretivas, com acompanhamento e verificação.', ('REG-26', 'PRO-18')),
}

MODELS_BY_CODE = {doc['code']: doc for doc in DOCS}
CONTEXT_CODES = {'4.1', '4.2', '4.3', '5.3'}
RISK_CODES = {'6.1', '8.2', '8.3'}
RISK_STAGE = 'Riscos e tratamento'
DOCUMENT_STAGE = 'Documentos e revisão'


@dataclass
class Task:
    title: str
    detail: str
    href: str
    action: str
    ref: str = ''
    draft: bool = False
    due_date: str = ''
    owner: str = ''
    status: str = ''


@dataclass
class Stage:
    title: str
    purpose: str
    tasks: list[Task] = field(default_factory=list)


def requirement_help(item):
    return REQUIREMENT_HELP.get(item['item_code']) if item['item_kind'] == 'requisito' else None


def suggested_models(item):
    help_text = requirement_help(item)
    if help_text and help_text[2]:
        return [MODELS_BY_CODE[code] for code in help_text[2]]
    return [doc for doc in DOCS if doc['category'] != 'Guias' and item['item_code'] in doc['controls']][:3]


def applicability_task(item):
    if item['item_kind'] != 'controle':
        return None
    if item['applicable'] == 'a_definir':
        return 'Decida se este controle se aplica ao escopo e registre o motivo com base nos riscos.', 'Registrar aplicabilidade'
    reason = item['applicability_reason'].strip()
    if item['applicable'] == 'nao' and len(reason) < 12:
        return 'Explique por que o controle fica de fora, considerando o escopo e os riscos.', 'Justificar exclusão'
    if not reason:
        return 'Explique como o controle se relaciona aos riscos ou às necessidades da organização.', 'Justificar inclusão'
    return None


def item_task(item, answers, evidence_count, *, can_edit, draft=False):
    code = item['item_code']
    base_url = f"/item/{item['id']}"
    title = CATALOG_BY_KEY[(item['item_kind'], code)]['title']
    decision = applicability_task({**item, **answers})
    tracking = dict(ref=code, draft=draft, due_date=item['due_date'], owner=item['owner'], status=item['status'])
    step = 'resposta'
    if decision:
        detail, action = decision
    elif item['item_kind'] == 'controle' and answers['applicable'] == 'nao':
        if draft:
            return Task(title, 'Confira o rascunho e confirme a decisão de aplicabilidade.',
                        base_url, 'Retomar rascunho', **tracking)
        return None
    elif not answers['implementation'].strip():
        help_text = requirement_help(item)
        detail = help_text[0] if help_text else 'Descreva a prática existente, quem a executa e com que frequência. Se ela ainda não existe, registre o que precisa ser feito.'
        action = 'Registrar a prática'
    elif not evidence_count:
        help_text = requirement_help(item)
        detail = 'Vincule um documento do inventário ou anexe outro registro que demonstre a prática informada.'
        if help_text:
            detail += f' Exemplos — {help_text[1]}'
        step, action = 'evidencias', 'Vincular evidência'
    elif draft:
        # For older drafts the regular item route directs the editor to reconcile the saved response.
        return Task(title, 'Confira o rascunho e confirme a avaliação para atualizar a situação registrada.',
                    base_url, 'Retomar rascunho', **tracking)
    elif answers['status'] != 'concluido':
        detail = 'Confira se o registro corresponde ao trabalho realizado e atualize a situação da avaliação.'
        action = 'Atualizar situação'
    else:
        return None
    return Task(title, detail, f'{base_url}?etapa={step}', action if can_edit else 'Consultar avaliação',
                **tracking)


def build_journey(conn, org, role, *, include_inventory_links=True):
    oid = org['id']
    can_edit = role != 'viewer'
    items = [dict(row) for row in conn.execute('''
        SELECT a.*,
            (SELECT COUNT(*) FROM assessment_evidence e WHERE e.org_id=a.org_id AND e.assessment_id=a.id) AS evidence_count,
            (? AND EXISTS (SELECT 1 FROM assessment_drafts d WHERE d.org_id=a.org_id AND d.assessment_id=a.id)) AS has_draft
        FROM assessments a WHERE a.org_id=? ORDER BY a.id
    ''', (can_edit, oid))]
    context = Stage('Escopo e responsabilidades', 'Defina o que está abrangido e quem coordena a segurança.')
    risks = Stage(RISK_STAGE, 'Identifique o que pode dar errado e como a empresa pretende tratar cada risco.')
    soa = Stage('Declaração de Aplicabilidade (SoA)', 'Decida quais controles do Anexo A fazem sentido para o escopo e explique cada decisão.')
    implementation = Stage('Práticas e evidências', 'Registre o trabalho realizado e vincule documentos ou registros que o demonstrem.')
    documents = Stage(DOCUMENT_STAGE, 'Confira os dados dos documentos vinculados e encaminhe as minutas para revisão interna.')
    inventory_pending = defaultdict(list)
    if include_inventory_links:
        today = db.local_date().isoformat()
        for document in inventario.linked_documents(conn, oid):
            gaps = inventario.gaps(document, today)
            if gaps:
                detail = f"{document['title']} ({', '.join(gaps)})."
                inventory_pending[document['assessment_id']].append(detail)

    missing_scope = not org['scope'].strip()
    missing_owner = not org['owner'].strip()
    if missing_scope or missing_owner:
        detail = []
        if missing_scope:
            detail.append('Liste os serviços, locais, sistemas e equipes abrangidos pelo SGSI.')
        if missing_owner:
            detail.append('Identifique a pessoa ou a área que coordena o trabalho.')
        admin = role in ('platform', 'admin')
        if not admin:
            detail.append('Peça ao administrador da organização para atualizar esses campos.')
        context.tasks.append(Task('Completar os dados da organização', ' '.join(detail), '/configuracoes',
                                  'Preencher dados' if admin else 'Consultar dados da organização'))

    risk_evidence = any(item['item_kind'] == 'requisito' and item['item_code'] == '8.2' and item['evidence_count'] for item in items)
    if not risk_evidence and not conn.execute('SELECT 1 FROM risks WHERE org_id=? LIMIT 1', (oid,)).fetchone():
        risks.tasks.append(Task('Localizar ou iniciar a avaliação de riscos',
                               'Se a empresa já tem uma avaliação, vincule-a ao requisito 8.2. Se vai começar, registre o que pode acontecer, a probabilidade, o impacto e a ação prevista.',
                               '/riscos', 'Abrir registro de riscos'))

    for item in items:
        code = item['item_code']
        pending = inventory_pending.get(item['id'])
        if pending:
            title = CATALOG_BY_KEY[(item['item_kind'], code)]['title']
            documents.tasks.append(Task(title, ' '.join(pending),
                                        f"/item/{item['id']}?etapa=evidencias#documentos-vinculados",
                                        'Consultar documentos vinculados', code))
        task = item_task(item, item, item['evidence_count'], can_edit=can_edit, draft=item['has_draft'])
        if not task:
            continue
        if item['has_draft']:
            task.href = f"/item/{item['id']}"
            task.action = 'Retomar rascunho'
        if applicability_task(item):
            soa.tasks.append(task)
        elif item['item_kind'] == 'requisito' and code in CONTEXT_CODES:
            context.tasks.append(task)
        elif item['item_kind'] == 'requisito' and code in RISK_CODES:
            risks.tasks.append(task)
        else:
            implementation.tasks.append(task)

    implementation.tasks.sort(key=lambda task: (not bool(task.due_date), task.due_date, not task.draft))
    latest_docs = conn.execute('''
        SELECT d.id,d.template_id,d.title,d.unfilled,d.status
        FROM generated_documents d
        JOIN (
            SELECT MAX(id) AS id FROM generated_documents WHERE org_id=? GROUP BY template_id
        ) latest ON latest.id=d.id
        WHERE d.org_id=? ORDER BY d.id DESC
    ''', (oid, oid)).fetchall()
    if not soa.tasks and not any(doc['template_id'] == 'SOA' for doc in latest_docs):
        documents.tasks.append(Task('Consolidar as decisões na SoA', 'Gere a minuta com os controles e as justificativas registradas.',
                                    '/relatorio', 'Abrir relatório e SoA'))
    for doc in latest_docs:
        if doc['unfilled']:
            if doc['template_id'] == 'SOA':
                detail = 'Esta versão foi gerada com lacunas de aplicabilidade. Confira as decisões e gere uma versão atualizada.'
            else:
                detail = 'Abra o Word e confira os campos indicados no anexo de origem da minuta.'
            task = Task(doc['title'], detail, f"/documentos#documento-{doc['id']}", 'Ver minuta',
                        status='Campos pendentes')
            documents.tasks.append(task)
        elif doc['status'] != 'aprovado':
            detail = 'Confira a versão com a pessoa responsável pelo documento e registre a revisão com um administrador.'
            documents.tasks.append(Task(doc['title'], detail, f"/documentos#documento-{doc['id']}", 'Ver documento',
                                        owner=org['approver'], status='Aguardando revisão'))

    return (context, risks, soa, implementation, documents)
