"""Authoritative private, unranked friendly matches shared by web and Discord adapters."""
import json
import os
import re
import secrets
from contextlib import closing
from models.bowler import Bowler
from services import web_account
from services.game_engine import GameSession
from services.lane_physics import PATTERNS
from services.equipment import get_ball
from services.v25 import session_dict,session_from_dict
from services.web_broadcast import delivery,project
from services.spectator_scoring import frame_card

TOKEN=re.compile(r'[A-Za-z0-9_-]{32}\Z')
LIVE=('pending','active')
BOWLER_FIELDS=('id','name','owner_id','handedness','rank','accuracy','style','flair','consistency','spin','nerves','sprite_key')


class ChallengeConflict(ValueError):
    pass


def enabled():
    return web_account.enabled() and os.getenv('BOWLING_WEB_FRIENDLY','0')=='1'


def _owned(con,owner):
    return con.execute("""SELECT b.*,p.primary_ball FROM bowlers b
        LEFT JOIN bowler_presentation p ON p.bowler_id=b.id
        WHERE b.owner_id=? ORDER BY b.id LIMIT 1""",(owner,)).fetchone()


def _token():
    return secrets.token_urlsafe(24)


def _expire(con):
    con.execute("""UPDATE web_friendly_matches SET status='expired',state_json=NULL,updated_at=CURRENT_TIMESTAMP
        WHERE status IN ('pending','active') AND updated_at<=datetime('now','-24 hours')""")
    con.execute("""DELETE FROM web_friendly_matches
        WHERE status NOT IN ('pending','active') AND updated_at<datetime('now','-7 days')""")


def _status(row):
    return 'expired' if row['status'] in LIVE and row['overdue'] else row['status']


def _get(con,match_id,owner):
    return con.execute("""SELECT *,updated_at<=datetime('now','-24 hours') overdue
        FROM web_friendly_matches WHERE match_id=? AND (host_owner=? OR guest_owner=?)""",
        (match_id,owner,owner)).fetchone()


def _active(con,owner):
    return con.execute("""SELECT 1 FROM web_friendly_matches WHERE status='active'
        AND (host_owner=? OR guest_owner=?) LIMIT 1""",(owner,owner)).fetchone()


def _restore(row):
    d=json.loads(row['state_json'])
    if (d.get('persisted') or not d.get('practice_no_rewards') or not d.get('friendly_challenge')
        or len(d.get('players',[]))!=2 or any(d.get(k) is not None for k in
            ('competition_id','fixture_id','tournament_id','match_id','season_id'))
        or [p['bowler']['owner_id'] for p in d['players']]!=[row['host_owner'],row['guest_owner']]
        or [p['bowler']['id'] for p in d['players']]!=[row['host_bowler'],row['guest_bowler']]
        or d['lane'] not in PATTERNS or type(d['ball_count']) is not int or not 0<=d['ball_count']<=42):
        raise ChallengeConflict('Saved match is invalid. Contact an administrator.')
    return session_from_dict(d)


def _view(row,owner):
    status=_status(row)
    host=owner==row['host_owner']
    result={'match_id':row['match_id'],'revision':row['revision'],'status':status,
            'host':row['host_name'],'guest':row['guest_name'],'incoming':not host,
            'lane':row['lane'],'updated_at':row['updated_at'],'game':None,
            'can_accept':status=='pending' and not host,
            'can_cancel':status=='pending' and host,
            'can_decline':status=='pending' and not host,
            'can_abandon':status=='active','can_bowl':False}
    if status in ('active','complete'):
        s=_restore(row)
        p=s.current()
        payload=session_dict(s)
        cards=[{'name':x.bowler.name,**frame_card(x.frames)} for x in s.players]
        scores=s.scores() if s.complete else {}
        winner=None
        if len(scores)==2 and len(set(scores.values()))==2:
            winner=max(scores,key=scores.get)
        result['game']={'delivery_no':s.ball_count,'turn':p.bowler.name if not s.complete else None,
            'frame':min(p.frame,10),'ball':p.ball,'scorecards':cards,'scores':scores,'winner':winner,
            'broadcast':project(payload,payload['players'][s.turn])}
        result['can_bowl']=status=='active' and not s.complete and p.bowler.owner_id==owner
    return result


def lobby(identity,database=None):
    owner=web_account.owner_number(identity)
    with closing(web_account.connection(database)) as con:
        con.execute('BEGIN')
        owned=_owned(con,owner)
        rows=con.execute("""SELECT *,updated_at<=datetime('now','-24 hours') overdue
            FROM web_friendly_matches WHERE (host_owner=? OR guest_owner=?)
            AND updated_at>=datetime('now','-7 days')
            ORDER BY CASE WHEN status='active' THEN 0 WHEN status='pending' THEN 1 ELSE 2 END,
            updated_at DESC LIMIT 16""",(owner,owner)).fetchall()
        return {'bowler':owned['name'] if owned else None,'matches':[_view(r,owner) for r in rows]}


