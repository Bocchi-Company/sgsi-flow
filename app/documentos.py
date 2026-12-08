"""Customizes the user's DOCX toolkit without modifying the originals."""
import io,re,zipfile
from datetime import date
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from .db import ROOT

ZIP=ROOT/'app/assets/toolkit.zip'
TAG=re.compile(r'\[[^\[\]\r\n]{1,100}\]')


def paragraphs(doc):
    for p in doc.paragraphs: yield p
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:yield p
    for section in doc.sections:
        for h in (section.header, section.footer):
            for p in h.paragraphs:yield p
            for table in h.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for p in cell.paragraphs:yield p


def clear_replacement_highlight(run):
    run.font.highlight_color=None
    rpr=run._r.get_or_add_rPr()
    for tag in ('w:shd',):
        for node in list(rpr.findall(qn(tag))):
            rpr.remove(node)


def add_draft_marker(doc):
    anchor=doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph('')
    marker=anchor.insert_paragraph_before('MINUTA | Pendente de revisao e aprovacao formal')
    marker.paragraph_format.space_after=Pt(8)
    for r in marker.runs:
        r.bold=True
        r.font.color.rgb=RGBColor(159,97,24)
        r.font.size=Pt(9)
    return marker


def approve_file(path,approver):
    doc=Document(path)
    found=False
    for p in doc.paragraphs:
        if p.text.startswith('MINUTA | Pendente'):
            p.text=f'APROVACAO ADMINISTRATIVA REGISTRADA | {date.today():%d/%m/%Y} | {approver} (sem assinatura digital)'
            for r in p.runs:
                r.bold=True
                r.font.size=Pt(8)
                r.font.color.rgb=RGBColor(28,113,95)
            found=True
            break
    if found:
        doc.core_properties.subject='Documento aprovado administrativamente no sistema (sem assinatura digital)'
        doc.save(path)
    return found


def replace_runwise(p,replacements):
    spans = []
    offset = 0
    for run in p.runs:
        if run.text:
            end = offset + len(run.text)
            spans.append((offset, end, run))
            offset = end
    text = ''.join(run.text for _, _, run in spans)
    matches = list(TAG.finditer(text))
    filled = set()
    for match in reversed(matches):
        tag = match.group()
        if tag not in replacements:
            continue
        start, end = match.span()
        for left, right, run in spans:
            if left >= end:
                break
            if right <= start:
                continue
            prefix = run.text[:max(0, start-left)]
            suffix = run.text[end-left:]
            run.text = prefix + (replacements[tag] if left <= start else '') + suffix
            clear_replacement_highlight(run)
        filled.add(tag)
    return filled


def repair_page_fields(doc):
    # Several supplied DOCX footers only say 'Página  de ' without actual fields.
    for section in doc.sections:
        for p in section.footer.paragraphs:
            for run in list(p.runs):
                if 'Página  de ' not in run.text:
                    continue
                run.text=run.text.replace('Página  de ','Página ')
                for i,field in enumerate(('PAGE','NUMPAGES')):
                    if i:p.add_run(' de ')
                    tag=OxmlElement('w:fldSimple')
                    tag.set(qn('w:instr'),field)
                    wordrun=OxmlElement('w:r')
                    output=OxmlElement('w:t')
                    output.text='1'
                    wordrun.append(output)
                    tag.append(wordrun)
                    p._p.append(tag)
                break


def cleanse_guidance(doc):
    for t in list(doc.tables):
        if len(t.rows)==1 and len(t.columns)==1 and 'ORIENTAÇÃO DE PREENCHIMENTO' in t.cell(0,0).text.upper():
            parent=t._element.getparent()
            if parent is not None:parent.remove(t._element)
        else:
            # Empty revision-history template rows ([ ] in each cell) are removed.
            for row in list(t.rows):
                cells=[c.text.strip() for c in row.cells]
                if cells and all(x in ('[ ]','[]','') for x in cells) and any('[' in x for x in cells):
                    t._tbl.remove(row._tr)


