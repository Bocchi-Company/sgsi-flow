"""Cópia e restauração offline do volume Docker do SGSI Flow."""

import argparse
from contextlib import closing
import fcntl
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from shutil import copyfileobj
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from . import db

DATABASE = 'sgsi.sqlite3'
MANIFEST = 'manifesto.json'
FORMAT = 'sgsi-flow-backup-1'
CHUNK_SIZE = 1024 * 1024


def open_database(path, *, readonly=False):
    return closing(sqlite3.connect(f'{path.as_uri()}?mode=ro', uri=True) if readonly else sqlite3.connect(path))


def validate_database(path, uploads):
    with open_database(path, readonly=True) as conn:
        schema = conn.execute('PRAGMA user_version').fetchone()[0]
        if not 3 <= schema <= max(db.MIGRATIONS):
            raise ValueError('A versão do banco no backup é incompatível com esta instalação.')
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or conn.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('O banco de dados falhou na verificação de integridade.')
        references = conn.execute('''
            SELECT org_id,'evidence',storage_name FROM evidences
            UNION SELECT org_id,'inventory',storage_name FROM inventory_versions
            UNION SELECT org_id,'inventory',storage_name FROM inventory_documents
            UNION SELECT org_id,'documents',storage_name FROM generated_documents
            UNION SELECT id,'branding',logo_path FROM organizations WHERE logo_path!=''
        ''')
        for oid, folder, name in references:
            if not safe_component(name) or not (uploads / f'org-{oid}' / folder / name).is_file():
                raise ValueError(f'Arquivo referenciado no banco está indisponível: org-{oid}/{folder}/{name}.')


def safe_component(name):
    return name not in ('.', '..') and bool(re.fullmatch(r'[A-Za-z0-9._-]+', name))


def validate_member(member):
    name = member.filename
    path = PurePosixPath(name)
    regular_file = stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)
    allowed = (
        name in (DATABASE, MANIFEST)
        or (len(path.parts) >= 2 and path.parts[0] == 'uploads' and name == path.as_posix()
            and all(safe_component(part) for part in path.parts))
    )
    if member.is_dir() or not regular_file or not allowed:
        raise ValueError('O backup contém um caminho ou tipo de arquivo inválido.')


def copy_and_hash(source, destination):
    digest = sha256()
    while block := source.read(CHUNK_SIZE):
        destination.write(block)
        digest.update(block)
    return digest.hexdigest()


def add_member(archive, source_path, name):
    with source_path.open('rb') as source, archive.open(name, 'w', force_zip64=True) as destination:
        return copy_and_hash(source, destination)


def create(output):
    with TemporaryDirectory(prefix='sgsi-backup-') as scratch:
        snapshot = Path(scratch) / DATABASE
        with open_database(db.DB_PATH.resolve(), readonly=True) as source, open_database(snapshot) as copy:
            source.backup(copy)
        uploads = db.STORAGE_PATH
        if not uploads.is_dir() or uploads.is_symlink():
            raise ValueError('O diretório de arquivos do SGSI não está disponível.')
        validate_database(snapshot, uploads)
        files = []
        for path in sorted(uploads.rglob('*')):
            relative = path.relative_to(uploads)
            if path.is_symlink() or not all(safe_component(part) for part in relative.parts):
                raise ValueError('O armazenamento contém um caminho inválido para backup.')
            if path.is_dir():
                continue
            if not path.is_file():
                raise ValueError('O armazenamento contém um tipo de arquivo inválido para backup.')
            files.append((path, f'uploads/{relative.as_posix()}'))
        with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
            hashes = {DATABASE: add_member(archive, snapshot, DATABASE)}
            for path, name in files:
                hashes[name] = add_member(archive, path, name)
            archive.writestr(MANIFEST, json.dumps({'formato': FORMAT, 'criado_em': db.timestamp(), 'sha256': hashes}))


def stage_archive(source, directory):
    bundled = directory / 'entrada.zip'
    with bundled.open('wb') as output:
        copyfileobj(source, output)
    extract_archive(bundled, directory)


def extract_archive(bundled, directory):
    uploads = directory / 'uploads'
    uploads.mkdir()
    with ZipFile(bundled) as archive:
        entries = archive.infolist()
        for member in entries:
            validate_member(member)
        names = {member.filename for member in entries}
        if len(entries) != len(names) or not {MANIFEST, DATABASE}.issubset(names):
            raise ValueError('O backup está incompleto ou contém entradas duplicadas.')
        manifest = json.loads(archive.read(MANIFEST))
        hashes = manifest.get('sha256') if isinstance(manifest, dict) and manifest.get('formato') == FORMAT else None
        if not isinstance(hashes, dict) or hashes.keys() != names - {MANIFEST}:
            raise ValueError('O manifesto está ausente, incompleto ou em um formato incompatível.')
        for name, expected in hashes.items():
            destination = directory / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as content, destination.open('xb') as file:
                if copy_and_hash(content, file) != expected:
                    raise ValueError(f'Falha na verificação da cópia de {name}.')
    validate_database(directory / DATABASE, uploads)


def empty_destination():
    if any(path.exists() or path.is_symlink() for path in (db.DB_PATH, db.STORAGE_PATH)):
        raise ValueError('O volume já contém dados. Use um projeto Compose com um volume vazio para restaurar.')


def restore(source):
    if db.DB_PATH.parent != db.STORAGE_PATH.parent:
        raise ValueError('Banco e anexos precisam estar no mesmo volume Docker.')
    empty_destination()
    with TemporaryDirectory(prefix='.sgsi-restore-', dir=db.DB_PATH.parent) as scratch:
        directory = Path(scratch)
        stage_archive(source, directory)
        empty_destination()
        (directory / 'uploads').rename(db.STORAGE_PATH)
        try:
            (directory / DATABASE).rename(db.DB_PATH)
        except BaseException:
            db.STORAGE_PATH.rename(directory / 'uploads')
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('criar', 'verificar', 'restaurar'))
    mode = parser.parse_args().mode
    try:
        if mode == 'verificar':
            with TemporaryDirectory(prefix='sgsi-verify-') as scratch:
                stage_archive(sys.stdin.buffer, Path(scratch))
            print('Integridade do backup confirmada.')
        else:
            with (db.DB_PATH.parent / '.manutencao.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if mode == 'criar':
                    create(sys.stdout.buffer)
                else:
                    restore(sys.stdin.buffer)
                    print('Restauração concluída. Inicie o serviço e confira os dados restaurados.')
    except (OSError, ValueError, sqlite3.Error, BadZipFile, RuntimeError) as error:
        print(f'Operação interrompida. {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
