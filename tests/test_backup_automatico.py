from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import Mock

from zoneinfo import ZoneInfo


def test_schedule_uses_local_time(monkeypatch):
    from app import backup_automatico as scheduler
    from app import db

    before = datetime(2026, 12, 9, 4, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(db, 'LOCAL_TIMEZONE', ZoneInfo('America/Sao_Paulo'))
    assert scheduler.scheduled_slot(before, time(2)) == date(2026, 12, 8)
    assert scheduler.scheduled_slot(before + timedelta(minutes=1), time(2)) == date(2026, 12, 9)


def test_failed_upload_retries_same_copy_and_applies_retention_after_success(tmp_path, monkeypatch):
    from app import backup, db
    from app import backup_automatico as scheduler

    data = tmp_path / 'appdata'
    data.mkdir()
    monkeypatch.setattr(db, 'DB_PATH', data / 'sgsi.sqlite3')
    monkeypatch.setattr(db, 'STORAGE_PATH', data / 'uploads')
    db.storage_lock_path().touch()
    db.init_db()
    with db.connect() as conn:
        db.create_org(conn, 'Organização para backup diário', 'backup-diario')

    directory = tmp_path / 'copies'
    directory.mkdir()
    older = directory / 'sgsi-auto-2026-12-03.sgsi.zip'
    older.write_bytes(b'anterior')
    manual = directory / 'manual.sgsi.zip'
    manual.write_bytes(b'manual')
    config = scheduler.Config(time(2), 3, 5, 'bucket', 'cliente/automatico/', '',
                              'AES256', 'https://example.invalid/alert', directory)
    offsite = Mock()
    offsite.publish.side_effect = ConnectionError('Detalhe interno')
    alert = Mock()
    monkeypatch.setattr(scheduler, 'Offsite', lambda config: offsite)
    monkeypatch.setattr(scheduler, 'send_alert', alert)
    now = datetime(2026, 12, 9, 6, tzinfo=timezone.utc)
    assert scheduler.run_slot(config, now) == 1
    alert.assert_called_once_with(config.webhook, 'cliente/automatico', date(2026, 12, 9),
                                  'enviar e conferir a cópia externa', 'ConnectionError')
    saved = directory / 'sgsi-auto-2026-12-09.sgsi.zip'
    assert saved.is_file() and older.exists()
    initial_bytes = saved.read_bytes()
    assert scheduler.status(config, now) == 1
    offsite.prune.assert_not_called()

    assert scheduler.run_slot(config, now + timedelta(minutes=14)) == 0
    offsite.publish.assert_called_once_with(saved)
    assert scheduler.run_slot(config, now + timedelta(minutes=16)) == 1
    assert alert.call_count == 1
    offsite.publish.side_effect = None
    assert scheduler.run_slot(config, now + timedelta(minutes=32)) == 0
    offsite.prune.assert_called_once_with(date(2026, 12, 5))
    assert saved.read_bytes() == initial_bytes
    restored = tmp_path / 'verify'
    restored.mkdir()
    backup.extract_archive(saved, restored)
    assert (restored / 'sgsi.sqlite3').is_file()
    assert not older.exists() and manual.exists()
    assert scheduler.run_slot(config, now + timedelta(minutes=34)) == 0
    assert offsite.publish.call_count == 3
    assert scheduler.status(config, datetime.now(timezone.utc)) == 0


def test_remote_verification_and_retention_are_scoped(tmp_path):
    from hashlib import sha256
    import pytest

    from app import backup_automatico as scheduler

    archive = tmp_path / 'sgsi-auto-2026-12-09.sgsi.zip'
    payload = b'arquivo de teste'
    archive.write_bytes(payload)
    copy = scheduler.Offsite.__new__(scheduler.Offsite)
    copy.bucket = 'bucket'
    copy.prefix = 'sgsi/instalacao/automatico/'
    copy.encryption = 'AES256'
    copy.client = Mock()
    copy.client.list_objects_v2.return_value = {}
    body = Mock()
    body.iter_chunks.return_value = [payload]
    copy.client.get_object.return_value = {'Body': body}
    copy.publish(archive)
    key = copy.prefix + archive.name
    copy.client.upload_file.assert_called_once_with(
        str(archive), copy.bucket, key,
        ExtraArgs={'ContentType': 'application/zip', 'Metadata': {'sha256': sha256(payload).hexdigest()},
                   'ServerSideEncryption': 'AES256'},
    )
    copy.client.list_objects_v2.return_value = {'Contents': [{'Key': key}]}
    body.iter_chunks.return_value = [b'conteudo diferente']
    with pytest.raises(ValueError, match='diverge'):
        copy.publish(archive)
    assert copy.client.upload_file.call_count == 1

    old = copy.prefix + 'sgsi-auto-2026-11-01.sgsi.zip'
    keys = [old, key, copy.prefix + 'manual.sgsi.zip', copy.prefix + 'sgsi-auto-2026-11-31.sgsi.zip',
            'sgsi/outro/automatico/sgsi-auto-2026-11-01.sgsi.zip']
    copy.client.get_paginator.return_value.paginate.return_value = [{'Contents': [{'Key': name} for name in keys]}]
    copy.prune(date(2026, 12, 8))
    copy.client.delete_object.assert_called_once_with(Bucket=copy.bucket, Key=old)