def document_fields(template, org, values):
    """Return values and provenance for unambiguous toolkit placeholders."""
    name = (org['name'], 'Cadastro da organização · Nome')
    owner = (org['owner'], 'Cadastro da organização · Responsável pelo SGSI')
    approver = (org['approver'], 'Cadastro da organização · Aprovador / Alta direção')
    classification = (values.get('classification', 'Uso Interno'), 'Dados da minuta · Classificação')
    cycle = org['review_cycle']
    cycle_description = {
        'Anual': 'anualmente',
        'Semestral': 'semestralmente',
        'Trimestral': 'trimestralmente',
        'Conforme necessidade': 'conforme a necessidade',
    }.get(cycle, cycle)
    fields = {
        '[NOME DA ORGANIZAÇÃO]': name,
        '[NOME DA ORGANIZACAO]': name,
        '[NOME DA EMPRESA]': name,
        '[NOME DO RESPONSÁVEL PELO SGSI]': owner,
        '[RESPONSÁVEL PELO SGSI]': owner,
        '[COMITÊ DE SEGURANÇA DA INFORMAÇÃO / ALTA DIREÇÃO]': approver,
        '[NOME — CARGO / Alta Direção]': approver,
        '[ex.: anualmente]': (cycle_description, 'Cadastro da organização · Ciclo de revisão'),
        '[CÓD. DO DOCUMENTO]': (template['code'], 'Catálogo de modelos · Código'),
        '[1.0]': (values.get('version', '1.0'), 'Dados da minuta · Versão'),
        '[USO INTERNO]': classification,
        '[Uso Interno / Confidencial / Restrito]': classification,
    }
    for tag in template['placeholders']:
        value = values.get(tag, '').strip()
        if value and tag != '[ ]':
            fields[tag] = (value, 'Resposta informada no formulário')
    return {tag: (value.strip(), source) for tag, (value, source) in fields.items() if value.strip()}


def add_safe_heading(doc,text,level):
    style='Title' if level==0 else f'Heading {level}'
    # Some supplied templates omit English heading styles. Check BEFORE inserting.
    try:
        doc.styles[style]
        return doc.add_heading(text,level=level)
    except KeyError:
        p=doc.add_paragraph(text)
        for run in p.runs:
            run.bold=True
            run.font.size=Pt(19 if level==0 else 15 if level==1 else 12)
            run.font.color.rgb=RGBColor(45,66,116)
        p.paragraph_format.space_before=Pt(14)
        p.paragraph_format.space_after=Pt(8)
        return p


def set_cell_shading(cell,color):
    tcPr=cell._tc.get_or_add_tcPr()
    shd=OxmlElement('w:shd')
    shd.set(qn('w:fill'),color)
    tcPr.append(shd)


def set_table_style(table,widths=None):
    # Restrained borders, no alternating banding; repeat the headings on page breaks.
    table.autofit=False
    if widths:
        for i,w in enumerate(widths):
            table.columns[i].width=Cm(w)
            for row in table.rows:row.cells[i].width=Cm(w)
    for j,row in enumerate(table.rows):
        for cell in row.cells:
            if j==0:set_cell_shading(cell,'EAF0FC')
            tcPr=cell._tc.get_or_add_tcPr()
            borders=tcPr.first_child_found_in('w:tcBorders')
            if borders is None:
                borders=OxmlElement('w:tcBorders');tcPr.append(borders)
            edge=OxmlElement('w:bottom');edge.set(qn('w:val'),'single')
            edge.set(qn('w:sz'),'4');edge.set(qn('w:color'),'E1E7F0')
            borders.append(edge)
            for p in cell.paragraphs:
                for run in p.runs:
                    run.font.name='Liberation Sans'
                    run.font.size=Pt(8 if widths and len(widths)==5 else 9)
                    if j==0:run.bold=True
        if j==0:
            trPr=row._tr.get_or_add_trPr()
            repeat=OxmlElement('w:tblHeader');repeat.set(qn('w:val'),'true');trPr.append(repeat)


