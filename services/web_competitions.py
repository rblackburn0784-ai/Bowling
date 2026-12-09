"""Owner/captain-scoped competition management with explicit registration approval."""
import os
import re
import secrets
import unicodedata
from contextlib import closing
from services import web_account
from services.league_engine import standings

class CompetitionConflict(ValueError):
    pass

def enabled():
    return web_account.enabled() and os.getenv('BOWLING_WEB_COMPETITIONS','0')=='1'

def admin(owner):
    return owner>0 and str(owner) in {x.strip() for x in os.getenv('BOWLING_WEB_COMPETITION_ADMINS','').split(',') if x.strip()}

def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,17}',value):
        raise ValueError('Invalid selection.')
    return int(value)

def _name(value):
    if not isinstance(value,str):
        raise ValueError('Invalid name.')
    name=unicodedata.normalize('NFC',value.strip())
    if not 1<=len(name)<=32 or any(unicodedata.category(c).startswith('C') for c in name):
        raise ValueError('Use 1–32 characters without control characters.')
    return name

def _owned(c,owner):
    return c.execute('SELECT id,name FROM bowlers WHERE owner_id=? ORDER BY id LIMIT 1',(owner,)).fetchone()

def _captain(c,owner,team):
    row=c.execute('SELECT id,name FROM teams WHERE id=? AND captain_id=?',(team,owner)).fetchone()
    if not row:
        raise CompetitionConflict('Only the team captain can do that.')
    return row

def _locked(c,team):
    return bool(c.execute("""SELECT 1 FROM competition_entries e JOIN competitions co ON co.id=e.competition_id
        WHERE e.entrant_id=? AND co.entrant_type='team' AND co.state IN ('registration','locked','active')
        UNION ALL SELECT 1 FROM tournament_entries e JOIN tournaments t ON t.id=e.tournament_id
        WHERE e.team_id=? AND t.status IN ('registration','active')
        UNION ALL SELECT 1 FROM series WHERE status='active' AND (team_a_id=? OR team_b_id=?) LIMIT 1""",
        (team,team,team,team)).fetchone())

def _free(c,bowler):
    return not c.execute('SELECT 1 FROM team_members WHERE bowler_id=? LIMIT 1',(bowler,)).fetchone()

def dashboard(identity,database=None):
    owner=web_account.owner_number(identity)
    with closing(web_account.connection(database)) as c:
        c.execute('BEGIN')
        b=_owned(c,owner)
        teams=c.execute("""SELECT DISTINCT t.id,t.name,t.captain_id FROM teams t
            LEFT JOIN team_members m ON m.team_id=t.id WHERE t.captain_id=? OR m.bowler_id=?
            ORDER BY t.name LIMIT 20""",(owner,b['id'] if b else -1)).fetchall()
        team_views=[]
        for t in teams:
            roster=c.execute("""SELECT b.name,m.slot,b.id FROM team_members m JOIN bowlers b ON b.id=m.bowler_id
                WHERE m.team_id=? ORDER BY m.slot,b.name""",(t['id'],)).fetchall()
            captain=t['captain_id']==owner
            team_views.append({'id':str(t['id']),'name':t['name'],'captain':captain,'locked':_locked(c,t['id']),
                'roster':[{'name':r['name'],'slot':r['slot'],'self':bool(b and b['id']==r['id'])} for r in roster]})
        invites=c.execute("""SELECT i.token,t.name FROM web_team_invites i JOIN teams t ON t.id=i.team_id
            WHERE i.bowler_id=? AND i.created_at>datetime('now','-24 hours') ORDER BY i.created_at DESC LIMIT 10""",
            (b['id'] if b else -1,)).fetchall()
        competitions=c.execute("""SELECT co.id,co.name,co.kind,co.format,co.state,co.entrant_type,co.lane_condition,
            s.name season, w.competition_id IS NOT NULL web_open FROM competitions co
            LEFT JOIN seasons s ON s.id=co.season_id LEFT JOIN web_competition_registration w ON w.competition_id=co.id
            WHERE co.state IN ('registration','locked','active','completed')
            ORDER BY CASE co.state WHEN 'active' THEN 0 WHEN 'registration' THEN 1 ELSE 2 END,co.id DESC LIMIT 24""").fetchall()
        results=[]
        for co in competitions:
            table='teams' if co['entrant_type']=='team' else 'bowlers'
            fixtures=c.execute(f"""SELECT f.round_no,f.fixture_no,f.bracket,f.status,f.scheduled_for,f.home_score,f.away_score,
                h.name home,a.name away,w.name winner,st.name stage FROM fixtures f
                LEFT JOIN {table} h ON h.id=f.home_id LEFT JOIN {table} a ON a.id=f.away_id
                LEFT JOIN {table} w ON w.id=f.winner_id LEFT JOIN competition_stages st ON st.id=f.stage_id
                WHERE f.competition_id=? ORDER BY st.stage_no,f.round_no,f.fixture_no LIMIT 100""",(co['id'],)).fetchall()
            candidates=([t for t in team_views if t['captain']] if table=='teams' else
                        [{'id':str(b['id']),'name':b['name']}] if b else [])
            registered={str(r[0]) for r in c.execute('SELECT entrant_id FROM competition_entries WHERE competition_id=?',(co['id'],))}
            results.append({**{k:co[k] for k in ('name','kind','format','state','entrant_type','lane_condition','season')},
                'id':str(co['id']),'web_open':bool(co['web_open']),
                'entrants':[{'name':r[0]} for r in c.execute(f"""SELECT e.name FROM competition_entries x JOIN {table} e ON e.id=x.entrant_id
                    WHERE x.competition_id=? ORDER BY e.name LIMIT 100""",(co['id'],))],
                'choices':[{'id':x['id'],'name':x['name'],'registered':x['id'] in registered} for x in candidates],
                'standings':[{k:r[k] for k in ('name','played','wins','draws','losses','points','pins_for','pins_against','differential')} for r in standings(co['id'],db=c)[:100]],
                'fixtures':[dict(r) for r in fixtures]})
        return {'bowler':b['name'] if b else None,'can_create':bool(b and _free(c,b['id']) and not any(t['captain'] for t in team_views)),
                'admin':admin(owner),'teams':team_views,'invites':[dict(r) for r in invites],'competitions':results}

