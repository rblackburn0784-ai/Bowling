"""Gutter Saints public web foundation (v2.9.7).

Read-only landing page + character gallery. No web-side bowling, account
impersonation, authentication shortcuts or progression writes are exposed.
The Discord bot remains the only game-state writer for this release.
"""
import html
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from config import DB_PATH, ROOT
from services.bowler_sprites import installed_sprites, sprite_label, has_sequence
from services.railway_migration import migration_verified
from services.ball_sprites import BALL_VARIANTS

VERSION = '2.9.9h1'
ART_DIR = ROOT / 'assets'
SPRITE_KEY = re.compile(r'[a-z0-9][a-z0-9_]{0,39}\Z')

def _database_flag():
    return os.getenv('BOWLING_DATA_READY', '0') == '1'

def _bot_flag():
    return os.getenv('RAILWAY_RUN_BOT', '0') == '1'

def migration_ready():
    """Require a verified private import before any Railway Discord startup."""
    return _database_flag() and migration_verified(DB_PATH)

def _public_totals():
    if not migration_ready():
        return {'bowlers': None, 'games': None}
    try:
        database_uri = 'file:' + quote(str(DB_PATH.resolve()), safe='/:') + '?mode=ro'
        with sqlite3.connect(database_uri, uri=True, timeout=2) as db:
            bowlers = int(db.execute('SELECT COUNT(*) FROM bowlers').fetchone()[0])
            games = int(db.execute("SELECT COUNT(*) FROM games WHERE status='completed'").fetchone()[0])
            return {'bowlers': bowlers, 'games': games}
    except sqlite3.Error:
        return {'bowlers': None, 'games': None}

