"""Account-scoped locker, using the same SQLite records as Discord."""
import os
from contextlib import closing
from services import web_account
from services.equipment import BALLS, get_ball
from services.ball_sprites import resolve_ball_variant
from services.bowler_sprites import installed_sprites, sprite_label, has_sequence
from services.roster import update_owned_sprite
from services.v271 import set_bowler_ball


class LockerConflict(ValueError):
    pass


def enabled():
    return web_account.enabled() and os.getenv('BOWLING_WEB_LOCKER','0') == '1'


def _owned(con, owner):
    return con.execute("""SELECT b.id,b.name,b.sprite_key,p.primary_ball
        FROM bowlers b LEFT JOIN bowler_presentation p ON p.bowler_id=b.id
        WHERE b.owner_id=? ORDER BY b.id LIMIT 1""",(owner,)).fetchone()


def _projection(row):
    if row is None:
        return None
    return {'name':row['name'],'sprite':row['sprite_key'] or '',
            'ball':get_ball(row['primary_ball']).key}


def state(identity,database=None):
    owner=web_account.owner_number(identity)
    with closing(web_account.connection(database)) as con:
        return _projection(_owned(con,owner))


def catalog(name=''):
    return {'sprites':[{'key':k,'label':sprite_label(k)} for k in installed_sprites()],
            'balls':[{'key':k,'name':b.name,'hook':b.hook,'length':b.length,
                      'control':b.control,'image':resolve_ball_variant(k,name)}
                     for k,b in BALLS.items()],
            'spare_ball':'plastic'}


def save(identity, kind, choice, expected, database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Website locker is not enabled.')
    owner=web_account.owner_number(identity)
    if kind not in ('sprite','ball') or not isinstance(choice,str) or not isinstance(expected,str):
        raise ValueError('Invalid equipment selection.')
    if kind=='sprite' and choice not in installed_sprites():
        raise ValueError('Choose an installed character.')
    if kind=='ball' and choice not in BALLS:
        raise ValueError('Choose an available bowling ball.')
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            row=_owned(con,owner)
            if row is None:
                raise LockerConflict('Create a bowler before editing equipment.')
            current=_projection(row)
            if current[kind]==choice:
                return current
            if current[kind]!=expected:
                raise LockerConflict('Equipment changed in another session. Reload the locker.')
            if kind=='sprite':
                ok,error=update_owned_sprite(owner,choice,con=con)
                if not ok:
                    raise LockerConflict(error)
            else:
                if not set_bowler_ball(row['id'],choice,con=con):
                    raise ValueError('Invalid ball.')
            return _projection(_owned(con,owner))
