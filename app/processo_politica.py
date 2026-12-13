"""Minuta de trabalho e sugestões de inventário para o requisito 5.2."""

import json
import re

from . import ai_pilot, inventario
from .pendencias import search_key


PATH = '/processo-politica/5.2'
ORIGIN = 'processo-52'
QUESTIONS = (
    ('preparacao', 'Preparação', 'Quem elabora a política, quais informações reúne e onde mantém a versão vigente?'),
    ('aprovacao', 'Aprovação', 'Quem analisa e aprova a versão e onde a decisão fica registrada?'),
    ('divulgacao', 'Divulgação', 'Quem recebe a política, qual canal é usado e onde é guardado o registro de divulgação?'),
    ('revisao', 'Revisão', 'Quem revisa a política, quando e como são registradas as mudanças?'),
)
INSTRUCTIONS = (
    'Organize em português brasileiro as quatro respostas escritas pelo responsável sobre o processo de gestão '
    'da política de segurança no requisito 5.2. Reescreva de forma objetiva e fiel, sem inventar atividades, '
    'pessoas, responsáveis, datas, frequências, decisões, assinaturas ou evidências. Preserve incertezas, '
    'condições e negações. Use "A confirmar" quando faltar informação. Devolva JSON com um texto por etapa.'
)
EVIDENCE_TYPES = (
    ('politica', 'Política vigente', 'Confira se o arquivo é a versão vigente da política antes de vinculá-lo.'),
    ('aprovacao', 'Registro da aprovação', 'Confira se o registro identifica a decisão e a versão da política.'),
    ('divulgacao', 'Registro da divulgação', 'Confira se o registro identifica a política e o público que a recebeu.'),
)
POLICY_TERMS = {'politica', 'psi', 'posic'}
APPROVAL_TERMS = {'aprovacao', 'aprovada', 'aprovado', 'deliberacao', 'homologacao'}
PUBLICATION_TERMS = {'comunicado', 'comunicacao', 'divulgacao', 'publicacao', 'ciencia'}


class ProcessText(ai_pilot.StructuredText):
    preparacao: str
    aprovacao: str
    divulgacao: str
    revisao: str


def providers():
    configured = ai_pilot.providers()
    del configured['demo']
    return configured


def compose_draft(answers, provider=None):
    answers = {name: answers[name].strip() for name, _, _ in QUESTIONS}
    rewritten = answers
    if provider:
        if not any(answers.values()):
            raise ai_pilot.PilotError('Informe ao menos uma etapa antes de organizar o texto com IA.')
        result = ai_pilot.generate_structured(provider, INSTRUCTIONS, json.dumps(answers, ensure_ascii=False), ProcessText)
        rewritten = result.model_dump()
    # Uma etapa sem resposta humana fica em aberto mesmo quando o modelo devolve texto.
    blocks = [f'{label}\n{rewritten[name] if answers[name] else "A confirmar — " + question}'
              for name, label, question in QUESTIONS]
    return '\n\n'.join(blocks)


def evidence_suggestions(conn, org_id, item_id, today):
    candidates = conn.execute('''
        SELECT d.id,d.title,d.category,d.version,d.owner,d.review_due,d.updated_at,
               v.id AS version_id,v.revision
        FROM inventory_documents d
        JOIN inventory_current_versions v ON v.org_id=d.org_id AND v.document_id=d.id
        WHERE d.org_id=?
          AND NOT EXISTS (SELECT 1 FROM inventory_archives a WHERE a.org_id=d.org_id AND a.document_id=d.id)
          AND NOT EXISTS (SELECT 1 FROM inventory_links l
                          WHERE l.org_id=d.org_id AND l.document_id=d.id AND l.assessment_id=?)
        ORDER BY d.title COLLATE NOCASE,d.id
    ''', (org_id, item_id))
    matches = {kind: [] for kind, _, _ in EVIDENCE_TYPES}
    for row in candidates:
        words = set(re.findall(r'[a-z0-9]+', search_key(row['title'])))
        about_policy = bool(words & POLICY_TERMS)
        about_security = bool(words & {'seguranca', 'psi', 'posic', 'sgsi'})
        if about_policy and about_security and words & APPROVAL_TERMS:
            kind, reason = 'aprovacao', 'O título menciona uma decisão sobre a política.'
        elif about_policy and about_security and words & PUBLICATION_TERMS:
            kind, reason = 'divulgacao', 'O título menciona a comunicação ou publicação da política.'
        elif about_security and (about_policy or row['category'] == 'Política'):
            kind, reason = 'politica', 'O título e o tipo indicam uma política de segurança.'
        else:
            continue
        if len(matches[kind]) < 3:
            matches[kind].append(dict(row, reason=reason, gaps=inventario.gaps(row, today)))
    return [(kind, label, guidance, matches[kind]) for kind, label, guidance in EVIDENCE_TYPES]
