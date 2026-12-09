"""Private, read-only career analytics for a verified OAuth account."""
from contextlib import closing
from services import web_account
from services.career import ATTRS,rank_title,rank_from_xp,rank_progress
from services.career_finale import MILESTONES

def dashboard(identity,database=None):
    owner=web_account.owner_number(identity)
    with closing(web_account.connection(database)) as con:
        # A single read transaction prevents mixed pre/post-game statistics.
        con.execute('BEGIN')
        bowler=con.execute('SELECT id,name,rank FROM bowlers WHERE owner_id=? ORDER BY id LIMIT 1',(owner,)).fetchone()
        if bowler is None:
            return None
        bid=bowler['id']
        stats=con.execute('SELECT games,total_pins,high_game,strikes,spares,splits,split_conversions,turkeys,clean_games,perfect_games FROM bowler_stats WHERE bowler_id=?',(bid,)).fetchone()
        totals={k:(v or 0) for k,v in dict(stats).items()} if stats else {}
        progress=con.execute('SELECT xp,credits,spent FROM bowler_progression WHERE bowler_id=?',(bid,)).fetchone()
        xp=max(0,progress['xp'] or 0) if progress else 0
        percent,next_xp=rank_progress(xp,rank_from_xp(xp))
        cosmetic=con.execute('SELECT cosmetic_xp FROM exhibition_rewards WHERE bowler_id=?',(bid,)).fetchone()
        history=con.execute("""SELECT score,strikes,spares,splits,split_conversions,clean,created_at
              FROM game_history WHERE bowler_id=? AND score BETWEEN 0 AND 300
              ORDER BY id DESC LIMIT 30""",(bid,)).fetchall()
        timeline=con.execute("""SELECT headline,detail,created_at FROM career_timeline
              WHERE bowler_id=? ORDER BY id DESC LIMIT 20""",(bid,)).fetchall()
        tendencies=con.execute("""SELECT stat,score,evidence FROM career_tendencies
              WHERE bowler_id=? ORDER BY ABS(score) DESC LIMIT 6""",(bid,)).fetchall()
        trophies=con.execute("""SELECT code,title,detail,earned_at FROM achievements
              WHERE bowler_id=? ORDER BY earned_at DESC LIMIT 100""",(bid,)).fetchall()
        earned_codes={r['code'] for r in con.execute('SELECT code FROM achievements WHERE bowler_id=?',(bid,))}
        honours=con.execute("""SELECT title,detail,placing,created_at FROM career_honours
              WHERE bowler_id=? ORDER BY id DESC LIMIT 30""",(bid,)).fetchall()
        origins=con.execute('SELECT accuracy,style,flair,consistency,spin,nerves FROM bowler_origins WHERE bowler_id=?',(bid,)).fetchone()
        games=totals.get('games',0)
        recent=[dict(r) for r in reversed(history)]
        milestones=[{'title':title,'detail':detail,'target':target,'current':totals.get(stat,0),
                     'earned':code in earned_codes} for code,title,detail,stat,target in MILESTONES]
        return {'name':bowler['name'],'rank':bowler['rank'],'rank_title':rank_title(bowler['rank']),
                'xp':xp,'rank_percent':round(percent,1),'next_rank_xp':next_xp,
                'credits':(progress['credits'] or 0) if progress else 0,
                'cosmetic_xp':(cosmetic['cosmetic_xp'] or 0) if cosmetic else 0,
                'statistics':totals,'average':round(totals.get('total_pins',0)/games,2) if games else None,
                'recent':recent,'recent_average':round(sum(r['score'] for r in recent)/len(recent),2) if recent else None,
                'timeline':[dict(r) for r in timeline],
                'tendencies':[dict(r) for r in tendencies if r['stat'] in ATTRS],
                'trophies':[{k:r[k] for k in ('title','detail','earned_at')} for r in trophies],
                'achievement_count':len(earned_codes),'honours':[dict(r) for r in honours],
                'origins':dict(origins) if origins else None,'milestones':milestones}
