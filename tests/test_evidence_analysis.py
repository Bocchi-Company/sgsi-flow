import io

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import extrair_evidencia


def sample_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/Font'): DictionaryObject({
            NameObject('/F1'): DictionaryObject({
                NameObject('/Type'): NameObject('/Font'),
                NameObject('/Subtype'): NameObject('/Type1'),
                NameObject('/BaseFont'): NameObject('/Helvetica'),
            }),
        }),
    })
    stream = DecodedStreamObject()
    stream.set_data(f'BT /F1 12 Tf 10 250 Td ({text}) Tj ET'.encode())
    page.replace_contents(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_pdf_and_docx_extraction_have_source_locations():
    assert list(extrair_evidencia.pdf_units(sample_pdf('Politica de teste'))) == [('Página 1', 'Politica de teste')]
    doc = Document()
    doc.add_heading('Decisões', 1)
    doc.add_paragraph('A direção analisou a versão informada.')
    out = io.BytesIO()
    doc.save(out)
    assert ('Decisões · parágrafo 2', 'A direção analisou a versão informada.') in list(
        extrair_evidencia.docx_units(out.getvalue()))