def invite(identity,opponent,lane,database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Friendly challenges are not enabled.')
    owner=web_account.owner_number(identity)
    if not isinstance(opponent,str) or not 1<=len(opponent.strip())<=32 or lane not in PATTERNS:
        raise ValueError('Choose a registered bowler and lane.')
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            _expire(con)
            host=_owned(con,owner)
            other=con.execute('SELECT id,owner_id,name FROM bowlers WHERE name=? COLLATE NOCASE AND (owner_id>0 OR EXISTS (SELECT 1 FROM standalone_accounts a WHERE a.id=-owner_id-1000000000000000))',
                              (opponent.strip(),)).fetchone()
            if not host or not other or other['owner_id']==owner:
                raise ChallengeConflict('Choose another linked bowler.')
            guest=_owned(con,other['owner_id'])
            if not guest or guest['id']!=other['id']:
                raise ChallengeConflict('That bowler is not available.')
            if _active(con,owner) or _active(con,guest['owner_id']):
                raise ChallengeConflict('One of the bowlers already has an active friendly.')
            if con.execute("""SELECT 1 FROM web_friendly_matches WHERE host_owner=?
                AND (status='pending' OR created_at>datetime('now','-60 seconds')) LIMIT 1""",(owner,)).fetchone():
                raise ChallengeConflict('Cancel your outgoing invitation or wait a minute before inviting again.')
            if con.execute("""SELECT COUNT(*) FROM web_friendly_matches
                WHERE guest_owner=? AND status='pending'""",(guest['owner_id'],)).fetchone()[0]>=5:
                raise ChallengeConflict('That bowler has too many pending invitations.')
            match_id=_token()
            con.execute("""INSERT INTO web_friendly_matches
                (match_id,revision,host_owner,guest_owner,host_bowler,guest_bowler,host_name,guest_name,lane,status)
                VALUES(?,?,?,?,?,?,?,?,?,'pending')""",
                (match_id,_token(),owner,guest['owner_id'],host['id'],guest['id'],host['name'],guest['name'],lane))
            return _view(_get(con,match_id,owner),owner)


def action(identity,match_id,revision,operation,database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Friendly challenges are not enabled.')
    owner=web_account.owner_number(identity)
    if (not isinstance(match_id,str) or not TOKEN.fullmatch(match_id)
        or not isinstance(revision,str) or not TOKEN.fullmatch(revision)
        or operation not in ('accept','decline','cancel','bowl','abandon')):
        raise ValueError('Invalid challenge action.')
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            _expire(con)
            row=_get(con,match_id,owner)
            if row is None or row['revision']!=revision or _status(row) not in LIVE:
                raise ChallengeConflict('Challenge unavailable or changed. Reload the lobby.')
            status=row['status']
            host=owner==row['host_owner']
            snapshot=row['state_json']
            if operation=='accept' and status=='pending' and not host:
                if _active(con,row['host_owner']) or _active(con,row['guest_owner']):
                    raise ChallengeConflict('One of the bowlers already has an active friendly.')
                players=[_owned(con,row[k]) for k in ('host_owner','guest_owner')]
                if any(p is None for p in players) or [p['id'] for p in players]!=[row['host_bowler'],row['guest_bowler']]:
                    raise ChallengeConflict('One of the bowlers is no longer available.')
                s=GameSession([Bowler(**{k:p[k] for k in BOWLER_FIELDS}) for p in players],lane=row['lane'])
                s.friendly_challenge=True
                s.practice_no_rewards=True
                for p,profile in zip(s.players,players):
                    p.ball_key=get_ball(profile['primary_ball']).key
                status='active'
                snapshot=json.dumps(session_dict(s),separators=(',',':'))
            elif operation=='decline' and status=='pending' and not host:
                status='declined'
            elif operation=='cancel' and status=='pending' and host:
                status='cancelled'
            elif operation=='abandon' and status=='active':
                status='abandoned'
                snapshot=None
            elif operation=='bowl' and status=='active':
                s=_restore(row)
                p=s.current()
                if s.complete or s.ball_count>=42 or p.bowler.owner_id!=owner:
                    raise ChallengeConflict('It is not your turn.')
                current=_owned(con,owner)
                if current is None or current['id']!=p.bowler.id:
                    raise ChallengeConflict('Your linked bowler has changed.')
                ev=s.bowl()
                s.broadcast_delivery=delivery(ev,p.bowler.sprite_key)
                status='complete' if s.complete else 'active'
                snapshot=json.dumps(session_dict(s),separators=(',',':'))
            else:
                raise ChallengeConflict('That action is not permitted for this challenge.')
            con.execute("""UPDATE web_friendly_matches SET status=?,revision=?,state_json=?,
                updated_at=CURRENT_TIMESTAMP WHERE match_id=?""",(status,_token(),snapshot,match_id))
            return _view(_get(con,match_id,owner),owner)
