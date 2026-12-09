"""Shared, transactional rookie creation for Discord and web."""
import sqlite3
import unicodedata
from contextlib import closing
from models.bowler import Bowler
from config import DEFAULT_STAT_BUDGET, CREATION_MIN_STAT, CREATION_MAX_STAT
from services.bowler_sprites import installed_sprites
from services.roster import create_bowler
from storage.database import connect
from services import web_account
import os

STATS = ('accuracy','style','flair','consistency','spin','nerves')


class RookieConflict(ValueError):
    pass


def enabled():
    return web_account.enabled() and os.getenv('BOWLING_WEB_CREATE','0') == '1'


def validate(owner, name, hand, sprite, stats):
    if type(owner) is not int or not (0 < owner <= 2**63-1 or web_account.is_local_owner(owner)):
        raise ValueError('A linked account is required.')
    if not isinstance(name,str):
        raise ValueError('Enter a bowler name.')
    name = unicodedata.normalize('NFC',name.strip())
    if not 1 <= len(name) <= 32 or any(unicodedata.category(c).startswith('C') for c in name):
        raise ValueError('Name must be 1–32 characters without control characters.')
    if hand not in ('R','L'):
        raise ValueError('Choose right- or left-handed.')
    if not isinstance(sprite,str) or sprite not in installed_sprites():
        raise ValueError('Choose an available character.')
    if not isinstance(stats,dict) or set(stats)!=set(STATS):
        raise ValueError('All six starting attributes are required.')
    if any(type(v) is not int or not CREATION_MIN_STAT <= v <= CREATION_MAX_STAT for v in stats.values()):
        raise ValueError(f'Each attribute must be {CREATION_MIN_STAT}–{CREATION_MAX_STAT}.')
    if sum(stats.values()) != DEFAULT_STAT_BUDGET:
        raise ValueError(f'Spend exactly {DEFAULT_STAT_BUDGET} attribute points.')
    return Bowler(None,name,owner,hand,1,**stats,sprite_key=sprite)


def _insert(con,bowler):
    con.execute('BEGIN IMMEDIATE')
    if web_account.is_local_owner(bowler.owner_id):
        row=web_account.local_account_row(con,bowler.owner_id)
        if not row or not row['password_hash']:
            raise RookieConflict('Sign in again before creating your bowler.')
    if con.execute('SELECT 1 FROM bowlers WHERE owner_id=? LIMIT 1',(bowler.owner_id,)).fetchone():
        raise RookieConflict('You already have a linked bowler.')
    if con.execute('SELECT 1 FROM bowlers WHERE name=? COLLATE NOCASE',(bowler.name,)).fetchone():
        raise RookieConflict('That bowler name is already taken.')
    try:
        return create_bowler(bowler,con=con)
    except sqlite3.IntegrityError:
        raise RookieConflict('The bowler could not be registered with that name.') from None


def create_linked_rookie(owner,name,hand,sprite,stats):
    bowler=validate(owner,name,hand,sprite,stats)
    with connect() as con:
        return _insert(con,bowler)


def create_web_rookie(identity,name,hand,sprite,stats,database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Website bowler creation is not enabled.')
    bowler=validate(web_account.owner_number(identity),name,hand,sprite,stats)
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            return _insert(con,bowler)
