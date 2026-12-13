"""Minutas de avaliação e sugestões baseadas nos metadados do inventário."""

import json
import re

from . import ai_pilot, inventario
from .orientacao import requirement_help
from .pendencias import search_key


PATH = '/assistencia'
LEGACY_PATH = '/processo-politica/5.2'
ORIGIN = 'assistencia'
LEGACY_ORIGIN = 'processo-52'
POLICY_QUESTIONS = (
    ('preparacao', 'Preparação', 'Quem elabora a política, quais informações reúne e onde mantém a versão vigente?'),
    ('aprovacao', 'Aprovação', 'Quem analisa e aprova a versão e onde a decisão fica registrada?'),
    ('divulgacao', 'Divulgação', 'Quem recebe a política, qual canal é usado e onde é guardado o registro de divulgação?'),
    ('revisao', 'Revisão', 'Quem revisa a política, quando e como são registradas as mudanças?'),
)
INSTRUCTIONS = (
    'Organize em português brasileiro as quatro respostas sobre a prática da empresa no item informado. '
    'Reescreva de forma objetiva e fiel, sem inventar atividades, '
    'pessoas, responsáveis, datas, frequências, decisões, assinaturas ou evidências. Preserve incertezas, '
    'condições e negações. Use "A confirmar" quando faltar informação. Use as orientações do catálogo como '
    'contexto, nunca como fatos sobre a empresa. Devolva JSON com um texto por etapa.'
)
EVIDENCE_TYPES = (
    ('politica', 'Política vigente', 'Confira se o arquivo é a versão vigente da política antes de vinculá-lo.'),
    ('aprovacao', 'Registro da aprovação', 'Confira se o registro identifica a decisão e a versão da política.'),
    ('divulgacao', 'Registro da divulgação', 'Confira se o registro identifica a política e o público que a recebeu.'),
)
POLICY_TERMS = {'politica', 'psi', 'posic'}
APPROVAL_TERMS = {'aprovacao', 'aprovada', 'aprovado', 'deliberacao', 'homologacao'}
PUBLICATION_TERMS = {'comunicado', 'comunicacao', 'divulgacao', 'publicacao', 'ciencia'}
STOP_WORDS = {
    'aos', 'com', 'como', 'das', 'dos', 'ela', 'eles', 'entre', 'esta', 'este', 'isso', 'mais',
    'nas', 'nos', 'onde', 'para', 'pela', 'pelo', 'pelos', 'por', 'qual', 'quando', 'que', 'quem',
    'sao', 'seu', 'sua', 'uma', 'usar', 'utiliza',
}
GENERIC_TERMS = {
    'ata', 'avaliacao', 'buscar', 'conferir', 'controle', 'documento', 'empresa', 'evidencia',
    'existencia', 'gestao', 'identificar', 'informacao', 'organizar', 'organizacao', 'plano',
    'politica', 'pratica', 'procedimento', 'processo', 'registro', 'relatorio', 'responsavel',
    'resultado', 'requisito', 'seguranca', 'sgsi', 'sistema', 'verificar',
}


class ProcessText(ai_pilot.StructuredText):
    preparacao: str
    aprovacao: str
    divulgacao: str
    revisao: str


def providers():
    configured = ai_pilot.providers()
    del configured['demo']
    return configured


def item_url(item_id, suffix=''):
    return f'{PATH}{suffix}?item_id={item_id}'


def is_policy(item):
    return (item['item_kind'], item['item_code']) == ('requisito', ai_pilot.REQUIREMENT)


def guidance_for(item):
    help_text = requirement_help(item)
    return help_text[:2] if help_text else (item['question'], item['evidence_examples'])


def questions_for(item):
    if is_policy(item):
        return POLICY_QUESTIONS
    return (
        ('preparacao', 'Prática e escopo', item['question'] or 'Como a empresa aplica este item e em quais áreas?'),
        ('aprovacao', 'Responsáveis e decisões', 'Quem executa, quem revisa e quem decide quando é necessário?'),
        ('divulgacao', 'Execução e registros', 'Como a atividade é executada e onde ficam os registros que a demonstram?'),
        ('revisao', 'Verificação e pendências', 'Como a empresa verifica o resultado e quais pontos ainda precisam de ação?'),
    )


def compose_draft(item, answers, provider=None):
    questions = questions_for(item)
    answers = {name: answers[name].strip() for name, _, _ in questions}
    rewritten = answers
    if provider:
        if not any(answers.values()):
            raise ai_pilot.PilotError('Informe ao menos uma etapa antes de organizar o texto com IA.')
        guide, _ = guidance_for(item)
        fields = ', '.join(f'{name}: {label}' for name, label, _ in questions)
        instructions = f"{INSTRUCTIONS}\nItem {item['code']} — {item['title']}.\nOrientação do catálogo: {guide}\nCampos: {fields}."
        result = ai_pilot.generate_structured(provider, instructions, json.dumps(answers, ensure_ascii=False), ProcessText)
        rewritten = result.model_dump()
    # Uma etapa sem resposta humana fica em aberto mesmo quando o modelo devolve texto.
    blocks = [f'{label}\n{rewritten[name] if answers[name] else "A confirmar — " + question}'
              for name, label, question in questions]
    return '\n\n'.join(blocks)


def evidence_suggestions(conn, org_id, item, today):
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
    ''', (org_id, item['id']))
    if not is_policy(item):
        return general_suggestions(item, candidates, today)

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


def singular(word):
    if word.endswith('oes'):
        return word[:-3] + 'ao'
    if len(word) > 3 and word.endswith('s'):
        return word[:-1]
    return word


def terms(text):
    words = re.findall(r'[a-z][a-z0-9]{2,}', search_key(text))
    return {singular(word) for word in words if word not in STOP_WORDS}


def general_suggestions(item, candidates, today):
    topic = terms(item['title']) - GENERIC_TERMS
    _, examples = guidance_for(item)
    evidence_terms = terms(examples)
    # Um código de controle inclui o prefixo A. Um código de requisito precisa de contexto no título.
    code = re.escape(item['code'].casefold())
    reference = (rf'(?<![\w.]){code}(?![\w.])' if item['item_kind'] == 'controle'
                 else rf'(?:^|\b(?:requisito|clausula|item)\s+){code}(?![\w.])')
    matches = []
    for row in candidates:
        title_words = terms(row['title'])
        topic_matches = title_words & topic
        example_matches = title_words & evidence_terms
        specific_examples = example_matches - GENERIC_TERMS
        if re.search(reference, search_key(row['title']).strip()):
            rank = (3, 0)
            reason = f"O título cita o código {item['code']}."
        elif topic_matches:
            rank = (2, len(topic_matches))
            reason = 'O título contém termos do tema do item.'
        elif specific_examples and len(example_matches) >= 2:
            rank = (1, len(specific_examples))
            reason = 'O título coincide com termos dos exemplos de evidência do catálogo.'
        else:
            continue
        matches.append((rank, dict(row, reason=reason, gaps=inventario.gaps(row, today))))
    matches.sort(key=lambda match: match[0], reverse=True)
    return [('catalogo', 'Candidatos relacionados ao item',
             'Confira se o documento cobre a prática, o período e o escopo da avaliação.',
             [document for _, document in matches[:8]])]