def action(identity,op,fields,database=None):
    if not enabled():
        raise web_account.AccountUnavailable('Website competition management is not enabled.')
    owner=web_account.owner_number(identity)
    allowed={'create':{'name'},'invite':{'team','name'},'accept':{'token'},'decline':{'token'},
             'leave':{'team'},'register':{'competition','entrant'},'registration':{'competition','open'}}
    if op not in allowed or set(fields)!=allowed[op]:
        raise ValueError('Invalid competition action.')
    with closing(web_account.connection(database,write=True)) as c:
        with c:
            c.execute('BEGIN IMMEDIATE')
            c.execute("DELETE FROM web_team_invites WHERE created_at<=datetime('now','-24 hours')")
            b=_owned(c,owner)
            if op=='registration':
                if not admin(owner):
                    raise CompetitionConflict('Competition administrator permission required.')
                cid=_id(fields['competition'])
                co=c.execute('SELECT state FROM competitions WHERE id=?',(cid,)).fetchone()
                if not co or co['state']!='registration' or fields['open'] not in ('0','1'):
                    raise CompetitionConflict('Only competitions in registration may be opened or closed.')
                if fields['open']=='1':
                    c.execute('INSERT OR IGNORE INTO web_competition_registration VALUES(?)',(cid,))
                else:
                    c.execute('DELETE FROM web_competition_registration WHERE competition_id=?',(cid,))
                return
            if not b:
                raise CompetitionConflict('Create a linked bowler first.')
            if op=='create':
                name=_name(fields['name'])
                if not _free(c,b['id']) or c.execute('SELECT 1 FROM teams WHERE captain_id=?',(owner,)).fetchone():
                    raise CompetitionConflict('Leave your existing team before creating another.')
                if c.execute('SELECT 1 FROM teams WHERE name=? COLLATE NOCASE',(name,)).fetchone():
                    raise CompetitionConflict('That team name is taken.')
                team=c.execute('INSERT INTO teams(name,captain_id,flair) VALUES(?,?,0)',(name,owner)).lastrowid
                c.execute('INSERT INTO team_members(team_id,bowler_id,slot) VALUES(?,?,1)',(team,b['id']))
            elif op=='invite':
                team=_id(fields['team'])
                _captain(c,owner,team)
                if _locked(c,team):
                    raise CompetitionConflict('Roster is protected while the team is registered or competing.')
                other=c.execute('SELECT id,owner_id FROM bowlers WHERE name=? COLLATE NOCASE AND (owner_id>0 OR EXISTS (SELECT 1 FROM standalone_accounts a WHERE a.id=-owner_id-1000000000000000))',(_name(fields['name']),)).fetchone()
                if not other or other['owner_id']==0 or not _free(c,other['id']):
                    raise CompetitionConflict('Choose an available linked bowler.')
                if c.execute('SELECT count(*) FROM team_members WHERE team_id=?',(team,)).fetchone()[0]>=5:
                    raise CompetitionConflict('Team roster is full.')
                if c.execute('SELECT count(*) FROM web_team_invites WHERE team_id=?',(team,)).fetchone()[0]>=5:
                    raise CompetitionConflict('Too many pending team invitations.')
                if c.execute('SELECT count(*) FROM web_team_invites WHERE bowler_id=?',(other['id'],)).fetchone()[0]>=5:
                    raise CompetitionConflict('Bowler has too many pending invitations.')
                c.execute('INSERT OR IGNORE INTO web_team_invites(token,team_id,bowler_id) VALUES(?,?,?)',
                          (secrets.token_urlsafe(24),team,other['id']))
            elif op in ('accept','decline'):
                token=fields['token']
                if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32}',token):
                    raise ValueError('Invalid invitation.')
                inv=c.execute('SELECT team_id FROM web_team_invites WHERE token=? AND bowler_id=?',(token,b['id'])).fetchone()
                if not inv:
                    raise CompetitionConflict('Invitation unavailable.')
                team=inv['team_id']
                if op=='accept':
                    if _locked(c,team) or not _free(c,b['id']):
                        raise CompetitionConflict('Team or bowler is no longer available.')
                    slots={r[0] for r in c.execute('SELECT slot FROM team_members WHERE team_id=?',(team,))}
                    count=c.execute('SELECT count(*) FROM team_members WHERE team_id=?',(team,)).fetchone()[0]
                    free=next((s for s in range(1,6) if s not in slots),None)
                    if free is None or count>=5:
                        raise CompetitionConflict('Team roster is full.')
                    c.execute('INSERT INTO team_members(team_id,bowler_id,slot) VALUES(?,?,?)',(team,b['id'],free))
                    c.execute('DELETE FROM web_team_invites WHERE bowler_id=?',(b['id'],))
                else:
                    c.execute('DELETE FROM web_team_invites WHERE token=?',(token,))
            elif op=='leave':
                team=_id(fields['team'])
                if _locked(c,team):
                    raise CompetitionConflict('Roster is protected while the team is registered or competing.')
                if c.execute('SELECT 1 FROM teams WHERE id=? AND captain_id=?',(team,owner)).fetchone():
                    raise CompetitionConflict('Captains must use the Discord administrator to transfer or dissolve a team.')
                c.execute('DELETE FROM team_members WHERE team_id=? AND bowler_id=?',(team,b['id']))
            elif op=='register':
                cid,eid=_id(fields['competition']),_id(fields['entrant'])
                co=c.execute("""SELECT co.state,co.entrant_type,co.format FROM competitions co
                    JOIN web_competition_registration w ON w.competition_id=co.id WHERE co.id=?""",(cid,)).fetchone()
                if not co or co['state']!='registration':
                    raise CompetitionConflict('Web registration is closed.')
                if co['format']=='groups_knockout':
                    raise CompetitionConflict('Group assignment is managed by the Discord competition director.')
                if co['entrant_type']=='team':
                    _captain(c,owner,eid)
                    members=c.execute('SELECT bowler_id,slot FROM team_members WHERE team_id=?',(eid,)).fetchall()
                    if not 1<=len(members)<=5 or len({r['slot'] for r in members})!=len(members) or any(not 1<=r['slot']<=5 for r in members):
                        raise CompetitionConflict('A valid team roster is required.')
                    if c.execute("""SELECT 1 FROM team_members m JOIN team_members other ON other.bowler_id=m.bowler_id
                        JOIN competition_entries e ON e.entrant_id=other.team_id
                        WHERE m.team_id=? AND other.team_id<>? AND e.competition_id=? LIMIT 1""",(eid,eid,cid)).fetchone():
                        raise CompetitionConflict('A bowler is already registered with another team.')
                elif co['entrant_type']!='individual' or eid!=b['id']:
                    raise CompetitionConflict('You can register only your own bowler.')
                # Idempotent; never overwrite an administrator's seed/group.
                c.execute('INSERT OR IGNORE INTO competition_entries(competition_id,entrant_id) VALUES(?,?)',(cid,eid))
