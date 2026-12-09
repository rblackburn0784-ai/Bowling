"""Authenticated web account preferences; no bowling or career mutations.

Discord remains the identity authority in this release. The only writable
field is a spectator preference, scoped to the verified OAuth account.
"""
import os
import re
import sqlite3
from contextlib import closing
from contextvars import ContextVar
from pathlib import Path
from config import DB_PATH
from services.railway_migration import migration_verified

OWNER = re.compile(r'[0-9]{15,19}\Z')
MODES = ('automatic', 'manual')
DEFAULT = {'replay_mode':'automatic', 'revision':0}


class AccountUnavailable(RuntimeError):
    pass


class AccountConflict(RuntimeError):
    pass


def enabled():
    return os.getenv('BOWLING_WEB_INTERACTIVE','0') == '1'


LOCAL_OWNER_BASE = 10**15


def is_local_owner(number):
    return type(number) is int and -10**18 < number < -LOCAL_OWNER_BASE


def owner_number(identity):
    if isinstance(identity,str) and re.fullmatch(r'-[1-9][0-9]{15,17}',identity):
        number=int(identity)
        if is_local_owner(number):
            return number
    if not isinstance(identity,str) or not OWNER.fullmatch(identity):
        raise ValueError('Invalid verified identity')
    number = int(identity)
    if not 0 < number <= 2**63-1:
        raise ValueError('Invalid verified identity')
    return number


# A request's verified local epoch follows asyncio.to_thread into write transactions.
local_write_identity=ContextVar('local_write_identity',default=None)

def local_account_row(con,owner):
    if is_local_owner(owner):
        return con.execute("""SELECT a.id,a.epoch,a.password_hash FROM standalone_accounts a
            LEFT JOIN standalone_discord_links l ON l.account_id=a.id
            WHERE a.id=? AND l.account_id IS NULL""",(-owner-LOCAL_OWNER_BASE,)).fetchone()
    return con.execute("""SELECT a.id,a.epoch,a.password_hash FROM standalone_accounts a
        JOIN standalone_discord_links l ON l.account_id=a.id WHERE l.discord_owner=?""",(owner,)).fetchone()

class GuardedConnection(sqlite3.Connection):
    def execute(self,sql,parameters=()):
        result=super().execute(sql,parameters)
        if sql.strip().upper()=='BEGIN IMMEDIATE':
            identity=local_write_identity.get()
            if identity:
                owner,epoch=identity
                row=local_account_row(self,owner_number(owner))
                if not row or not row['password_hash'] or row['epoch']!=epoch:
                    self.rollback()
                    raise AccountUnavailable('Your session changed. Sign in again.')
        return result

def connection(database=None, write=False):
    db = Path(database or DB_PATH)
    if os.getenv('BOWLING_DATA_READY','0') != '1' or not migration_verified(db):
        raise AccountUnavailable('Player records are not available')
    if write and not enabled():
        raise AccountUnavailable('Interactive account settings are not enabled')
    con = sqlite3.connect(db.resolve().as_uri() + ('?mode=rw' if write else '?mode=ro'),
                          uri=True,timeout=3,factory=GuardedConnection)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA busy_timeout=3000')
    con.execute('PRAGMA foreign_keys=ON')
    if not write:
        con.execute('PRAGMA query_only=ON')
    return con


def preferences(identity, database=None):
    owner = owner_number(identity)
    with closing(connection(database)) as con:
        row = con.execute('SELECT replay_mode,revision FROM web_account_preferences WHERE owner_id=?',
                          (owner,)).fetchone()
        return dict(row) if row else dict(DEFAULT)


def save_preferences(identity, replay_mode, expected_revision, database=None):
    owner = owner_number(identity)
    if replay_mode not in MODES or type(expected_revision) is not int or not 0 <= expected_revision < 2**31:
        raise ValueError('Invalid preference or revision')
    with closing(connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT replay_mode,revision FROM web_account_preferences WHERE owner_id=?',
                              (owner,)).fetchone()
            current = dict(row) if row else dict(DEFAULT)
            # Repeated identical submissions cannot advance the revision.
            if current['replay_mode'] == replay_mode:
                return current
            if current['revision'] != expected_revision:
                raise AccountConflict('Settings changed in another tab. Reload and try again.')
            revision = expected_revision+1
            con.execute("""
                INSERT INTO web_account_preferences(owner_id,replay_mode,revision)
                VALUES(?,?,?) ON CONFLICT(owner_id) DO UPDATE SET
                replay_mode=excluded.replay_mode,revision=excluded.revision
            """,(owner,replay_mode,revision))
            return {'replay_mode':replay_mode,'revision':revision}