def generate(template,org,author,fields,implementation,linked_items,outpath,remove_guidance=True):
    with zipfile.ZipFile(ZIP) as z:
        raw=z.read(template['zip_name'])
    doc=Document(io.BytesIO(raw))
    if remove_guidance:cleanse_guidance(doc)
    resolved = document_fields(template, org, fields)
    replacements = {tag: value for tag, (value, _) in resolved.items()}
    filled = set()
    remaining = set()
    visited = set()
    for paragraph in paragraphs(doc):
        if paragraph._p in visited:
            continue
        visited.add(paragraph._p)
        tags = set(TAG.findall(paragraph.text)) - {'[ ]'}
        applied = replace_runwise(paragraph, replacements)
        filled.update(applied)
        remaining.update(tags - applied)
    repair_page_fields(doc)
    add_draft_marker(doc)
    if implementation.strip() or linked_items:
        doc.add_page_break()
        add_safe_heading(doc,'Anexo — Contexto de implementação',level=1)
        p=doc.add_paragraph('Organização: ');p.add_run(org['name']).bold=True
        if org['scope']:
            p=doc.add_paragraph('Escopo do SGSI: ');p.add_run(org['scope'])
        if implementation.strip():
            add_safe_heading(doc,'Diretrizes e particularidades da organização',level=2)
            for line in implementation.strip().splitlines():
                if line.strip():doc.add_paragraph(line.strip())
        if linked_items:
            add_safe_heading(doc,'Rastreabilidade de requisitos e evidências',level=2)
            doc.add_paragraph('O registro a seguir é informativo. A comprovação da execução do controle depende das evidências e da avaliação do SGSI.')
            table=doc.add_table(rows=1, cols=3)
            table.rows[0].cells[0].text='Referência'
            table.rows[0].cells[1].text='Situação'
            table.rows[0].cells[2].text='Evidências cadastradas'
            for item in linked_items[:35]:
                cells=table.add_row().cells
                cells[0].text=item['code']+' — '+item['title']
                cells[1].text=item['status_label']
                cells[2].text='; '.join(item['evidence_names'][:3]) or 'Não anexadas'
            set_table_style(table,[6.6,3.2,6.4])
        registered = [item for item in linked_items[:35] if item.get('registered_answer', '').strip()]
        if registered:
            add_safe_heading(doc, 'Respostas registradas na avaliação', level=2)
            for item in registered:
                doc.add_paragraph(item['code'] + ' — ' + item['title']).runs[0].bold = True
                doc.add_paragraph(item['registered_answer'])
    if filled or remaining:
        doc.add_page_break()
        add_safe_heading(doc, 'Anexo — Origem dos campos da minuta', level=1)
        doc.add_paragraph('Os campos preenchidos e as lacunas devem ser conferidos durante a revisão.')
        table = doc.add_table(rows=1, cols=3)
        for cell, heading in zip(table.rows[0].cells, ('Campo do modelo', 'Situação', 'Fonte')):
            cell.text = heading
        for tag in sorted(filled | remaining):
            cells = table.add_row().cells
            cells[0].text = tag
            cells[1].text = 'Pendente de revisão' if tag in remaining else 'Preenchido · revisar'
            cells[2].text = resolved[tag][1] if tag in filled else 'Sem valor aplicado'
        set_table_style(table, [6.4, 4, 5.8])
    doc.core_properties.title=template['title']+' — '+org['name']
    doc.core_properties.author=author
    doc.core_properties.subject='Minuta de documento do SGSI — ISO/IEC 27001:2022'
    outpath.parent.mkdir(parents=True,exist_ok=True)
    doc.save(outpath)
    return sorted(remaining)


def generate_soa(org,items,outpath):
    """Statement of Applicability with all 93 records, no false compliance claims."""
    doc=Document()
    section=doc.sections[0]
    section.page_width=Inches(11.69)
    section.page_height=Inches(8.27)
    section.top_margin=Inches(.63);section.bottom_margin=Inches(.63)
    section.left_margin=Inches(.7);section.right_margin=Inches(.7)
    style=doc.styles['Normal'];style.font.name='Liberation Sans';style.font.size=Pt(9)
    add_safe_heading(doc,'Declaração de Aplicabilidade (SoA)',0)
    add_draft_marker(doc)
    doc.add_paragraph(org['name']+' | ISO/IEC 27001:2022 | '+date.today().strftime('%d/%m/%Y'))
    if org['scope']:doc.add_paragraph('Escopo do SGSI: '+org['scope'])
    doc.add_paragraph('A aplicabilidade foi registrada no sistema e deve ser justificada e aprovada após avaliação e tratamento dos riscos. Os estados informam progresso de implementação, não conformidade certificada.')
    approval=doc.add_paragraph('Aprovação da direção: ____________________________________    Data: ___ / ___ / ______')
    approval.paragraph_format.space_after=Pt(10)
    group=''
    for row in items:
        if row['group']!=group:
            group=row['group']
            add_safe_heading(doc,group,2)
            tbl=doc.add_table(rows=1,cols=5)
            hdr=tbl.rows[0].cells
            for c,t in zip(hdr,['Controle','Aplicabilidade','Justificativa','Status','Evidências']):c.text=t
        cells=tbl.add_row().cells
        for c,value in zip(cells,[row['code']+' '+row['title'],row['applicable_label'],row['applicability_reason'] or 'Pendente de justificativa',row['status_label'],str(row['evidence_count'])]):
            c.text=value
    for t in doc.tables:set_table_style(t,[7.3,2.6,9.4,3.2,2.8])
    linked_controls = [row for row in items if row.get('linked_risks')]
    if linked_controls:
        add_safe_heading(doc, 'Riscos relacionados aos controles', 2)
        for row in linked_controls:
            add_safe_heading(doc, f"{row['code']} {row['title']}", 3)
            for risk in row['linked_risks']:
                parts = [risk['title'], risk['status']]
                if risk['residual_score'] is not None:
                    parts.extend((f"Risco residual {risk['residual_score']}/25", risk['decision']))
                if risk['decision_on']:
                    parts.extend((risk['decision_owner'], date.fromisoformat(risk['decision_on']).strftime('%d/%m/%Y')))
                doc.add_paragraph(' · '.join(parts))
    outpath.parent.mkdir(parents=True,exist_ok=True)
    doc.save(outpath)
    return outpath
