"""Exportação de registros de auditoria de uma organização."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_DEFLATED, ZipFile

from . import db, governanca, inventario, revisao_evidencias
from .documentos import generate_soa
from .orientacao import applicability_task


@dataclass(frozen=True)
class Attachment:
    entry: str
    path: Path
    title: str
    sha256: str


def attachment(kind, record, path, title):
    extension = path.suffix.lower()
    if extension not in ('.pdf', '.png', '.jpg', '.jpeg', '.docx', '.xlsx', '.csv', '.txt'):
        extension = '.bin'
    return Attachment(f"arquivos/{kind}-{record['id']}{extension}", path, title, record['sha256'])


def collect(conn, oid):
    audits = governanca.audit_list(conn, oid)
    reviews = governanca.review_list(conn, oid)
    findings_by_audit = defaultdict(list)
    findings = conn.execute('''
        SELECT f.*,a.item_code AS ref FROM audit_findings f
        LEFT JOIN assessments a ON a.org_id=f.org_id AND a.id=f.assessment_id
        WHERE f.org_id=? ORDER BY f.id
    ''', (oid,)).fetchall()
    for record in findings:
        findings_by_audit[record['audit_id']].append(record)
    actions_by_finding = defaultdict(list)
    actions_by_review = defaultdict(list)
    actions = conn.execute('''
        SELECT g.*,u.name AS closed_by_name FROM governance_actions g
        LEFT JOIN users u ON u.id=g.closed_by AND (u.org_id=g.org_id OR u.role='platform')
        WHERE g.org_id=? ORDER BY g.id
    ''', (oid,)).fetchall()
    for record in actions:
        if record['finding_id'] is not None:
            actions_by_finding[record['finding_id']].append(record)
        else:
            actions_by_review[record['review_id']].append(record)

    accepted = revisao_evidencias.accepted(conn, oid).fetchall()
    version_ids = {r['report_version_id'] for r in audits} | {r['minutes_version_id'] for r in reviews}
    version_ids.update(r['evidence_version_id'] for r in findings)
    version_ids.update(r['verification_version_id'] for r in actions)
    version_ids.update(r['version_id'] for r in accepted)
    versions = {}
    for row in conn.execute('SELECT * FROM inventory_versions WHERE org_id=?', (oid,)):
        if row['id'] in version_ids:
            title = f"{row['title']} · cópia {row['revision']}"
            if row['version']:
                title += f" · versão {row['version']}"
            versions[row['id']] = attachment('versao', row, inventario.storage_path(oid, row['storage_name']), title)

    direct = {row['id']: row for row in conn.execute(
        'SELECT id,original_name,storage_name,sha256 FROM evidences WHERE org_id=?', (oid,))}
    files = {file.entry: file for file in versions.values()}
    evidence = []
    for row in accepted:
        if row['version_id'] is not None:
            file = versions[row['version_id']]
        else:
            record = direct[row['evidence_id']]
            file = attachment('anexo', record, revisao_evidencias.file_path(row), record['original_name'])
        files[file.entry] = file
        evidence.append(dict(row, file=file))
    return dict(audits=audits, reviews=reviews, findings_by_audit=findings_by_audit,
                actions_by_finding=actions_by_finding, actions_by_review=actions_by_review,
                evidence=evidence, versions=versions, files=files.values(),
                audit_status=governanca.AUDIT_STATUS, finding_kinds=governanca.FINDING_KINDS,
                action_status=governanca.ACTION_STATUS)


def build(directory, org, controls, records, index_template):
    soa = directory / 'soa.docx'
    generate_soa(org, controls, soa)
    index = index_template.render(org=org, created_at=db.timestamp(),
                                  soa_pending=sum(bool(applicability_task(control)) for control in controls),
                                  **records)
    target = directory / 'dossie.zip'
    with ZipFile(target, 'w', ZIP_DEFLATED) as package:
        package.writestr('indice.html', index)
        package.write(soa, 'soa.docx')
        for file in records['files']:
            try:
                with file.path.open('rb') as source:
                    if file_digest(source, 'sha256').hexdigest() != file.sha256:
                        raise ValueError(f'O conteúdo de {file.title} diverge do registro. Confira o arquivo e tente novamente.')
                    source.seek(0)
                    with package.open(file.entry, 'w', force_zip64=True) as output:
                        copyfileobj(source, output)
            except FileNotFoundError:
                raise ValueError(f'Arquivo indisponível no dossiê: {file.title}. Confira o vínculo e tente novamente.') from None
    return target
