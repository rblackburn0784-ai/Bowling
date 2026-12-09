"""Bounded, opt-in private local backups. Never restore over the live database."""
import asyncio
import datetime as dt
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from config import DB_PATH
from services.railway_migration import migration_verified,receipt_path,sha256_file,snapshot_counts

LOG=logging.getLogger(__name__)
DAY=re.compile(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}\Z')
FORMAT='gutter-saints-local-backup-v1'

def enabled():
    return os.getenv('BOWLING_DAILY_BACKUPS','0')=='1'

def verify(folder):
    folder=Path(folder)
    db=folder/'gutter_saints.db'
    receipt=receipt_path(db)
    manifest=folder/'backup.json'
    if folder.is_symlink() or any(not p.is_file() or p.is_symlink() for p in (db,receipt,manifest)):
        return False
    try:
        info=json.loads(manifest.read_text(encoding='utf-8'))
        return (info.get('format')==FORMAT and info.get('database_sha256')==sha256_file(db)
            and info.get('receipt_sha256')==sha256_file(receipt)
            and migration_verified(db) and info.get('counts')==snapshot_counts(db))
    except (OSError,ValueError,TypeError,sqlite3.Error,RuntimeError):
        return False

def snapshot(database=DB_PATH,root=None,day=None):
    database=Path(database)
    root=Path(root) if root is not None else database.parent/'private_daily_backups'
    day=day or dt.datetime.now(dt.timezone.utc).date().isoformat()
    if not isinstance(day,str) or not DAY.fullmatch(day) or root.is_symlink() or not migration_verified(database):
        raise ValueError('Backup prerequisites not satisfied')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.name!='nt':root.chmod(0o700)
    final=root/day
    if final.exists():
        if verify(final):return False
        raise ValueError('Existing backup is invalid; operator review required')
    size=database.stat().st_size
    wal=database.with_name(database.name+'-wal')
    if wal.exists():size+=wal.stat().st_size
    if size>128*1024*1024 or shutil.disk_usage(root).free<2*size+32*1024*1024:
        raise ValueError('Insufficient space for bounded backup')
    temp=Path(tempfile.mkdtemp(prefix='.snapshot-',dir=root))
    try:
        target=temp/'gutter_saints.db'
        deadline=time.monotonic()+30
        def progress(_status,_remaining,_total):
            if time.monotonic()>deadline:raise TimeoutError('Backup time limit')
        with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as source:
            with closing(sqlite3.connect(target)) as dest:
                source.backup(dest,pages=128,progress=progress,sleep=.05)
                dest.execute('PRAGMA journal_mode=DELETE')
                dest.commit()
        shutil.copyfile(receipt_path(database),receipt_path(target))
        manifest={'format':FORMAT,'database_sha256':sha256_file(target),'receipt_sha256':sha256_file(receipt_path(target)),'counts':snapshot_counts(target)}
        (temp/'backup.json').write_text(json.dumps(manifest,sort_keys=True),encoding='utf-8')
        if os.name!='nt':
            for file in temp.iterdir():
                if file.is_file():file.chmod(0o600)
        if not verify(temp):raise ValueError('Backup verification failed')
        temp.rename(final)
    finally:
        if temp.exists():shutil.rmtree(temp)
    # Only prune verified, named snapshots after publishing a fresh verified one.
    dated=sorted((p for p in root.iterdir() if DAY.fullmatch(p.name) and p.is_dir() and not p.is_symlink()),reverse=True)
    for old in dated[3:]:
        if verify(old):shutil.rmtree(old)
    return True

async def backup_loop(bot):
    if not enabled():return
    await bot.wait_until_ready()
    while True:
        try:
            created=await asyncio.to_thread(snapshot)
            if created:LOG.info('Daily private database backup verified')
        except (OSError,ValueError,sqlite3.Error,RuntimeError):
            LOG.error('Daily backup failed; operator review required')
        await asyncio.sleep(3600)
