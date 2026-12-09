"""Read-only connected Bowling Club views backed by the migrated game DB.

Public competition summaries and private career profiles never write gameplay
state, expose snapshot payloads, reveal owner IDs or trust browser-supplied IDs.
"""
import json
import os
import re
import sqlite3
from contextlib import closing
from urllib.parse import quote
from config import DB_PATH
from services.railway_migration import migration_verified
from services.spectator_scoring import frame_card
from services.web_broadcast import project
from services.web_broadcast_studio import presentation, finals

SNOWFLAKE = re.compile(r'[0-9]{15,22}\Z')


def _db():
    if os.getenv('BOWLING_DATA_READY', '0') != '1' or not migration_verified(DB_PATH):
        return None
    uri = DB_PATH.resolve().as_uri() + '?mode=ro'
    con = sqlite3.connect(uri, uri=True, timeout=3)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA query_only=ON')
    con.execute('PRAGMA busy_timeout=3000')
    return con


def personal_dashboard(discord_user_id):
    """Use only the ID from Discord's OAuth verification, never a URL argument."""
    from services.web_account import owner_number
    try:
        owner=owner_number(discord_user_id)
    except ValueError:
        return None
    db = _db()
    if db is None:
        return None
    with closing(db):
        bowler = db.execute(
            'SELECT id,name,rank,handedness,accuracy,style,flair,consistency,spin,nerves,sprite_key '
            'FROM bowlers WHERE owner_id=? ORDER BY id LIMIT 1',
            (owner,)
        ).fetchone()
        if bowler is None:
            return {'bowler': None, 'statistics': None, 'progress': None,
                    'recent': [], 'honours': [], 'achievements': [], 'teams': []}
        bid = bowler['id']
        stats = db.execute(
            'SELECT games,total_pins,high_game,strikes,spares,splits,split_conversions,'
            'turkeys,clean_games,perfect_games FROM bowler_stats WHERE bowler_id=?',
            (bid,)
        ).fetchone()
        progression = db.execute(
            'SELECT xp,credits,spent FROM bowler_progression WHERE bowler_id=?',
            (bid,)
        ).fetchone()
        recent = db.execute(
            'SELECT score,strikes,spares,clean,created_at FROM game_history '
            'WHERE bowler_id=? ORDER BY id DESC LIMIT 8',
            (bid,)
        ).fetchall()
        honours = db.execute(
            'SELECT title,detail,created_at FROM career_honours WHERE bowler_id=? '
            'ORDER BY id DESC LIMIT 12', (bid,)
        ).fetchall()
        achievements = db.execute(
            'SELECT title,detail,earned_at FROM achievements WHERE bowler_id=? '
            'ORDER BY earned_at DESC LIMIT 12', (bid,)
        ).fetchall()
        teams = db.execute(
            'SELECT t.name FROM teams t JOIN team_members m ON m.team_id=t.id '
            'WHERE m.bowler_id=? ORDER BY t.name LIMIT 8',
            (bid,)
        ).fetchall()
        # No id, owner_id, game session seed or full match JSON is released.
        public_bowler = {k: bowler[k] for k in (
            'name','rank','handedness','accuracy','style','flair','consistency',
            'spin','nerves','sprite_key'
        )}
        return {
            'bowler': public_bowler,
            'statistics': dict(stats) if stats is not None else None,
            'progress': dict(progression) if progression is not None else None,
            'recent': [dict(x) for x in recent],
            'honours': [dict(x) for x in honours],
            'achievements': [dict(x) for x in achievements],
            'teams': [x['name'] for x in teams],
        }


