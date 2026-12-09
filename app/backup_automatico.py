"""Agendamento, cópia externa e retenção de backups do SGSI Flow."""

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import fcntl
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import signal
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import backup, db

ARCHIVE_NAME = re.compile(r'sgsi-auto-(\d{4}-\d{2}-\d{2})\.sgsi\.zip')
RETRY_INTERVAL = timedelta(minutes=15)
POLL_SECONDS = 30


def https_url(name, *, required=False):
    value = os.getenv(name, '').strip()
    if value or required:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError(f'{name} deve conter uma URL HTTPS.')
    return value


def retention_days(name, default):
    raw = os.getenv(name, str(default))
    if not raw.isdecimal() or int(raw) < 1:
        raise ValueError(f'{name} deve conter um número inteiro de dias, maior que zero.')
    return int(raw)


@dataclass(frozen=True)
class Config:
    hour: time
    local_days: int
    remote_days: int
    bucket: str
    prefix: str
    endpoint: str
    encryption: str
    webhook: str
    directory: Path

    @classmethod
    def load(cls):
        schedule = os.getenv('SGSI_BACKUP_HORARIO', '02:00')
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', schedule):
            raise ValueError('SGSI_BACKUP_HORARIO deve usar o formato HH:MM.')
        bucket = os.getenv('SGSI_BACKUP_S3_BUCKET', '').strip()
        prefix = os.getenv('SGSI_BACKUP_S3_PREFIXO', '').strip().strip('/')
        if not bucket or not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', prefix):
            raise ValueError('Configure o bucket S3 e um prefixo exclusivo desta instalação.')
        endpoint = https_url('SGSI_BACKUP_S3_ENDPOINT')
        webhook = https_url('SGSI_BACKUP_WEBHOOK_URL', required=True)
        encryption = os.getenv('SGSI_BACKUP_S3_SSE', 'AES256')
        if encryption not in ('AES256', 'aws:kms', 'bucket'):
            raise ValueError('SGSI_BACKUP_S3_SSE deve ser AES256, aws:kms ou bucket.')
        destination = sha256(f'{endpoint}\n{bucket}\n{prefix}'.encode()).hexdigest()[:16]
        return cls(time.fromisoformat(schedule), retention_days('SGSI_BACKUP_RETENCAO_LOCAL_DIAS', 7),
                   retention_days('SGSI_BACKUP_RETENCAO_REMOTA_DIAS', 30), bucket, prefix + '/automatico/',
                   endpoint, encryption, webhook, Path('/backups') / destination)


def scheduled_slot(now, hour):
    local = now.astimezone(db.LOCAL_TIMEZONE)
    return local.date() - timedelta(days=local.time() < hour)


def backup_date(filename):
    match = ARCHIVE_NAME.fullmatch(filename)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            pass
    return None


