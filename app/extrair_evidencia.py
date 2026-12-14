"""Extrai texto em um processo local com limites de tempo e memória."""

import io
import json
import resource
import sys
from zipfile import ZipFile

from lxml import etree
from pypdf import PdfReader


MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_XML_BYTES = 2 * 1024 * 1024
MAX_PAGES = 25
MAX_PARAGRAPHS = 250
MAX_UNIT_CHARS = 6000
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def pdf_units(data):
    pdf = PdfReader(io.BytesIO(data))
    if pdf.is_encrypted:
        raise ValueError('O PDF está protegido.')
    for number, page in enumerate(pdf.pages[:MAX_PAGES], 1):
        text = page.extract_text() or ''
        yield f'Página {number}', text[:MAX_UNIT_CHARS]


def docx_units(data):
    with ZipFile(io.BytesIO(data)) as archive:
        part = archive.getinfo('word/document.xml')
        if part.file_size > MAX_XML_BYTES:
            raise ValueError('O documento excede o limite de leitura.')
        xml = archive.read(part)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(xml, parser)
    heading = 'Corpo do documento'
    for number, paragraph in enumerate(root.iter(WORD + 'p'), 1):
        if number > MAX_PARAGRAPHS:
            break
        text = ''.join(element.text or '' for element in paragraph.iter(WORD + 't'))
        style = paragraph.find(f'{WORD}pPr/{WORD}pStyle')
        if style is not None and style.get(WORD + 'val', '').lower().startswith(('heading', 'titulo')):
            heading = ' '.join(text.split())[:80] or heading
        yield f'{heading} · parágrafo {number}', text[:MAX_UNIT_CHARS]


def main():
    memory = 300 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
    try:
        data = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
        if not 0 < len(data) <= MAX_FILE_BYTES:
            return 1
        reader = {'.pdf': pdf_units, '.docx': docx_units}[sys.argv[1]]
        units = [(location, text) for location, text in reader(data) if text.strip()]
        print(json.dumps(units, ensure_ascii=False))
    except Exception:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