def competition_dashboard():
    """Public competition scoreboards from published/active game state only."""
    db = _db()
    if db is None:
        return None
    with closing(db):
        seasons = db.execute(
            "SELECT name,status FROM seasons WHERE status != 'draft' "
            'ORDER BY id DESC LIMIT 6'
        ).fetchall()
        competitions = db.execute(
            "SELECT id,name,kind,state,entrant_type,season_id FROM competitions "
            "WHERE state IN ('registration','locked','active','completed') "
            'ORDER BY id DESC LIMIT 8'
        ).fetchall()
        result = []
        for competition in competitions:
            kind = competition['entrant_type']
            # The table name is never user-supplied SQL.
            name_join = (
                'JOIN bowlers e ON e.id=s.entrant_id' if kind in ('bowler', 'individual')
                else 'JOIN teams e ON e.id=s.entrant_id'
            )
            standings = db.execute(
                'SELECT e.name,s.played,s.wins,s.draws,s.losses,s.points,'
                's.pins_for,s.pins_against FROM competition_standings s '
                + name_join +
                ' WHERE s.competition_id=? '
                'ORDER BY s.points DESC,s.pins_for-s.pins_against DESC,e.name '
                'LIMIT 12', (competition['id'],)
            ).fetchall()
            result.append({
                'name': competition['name'],
                'kind': competition['kind'],
                'state': competition['state'],
                'entrant_type': kind,
                'standings': [dict(s) for s in standings],
            })
        tournaments = db.execute(
            "SELECT name,status,format FROM tournaments "
            "WHERE status != 'draft' ORDER BY id DESC LIMIT 8"
        ).fetchall()
        return {'seasons': [dict(s) for s in seasons],
                'competitions': result, 'tournaments': [dict(t) for t in tournaments]}


def live_competitive_matches():
    """Only safe public match summaries. No private challenge or RNG snapshot."""
    db = _db()
    if db is None:
        return None
    results = []
    with closing(db):
        rows = db.execute(
            "SELECT state_json,updated_at FROM active_sessions "
            "WHERE updated_at >= datetime('now','-2 hours') "
            "ORDER BY updated_at DESC LIMIT 25"
        ).fetchall()
        for row in rows:
            try:
                payload = json.loads(row['state_json'])
                if not isinstance(payload, dict):
                    continue
                if not (payload.get('competition_id') or payload.get('tournament_id')):
                    continue
                if payload.get('friendly_challenge') or payload.get('practice_no_rewards') or payload.get('persisted'):
                    continue
                players = payload.get('players', [])
                if not isinstance(players, list) or not 1 <= len(players) <= 8:
                    continue
                names = []
                scorecards = []
                for player in players:
                    if not isinstance(player, dict) or not isinstance(player.get('bowler'), dict):
                        raise ValueError('Invalid snapshot')
                    name = player['bowler'].get('name')
                    if not isinstance(name, str):
                        raise ValueError('Invalid bowler')
                    names.append(name[:60])
                    card = frame_card(player.get('frames', []))
                    if card is not None:
                        scorecards.append({'name': name[:60], **card})
                current_index = payload.get('turn', 0)
                if not isinstance(current_index, int) or not 0 <= current_index < len(players):
                    current_index = 0
                frame_no = players[current_index].get('frame', 1)
                if type(frame_no) is not int or frame_no < 1:
                    frame_no = 1
                results.append({**presentation(payload), 'bowlers': names,
                                'frame': min(frame_no, 10),
                                'scorecards': scorecards,
                                'broadcast': project(payload, players[current_index]),
                                'lane': str(payload.get('lane', 'house'))[:24],
                                'updated_at': str(row['updated_at'])[:19]})
            except (ValueError, TypeError, KeyError):
                continue
            if len(results) >= 8:
                break
    return results


def recent_competitive_results():
    """Published completed fixture results only; no friendly or private history."""
    db = _db()
    if db is None:
        return None
    with closing(db):
        rows = db.execute("""
            SELECT c.name AS competition, f.home_score, f.away_score, f.played_at,
              CASE WHEN c.entrant_type IN ('bowler','individual') THEN hb.name ELSE ht.name END AS home,
              CASE WHEN c.entrant_type IN ('bowler','individual') THEN ab.name ELSE at.name END AS away
            FROM fixtures f JOIN competitions c ON c.id=f.competition_id
            LEFT JOIN bowlers hb ON hb.id=f.home_id
            LEFT JOIN bowlers ab ON ab.id=f.away_id
            LEFT JOIN teams ht ON ht.id=f.home_id
            LEFT JOIN teams at ON at.id=f.away_id
            WHERE c.state IN ('active','completed') AND f.status='complete'
              AND f.home_score IS NOT NULL AND f.away_score IS NOT NULL
            ORDER BY f.played_at DESC, f.id DESC LIMIT 10
        """).fetchall()
        return [dict(r) for r in rows if r['home'] and r['away']]


def recent_broadcast_finals():
    db = _db()
    if db is None:
        return None
    with closing(db):
        return finals(db)
