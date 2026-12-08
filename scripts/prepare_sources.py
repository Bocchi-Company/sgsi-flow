"""Executado durante a montagem do pacote, não necessário no runtime."""
import os, re, io, json, hashlib, zipfile, shutil, collections
from pathlib import Path
import openpyxl
from docx import Document

root=Path(__file__).resolve().parents[1]
xlsx=Path(os.environ.get('SOURCE_XLSX','/mnt/data/For-43 - Cronograma de Implementação e Anexo A - ISO 27001 (1)(1).xlsx'))
archive=Path(os.environ.get('SOURCE_ZIP','/mnt/data/ISO 27001 ToolKit.zip'))
if not xlsx.is_file():xlsx=root/'app/assets/cronograma_original.xlsx'
if not archive.is_file():archive=root/'app/assets/toolkit.zip' 


def clean(x):
    return re.sub(r'\s+', ' ', str(x or '').strip())


def pretty(x):
    return str(x or '').strip().replace('\r\n','\n')


def decode_name(s):
    # Alguns membros do ZIP misturam palavras CP437 e nomes já decodificados.
    # Corrigimos cada palavra isoladamente para não corromper letras acentuadas válidas.
    def fix(word):
        try:return word.encode('cp850').decode('utf-8')
        except UnicodeError:return word
    return re.sub(r'\S+',lambda m:fix(m.group()),s)


workbook=openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
rows=[]
s=workbook['Requisitos Normativos'];s.reset_dimensions()
for r in s.iter_rows(values_only=True):
    if len(r)<2:continue
    code=clean(r[0])
    if not re.fullmatch(r'(?:[4-9]|10)\.\d+', code):continue
    rows.append({'kind':'requisito','code':code,'title':clean(r[1]),'description':'','evidence_examples':pretty(r[2]) if len(r)>2 else '', 'justification_hint':'','group':'Requisitos 4–10'})

s=workbook['Anexo A 27001'];s.reset_dimensions()
groups={'5':'Organizacionais','6':'Pessoas','7':'Físicos','8':'Tecnológicos'}
for r in s.iter_rows(values_only=True):
    if len(r)<5:continue
    code=clean(r[1])
    if not re.fullmatch(r'[5-8]\.\d{1,2}',code):continue
    rows.append({'kind':'controle','code':'A.'+code,'title':clean(r[2]),'description':pretty(r[3]),'evidence_examples':pretty(r[4]),'justification_hint':pretty(r[11]) if len(r)>11 else '', 'group':groups[code.split('.')[0]]})
assert sum(r['kind']=='controle' for r in rows)==93
assert sum(r['kind']=='requisito' for r in rows)==23
assert collections.Counter(r['group'] for r in rows if r['kind']=='controle')=={'Organizacionais':37,'Pessoas':8,'Físicos':14,'Tecnológicos':34}

questions={
 '4.1':'Quais fatores internos e externos afetam o SGSI? A mudança climática é relevante para a organização? Como isso foi avaliado?',
 '4.2':'Quem são as partes interessadas, quais suas exigências e existem requisitos relacionados às mudanças climáticas?',
 '4.3':'Quais unidades, processos, sistemas, locais e interfaces estão dentro ou fora do escopo do SGSI?',
 '4.4':'Como o SGSI está estruturado, operado, monitorado e melhorado continuamente?',
 '5.1':'Como a alta direção demonstra compromisso e disponibiliza recursos ao SGSI?',
 '5.2':'A política foi definida, aprovada pela direção, divulgada e disponibilizada?',
 '5.3':'Quem tem autoridade para decisões e responsabilidades de segurança da informação?',
 '6.1':'Como riscos e oportunidades de segurança são identificados, avaliados e tratados?',
 '6.2':'Quais os objetivos mensuráveis de segurança, prazos, responsáveis e métricas?',
 '6.3':'Como são planejadas mudanças no SGSI, avaliando impactos e aprovações?',
 '7.1':'Quais recursos financeiros, humanos e tecnológicos sustentam o SGSI?',
 '7.2':'Como competências são definidas, verificadas e desenvolvidas?',
 '7.3':'Como colaboradores e terceiros são conscientizados e como isso é comprovado?',
 '7.4':'O que, quando, com quem e por quais canais são feitas as comunicações de segurança?',
 '7.5':'Como documentos do SGSI são identificados, versionados, aprovados e protegidos?',
 '8.1':'Quais processos operacionais possuem critérios, responsáveis e controle de mudanças?',
 '8.2':'Qual a metodologia de avaliação de riscos, periodicidade e resultado da última avaliação?',
 '8.3':'Quais decisões e planos de tratamento de risco foram aprovados e acompanhados?',
 '9.1':'Quais indicadores de segurança são medidos, por quem, em que frequência e com que resultados?',
 '9.2':'Qual o programa de auditorias internas, resultados, independência e ações?',
 '9.3':'Como e quando a direção analisa o SGSI e documenta as decisões?',
 '10.1':'Quais iniciativas demonstram melhoria contínua do SGSI?',
 '10.2':'Como não conformidades são registradas, tratadas e verificadas quanto à eficácia?'
}
for r in rows:
 if r['kind']=='requisito':r['question']=questions[r['code']]
 else:r['question']=f'Como a organização aplica o controle “{r["title"]}” na prática? Descreva processos, periodicidade e responsáveis.'