class Offsite:
    def __init__(self, config):
        import boto3
        from botocore.config import Config as S3Config

        sdk_config = S3Config(
            connect_timeout=10, read_timeout=60, retries={'mode': 'standard', 'total_max_attempts': 4},
            s3={'addressing_style': 'path'} if config.endpoint else None,
        )
        self.client = boto3.client('s3', endpoint_url=config.endpoint or None, config=sdk_config)
        self.bucket = config.bucket
        self.prefix = config.prefix
        self.encryption = config.encryption

    def publish(self, archive):
        key = self.prefix + archive.name
        with archive.open('rb') as content:
            digest = file_digest(content, 'sha256').hexdigest()
        matches = self.client.list_objects_v2(Bucket=self.bucket, Prefix=key, MaxKeys=1)
        if not any(obj['Key'] == key for obj in matches.get('Contents', ())):
            options = {'ContentType': 'application/zip', 'Metadata': {'sha256': digest}}
            if self.encryption != 'bucket':
                options['ServerSideEncryption'] = self.encryption
            self.client.upload_file(str(archive), self.bucket, key, ExtraArgs=options)

        response = self.client.get_object(Bucket=self.bucket, Key=key)
        received = sha256()
        with closing(response['Body']) as content:
            for chunk in content.iter_chunks(chunk_size=backup.CHUNK_SIZE):
                received.update(chunk)
        if received.hexdigest() != digest:
            raise ValueError('A cópia externa diverge do arquivo local.')

    def prune(self, cutoff):
        for page in self.client.get_paginator('list_objects_v2').paginate(Bucket=self.bucket, Prefix=self.prefix):
            for obj in page.get('Contents', ()):
                key = obj['Key']
                if key.startswith(self.prefix):
                    day = backup_date(key[len(self.prefix):])
                    if day is not None and day < cutoff:
                        self.client.delete_object(Bucket=self.bucket, Key=key)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_alert(webhook, installation, slot, stage, code):
    message = f'SGSI Flow · Falha no backup de {installation} ({slot}) na etapa {stage} ({code}).'
    payload = {'evento': 'sgsi.backup.falhou', 'instalacao': installation, 'data': str(slot),
               'etapa': stage, 'codigo': code, 'text': message}
    request = Request(webhook, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with build_opener(NoRedirect).open(request, timeout=15) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError('O destinatário recusou o aviso.')


def snapshot(output):
    deadline = monotonic() + 300
    with db.storage_lock_path().open('rb') as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= deadline:
                    raise TimeoutError('Tempo limite ao aguardar as operações de escrita.')
                sleep(0.5)
        backup.create(output)


def prepare_archive(path):
    with TemporaryDirectory(prefix='.preparando-', dir=path.parent) as temporary:
        directory = Path(temporary)
        candidate = directory / path.name
        if not path.exists():
            with candidate.open('xb') as output:
                snapshot(output)
                output.flush()
                os.fsync(output.fileno())
        else:
            candidate = path
        backup.extract_archive(candidate, directory)
        if candidate != path:
            candidate.replace(path)


def read_state(directory):
    try:
        return json.loads((directory / 'estado.json').read_text())
    except FileNotFoundError:
        return {}


def save_state(directory, state):
    pending = directory / '.estado.tmp'
    pending.write_text(json.dumps(state))
    pending.replace(directory / 'estado.json')


def error_code(error):
    response = getattr(error, 'response', None)
    if isinstance(response, dict):
        code = response.get('Error', {}).get('Code')
        if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', code):
            return code
    return type(error).__name__


def report_failure(config, state, slot, stage, error):
    code = error_code(error)
    print(f'Falha no backup de {slot} · {stage} ({code}).', file=sys.stderr)
    if state.get('aviso_enviado') == str(slot):
        return
    try:
        send_alert(config.webhook, config.prefix.rstrip('/'), slot, stage, code)
        state['aviso_enviado'] = str(slot)
    except Exception as alert_error:
        print(f'Falha ao entregar aviso de backup ({error_code(alert_error)}).', file=sys.stderr)


def run_slot(config, now, *, force=False):
    slot = scheduled_slot(now, config.hour)
    config.directory.mkdir(parents=True, exist_ok=True)
    with (config.directory / '.execucao.lock').open('ab') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 75
        state = read_state(config.directory)
        if not force and state.get('resultado') == 'ok' and state.get('data_concluida', '') >= str(slot):
            return 0
        if (not force and state.get('data_tentativa') == str(slot)
                and now - datetime.fromisoformat(state['ultima_tentativa']) < RETRY_INTERVAL):
            return 0
        state.update(data_tentativa=str(slot), ultima_tentativa=now.isoformat())
        archive = config.directory / f'sgsi-auto-{slot}.sgsi.zip'
        stage = 'gerar e validar'
        try:
            prepare_archive(archive)
            stage = 'enviar e conferir a cópia externa'
            remote = Offsite(config)
            remote.publish(archive)
            stage = 'aplicar retenção'
            remote.prune(slot - timedelta(days=config.remote_days - 1))
            for item in config.directory.iterdir():
                day = backup_date(item.name)
                if day is not None and item.is_file() and day < slot - timedelta(days=config.local_days - 1):
                    item.unlink()
            state.update(resultado='ok', data_concluida=str(slot), ultima_copia=datetime.now(timezone.utc).isoformat())
            state.pop('aviso_enviado', None)
            save_state(config.directory, state)
        except Exception as error:
            state.update(resultado='falha', etapa=stage)
            report_failure(config, state, slot, stage, error)
            save_state(config.directory, state)
            return 1
        print(f'Backup de {slot} verificado no destino externo.')
        return 0


def status(config, now):
    state = read_state(config.directory)
    if state.get('resultado') != 'ok' or now - datetime.fromisoformat(state['ultima_copia']) > timedelta(hours=26):
        print('Aguardando uma cópia externa recente e íntegra.')
        return 1
    print(f"Última cópia externa verificada em {state['ultima_copia']}.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('agendar', 'agora', 'status'))
    mode = parser.parse_args().mode
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        config = Config.load()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        if mode != 'status':
            try:
                webhook = https_url('SGSI_BACKUP_WEBHOOK_URL')
                if webhook:
                    send_alert(webhook, 'backup', db.local_date(), 'configuração', 'Configuração inválida')
            except Exception as alert_error:
                print(f'Falha ao entregar aviso de configuração ({error_code(alert_error)}).', file=sys.stderr)
        return 1
    if mode == 'status':
        return status(config, datetime.now(timezone.utc))
    while True:
        now = datetime.now(timezone.utc)
        try:
            result = run_slot(config, now, force=mode == 'agora')
        except Exception as error:
            report_failure(config, {}, scheduled_slot(now, config.hour), 'armazenar estado local', error)
            result = 1
        if mode == 'agora':
            return result
        sleep(POLL_SECONDS if result != 1 else RETRY_INTERVAL.total_seconds())


if __name__ == '__main__':
    sys.exit(main())
