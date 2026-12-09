"""Private unranked practice: existing game engine, isolated persistent snapshots."""
import json
import os
import secrets
from contextlib import closing
from models.bowler import Bowler
from services import web_account
from services.game_engine import GameSession
from services.lane_physics import PATTERNS
from services.equipment import BALLS,get_ball
from services.v25 import session_dict,session_from_dict
from services.web_broadcast import delivery,project
from services.spectator_scoring import frame_card

class PracticeConflict(ValueError):
    pass

def enabled():
    return web_account.enabled() and os.getenv('BOWLING_WEB_PRACTICE','0')=='1'

def _row(con,owner):
    return con.execute('SELECT revision,state_json FROM web_practice_sessions WHERE owner_id=?',(owner,)).fetchone()

def _owned(con,owner):
    return con.execute("""SELECT b.id,b.name,b.owner_id,b.handedness,b.rank,b.accuracy,b.style,b.flair,
            b.consistency,b.spin,b.nerves,b.sprite_key,p.primary_ball
            FROM bowlers b LEFT JOIN bowler_presentation p ON p.bowler_id=b.id
            WHERE b.owner_id=? ORDER BY b.id LIMIT 1""",(owner,)).fetchone()

def _restore(row,owner,bid):
    if row is None or row['state_json'] is None:
        return None
    d=json.loads(row['state_json'])
    if (not d.get('practice_no_rewards') or not d.get('friendly_challenge') or
        len(d.get('players',[]))!=1 or d.get('persisted') or
        any(d.get(k) is not None for k in ('competition_id','fixture_id','tournament_id','match_id','season_id')) or
        d['players'][0]['bowler']['owner_id']!=owner or d['players'][0]['bowler']['id']!=bid or
        d['lane'] not in PATTERNS or not 0<=d['ball_count']<=21):
        raise PracticeConflict('Practice session is no longer valid. Abandon it and start again.')
    return session_from_dict(d)

def _view(row,owned,owner):
    result={'revision':row['revision'] if row else '', 'game':None,
            'bowler':owned['name'] if owned else None,
            'primary_ball':get_ball(owned['primary_ball']).key if owned else 'hybrid'}
    if owned is None:
        return result
    s=_restore(row,owner,owned['id'])
    if s is None:
        return result
    p=s.current()
    payload=session_dict(s)
    card=frame_card(p.frames)
    result['game']={'name':p.bowler.name,'lane':s.lane,'ball_key':p.ball_key,
                    'complete':s.complete,'delivery_no':s.ball_count,
                    'frame':min(p.frame,10),'ball':p.ball,'standing':sorted(p.standing) if not s.complete else [],
                    'scorecard':{'name':p.bowler.name,**card},
                    'broadcast':project(payload,payload['players'][0]),
                    'score':s.scores().get(p.bowler.name) if s.complete else None}
    return result

def state(identity,database=None):
    owner=web_account.owner_number(identity)
    with closing(web_account.connection(database)) as con:
        con.execute('BEGIN')
        return _view(_row(con,owner),_owned(con,owner),owner)

def action(identity,operation,revision,lane=None,ball=None,database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Web practice is not enabled.')
    owner=web_account.owner_number(identity)
    if operation not in ('start','bowl','abandon') or not isinstance(revision,str) or len(revision)>64:
        raise ValueError('Invalid practice action.')
    if operation=='start' and (lane not in PATTERNS or ball not in BALLS):
        raise ValueError('Select an available lane and primary ball.')
    if operation!='start' and (lane is not None or ball is not None):
        raise ValueError('Unexpected equipment fields.')
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            row=_row(con,owner)
            if revision!=(row['revision'] if row else ''):
                raise PracticeConflict('Practice changed in another request. Reload before continuing.')
            owned=_owned(con,owner)
            if owned is None and operation!='abandon':
                raise PracticeConflict('Create a linked bowler first.')
            if operation=='abandon':
                s=None
            else:
                s=_restore(row,owner,owned['id'])
                if operation=='start':
                    if s is not None and not s.complete:
                        raise PracticeConflict('Finish or abandon your current practice game first.')
                    b=Bowler(**{k:owned[k] for k in ('id','name','owner_id','handedness','rank','accuracy','style','flair','consistency','spin','nerves','sprite_key')})
                    s=GameSession([b],lane=lane)
                    s.friendly_challenge=True
                    s.practice_no_rewards=True
                    s.current().ball_key=ball
                else:
                    if s is None or s.complete or s.ball_count>=21:
                        raise PracticeConflict('No unfinished practice game.')
                    ev=s.bowl()
                    s.broadcast_delivery=delivery(ev,s.current().bowler.sprite_key)
            new_revision=secrets.token_urlsafe(24)
            snapshot=json.dumps(session_dict(s),separators=(',',':')) if s is not None else None
            con.execute("""INSERT INTO web_practice_sessions(owner_id,revision,state_json,updated_at)
                        VALUES(?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(owner_id) DO UPDATE SET
                        revision=excluded.revision,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                        (owner,new_revision,snapshot))
            return _view(_row(con,owner),owned,owner)
