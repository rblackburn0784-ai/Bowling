"""Public broadcast identities and committed game results; no gameplay writes."""
import hashlib
import re
from services.web_broadcast import sprite

UID = re.compile(r'[a-f0-9]{32}\Z')


def match_key(uid):
    if not isinstance(uid,str) or not UID.fullmatch(uid):
        return ''
    return hashlib.sha256(('public-broadcast-v1:'+uid).encode()).hexdigest()[:24]


def presentation(payload):
    roster = []
    for player in payload['players']:
        bowler = player['bowler']
        team = bowler.get('team_name')
        roster.append({'name':bowler['name'][:60], 'sprite':sprite(bowler.get('sprite_key')),
                       'team':team[:60] if isinstance(team,str) else ''})
    count = payload.get('ball_count',0)
    return {'match_key':match_key(payload.get('session_uid')),
            'delivery_no':count if type(count) is int and 0 <= count <= 264 else 0,
            'roster':roster}


def finals(db):
    """Recent committed public fixture/tournament games; exclude unlinked exhibitions."""
    games = db.execute("""
        SELECT g.id,g.session_uid,g.finished_at FROM games g
        WHERE g.status='complete' AND g.finished_at >= datetime('now','-2 hours')
        AND (EXISTS (SELECT 1 FROM fixture_games fg JOIN fixtures f ON f.id=fg.fixture_id
                    JOIN competitions c ON c.id=f.competition_id
                    WHERE fg.game_id=g.id AND fg.status='complete' AND c.state IN ('active','completed'))
             OR EXISTS (SELECT 1 FROM game_results gr JOIN tournaments t ON t.id=gr.tournament_id
                        WHERE gr.game_id=g.id AND t.status IN ('active','complete')))
        ORDER BY g.finished_at DESC,g.id DESC LIMIT 8
    """).fetchall()
    out = []
    for game in games:
        key = match_key(game['session_uid'])
        if not key:
            continue
        rows = db.execute("""
            SELECT b.name,b.sprite_key,t.name AS team,gb.score
            FROM game_bowlers gb JOIN bowlers b ON b.id=gb.bowler_id
            LEFT JOIN teams t ON t.id=gb.team_id
            WHERE gb.game_id=? AND gb.score BETWEEN 0 AND 300
            ORDER BY gb.score DESC,gb.position LIMIT 8
        """,(game['id'],)).fetchall()
        if not rows:
            continue
        scores = [{'name':str(r['name'])[:60], 'sprite':sprite(r['sprite_key']),
                   'team':str(r['team'] or '')[:60], 'score':r['score']} for r in rows]
        out.append({'match_key':key,'finished_at':str(game['finished_at'])[:19],
                    'scores':scores,'high_game':scores[0]['score'],
                    'perfect':[r['name'] for r in scores if r['score']==300]})
    return out
