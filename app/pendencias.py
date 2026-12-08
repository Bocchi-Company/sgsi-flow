"""Fila de trabalho derivada dos registros do SGSI."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import unicodedata

from . import inventario
from .orientacao import DOCUMENT_STAGE, RISK_STAGE, Task, build_journey

PERIODS = {
    'atrasadas': 'Atrasadas',
    'proximas': 'Vencem em até 7 dias',
    'sem-prazo': 'Sem prazo',
    'futuras': 'Vencem após 7 dias',
}
OWNER_UNSET = 'sem-responsavel'


def search_key(value):
    normalized = unicodedata.normalize('NFD', value.casefold())
    return ''.join(char for char in normalized if not unicodedata.combining(char))


@dataclass(frozen=True)
class Entry:
    task: Task
    stage: str
    deadline: date | None
    period: str
    deadline_label: str

    @property
    def owner_key(self):
        return 'nome:' + self.task.owner.strip().casefold() if self.task.owner.strip() else OWNER_UNSET


def deadline_state(due_date, today):
    try:
        deadline = date.fromisoformat(due_date)
    except ValueError:
        return None, 'sem-prazo', 'Sem prazo'
    days = (deadline - today).days
    if days < 0:
        return deadline, 'atrasadas', 'Atrasada'
    if days == 0:
        return deadline, 'proximas', 'Vence hoje'
    if days <= 7:
        return deadline, 'proximas', 'Vence em breve'
    return deadline, 'futuras', 'Programada'


def inventory_tasks(conn, oid, today):
    refs = defaultdict(list)
    for row in conn.execute('''
        SELECT l.document_id,a.item_code FROM inventory_links l
        JOIN assessments a ON a.org_id=l.org_id AND a.id=l.assessment_id
        WHERE l.org_id=? ORDER BY a.id
    ''', (oid,)):
        refs[row['document_id']].append(row['item_code'])

    for doc in inventario.list_documents(conn, oid):
        gaps = inventario.gaps(doc, today.isoformat())
        codes = refs[doc['id']]
        detail = ', '.join(gaps) + '.' if gaps else 'Confira se a versão atual continua em uso e registre a próxima revisão.'
        if not doc['reviewed_at']:
            detail += ' A cópia atual tem revisão pendente.'
        yield Task(doc['title'], detail, f"/inventario/{doc['id']}", 'Abrir documento',
                   ref=' · '.join(codes), due_date=doc['review_due'],
                   owner=doc['owner'], status='Dados a revisar' if gaps else 'Revisão programada')


def risk_tasks(conn, oid):
    for risk in conn.execute('''
        SELECT id,title,action_plan,owner,due_date,status FROM risks
        WHERE org_id=? AND status!='tratado' ORDER BY id
    ''', (oid,)):
        action_plan = risk['action_plan'].strip() or 'Confira a decisão de tratamento e atualize a situação do risco.'
        yield Task(risk['title'], action_plan, f"/riscos#risco-{risk['id']}", 'Abrir risco',
                   due_date=risk['due_date'], owner=risk['owner'],
                   status='Em tratamento' if risk['status'] == 'em_tratamento' else 'Aberto')


def build_queue(conn, org, role, today):
    stages = build_journey(conn, org, role, include_inventory_links=False)
    entries = [(stage.title, task) for stage in stages for task in stage.tasks]
    entries.extend((DOCUMENT_STAGE, task) for task in inventory_tasks(conn, org['id'], today))
    entries.extend((RISK_STAGE, task) for task in risk_tasks(conn, org['id']))
    queue = [Entry(task, stage, *deadline_state(task.due_date, today)) for stage, task in entries]
    priority = {period: index for index, period in enumerate(PERIODS)}
    return sorted(queue, key=lambda entry: (priority[entry.period], entry.deadline or date.max))
