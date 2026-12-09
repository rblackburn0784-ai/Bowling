"""Invitation-only local credentials; negative owner IDs never overlap Discord."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from services import web_account

PLAYER=re.compile(r'[a-zA-Z0-9_]{3,24}\Z')
TOKEN=re.compile(r'[A-Za-z0-9_-]{43}\Z')
KDF=threading.BoundedSemaphore(2)
RATE_LOCK=threading.Lock()
ATTEMPTS=deque()
DUMMY_SALT=bytes.fromhex('cfde8b0c0d9719fc27403a732464529c')
LINK_TTL=24*60*60
LOCK_SECONDS=15*60

class AuthFailure(ValueError):
    pass

class AuthBusy(RuntimeError):
    pass

def enabled():
    return web_account.enabled() and os.getenv('BOWLING_STANDALONE_ACCOUNTS','0')=='1'

def require_enabled():
    if not enabled():
        raise web_account.AccountUnavailable('Player accounts are disabled.')

def admin(identity):
    try:
        owner=web_account.owner_number(identity)
    except ValueError:
        return False
    return owner>0 and str(owner) in {x.strip() for x in os.getenv('BOWLING_ACCOUNT_ADMINS','').split(',') if x.strip()}

def _admin(identity):
    require_enabled()
    if not admin(identity):
        raise AuthFailure('Account administrator permission required.')

def _player(player):
    if not isinstance(player,str) or not PLAYER.fullmatch(player):
        raise AuthFailure('Player ID must contain 3–24 letters, numbers or underscores.')
    return player.lower()

def _password(password,creating=False):
    if not isinstance(password,str):
        raise AuthFailure('Invalid password.')
    raw=password.encode('utf-8')
    if len(raw)>256 or not raw or (creating and len(password)<12):
        raise AuthFailure('Use a password of at least 12 characters and at most 256 UTF-8 bytes.')
    return raw

def _digest(token):
    if not isinstance(token,str) or not TOKEN.fullmatch(token):
        raise AuthFailure('Invalid or expired invitation.')
    return hashlib.sha256(token.encode('ascii')).hexdigest()

def _rate():
    now=time.monotonic()
    with RATE_LOCK:
        while ATTEMPTS and ATTEMPTS[0]<=now-60:
            ATTEMPTS.popleft()
        if len(ATTEMPTS)>=30:
            raise AuthBusy('Sign-in capacity reached. Try again shortly.')
        ATTEMPTS.append(now)

def _derive(raw,salt):
    if not KDF.acquire(blocking=False):
        raise AuthBusy('Sign-in capacity reached. Try again shortly.')
    try:
        return hashlib.scrypt(raw,salt=salt,n=2**15,r=8,p=1,dklen=32,maxmem=64*1024*1024)
    finally:
        KDF.release()

def _hash(password):
    salt=secrets.token_bytes(16)
    return 'scrypt-v1$'+salt.hex()+'$'+_derive(_password(password,True),salt).hex()

def _check(password,stored):
    raw=_password(password)
    salt,expected=DUMMY_SALT,bytes(32)
    if stored:
        version,salt_hex,digest_hex=stored.split('$')
        if version!='scrypt-v1':
            raise AuthFailure('Invalid credentials.')
        salt,expected=bytes.fromhex(salt_hex),bytes.fromhex(digest_hex)
        if len(salt)!=16 or len(expected)!=32:
            raise AuthFailure('Invalid credentials.')
    actual=_derive(raw,salt)
    return bool(stored) and hmac.compare_digest(actual,expected)

def _owner(account_id):
    owner=-web_account.LOCAL_OWNER_BASE-account_id
    if not web_account.is_local_owner(owner):
        raise AuthFailure('Player account capacity reached.')
    return owner

def issue(identity,player,reset=False,database=None):
    _admin(identity)
    player=_player(player)
    token=secrets.token_urlsafe(32)
    with closing(web_account.connection(database,write=True)) as c:
        with c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT id FROM standalone_accounts WHERE player_id=?',(player,)).fetchone()
            if reset:
                if not row:
                    raise AuthFailure('Player account not found.')
                aid=row['id']
                # Revoke all existing sessions and passwords immediately.
                c.execute('UPDATE standalone_accounts SET password_hash=NULL,epoch=epoch+1,failures=0,locked_until=0 WHERE id=?',(aid,))
            else:
                if row:
                    raise AuthFailure('Player ID already exists. Use reset for the same player.')
                aid=c.execute('INSERT INTO standalone_accounts(player_id) VALUES(?)',(player,)).lastrowid
                owner=_owner(aid)
                if c.execute('SELECT 1 FROM bowlers WHERE owner_id=? UNION ALL SELECT 1 FROM teams WHERE captain_id=? LIMIT 1',(owner,owner)).fetchone():
                    raise AuthFailure('Reserved player owner already in use.')
            c.execute("""INSERT INTO standalone_links(account_id,token_hash,expires_at) VALUES(?,?,?)
                ON CONFLICT(account_id) DO UPDATE SET token_hash=excluded.token_hash,expires_at=excluded.expires_at""",
                (aid,_digest(token),int(time.time())+LINK_TTL))
    return token

def redeem(token,password,database=None):
    require_enabled()
    digest=_digest(token)
    _rate()
    # Cheap pre-check before expensive password hashing; transaction rechecks.
    with closing(web_account.connection(database)) as c:
        if not c.execute('SELECT 1 FROM standalone_links WHERE token_hash=? AND expires_at>?',(digest,int(time.time()))).fetchone():
            raise AuthFailure('Invalid or expired invitation.')
    hashed=_hash(password)
    with closing(web_account.connection(database,write=True)) as c:
        with c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("""SELECT a.id,a.password_hash FROM standalone_links l JOIN standalone_accounts a ON a.id=l.account_id
                WHERE l.token_hash=? AND l.expires_at>?""",(digest,int(time.time()))).fetchone()
            if not row or row['password_hash'] is not None:
                raise AuthFailure('Invalid or expired invitation.')
            c.execute('UPDATE standalone_accounts SET password_hash=?,epoch=epoch+1,failures=0,locked_until=0 WHERE id=?',(hashed,row['id']))
            c.execute('DELETE FROM standalone_links WHERE account_id=?',(row['id'],))

def login(player,password,database=None):
    require_enabled()
    _rate()
    try:
        player=_player(player)
    except AuthFailure:
        player=''
    with closing(web_account.connection(database)) as c:
        row=c.execute('SELECT * FROM standalone_accounts WHERE player_id=?',(player,)).fetchone()
    now=int(time.time())
    stored=row['password_hash'] if row and row['locked_until']<=now else None
    try:
        valid=_check(password,stored)
    except (ValueError,UnicodeError):
        valid=False
    if row and stored:
        with closing(web_account.connection(database,write=True)) as c:
            with c:
                c.execute('BEGIN IMMEDIATE')
                current=c.execute('SELECT * FROM standalone_accounts WHERE id=?',(row['id'],)).fetchone()
                if current and current['epoch']==row['epoch'] and current['password_hash']==stored and current['locked_until']<=int(time.time()):
                    if valid:
                        c.execute('UPDATE standalone_accounts SET failures=0,locked_until=0 WHERE id=?',(row['id'],))
                        return _owner(row['id']),row['player_id'],row['epoch']
                    failures=(0 if current['locked_until'] else current['failures'])+1
                    c.execute('UPDATE standalone_accounts SET failures=?,locked_until=? WHERE id=?',
                        (failures,int(time.time())+LOCK_SECONDS if failures>=5 else 0,row['id']))
    raise AuthFailure('Invalid credentials or temporarily locked account.')

def session_valid(identity,epoch,database=None):
    if not enabled():
        return False
    try:
        owner=web_account.owner_number(identity)
        if not web_account.is_local_owner(owner):
            return False
        with closing(web_account.connection(database)) as c:
            r=c.execute('SELECT epoch,password_hash FROM standalone_accounts WHERE id=?',(-owner-web_account.LOCAL_OWNER_BASE,)).fetchone()
        return bool(r and r['password_hash'] and r['epoch']==epoch)
    except (ValueError,sqlite3.Error,web_account.AccountUnavailable):
        return False