def _page(discord_connected, data_ready, totals):
    cards = []
    for key in installed_sprites():
        if not SPRITE_KEY.fullmatch(key):
            continue
        title = html.escape(sprite_label(key))
        url = '/art/sprites/' + quote(key) + '/1.png'
        cards.append(
            f'<article class="bowler"><div class="portrait">'
            f'<img src="{url}" loading="lazy" width="210" height="244" '
            f'alt="Bowling character {title}"></div><h3>{title}</h3></article>'
        )
    if not cards:
        cards = ['<p>Character artwork is being prepared.</p>']
    state = ('DISCORD CONNECTED' if discord_connected else
             'WEB PREVIEW · DISCORD NOT YET CONNECTED')
    data_line = ('Existing progress is connected.' if data_ready else
                 'Existing player records have not been imported yet.')
    total_text = ('—' if totals['bowlers'] is None else str(totals['bowlers']))
    games_text = ('—' if totals['games'] is None else str(totals['games']))
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Gutter Saints Bowling — a neon-lit Chicago bowling league.">
<meta name="theme-color" content="#080f1e">
<title>Gutter Saints Bowling · Under the Neon</title>
<style>
:root{color-scheme:dark;--bg:#080f1e;--surface:#12243a;--ink:#f4f4ee;--mute:#a7b8cc;--cyan:#54ddf4;--gold:#ffcf72}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
a{color:inherit;text-decoration:none}nav{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding:19px max(18px,calc((100vw - 1100px)/2));background:rgba(8,15,30,.96);border-bottom:1px solid #334b60}
.brand{font-weight:900;letter-spacing:.1em;font-size:.95rem}.brand span{color:var(--cyan)}.links{display:flex;gap:20px;font-size:.83rem;color:var(--mute)}
.hero{position:relative;min-height:420px;padding:90px 20px 70px;display:grid;place-items:center;text-align:center;background:linear-gradient(90deg,rgba(8,15,30,.89),rgba(8,15,30,.65)),url('/art/start.png') center/cover}
.hero>div{max-width:800px}.eyebrow{font-size:.73rem;letter-spacing:.23em;color:var(--cyan);font-weight:850}
h1{font-size:clamp(2.5rem,6.5vw,5rem);letter-spacing:-.055em;margin:15px 0 10px;line-height:1.04;text-shadow:0 4px 20px #050911}
.hero p{color:#d9e2ee;font-size:1.08rem;line-height:1.65}.pills{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin:23px 0}
.pill{border:1px solid #3a7384;border-radius:20px;padding:8px 14px;background:rgba(8,28,42,.8);font-size:.74rem;letter-spacing:.04em}
.cta{display:inline-block;border-radius:9px;margin:12px 4px;padding:13px 18px;font-weight:800;background:var(--cyan);color:#061321}
.cta.alt{background:transparent;color:#fff;border:1px solid #738da6}
.container{max-width:1100px;margin:auto;padding:50px 20px}
.kicker{color:var(--cyan);font-size:.72rem;font-weight:800;letter-spacing:.16em;text-transform:uppercase}
h2{margin:8px 0 12px;font-size:clamp(1.7rem,4vw,2.5rem)}
.sub{color:var(--mute);max-width:680px;line-height:1.6}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-top:-32px;position:relative}
.stat,.feature{padding:23px;background:#111f32;border:1px solid #28435b;border-radius:12px}
.stat strong{font-size:1.8rem;color:var(--gold)}.stat span{display:block;font-size:.8rem;color:var(--mute);margin-top:4px}
.features{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-top:25px}
.feature h3{margin:8px 0;color:#fff}.feature p{font-size:.92rem;line-height:1.5;color:var(--mute)}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:16px;margin-top:24px}
.bowler{background:linear-gradient(#142942,#0a1626);border:1px solid #284e66;border-radius:12px;overflow:hidden;text-align:center}
.portrait{background:radial-gradient(ellipse at 50% 90%,#1c6074 0%,#102438 43%,#081322 100%);height:230px;display:flex;align-items:end;justify-content:center}
.portrait img{max-width:100%;max-height:223px;object-fit:contain}
.bowler h3{font-size:.79rem;padding:3px 7px 13px;margin:0;font-weight:650}
.note{margin-top:20px;color:var(--mute);font-size:.9rem}
footer{padding:35px 20px;border-top:1px solid #22364a;text-align:center;color:#8ba0b6;font-size:.84rem}
@media(max-width:640px){.links{gap:10px}.links a:last-child{display:none}.stats,.features{grid-template-columns:1fr}.hero{padding:65px 18px 62px;min-height:390px}.container{padding:38px 15px}.gallery{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
</style></head>
<body><nav><a class="brand" href="/">🎳 GUTTER <span>SAINTS</span></a><div class="links"><a href="/club">Connected Club</a><a href="#bowlers">Bowlers</a><a href="/club/competitions">Competitions</a></div></nav>
<section class="hero"><div><div class="eyebrow">CHICAGO AFTER DARK · THE LANES NEVER SLEEP</div>
<h1>STRIKE LIKE<br> A SAINT.</h1>
<p>Welcome to Gutter Saints Bowling. Choose your style, build your legacy, and compete for the top spot under the neon.</p>
<div class="pills"><span class="pill">🎥 LIVE-STYLE BROADCASTS</span><span class="pill">🏆 TOURNAMENTS</span><span class="pill">🎳 20 CUSTOM BOWLERS</span></div>
<a class="cta" href="/club">Enter the Bowling Club</a><a class="cta alt" href="#bowlers">Meet the Bowlers</a>
</div></section>
<main><div class="container"><div class="stats">
<div class="stat"><strong>20</strong><span>Playable character styles</span></div>
<div class="stat"><strong>""" + total_text + """</strong><span>Registered bowlers</span></div>
<div class="stat"><strong>""" + games_text + """</strong><span>Completed matches</span></div></div></div>
<section class="container" id="experience"><div class="kicker">The Gutter Saints Experience</div><h2>More than just ten pins.</h2>
<p class="sub">The Discord game is the competition engine. The new Railway site is the beginning of one connected home for your bowler, records and matches.</p>
<div class="features"><article class="feature"><h3>🎳 Your Bowler</h3><p>Create a character, develop six attributes and chase your personal best.</p></article>
<article class="feature"><h3>📺 Broadcast Studio</h3><p>Three views of the lane, animated pinfall and signature replay moments.</p></article>
<article class="feature"><h3>🏆 The Competition</h3><p>Rankings, teams, seasonal contests, trophies and career milestones.</p></article></div></section>
<section class="container" id="bowlers"><div class="kicker">Choose your look</div><h2>The Bowler Line-up</h2>
<p class="sub">Twenty distinctive bowlers with full five-frame animations and a separate victory pose. Selection and saving are currently handled in Discord.</p>
<div class="gallery">""" + ''.join(cards) + """</div></section>
<section class="container" id="future"><div class="kicker">Your Connected Club</div><h2>Discord today. Career dashboards on the web.</h2>
<p class="sub">Read-only career dashboards, competition tables and live match summaries are built. Discord sign-in activates after OAuth credentials and the verified player database are configured. Bowling deliveries remain controlled by Discord.</p>
<p class="note"><strong>Service status:</strong> """ + html.escape(state) + """ · """ + html.escape(data_line) + """</p></section></main>
<footer>GUTTER SAINTS BOWLING · RAILWAY FOUNDATION v""" + VERSION + """ · BUILT FOR THE LANE</footer></body></html>"""

@web.middleware
async def security_headers(request, handler):
    from services import web_oauth,web_account,standalone_accounts
    import asyncio
    token=None
    try:
        if request.path.startswith(('/club','/auth/','/api/')) and 'club_oauth' in request.app:
            manager=request.app['club_oauth']
            cookie=request.cookies.get(web_oauth.COOKIE_NAME)
            session=manager.identify_session(cookie)
            if session and session.local_epoch is not None:
                valid=await asyncio.to_thread(standalone_accounts.session_valid,session.discord_id,session.local_epoch)
                if not valid:
                    manager.sessions.pop(cookie,None)
                    session=None
                elif request.path.startswith('/club/play'):
                    token=web_account.local_write_identity.set((session.discord_id,session.local_epoch))
            request['verified_club_session']=session
        response = await handler(request)
    except web.HTTPException as error:
        # Include security and cache headers even on 401/403/404 and OAuth redirects.
        response = error
    finally:
        if token is not None:web_account.local_write_identity.reset(token)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Cache-Control'] = ('no-store' if request.path.startswith(('/api/','/auth/','/club')) else 'public, max-age=300')
    response.headers['Vary'] = 'Cookie'
    response.headers['Content-Security-Policy'] = (
        "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return response

def create_public_app(discord_bot=None):
    app = web.Application(middlewares=[security_headers])
    app['discord_bot'] = discord_bot

    async def health(_):
        return web.json_response({'status': 'ok', 'version': VERSION})

    async def ready(_):
        connected = bool(discord_bot and discord_bot.is_ready())
        ready_now = connected and migration_ready()
        return web.json_response({'status': 'ready' if ready_now else 'not_ready',
            'discord_connected': connected, 'data_ready': migration_ready()},
            status=200 if ready_now else 503)

    async def overview(_):
        connected = bool(discord_bot and discord_bot.is_ready())
        totals = _public_totals()
        return web.json_response({'version': VERSION, 'discord_connected': connected,
            'data_ready': migration_ready(), 'characters': len(installed_sprites()),
            'totals': totals})

    async def index(_):
        connected = bool(discord_bot and discord_bot.is_ready())
        return web.Response(text=_page(connected, migration_ready(), _public_totals()),
            content_type='text/html', charset='utf-8')

    async def sprite(request):
        key = request.match_info['key']
        file_name = request.match_info['name']
        if not SPRITE_KEY.fullmatch(key) or key not in installed_sprites():
            raise web.HTTPNotFound()
        if file_name not in ('1.png','cheer.png'):
            raise web.HTTPNotFound()
        path = ART_DIR / 'sprites' / key / file_name
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def broadcast_art(request):
        key = request.match_info['name']
        paths = {'lane':'lane/gutter_saints_empty.png','overhead':'cameras/overhead_empty.png',
                 'pit':'cameras/pit_empty.png','standing':'pins/vertical/standing.png'}
        paths.update({'overhead-'+str(n):'pins/overhead/pin_'+str(n)+'.png' for n in range(1,11)})
        paths.update({'ball-'+name[:-4]:'balls/'+name for variants in BALL_VARIANTS.values() for name in variants})
        name = paths.get(key)
        if name is None or not (ART_DIR / name).is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(ART_DIR / name)

    async def broadcast_sprite(request):
        key, frame = request.match_info['key'], request.match_info['frame']
        if not SPRITE_KEY.fullmatch(key) or frame not in ('1','2','3','4','5','cheer') or not has_sequence(key):
            raise web.HTTPNotFound()
        path = ART_DIR / 'sprites' / key / (frame+'.png')
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def start_art(_):
        path = ART_DIR / 'scoreboards' / 'start.png'
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def robots(_):
        return web.Response(text='User-agent: *\nDisallow: /\n', content_type='text/plain')

    app.router.add_get('/', index)
    app.router.add_get('/healthz', health)
    app.router.add_get('/readyz', ready)
    app.router.add_get('/api/v1/public/overview', overview)
    app.router.add_get('/art/start.png', start_art)
    app.router.add_get('/art/broadcast/{name}.png', broadcast_art)
    app.router.add_get('/art/broadcast/sprite/{key}/{frame}.png', broadcast_sprite)
    app.router.add_get('/art/sprites/{key}/{name}', sprite)
    app.router.add_get('/robots.txt', robots)
    from services.web_club_ui import register_club_routes
    register_club_routes(app, migration_ready)
    return app