(root/'app/data/catalog.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')

policy_map={
 'POL-01':['A.5.1','5.2'],'POL-02':['A.5.15','A.5.16','A.5.18','A.8.3'],
 'POL-03':['A.5.15','A.8.3'],'POL-04':['A.8.24'], 'POL-05':['A.8.13'],
 'POL-06':['A.8.7'],'POL-07':['A.8.23'],'POL-08':['A.8.23'],
 'POL-09':['A.7.1','A.7.2','A.7.3'],'POL-10':['A.5.9','A.5.10','A.5.12'],
 'POL-11':['A.8.1'],'POL-12':['A.8.1'],'POL-13':['A.5.14'],
 'POL-14':['A.8.25','A.8.26'],'POL-15':['A.8.28'],
 'POL-16':['A.8.9'],'POL-17':['A.8.6','A.8.14'],'POL-18':['A.8.10'],
 'POL-19':['A.6.8'],'POL-20':['A.5.32'],'POL-21':['A.8.20','A.8.21'],
 'POL-22':['A.8.8'],'POL-23':['A.8.15','A.8.16'],'POL-24':['A.8.16'],
 'POL-25':['A.5.7'],'POL-26':['A.8.12'],'POL-27':['A.8.11'],
 'POL-28':['A.5.23'],'POL-29':['A.8.19'],'POL-30':['A.5.19','A.5.20'],
 'POL-31':['A.5.33'],'POL-32':['A.6.1','A.6.2'],'POL-33':['A.6.7'],
 'POL-34':['A.5.10'],'POL-35':['A.5.34'],'POL-36':['A.7.4'],
 'POL-37':['A.7.7'],'POL-38':['A.5.14'],'POL-39':['A.5.10']
}
pattern=re.compile(r'\[[^\[\]\r\n]{1,100}\]')
def pars(doc):
 for p in doc.paragraphs: yield p.text
 for t in doc.tables:
  for row in t.rows:
   for cell in row.cells:
    for p in cell.paragraphs: yield p.text
 for section in doc.sections:
  for hf in (section.header, section.footer):
   for p in hf.paragraphs: yield p.text
   for t in hf.tables:
    for row in t.rows:
     for cell in row.cells:
      for p in cell.paragraphs: yield p.text
catalog=[]
with zipfile.ZipFile(archive) as z:
 for entry in z.infolist():
  if not entry.filename.lower().endswith('.docx'): continue
  fixed=decode_name(entry.filename)
  parts=fixed.split('/')
  basename=os.path.splitext(parts[-1])[0]
  m=re.match(r'^([A-Z]{3,4}-\d+)',basename,re.I)
  code=m.group(1) if m else ('MAN-'+basename[:2] if parts[1].startswith('01') else basename[:8])
  doc=Document(io.BytesIO(z.read(entry)))
  text='\n'.join(pars(doc))
  placeholders=[p for p in dict.fromkeys(pattern.findall(text)) if p not in ('[AMARELO]','[ ]')]
  if '02 - Politicas' in fixed: cat='Políticas'
  elif '01 - Manual' in fixed:cat='Manuais e Planos'
  elif '03 - Procedimentos' in fixed:cat='Procedimentos'
  elif '04 - Processos' in fixed:cat='Processos'
  elif '05 - Procedimentos Operacionais' in fixed:cat='Operacionais'
  elif '06 - Registros' in fixed:cat='Registros'
  else:cat='Guias'
  title=basename.replace(code+' - ','',1) if basename.startswith(code+' - ') else re.sub(r'^\d+ - ', '', basename)
  extracted=sorted(set(re.findall(r'A\.[5-8]\.\d{1,2}',text)))
  links=policy_map.get(code,extracted)
  links=[v for v in links if v in {r['code'] for r in rows}]
  catalog.append({'id':hashlib.sha256(entry.filename.encode('utf8')).hexdigest()[:14],
   'zip_name':entry.filename,'category':cat,'code':code,'title':title,
   'placeholders':placeholders,'controls':links})
assert len(catalog)==158, len(catalog)
(root/'app/data/documents.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding='utf8')
if archive.resolve()!=(root/'app/assets/toolkit.zip').resolve():shutil.copy(archive,root/'app/assets/toolkit.zip')
if xlsx.resolve()!=(root/'app/assets/cronograma_original.xlsx').resolve():shutil.copy(xlsx,root/'app/assets/cronograma_original.xlsx')
print('prepared',len(rows),'items and',len(catalog),'docx templates,',sum(d['category']=='Políticas' for d in catalog),'policies')
print('Groups:',dict(collections.Counter(d['category'] for d in catalog)))
