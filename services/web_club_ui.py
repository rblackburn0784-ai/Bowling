"""Connected Bowling Club: mobile pages, Discord OAuth and read-only APIs."""
import html
import asyncio
import hmac
from urllib.parse import urlsplit
import os
import sqlite3
from pathlib import Path
from urllib.parse import quote
from aiohttp import web
from services import web_club
from services import web_oauth, web_account, rookie_builder, web_locker, web_career, web_practice, web_friendly, web_competitions, standalone_accounts
from services.lane_physics import PATTERNS
from services.equipment import BALLS
from services.bowler_sprites import installed_sprites, sprite_label
from config import DEFAULT_STAT_BUDGET, CREATION_MIN_STAT, CREATION_MAX_STAT
from services.cutover_readiness import public_status
from services.web_broadcast_ui import render as broadcast_panel
from services.bowler_sprites import has_sequence

SCHEME = 'https'
REFRESH_SECONDS = 12


def _h(value):
    return html.escape(str(value), quote=True)


def _shell(title, content, session=None, refresh=False, login_available=False):
    user = '<a class="navlink" href="/club/me">My Bowler</a>' if session else ''
    user += '<a class="navlink" href="/club/play"' + (' aria-current="page"' if title=='Player Hub' else '') + '>Player Hub</a>'
    auth = ('<a class="pill" href="/auth/discord/start">Sign in with Discord</a>'
            if login_available else '<span class="tag" role="status">Club preview</span>')
    if not session and standalone_accounts.enabled():
        auth += ' <a class="pill" href="/auth/player/login">Player login</a>'
    if session:
        auth = '<span class="user">' + _h(session.display_name) + '</span>'
    active = {'Connected Club':'/club','Competitions':'/club/competitions',
              'Live Alley':'/club/live','My Bowler':'/club/me',
              'Connection Status':'/club/connection','Player Hub':'/club/play','Create Bowler':'/club/play/create','Equipment Locker':'/club/play/locker','Career Dashboard':'/club/play/career','Practice Alley':'/club/play/practice','Friendly Challenges':'/club/play/friendly','Competition Centre':'/club/play/competitions'}.get(title)
    def nav(label,path):
        marker = ' aria-current="page"' if active == path else ''
        return '<a class="navlink" href="' + path + '"' + marker + '>' + label + '</a>'
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#08101f">
<meta name="description" content="Gutter Saints Bowling — your connected club.">
<title>""" + _h(title) + """ · Gutter Saints</title>""" + (
    '<script defer src="/club/spectator.js"></script>' if refresh else ''
) + """<style>
:root{color-scheme:dark;--bg:#080f1e;--panel:#12243a;--panel2:#172e45;--line:#31506a;
--ink:#f6f7f4;--muted:#b6c7d8;--cyan:#60e2f5;--amber:#ffd081}
*{box-sizing:border-box}html{scroll-behavior:smooth}
:focus-visible{outline:3px solid var(--amber);outline-offset:3px}
.skip{position:absolute;top:-90px;left:12px;z-index:99;padding:12px;background:var(--cyan);color:#081320;border-radius:8px}
.skip:focus{top:8px}[aria-current="page"]{color:var(--cyan);font-weight:850;text-decoration:underline;text-underline-offset:6px}
.preview-strip{margin:0 0 26px;border:1px solid #486179;border-left:4px solid var(--amber);background:#13243a;border-radius:10px;padding:13px 16px;color:#f7e5c0;line-height:1.5}
.preview-strip strong{display:block;color:var(--amber);margin-bottom:3px}.preview-strip p{margin:0;color:var(--muted);font-size:.87rem}
.button[aria-disabled="true"]{opacity:.62;cursor:not-allowed}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
body{background:radial-gradient(ellipse at 65% -15%,#173d58,transparent 57%),var(--bg);color:var(--ink);
font-family:system-ui,-apple-system,'Segoe UI',sans-serif;margin:0;min-height:100vh}
nav{background:#091524ed;border-bottom:1px solid #31506a;display:flex;align-items:center;
justify-content:space-between;gap:14px;padding:16px max(14px,calc((100vw - 1050px)/2))}
.brand{font-weight:900;letter-spacing:.08em;font-size:.94rem}.brand span{color:var(--cyan)}
a{text-decoration:none;color:inherit}.navlink{color:var(--muted);font-size:.85rem}
.navitems{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.navitems a{min-height:36px;display:inline-flex;align-items:center}.navitems .tag{display:inline-flex;align-items:center;min-height:30px}
.pill,.button{border:1px solid #59cde0;border-radius:8px;padding:10px 13px;font-size:.85rem;
font-weight:750;background:#102e40;color:#c8faff;display:inline-block}
.button{background:var(--cyan);color:#081320;border-color:var(--cyan)}
.user{font-size:.8rem;color:var(--amber)}
main{max-width:1050px;padding:42px 18px 70px;margin:auto}
.kicker{font-size:.74rem;text-transform:uppercase;letter-spacing:.19em;color:var(--cyan);font-weight:800}
h1{font-size:clamp(2rem,6vw,3.4rem);margin:10px 0 12px;letter-spacing:-.045em;line-height:1.1}
h2{font-size:1.3rem;margin:5px 0 18px}h3{font-size:1rem;margin:9px 0}
.lead{max-width:690px;color:var(--muted);line-height:1.6;margin-bottom:26px}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:22px 0}
.card{background:linear-gradient(145deg,var(--panel2),var(--panel));border:1px solid var(--line);
border-radius:14px;padding:20px;min-width:0}
.card p{color:var(--muted);font-size:.89rem;line-height:1.5}
.card strong.metric{font-size:1.9rem;display:block;color:var(--amber)}
.card a{color:var(--cyan);font-weight:750}
.state{border:1px solid var(--line);border-radius:11px;padding:22px;
background:#0d1b2b;line-height:1.6;color:var(--muted);margin:20px 0}
.profile{display:grid;grid-template-columns:220px 1fr;gap:22px;align-items:center;margin:24px 0}
.portrait{height:275px;background:radial-gradient(ellipse at 50% 85%,#28627a,#0d1b2b 70%);
border:1px solid var(--line);border-radius:12px;display:grid;place-items:end center;overflow:hidden}
.portrait img{max-width:100%;max-height:265px;object-fit:contain}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.stat{border:1px solid var(--line);background:#0b1a2a;border-radius:8px;padding:12px}
.stat span{display:block;color:var(--muted);font-size:.76rem}.stat b{font-size:1.4rem;color:var(--amber)}
.section{margin-top:36px}
.list{list-style:none;padding:0;margin:0}.list li{padding:11px 0;border-bottom:1px solid #2c4660;
font-size:.91rem;color:#dbe9f5}
.broadcast{margin:15px 0}.broadcast-header{display:flex;gap:8px;justify-content:space-between;align-items:center;flex-wrap:wrap}.broadcast-grid{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-top:8px}.broadcast-right{display:grid;gap:5px}.broadcast-camera{position:relative;overflow:hidden;border-radius:7px;background:#101e2d}.camera-plate{width:100%;height:100%;object-fit:fill;display:block}.hero{aspect-ratio:941/1672}.overhead,.pit{aspect-ratio:1}.camera-label{position:absolute;top:5px;left:5px;background:#08101fdd;padding:3px 6px;font-size:.65rem}.deck-pin{position:absolute;width:8%;height:15%;object-fit:contain;object-position:bottom;transform:translate(-50%,-100%);transition:opacity .25s}.overhead .deck-pin{width:9%;height:12%;transform:translate(-50%,-50%);object-position:center}.hero .deck-pin{width:6%;height:6%}.pin-hidden{opacity:0}.broadcast-bowler{position:absolute;left:50%;bottom:5%;height:31%;max-width:80%;object-fit:contain;transform:translateX(-50%)}@media(prefers-reduced-motion:reduce){.deck-pin{transition:none}}.cinematic-ball{position:absolute;height:auto;aspect-ratio:1;object-fit:contain;z-index:5;filter:drop-shadow(0 2px 2px #000)}.cinematic-banner{text-align:center;background:#17394c;border:1px solid #f4c36a;border-radius:8px;color:#ffe0a2;padding:9px;font-size:clamp(1rem,3vw,2rem);font-weight:900;letter-spacing:.08em}.pin-impact{animation:pin-fall .32s ease-in forwards}@keyframes pin-fall{to{opacity:0;rotate:72deg;scale:.75}}.broadcast:fullscreen,.broadcast-expanded{background:#080f1e;padding:12px;overflow:auto;margin:0}.broadcast-expanded{position:fixed;inset:0;z-index:100}.broadcast:fullscreen .broadcast-grid,.broadcast-expanded .broadcast-grid{max-width: min(100%,950px);margin:10px auto;grid-template-columns:1fr .88fr;align-items:start}.broadcast-right{align-content:start}.broadcast-grid{grid-template-columns:1fr .88fr;align-items:start}@media(max-width:480px){.broadcast-header .pill{font-size:.72rem;padding:8px}.camera-label{font-size:.55rem}}@media(prefers-reduced-motion:reduce){.pin-impact{animation:none}}.studio-match{margin-bottom:16px}.studio-roster{display:flex;gap:8px;overflow:auto;margin:10px 0}.studio-player{flex:0 0 110px;min-width:0;background:#0b1928;border:1px solid #31506a;border-radius:8px;text-align:center;padding:8px;display:grid;gap:4px}.studio-player img{width:100%;height:96px;object-fit:contain}.studio-player strong,.studio-player span{overflow-wrap:anywhere}.studio-player span{font-size:.72rem;color:var(--muted)}.studio-opening{position:relative;border-radius:10px;overflow:hidden;background:#0c1927}.studio-opening img{width:100%;max-height:260px;object-fit:cover;display:block}.studio-opening strong{display:block;padding:10px;color:var(--amber)}.studio-perfect{font-size:clamp(1.2rem,4vw,2.6rem);color:#ffe0a2;border:1px solid #ffd081;padding:18px;text-align:center;font-weight:900}.studio-match:fullscreen,.studio-match.broadcast-expanded{background:#080f1e;padding:12px;overflow:auto;margin:0}.studio-match:fullscreen .broadcast-grid,.studio-match.broadcast-expanded .broadcast-grid{max-width:800px;margin:10px auto}.broadcast-camera.director-focus{outline:2px solid var(--amber);outline-offset:-2px}.auto-replay{display:flex;gap:8px;align-items:center;margin:0 0 14px;color:var(--muted)}.account-form{display:grid;gap:14px;max-width:520px} .account-form{min-width:0}.account-form input,.account-form select,.account-form textarea{min-width:0;max-width:100%}.account-form button{justify-self:start}@media(max-width:640px){nav{flex-wrap:wrap;justify-content:flex-start}nav .pill{white-space:normal}.account-form button{width:100%}.account-form input,.account-form select,textarea[readonly]{font-size:16px}.account-form{width:100%}}.account-form label{display:grid;gap:6px}.account-form input,.account-form select,textarea[readonly]{width:100%;padding:10px;background:var(--panel2);color:var(--ink);border:1px solid var(--line);border-radius:6px;font:inherit}.competition-detail{margin:12px 0}.competition-detail summary{cursor:pointer;padding:8px 0}.competition-action{margin:8px 0}.competition-action input:not([type=hidden]){padding:8px;color:var(--ink);background:var(--panel2);border:1px solid var(--line);border-radius:6px}.friendly-action{margin:8px 0}.friendly-action input:not([type=hidden]),.friendly-action select{padding:8px;color:var(--ink);background:var(--panel2);border:1px solid var(--line);border-radius:6px}.practice-action{margin:12px 0}.practice-action select{padding:8px;color:var(--ink);background:var(--panel2);border:1px solid var(--line);border-radius:6px}.practice-bowl{width:100%;font-size:1.15rem;padding:15px}.career-graph{display:flex;align-items:stretch;gap:5px;overflow-x:auto;padding:12px 0}.career-column{flex:1 0 30px;min-width:30px;display:grid;grid-template-rows:20px 130px 20px;text-align:center;font-size:.68rem}.career-track{background:#08101f;display:flex;align-items:end}.career-track div{background:var(--cyan);width:100%;border-radius:4px 4px 0 0}.career-column small{color:var(--muted)}progress,meter{accent-color:var(--cyan);width:100%}.locker-ball meter{width:100%;accent-color:var(--cyan)}.locker-ball img{height:90px;object-fit:contain}.rookie-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:10px}.rookie-sprite{display:grid;gap:4px;text-align:center;padding:7px;border:1px solid var(--line);border-radius:8px;cursor:pointer}.rookie-sprite:has(input:checked){border:2px solid var(--cyan);background:#17394c}.rookie-sprite img{width:100%;height:110px;object-fit:contain}.rookie-sprite input{justify-self:center}.rookie-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:12px}#rookie-builder input:not([type=radio]),#rookie-builder select{display:block;width:100%;max-width:360px;padding:10px;border:1px solid var(--line);border-radius:6px;background:var(--panel2);color:var(--ink);font:inherit}#rookie-builder label{display:block;margin:7px 0}#rookie-builder .rookie-sprite{display:grid}.spectator-bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:18px}.scorecards{overflow-x:auto;margin-top:12px}.scorecards td small{display:block;color:var(--muted)}.tablewrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.82rem}
th{text-align:left;color:var(--cyan);font-size:.73rem;text-transform:uppercase;letter-spacing:.04em}
thead{background:#142b42}tbody tr:nth-child(even){background:#152a3a}
table{font-variant-numeric:tabular-nums}
td,th{padding:10px 9px;border-bottom:1px solid #29445c;white-space:nowrap}
td:first-child{white-space:normal}td.num,th.num{text-align:right}
.muted{color:var(--muted)}.tag{font-size:.7rem;background:#213d53;border-radius:10px;padding:4px 9px;color:var(--amber)}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:18px}
button{font:inherit;cursor:pointer}footer{text-align:center;padding:28px;color:#819db4;border-top:1px solid #254057;font-size:.8rem}
@media(max-width:720px){nav{align-items:flex-start;flex-direction:column}.navitems{gap:11px}.grid{grid-template-columns:1fr}
.profile{grid-template-columns:1fr}.portrait{height:235px;max-width:220px}.portrait img{max-height:230px}
.stats{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:30px 13px 55px}}
</style></head><body>
<a class="skip" href="#main-content">Skip to content</a>
<nav aria-label="Club navigation"><a class="brand" href="/">🎳 GUTTER <span>SAINTS</span></a>
<div class="navitems">""" + (nav('Club','/club') + nav('Competitions','/club/competitions') +
    nav('Live Alley','/club/live') + nav('Connection','/club/connection') +
    user + auth) + """</div></nav>
<main id="main-content" tabindex="-1">""" + content + """</main><footer>GUTTER SAINTS BOWLING · CONNECTED CLUB v2.9.9h1 · SERVER-AUTHORITATIVE PROGRESS</footer>
</body></html>"""


def _not_imported():
    return ('<div class="state"><h3>Player records not connected yet</h3>'
            '<p>The Railway database has not been migrated from the existing Discord game. '
            'This site is running in safe preview mode; existing careers remain untouched.</p>'
            '<a class="pill" href="/club/connection">Connection Status</a> '
            '<a class="pill" href="/club">Back to Club</a></div>')


def _club_page(ready, oauth_ready, connected):
    login = ('<a href="/club/me" class="button">Open My Bowler</a>' if connected else
             '<a href="/auth/discord/start" class="button">Connect Discord</a>' if ready and oauth_ready else
             '<span class="button" aria-disabled="true">Discord connection pending</span>')
    note = ('Your migrated game database is available.' if ready else
            'Preview only · The original player database is not migrated yet.')
    preview = ('' if ready else
        '<aside class="preview-strip" role="status"><strong>Preview mode — player data protected</strong>'
        '<p>The club is online, but your existing player database has not been migrated. '
        'No careers or scores are being reset.</p></aside>')
    return (preview + '<div class="kicker">Chicago · The bowling club</div><h1>YOUR LANE. YOUR LEGACY.</h1>'
            '<p class="lead">Every strike has a story. Follow your bowler, climb league tables '
            'and see competitive matches as they happen. The Discord game remains in charge of the results.</p>'
            '<div class="grid">'
            '<div class="card"><h3>🎳 My Bowler</h3><p>Career attributes, achievements, progression '
            'and recent scores.</p><a href="/club/me">View my profile</a></div>'
            '<div class="card"><h3>🏆 Competitions</h3><p>Seasons, standings and tournament '
            'activity from the same game data.</p><a href="/club/competitions">View competitions</a></div>'
            '<div class="card"><h3>📺 Live Alley</h3><p>Watch competitive match progress '
            'without triggering any extra deliveries.</p><a href="/club/live">See live matches</a></div>'
            '</div><div class="actions">' + login +
            '<a class="pill" href="/#bowlers">Explore 20 Bowlers</a>'
            '<a class="pill" href="/club/connection">Connection Status</a><a class="pill" href="/club/play">Player Hub</a></div>'
            '<p class="lead">' + _h(note) + '</p>')


def _table(headers, rows):
    if not rows:
        return '<p class="muted">No results recorded yet.</p>'
    title = '<tr>' + ''.join('<th scope="col">' + _h(col) + '</th>'
                               for col in headers) + '</tr>'
    body = ''.join('<tr>' + ''.join('<td class="' + ('num' if isinstance(v,(int,float)) else '') + '">' +
                                  _h(v if v is not None else '—') + '</td>'
                                  for v in row) + '</tr>' for row in rows)
    return '<div class="tablewrap"><table><thead>' + title + '</thead><tbody>' + body + '</tbody></table></div>'


def _personal_page(data, session):
    if data is None:
        return '<div class="kicker">My Bowler</div><h1>YOUR CAREER</h1>' + _not_imported()
    if not data['bowler']:
        return ('<div class="kicker">My Bowler</div><h1>WELCOME TO THE CLUB</h1>'
                '<div class="state">Account connected as <strong>' + _h(session.display_name) +
                '</strong>, but no linked bowler exists yet. Create one in Discord with /menu; '
                'or use the website Rookie Builder; it will appear here automatically.</div>')
    b = data['bowler']
    sprite = b.get('sprite_key')
    if isinstance(sprite, str) and re_sprite(sprite):
        portrait = '<img alt="Your bowler" src="/art/sprites/' + quote(sprite) + '/1.png">'
    else:
        portrait = '<div class="muted" style="align-self:center;padding:30px">🎳 Your Bowler</div>'
    stats = data.get('statistics') or {}
    progress = data.get('progress') or {}
    earned = stats.get('games') or 0
    avg = round((stats.get('total_pins') or 0) / earned, 1) if earned else '—'
    details = ''.join('<div class="stat"><span>' + _h(label) + '</span><b>' + _h(b.get(key, '—')) +
                      '</b></div>' for label, key in [
                          ('Accuracy','accuracy'),('Style','style'),('Flair','flair'),
                          ('Consistency','consistency'),('Spin','spin'),('Nerves','nerves')])
    metrics = ''.join('<div class="stat"><span>' + _h(label) + '</span><b>' + _h(value) +
                      '</b></div>' for label, value in [
                          ('Games',stats.get('games','—')),('Average',avg),
                          ('High Game',stats.get('high_game','—')),('Strikes',stats.get('strikes','—')),
                          ('Spares',stats.get('spares','—')),('Career XP',progress.get('xp','—'))])
    recents = [(x.get('score'),x.get('strikes'),x.get('spares'),
                str(x.get('created_at',''))[:10]) for x in data['recent']]
    honours = '<ul class="list">' + ''.join('<li>🏅 <strong>' + _h(x['title']) + '</strong> ' +
              _h(x.get('detail') or '') + '</li>' for x in data['honours']) + '</ul>' if data['honours'] else '<p class="muted">No honours awarded yet.</p>'
    achievements = '<ul class="list">' + ''.join('<li>⭐ <strong>' + _h(x['title']) + '</strong></li>' for x in data['achievements']) + '</ul>' if data['achievements'] else '<p class="muted">Achievements are earned through Discord games.</p>'
    return ('<div class="kicker">My Bowler · Shared career</div><h1>' + _h(b['name']) +
            '</h1><p class="lead">Rank ' + _h(b['rank']) + ' · ' +
            ('Right-handed' if b['handedness'] == 'R' else 'Left-handed') +
            ' · Teams: ' + _h(', '.join(data['teams']) or 'Unassigned') + '</p>'
            '<div class="profile"><div class="portrait">' + portrait + '</div>'
            '<div><h2>Bowler Attributes</h2><div class="stats">' + details +
            '</div></div></div><section class="section"><h2>Career Scorecard</h2><div class="stats">' +
            metrics + '</div></section><section class="section"><h2>Recent Games</h2>' +
            _table(('Score','Strikes','Spares','Date'),recents) + '</section>'
            '<div class="grid section"><div class="card"><h2>Career Honours</h2>' + honours +
            '</div><div class="card"><h2>Achievements</h2>' + achievements +
            '</div><div class="card"><h2>My Progress</h2><p>Credits: <strong>' +
            _h(progress.get('credits','—')) + '</strong></p><p>Spent: ' +
            _h(progress.get('spent','—')) + '</p></div></div>')


def re_sprite(sprite):
    from services.bowler_sprites import installed_sprites
    return len(sprite) <= 40 and sprite in installed_sprites()


def _competitions_page(data):
    if data is None:
        return '<div class="kicker">League Office</div><h1>COMPETITIONS</h1>' + _not_imported()
    fragments = ['<div class="kicker">League Office</div><h1>STANDINGS & SEASONS</h1>',
                 '<p class="lead">Live standings from your Bowling database. '
                 'Scores can only change through the Discord game engine.</p>']
    if data['seasons']:
        fragments.append('<div class="actions">' + ''.join(
            '<span class="tag">' + _h(s['name']) + ' · ' + _h(s['status']) + '</span>'
            for s in data['seasons']) + '</div>')
    if not data['competitions']:
        fragments.append('<div class="state">No active or completed competitions yet.</div>')
    for entry in data['competitions']:
        standings = [(x['name'],x['played'],x['wins'],x['draws'],x['losses'],x['points'])
                     for x in entry['standings']]
        fragments.append('<section class="card section"><span class="tag">' +
                         _h(entry['state']) + '</span><h2>' + _h(entry['name']) +
                         '</h2><p>' + _h(entry['kind']) + ' · ' + _h(entry['entrant_type']) +
                         ' standings</p>' +
                         _table(('Entrant','P','W','D','L','Pts'),standings) + '</section>')
    if data['tournaments']:
        fragments.append('<section class="section"><h2>Tournaments</h2>' +
                         _table(('Tournament','Status','Format'),[
                             (t['name'],t['status'],t['format']) for t in data['tournaments']
                         ]) + '</section>')
    return ''.join(fragments)


def _scorecard(match):
    cards = match.get('scorecards', [])
    if not cards:
        return ''
    rows = []
    for card in cards:
        cells = []
        for frame in card['frames']:
            total = '—' if frame['cumulative'] is None else _h(frame['cumulative'])
            cells.append('<td>' + _h(frame['rolls']) + '<small>' + total + '</small></td>')
        cells.extend(['<td>—</td>'] * (10 - len(cells)))
        rows.append('<tr><td>' + _h(card['name']) + '</td>' + ''.join(cells) +
                    '<td>' + _h(card['confirmed_score']) + '</td></tr>')
    return ('<div class="scorecards"><table><thead><tr><th scope="col">Bowler</th>' +
            ''.join('<th scope="col">' + str(i) + '</th>' for i in range(1, 11)) +
            '<th scope="col">Confirmed</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def _recent_results(data):
    if not data:
        return ''
    return '<section class="section"><h2>Recent competition results</h2>' + _table(
        ('Competition','Home','Score','Away','Played (UTC)'),
        [(r['competition'],r['home'],str(r['home_score'])+' – '+str(r['away_score']),
          r['away'],r['played_at'] or '—') for r in data]) + '</section>'


def _spectator(content, live=False, autoplay=True):
    return ('<div class="spectator-bar"><span id="spectator-status" role="status" aria-live="polite">'
            'Automatic updates every 12 seconds</span><button class="pill" id="spectator-toggle" '
            'type="button" aria-pressed="false">Pause updates</button></div>'
            + ('<label class="auto-replay"><input id="auto-replay" type="checkbox"' + (' checked' if autoplay else '') + '> Auto replay latest delivery</label>' if live else '') +
            '<noscript><p>Automatic updates need JavaScript. Reload this page for the latest saved view.</p></noscript>'
            '<div id="spectator-content">' + content + '</div>')


def _competition_centre(data,session):
    writable=web_competitions.enabled()
    def form(op,fields,body):
        if not writable:return ''
        hidden=''.join('<input type="hidden" name="'+_h(k)+'" value="'+_h(v)+'">' for k,v in fields.items())
        return ('<form class="competition-action" method="post" action="/club/play/competitions">'
                '<input type="hidden" name="csrf" value="'+_h(session.csrf)+'"><input type="hidden" name="action" value="'+op+'">'+hidden+body+'</form>')
    def button(label):
        return '<button class="pill" type="submit">'+_h(label)+'</button>'
    result='<p class="lead">Shared league and tournament records. Ranked matches and official results are managed by the Discord competition director.</p>'
    if not writable:result+='<p class="state">Website management is disabled; competition records remain visible.</p>'
    result+='<section class="section"><h2>My teams</h2>'
    if data['can_create']:
        result+=form('create',{},'<label>Team name <input name="name" maxlength="32" required></label> '+button('Create team'))
    for t in data['teams']:
        result+='<article class="card"><h3>'+_h(t['name'])+'</h3><p>'+('Captain' if t['captain'] else 'Member')+(' · Roster protected' if t['locked'] else '')+'</p>'
        result+=_table(('Slot','Bowler'),[(r['slot'],r['name']) for r in t['roster']])
        if not t['locked']:
            if t['captain']:
                result+=form('invite',{'team':t['id']},'<label>Bowler name <input name="name" maxlength="32" required></label> '+button('Invite'))
            else:
                result+=form('leave',{'team':t['id']},button('Leave team'))
        result+='</article>'
    if not data['teams']:result+='<p class="muted">No team membership yet.</p>'
    for i in data['invites']:
        result+='<p>Invitation to '+_h(i['name'])+'</p>'+form('accept',{'token':i['token']},button('Accept'))+form('decline',{'token':i['token']},button('Decline'))
    result+='</section><section class="section"><h2>Competitions</h2>'
    for co in data['competitions']:
        result+='<details class="card competition-detail"><summary><strong>'+_h(co['name'])+'</strong> · '+_h(co['state'].title())+'</summary><p>'+_h(co['season'] or 'Independent competition')+' · '+_h(co['format'].replace('_',' '))+' · '+_h(co['entrant_type'])+'</p>'
        if data['admin'] and co['state']=='registration':
            result+=form('registration',{'competition':co['id'],'open':'0' if co['web_open'] else '1'},button('Close web registration' if co['web_open'] else 'Open web registration'))
        if co['state']=='registration' and co['web_open'] and co['format']!='groups_knockout':
            for choice in co['choices']:
                result+=('<p>'+_h(choice['name'])+' · Registered</p>' if choice['registered'] else
                         form('register',{'competition':co['id'],'entrant':choice['id']},button('Register '+choice['name'])))
        result+='<h3>Entrants</h3><p>'+_h(', '.join(r['name'] for r in co['entrants']) or 'None yet')+'</p>'
        result+='<h3>Standings</h3>'+_table(('Entrant','P','W','D','L','Points','Pin diff.'),[(r['name'],r['played'],r['wins'],r['draws'],r['losses'],r['points'],r['differential']) for r in co['standings']])
        result+='<h3>Fixtures & bracket</h3>'+_table(('Stage / bracket','Round','Home','Away','Score','Status','Winner','Scheduled UTC'),
          [(str(r['stage'] or 'Main')+' / '+r['bracket'],r['round_no'],r['home'] or 'TBD',r['away'] or 'TBD',
            str(r['home_score'])+' – '+str(r['away_score']) if r['home_score'] is not None and r['away_score'] is not None else '—',
            r['status'],r['winner'],r['scheduled_for']) for r in co['fixtures']])
        result+='</details>'
    return result+'</section><p><a class="pill" href="/club/play">Player Hub</a> <a class="pill" href="/club/competitions">Public standings</a> <a class="pill" href="/club/live">Live Alley</a></p>'


def _friendly_matches(data,session):
    result=[]
    for m in data['matches']:
        controls=''
        for flag,op,label in [('can_accept','accept','Accept'),('can_decline','decline','Decline'),
                              ('can_cancel','cancel','Cancel invite'),('can_bowl','bowl','BOWL'),
                              ('can_abandon','abandon','Abandon match')]:
            if m[flag] and web_friendly.enabled():
                controls+=('<form method="post" action="/club/play/friendly" class="friendly-action">'
                          '<input type="hidden" name="csrf" value="'+_h(session.csrf)+'">'
                          '<input type="hidden" name="match_id" value="'+_h(m['match_id'])+'">'
                          '<input type="hidden" name="revision" value="'+_h(m['revision'])+'">'
                          '<input type="hidden" name="action" value="'+op+'"><button class="'+
                          ('button' if op in ('bowl','accept') else 'pill')+'" type="submit">'+label+'</button></form>')
        g=m['game']
        detail=''
        if g:
            if m['status']=='complete':
                detail='<h3>'+('Winner: '+_h(g['winner']) if g['winner'] else 'Draw')+'</h3>'
                detail+=_table(('Bowler','Final score'),list(g['scores'].items()))
            else:
                detail='<h3>'+_h(g['turn'])+' · Frame '+_h(g['frame'])+' · Ball '+_h(g['ball'])+'</h3>'
                detail+='<p>'+('Your turn' if m['can_bowl'] else 'Waiting for your opponent')+'</p>'
            detail+=broadcast_panel(g['broadcast'])+_scorecard({'scorecards':g['scorecards']})
        result.append('<article class="card studio-match friendly-match" data-match-key="'+_h(m['match_id'])+
                      '" data-delivery-no="'+str(g['delivery_no'] if g else 0)+'"><span class="tag">'+_h(m['status'].title())+
                      '</span><h2>'+_h(m['host'])+' vs '+_h(m['guest'])+'</h2><p>'+_h(PATTERNS[m['lane']]['name'])+
                      ' · '+_h(m['updated_at'])+' UTC</p>'+detail+'<div class="actions">'+controls+'</div></article>')
    return ''.join(result) if result else '<p class="muted">No recent friendly challenges.</p>'


def _friendly_page(data,session):
    if not data['bowler']:
        return '<div class="state">Create a linked bowler before challenging players.</div><a class="button" href="/club/play">Player Hub</a>'
    if not web_friendly.enabled():
        return '<div class="state">Friendly challenges are not enabled yet.</div>'
    lanes=''.join('<option value="'+k+'">'+_h(p['name'])+'</option>' for k,p in PATTERNS.items())
    return ('<p class="lead">Private, unranked two-player games. No XP, career growth, achievements or standings. Invitations and inactive matches expire after 24 hours. When Discord shared challenges are enabled, use /shared_friendly to continue this same match on Discord.</p>'
            '<form class="card section friendly-action" method="post" action="/club/play/friendly">'
            '<h2>Invite a bowler</h2><input type="hidden" name="csrf" value="'+_h(session.csrf)+'">'
            '<input type="hidden" name="action" value="invite"><label>Opponent name <input name="opponent" required maxlength="32"></label> '
            '<label>Lane <select name="lane">'+lanes+'</select></label> <button type="submit" class="button">Send challenge</button></form>'
            '<p id="friendly-status" role="status">Updates every 5 seconds while this page is visible.</p>'
            '<div id="friendly-matches">'+_friendly_matches(data,session)+'</div>'
            '<p><a class="pill" href="/club/play/friendly">Refresh lobby</a> <a class="pill" href="/club/play">Player Hub</a></p>')


def _practice_page(data,session):
    if not data['bowler']:
        return '<div class="state">Create your bowler before practising.</div><a class="button" href="/club/play">Player Hub</a>'
    if not web_practice.enabled():
        return '<div class="state">Website practice is not enabled yet.</div><a class="button" href="/club/play">Player Hub</a>'
    game=data['game']
    base=('<input type="hidden" name="csrf" value="'+_h(session.csrf)+'"><input type="hidden" name="revision" value="'+
          _h(data['revision'])+'">')
    def form(op,body):
        return '<form method="post" action="/club/play/practice" class="practice-action">'+base+'<input type="hidden" name="action" value="'+op+'">'+body+'</form>'
    result='<p class="lead">Private practice · No XP, achievements, attribute growth, standings or career records.</p>'
    if game:
        if game['complete']:
            result+='<h2>GAME COMPLETE · '+_h(game['score'])+' / 300</h2>'
        else:
            result+='<h2>Frame '+_h(game['frame'])+' · Ball '+_h(game['ball'])+'</h2>'
        result+='<p>'+_h(PATTERNS[game['lane']]['name'])+' · Primary '+_h(BALLS[game['ball_key']].name)+' · Automatic plastic spares</p>'
        result+=broadcast_panel(game['broadcast'])+_scorecard({'scorecards':[game['scorecard']]})
        if not game['complete']:
            result+='<p>Next delivery rack: '+_h(', '.join(map(str,game['standing'])) or 'None')+'</p>'
            result+=form('bowl','<button class="button practice-bowl" type="submit">BOWL</button>')
        result+=form('abandon','<button class="pill" type="submit">'+('Clear result' if game['complete'] else 'Abandon practice')+'</button>')
    if not game or game['complete']:
        lanes=''.join('<option value="'+k+'">'+_h(p['name'])+'</option>' for k,p in PATTERNS.items())
        balls=''.join('<option value="'+k+'"'+(' selected' if k==data['primary_ball'] else '')+'>'+_h(b.name)+'</option>' for k,b in BALLS.items())
        result+=form('start','<section class="card section"><h2>New practice game</h2><label>Lane condition <select name="lane">'+lanes+
                     '</select></label> <label>Primary ball <select name="ball">'+balls+'</select></label> <button class="button" type="submit">Start practice</button></section>')
    return result+'<p><a class="pill" href="/club/play">Player Hub</a></p>'


def _career_page(d):
    if d is None:
        return '<div class="state">Create your bowler to begin your career.</div><a class="button" href="/club/play">Player Hub</a>'
    stats=d['statistics']
    xp_text=('Maximum rank' if d['next_rank_xp'] is None else str(d['xp'])+' / '+str(d['next_rank_xp'])+' total XP to next rank')
    metrics=[('Games',stats.get('games',0)),('Career average',d['average'] if d['average'] is not None else '—'),
             ('High game',stats.get('high_game',0)),('Perfect games',stats.get('perfect_games',0)),
             ('Strikes',stats.get('strikes',0)),('Spares',stats.get('spares',0)),
             ('Split conversions',stats.get('split_conversions',0)),('Clean games',stats.get('clean_games',0))]
    tiles=''.join('<div class="stat"><span>'+_h(label)+'</span><b>'+_h(v)+'</b></div>' for label,v in metrics)
    recent=d['recent']
    graph=('<div class="career-graph" aria-label="Recent game scores, chronological, scale zero to 300">'+
           ''.join('<div class="career-column"><span>'+_h(r['score'])+'</span><div class="career-track"><div style="height:'+
                   str(round(r['score']/300*100,2))+'%"></div></div><small>'+str(i+1)+'</small></div>' for i,r in enumerate(recent))+'</div>'
           if recent else '<p class="muted">No ranked games recorded yet.</p>')
    milestones=''.join('<div class="card"><strong>'+_h(m['title'])+'</strong><p>'+_h(m['detail'])+
                       '</p><meter min="0" max="'+str(m['target'])+'" value="'+str(max(0,min(m['current'],m['target'])))+
                       '"></meter><p>'+('Earned' if m['earned'] else _h(m['current'])+' / '+str(m['target']))+'</p></div>' for m in d['milestones'])
    return ('<h2>'+_h(d['name'])+' · '+_h(d['rank_title'])+'</h2><section class="card section"><h2>Rank '+_h(d['rank'])+
            '</h2><progress max="100" value="'+_h(d['rank_percent'])+'">'+_h(d['rank_percent'])+
            '%</progress><p>'+_h(xp_text)+'</p><p>Credits: '+_h(d['credits'])+' · Exhibition cosmetic XP: '+_h(d['cosmetic_xp'])+
            ' (non-ranking)</p></section><div class="stats">'+tiles+'</div>'+
            '<section class="section"><h2>Recent performance</h2><p>Last '+str(len(recent))+
            ' recorded ranked games · Average '+_h(d['recent_average'] if d['recent_average'] is not None else '—')+
            ' · Scores out of 300</p>'+graph+_table(('Score','Strikes','Spares','Date'),
            [(r['score'],r['strikes'],r['spares'],str(r['created_at'])[:10]) for r in reversed(recent)])+'</section>'+
            '<section class="section"><h2>Career timeline</h2>'+_table(('Milestone','Details','Date'),
            [(r['headline'],r['detail'],str(r['created_at'])[:10]) for r in d['timeline']])+'</section>'+
            '<section class="section"><h2>Career tendencies</h2><p>Recorded development evidence, not a prediction of your next shot.</p>'+
            _table(('Attribute','Tendency','Evidence'),[(r['stat'].title(),round(r['score'],2),r['evidence']) for r in d['tendencies']])+'</section>'+
            '<section class="section"><h2>Trophy cabinet · '+str(d['achievement_count'])+' achievements</h2>'+
            _table(('Achievement','Details','Earned'),[(r['title'],r['detail'],str(r['earned_at'])[:10]) for r in d['trophies']])+'</section>'+
            '<section class="section"><h2>Honours</h2>'+_table(('Honour','Details','Placing'),
            [(r['title'],r['detail'],r['placing']) for r in d['honours']])+'</section>'+
            '<section class="section"><h2>Milestone tracker</h2><div class="grid">'+milestones+'</div></section>'+
            '<p><a class="button" href="/club/play/locker">Equipment Locker</a> <a class="pill" href="/club/play/practice">Practice Alley</a> <a class="pill" href="/club/me">My Bowler</a> <a class="pill" href="/club/play">Player Hub</a></p>'+
            '<p class="muted">Practice games do not count here. Only committed ranked records contribute to these performance totals.</p>')


def _locker_page(session, state, writable):
    if state is None:
        return '<div class="state">Create your bowler before opening the locker.</div><a class="button" href="/club/play">Player Hub</a>'
    catalog=web_locker.catalog(state['name'])
    def form(kind,items):
        return ('<form method="post" action="/club/play/locker"><input type="hidden" name="csrf" value="'+
                _h(session.csrf)+'"><input type="hidden" name="kind" value="'+kind+
                '"><input type="hidden" name="expected" value="'+_h(state[kind])+'">'+
                '<div class="rookie-grid">'+items+'</div>'+
                ('<p><button class="button" type="submit">Save '+('character' if kind=='sprite' else 'primary ball')+'</button></p>' if writable else '')+'</form>')
    def radio(kind,key):
        return ('<input type="radio" name="choice" required value="'+_h(key)+'"'+
                (' checked' if state[kind]==key else '')+(' disabled' if not writable else '')+'>')
    sprites=''.join('<label class="rookie-sprite">'+radio('sprite',s['key'])+
                    '<img loading="lazy" alt="" src="/art/sprites/'+_h(s['key'])+'/1.png"><span>'+
                    _h(s['label'])+'</span>'+('<strong>Equipped</strong>' if s['key']==state['sprite'] else '')+'</label>'
                    for s in catalog['sprites'])
    balls=''.join('<label class="rookie-sprite locker-ball">'+radio('ball',b['key'])+
                  '<img loading="lazy" alt="" src="/art/broadcast/ball-'+_h(b['image'][:-4])+'.png"><strong>'+
                  _h(b['name'])+'</strong>'+('<span>Equipped</span>' if b['key']==state['ball'] else '')+
                  ''.join('<span>'+_h(k.title())+' '+str(round(b[k]*100))+'%</span><meter min="0" max="1" value="'+
                          _h(b[k])+'">'+_h(b[k])+'</meter>' for k in ('hook','length','control'))+'</label>'
                  for b in catalog['balls'])
    return ('<p class="lead">'+_h(state['name'])+' · Shared Discord and website equipment</p>'+
            ('' if writable else '<div class="state">Locker editing is not enabled. You can still browse your equipment.</div>')+
            '<section class="card section"><h2>Character wardrobe</h2>'+form('sprite',sprites)+'</section>'+
            '<section class="card section"><h2>Primary bowling ball</h2>'+form('ball',balls)+
            '<p>Automatic spare ball: <strong>Plastic</strong>. Engine equipment ratings are relative game values. Equipment changes do not alter a saved delivery or guarantee changes to an already-started match.</p></section>')


def _rookie_form(session, values=None, error=''):
    values = values or {}
    name = values.get('name','')
    hand = values.get('handedness','R')
    available = installed_sprites()
    if not available:
        return '<div class="state">No complete character art packs available.</div>'
    selected = values.get('sprite',available[0])
    choices = ''.join('<label class="rookie-sprite"><input required type="radio" name="sprite" value="'+
                      _h(key)+'"'+(' checked' if selected==key else '')+'><img loading="lazy" alt="" src="/art/sprites/'+
                      _h(key)+'/1.png"><span>'+_h(sprite_label(key))+'</span></label>' for key in available)
    fields = ''.join('<label>'+_h(k.title())+'<input required type="number" name="'+k+
                     '" min="'+str(CREATION_MIN_STAT)+'" max="'+str(CREATION_MAX_STAT)+'" step="1" value="'+
                     _h(values.get(k,DEFAULT_STAT_BUDGET//len(rookie_builder.STATS)))+'"></label>'
                     for k in rookie_builder.STATS)
    message = '<p role="alert" class="state">'+_h(error)+'</p>' if error else ''
    return (message+'<form id="rookie-builder" method="post" action="/club/play/create">'
            '<input type="hidden" name="csrf" value="'+_h(session.csrf)+'">'
            '<section class="card section"><h2>1. Identity</h2><label>Bowler name<input required name="name" maxlength="32" value="'+
            _h(name)+'"></label><label>Handedness<select name="handedness"><option value="R"'+
            (' selected' if hand=='R' else '')+'>Right</option><option value="L"'+
            (' selected' if hand=='L' else '')+'>Left</option></select></label></section>'
            '<section class="card section"><h2>2. Character</h2><div class="rookie-grid">'+choices+'</div></section>'
            '<section class="card section"><h2>3. Rookie attributes</h2><p>Rank 1 · Allocate exactly '+
            str(DEFAULT_STAT_BUDGET)+' points. Each attribute must be 5–25.</p><div class="rookie-stats">'+
            fields+'</div><p id="rookie-budget" role="status" aria-live="polite"></p></section>'
            '<button class="button" type="submit">Create Bowler</button> <a class="pill" href="/club/play">Cancel</a></form>')


def _preference_form(pref,session):
    selected = pref['replay_mode']
    return ('<section class="card section"><h2>Broadcast preferences</h2>'
            '<form method="post" action="/club/play/settings"><input type="hidden" name="csrf" value="'+
            _h(session.csrf)+'"><input type="hidden" name="revision" value="'+_h(pref['revision'])+'">'
            '<label for="replay-mode">Latest-delivery replay</label> '
            '<select id="replay-mode" name="replay_mode"><option value="automatic"'+
            (' selected' if selected=='automatic' else '')+'>Automatic</option><option value="manual"'+
            (' selected' if selected=='manual' else '')+'>Manual</option></select> '
            '<button type="submit" class="pill">Save preference</button></form>'
            '<p>Applies when you open Live Alley while signed in. Does not affect other players or game results.</p></section>')


def _roster(roster):
    cards = []
    for player in roster:
        key = player.get('sprite')
        portrait = ('<img src="/art/broadcast/sprite/'+_h(key)+'/1.png" alt="">' if key and has_sequence(key) else '')
        cards.append('<div class="studio-player">'+portrait+'<strong>'+_h(player['name'])+
                     '</strong><span>'+_h(player.get('team') or 'Individual bowler')+'</span></div>')
    return '<div class="studio-roster">'+''.join(cards)+'</div>' if cards else ''


def _studio_finals(data, active=()):
    if not data:
        return ''
    fragments = []
    for game in data:
        if game['match_key'] in active:
            continue
        rows = [(r['name'],r['team'] or '—',r['score']) for r in game['scores']]
        leaders = [r['name'] for r in game['scores'] if r['score']==game['high_game']]
        banner = ('<div class="studio-perfect">PERFECT GAME · '+_h(', '.join(game['perfect']))+
                  ' · 300</div>') if game['perfect'] else ''
        fragments.append('<article class="card studio-match studio-final" data-match-key="'+
                         _h(game['match_key'])+'" data-delivery-no="0"><div class="broadcast-header">'
                         '<span class="tag">Committed final result</span><button type="button" class="pill broadcast-fullscreen" aria-pressed="false">Fullscreen</button></div>'+
                         banner+'<h2>FINAL SCORECARD</h2><p>High game: '+_h(', '.join(leaders))+
                         ' · '+_h(game['high_game'])+'</p>'+_roster(game['scores'])+
                         _table(('Bowler','Team','Score'),rows)+'<p class="muted">Finished '+_h(game['finished_at'])+' UTC</p></article>')
    return '<section class="section"><h2>Recent broadcast finals</h2>'+''.join(fragments)+'</section>' if fragments else ''


def _studio_match(m):
    roster = m.get('roster',[])
    opening = ('<div class="studio-opening"><img src="/art/start.png" alt=""><strong>ON THE LANES · MATCH INTRODUCTION</strong></div>'
               if m.get('delivery_no',0)==0 and roster else '')
    return ('<article class="card studio-match" data-match-key="'+_h(m.get('match_key',''))+
            '" data-delivery-no="'+_h(m.get('delivery_no',0))+'"><span class="tag">Frame '+_h(m['frame'])+
            '</span><h3>'+_h(' vs '.join(m['bowlers']))+'</h3><p>Oil pattern: '+_h(m['lane'])+
            '</p><p class="muted">Last saved: '+_h(m.get('updated_at','—'))+' UTC</p>'+opening+_roster(roster)+
            broadcast_panel(m.get('broadcast'))+_scorecard(m)+'</article>')


def _live_page(data):
    if data is None:
        return '<div class="kicker">Live Alley</div><h1>ON THE LANES</h1>' + _not_imported()
    intro = ('<div class="kicker">Live Alley</div><h1>LIVE BOWLING</h1>'
             '<p class="lead">Recently updated competitive match records (within the last two hours). '
             'Games may be paused between bowls. This view refreshes every 12 seconds '
             'and cannot throw or change a ball. Saved delivery replays are visual only. Confirmed scores exclude unresolved strike and spare bonuses.</p>')
    if not data:
        return intro + '<div class="state">No competitive matches are currently in progress.</div>'
    return intro + '<div>' + ''.join(_studio_match(m) for m in data) + '</div>'


def _connection_page(info):
    """Public, secret-free setup progress; no migration operations are exposed."""
    checks = info['checks']
    items = (
        ('🌐 Website online', checks['website'],
         'The Gutter Saints club pages and character gallery are online.'),
        ('🗃️ Player records', checks['player_records'],
         'Existing careers and competition history must be imported privately.'),
        ('🔐 Discord sign-in', checks['account_sign_in'],
         'Login requires the migrated database and verified Discord OAuth setup.'),
        ('🎳 Hosted Discord game', checks['discord_gateway'],
         'The Railway bot remains disabled until the real game is safely cut over.'),
    )
    steps = ''.join(
        '<article class="card"><span class="tag">' +
        ('Ready' if passed else 'Pending') +
        '</span><h3>' + _h(label) + '</h3><p>' + _h(description) +
        '</p></article>'
        for label, passed, description in items
    )
    preview = ('' if info['phase'] != 'preview' else
        '<aside class="preview-strip" role="status">'
        '<strong>Preview mode — existing careers protected</strong>'
        '<p>Player records and Discord account linking are not active yet. '
        'The current bowling game remains authoritative until its database is '
        'verified and cut over privately.</p></aside>')
    return (
        preview + '<div class="kicker">The Bowling Club · Connection Centre</div>'
        '<h1>CONNECTION STATUS</h1>'
        '<p class="lead">Follow the path from a public preview to a fully linked '
        'Discord bowling club. This page reports only service milestones, '
        'never secrets or individual player information.</p>'
        '<div class="grid">' + steps + '</div>'
        '<section class="section"><h2>What happens next?</h2>'
        '<div class="state" role="status">' + _h(info['next_step']) + '</div>'
        '<p class="lead">Your bowler progression is not reset or recreated by '
        'viewing these pages. Database transfer and activation are private '
        'operator steps, not public website actions.</p>'
        '<div class="actions"><a class="button" href="/club">Return to Club</a>'
        '<a class="pill" href="/club/competitions">View Competitions</a></div>'
        '</section>'
    )


def _login_available(ready):
    return bool(ready and web_oauth.settings())


def register_club_routes(app, ready_fn):
    manager = web_oauth.OAuthManager()
    app['club_oauth'] = manager

    async def club_home(request):
        session = web_oauth.session_from_request(request)
        ready = ready_fn()
        return web.Response(text=_shell('Connected Club',
            _club_page(ready, _login_available(ready), bool(session)), session,
            login_available=_login_available(ready)),
            content_type='text/html')

    async def connection_status(request):
        session = web_oauth.session_from_request(request)
        status = public_status(request.app['discord_bot'])
        ready = ready_fn()
        return web.Response(
            text=_shell('Connection Status', _connection_page(status), session,
                        login_available=_login_available(ready)),
            content_type='text/html'
        )

    async def connection_api(request):
        return web.json_response(public_status(request.app['discord_bot']))

    def spectator_view(kind):
        ready = ready_fn()
        if kind == 'live':
            data = web_club.live_competitive_matches() if ready else None
            recent = web_club.recent_competitive_results() if ready else None
            finals = web_club.recent_broadcast_finals() if ready else None
            active = {m.get('match_key') for m in data or []}
            return ready, _live_page(data) + _studio_finals(finals, active) + _recent_results(recent)
        data = web_club.competition_dashboard() if ready else None
        return ready, _competitions_page(data)

    async def spectator_fragment(request):
        kind = 'live' if request.path == '/club/live/fragment' else 'competitions'
        try:
            ready, content = spectator_view(kind)
        except sqlite3.Error:
            raise web.HTTPServiceUnavailable(text='Saved view temporarily unavailable') from None
        return web.json_response({'available': ready, 'html': content})

    async def spectator_script(_request):
        return web.FileResponse(Path(__file__).with_name('spectator.js'),
                                headers={'Content-Type': 'application/javascript'})

    async def competitions(request):
        session = web_oauth.session_from_request(request)
        ready, content = spectator_view('competitions')
        return web.Response(text=_shell('Competitions', _spectator(content), session,
            refresh=True, login_available=_login_available(ready)), content_type='text/html')

    async def live(request):
        session = web_oauth.session_from_request(request)
        ready, content = spectator_view('live')
        autoplay = True
        if session and ready and web_account.enabled():
            try:
                pref = await asyncio.to_thread(web_account.preferences,session.discord_id)
                autoplay = pref['replay_mode']=='automatic'
            except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
                pass
        return web.Response(text=_shell('Live Alley', _spectator(content, live=True, autoplay=autoplay), session,
            refresh=True, login_available=_login_available(ready)), content_type='text/html')

    async def player_hub(request):
        session = web_oauth.session_from_request(request)
        ready = ready_fn()
        content = '<div class="kicker">Interactive Club</div><h1>PLAYER HUB</h1>'
        if not session:
            content += ('<div class="state">Sign in to access your player account.</div>'+
                        ('<a class="button" href="/auth/discord/start">Sign in with Discord</a>' if _login_available(ready) else ''))
        elif not ready:
            content += _not_imported()
        else:
            profile = web_club.personal_dashboard(session.discord_id)
            if standalone_accounts.enabled() and session.local_epoch is None and standalone_accounts.admin(session.discord_id):
                content += '<p><a class="button" href="/auth/player/admin">Player account administration</a></p>'
            bowler = (profile or {}).get('bowler')
            content += ('<p class="lead">Signed in as '+_h(session.display_name)+
                        ' · '+(_h(bowler['name']) if bowler else 'No linked bowler yet')+'</p>')
            content += ('<div class="grid"><div class="card"><h3>My Bowler</h3><p>Shared career and statistics.</p>'
                        '<a href="/club/me">Open career</a></div><div class="card"><h3>Live Alley</h3>'
                        '<p>Watch saved competition deliveries.</p><a href="/club/live">Watch matches</a></div>'
                        '<div class="card"><h3>Practice Alley</h3><p>Private, unranked ten-pin practice.</p><a href="/club/play/practice">Open practice</a></div><div class="card"><h3>Friendly Challenges</h3><p>Private two-player games.</p><a href="/club/play/friendly">Challenge a bowler</a></div><div class="card"><h3>Competition Centre</h3><p>Teams, fixtures and registration.</p><a href="/club/play/competitions">Open competitions</a></div></div>')
            if standalone_accounts.enabled():
                content += '<p><a class="pill" href="/auth/player/account">Account &amp; sign-in settings</a></p>'
            if bowler:
                content += '<p><a class="button" href="/club/play/career">Career Dashboard</a> <a class="pill" href="/club/play/locker">Equipment Locker</a></p>'
            if not bowler and rookie_builder.enabled():
                content += '<p><a class="button" href="/club/play/create">Create your bowler</a></p>'
            if web_account.enabled():
                try:
                    pref = await asyncio.to_thread(web_account.preferences,session.discord_id)
                    content += _preference_form(pref,session)
                except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
                    content += '<div class="state">Account settings temporarily unavailable.</div>'
            else:
                content += '<div class="state">Interactive account settings are not enabled yet.</div>'
        return web.Response(text=_shell('Player Hub',content,session,
                            login_available=_login_available(ready)),content_type='text/html')

    async def competition_centre(request):
        session=web_oauth.session_from_request(request)
        if not session:raise web.HTTPSeeOther('/club/play')
        if not ready_fn():raise web.HTTPServiceUnavailable(text='Player records unavailable')
        try:
            data=await asyncio.to_thread(web_competitions.dashboard,session.discord_id)
            if session.local_epoch is not None:data['admin']=False
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Competition centre temporarily unavailable') from None
        content='<div class="kicker">Competition Centre</div><h1>LEAGUES &amp; TOURNAMENTS</h1>'+_competition_centre(data,session)
        return web.Response(text=_shell('Competition Centre',content,session,login_available=True),content_type='text/html')

    async def competition_submit(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not web_competitions.enabled():
            raise web.HTTPServiceUnavailable(text='Competition management unavailable')
        origin=request.headers.get('Origin')
        config=web_oauth.settings()
        if origin:
            expected=urlsplit(web_oauth.public_origin())
            if expected is None or origin!=expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length>2048:
            raise web.HTTPRequestEntityTooLarge(max_size=2048,actual_size=request.content_length or 0)
        if request.content_type!='application/x-www-form-urlencoded':raise web.HTTPUnsupportedMediaType()
        data=await request.post()
        if not {'csrf','action'}.issubset(data) or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid competition fields')
        csrf=data['csrf']
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        try:
            if data['action']=='registration' and session.local_epoch is not None:
                raise web.HTTPForbidden(text='Administrator actions require Discord sign-in')
            await asyncio.to_thread(web_competitions.action,session.discord_id,data['action'],
                                    {k:v for k,v in data.items() if k not in ('csrf','action')})
        except web_competitions.CompetitionConflict as exc:
            raise web.HTTPConflict(text=str(exc)+' Return to the Competition Centre.') from None
        except ValueError:raise web.HTTPBadRequest(text='Invalid competition selection') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Competition centre temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/play/competitions')

    async def friendly_data(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not web_friendly.enabled():
            raise web.HTTPServiceUnavailable(text='Friendly challenges unavailable')
        try:
            data=await asyncio.to_thread(web_friendly.lobby,session.discord_id)
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Friendly challenges temporarily unavailable') from None
        return session,data

    async def friendly_page(request):
        session=web_oauth.session_from_request(request)
        if not session:
            raise web.HTTPSeeOther('/club/play')
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        if web_friendly.enabled():
            session,data=await friendly_data(request)
            body=_friendly_page(data,session)
        else:
            body='<div class="state">Friendly challenges are not enabled yet.</div>'
        page=_shell('Friendly Challenges','<div class="kicker">Friendly Challenges</div><h1>CHALLENGE A BOWLER</h1>'+body,
                    session,refresh=True,login_available=True)
        page=page.replace('</head>','<script defer src="/club/friendly.js"></script></head>',1)
        return web.Response(text=page,content_type='text/html')

    async def friendly_fragment(request):
        session,data=await friendly_data(request)
        return web.json_response({'html':_friendly_matches(data,session)})

    async def friendly_submit(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not web_friendly.enabled():
            raise web.HTTPServiceUnavailable(text='Friendly challenges unavailable')
        origin=request.headers.get('Origin')
        config=web_oauth.settings()
        if origin:
            expected=urlsplit(web_oauth.public_origin())
            if expected is None or origin!=expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length>2048:
            raise web.HTTPRequestEntityTooLarge(max_size=2048,actual_size=request.content_length or 0)
        if request.content_type!='application/x-www-form-urlencoded':
            raise web.HTTPUnsupportedMediaType()
        data=await request.post()
        op=data.get('action')
        fields={'csrf','action'}|({'opponent','lane'} if op=='invite' else {'match_id','revision'})
        if set(data)!=fields or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid challenge fields')
        csrf=data['csrf']
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        try:
            if op=='invite':
                await asyncio.to_thread(web_friendly.invite,session.discord_id,data['opponent'],data['lane'])
            else:
                await asyncio.to_thread(web_friendly.action,session.discord_id,data['match_id'],data['revision'],op)
        except web_friendly.ChallengeConflict as exc:
            raise web.HTTPConflict(text=str(exc)+' Return to the Friendly Challenges lobby.') from None
        except ValueError:
            raise web.HTTPBadRequest(text='Invalid challenge selection') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Friendly challenges temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/play/friendly'+('?replay='+data['match_id'] if op=='bowl' else ''))

    async def friendly_script(_request):
        return web.FileResponse(Path(__file__).with_name('friendly.js'),headers={'Content-Type':'application/javascript'})

    async def practice_page(request):
        session=web_oauth.session_from_request(request)
        if not session:
            raise web.HTTPSeeOther('/club/play')
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        try:
            data=await asyncio.to_thread(web_practice.state,session.discord_id)
        except web_practice.PracticeConflict:
            raise web.HTTPConflict(text='Practice snapshot unavailable. Contact the club administrator.') from None
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Practice temporarily unavailable') from None
        content='<div class="kicker">Practice Alley</div><h1>PRACTICE BOWLING</h1>'+_practice_page(data,session)
        page=_shell('Practice Alley',content,session,refresh=True,login_available=True)
        page=page.replace('</head>','<script defer src="/club/practice.js"></script></head>',1)
        return web.Response(text=page,content_type='text/html')

    async def practice_submit(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not web_practice.enabled():
            raise web.HTTPServiceUnavailable(text='Website practice is not enabled')
        origin=request.headers.get('Origin')
        config=web_oauth.settings()
        if origin:
            expected=urlsplit(web_oauth.public_origin())
            if expected is None or origin!=expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length>2048:
            raise web.HTTPRequestEntityTooLarge(max_size=2048,actual_size=request.content_length or 0)
        if request.content_type!='application/x-www-form-urlencoded':
            raise web.HTTPUnsupportedMediaType()
        data=await request.post()
        fields={'csrf','revision','action'}|({'lane','ball'} if data.get('action')=='start' else set())
        if set(data)!=fields or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid practice fields')
        csrf=data['csrf']
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        try:
            await asyncio.to_thread(web_practice.action,session.discord_id,data['action'],data['revision'],data.get('lane'),data.get('ball'))
        except web_practice.PracticeConflict as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        except ValueError:
            raise web.HTTPBadRequest(text='Invalid practice selection') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Practice temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/play/practice'+('?replay=1' if data['action']=='bowl' else ''))

    async def practice_script(_request):
        return web.FileResponse(Path(__file__).with_name('practice.js'),headers={'Content-Type':'application/javascript'})

    async def career_page(request):
        session=web_oauth.session_from_request(request)
        if not session:
            raise web.HTTPSeeOther('/club/play')
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        try:
            data=await asyncio.to_thread(web_career.dashboard,session.discord_id)
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Career temporarily unavailable') from None
        content='<div class="kicker">Career Dashboard</div><h1>YOUR BOWLING CAREER</h1>'+_career_page(data)
        return web.Response(text=_shell('Career Dashboard',content,session,login_available=True),content_type='text/html')

    async def career_api(request):
        session=web_oauth.require_session(request)
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        try:
            data=await asyncio.to_thread(web_career.dashboard,session.discord_id)
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Career temporarily unavailable') from None
        return web.json_response({'career':data})

    async def locker_page(request):
        session=web_oauth.session_from_request(request)
        if not session:
            raise web.HTTPSeeOther('/club/play')
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        try:
            state=await asyncio.to_thread(web_locker.state,session.discord_id)
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Locker temporarily unavailable') from None
        content='<div class="kicker">Equipment Locker</div><h1>YOUR LOCKER</h1>'+_locker_page(session,state,web_locker.enabled())
        return web.Response(text=_shell('Equipment Locker',content,session,login_available=True),content_type='text/html')

    async def locker_submit(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not web_locker.enabled():
            raise web.HTTPServiceUnavailable(text='Website locker editing is not enabled')
        origin=request.headers.get('Origin')
        config=web_oauth.settings()
        if origin:
            expected=urlsplit(web_oauth.public_origin())
            if expected is None or origin!=expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length>2048:
            raise web.HTTPRequestEntityTooLarge(max_size=2048,actual_size=request.content_length or 0)
        if request.content_type!='application/x-www-form-urlencoded':
            raise web.HTTPUnsupportedMediaType()
        data=await request.post()
        if set(data)!={'csrf','kind','choice','expected'} or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid equipment fields')
        csrf=data['csrf']
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        try:
            await asyncio.to_thread(web_locker.save,session.discord_id,data['kind'],data['choice'],data['expected'])
        except web_locker.LockerConflict as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        except ValueError:
            raise web.HTTPBadRequest(text='Invalid equipment selection') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Locker temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/play/locker')

    async def create_bowler_page(request):
        session = web_oauth.session_from_request(request)
        if not session:
            raise web.HTTPSeeOther('/club/play')
        if not ready_fn() or not rookie_builder.enabled():
            raise web.HTTPServiceUnavailable(text='Website bowler creation is not enabled')
        profile = await asyncio.to_thread(web_club.personal_dashboard,session.discord_id)
        if profile is None:
            raise web.HTTPServiceUnavailable(text='Player records unavailable')
        if profile.get('bowler'):
            raise web.HTTPSeeOther('/club/me')
        return rookie_response(session)

    def rookie_response(session, values=None, error='', status=200):
        content = '<div class="kicker">Rookie Builder</div><h1>CREATE YOUR BOWLER</h1>'+_rookie_form(session,values,error)
        page = _shell('Create Bowler',content,session,login_available=True)
        page = page.replace('</head>','<script defer src="/club/rookie.js"></script></head>',1)
        return web.Response(text=page,content_type='text/html',status=status)

    async def create_bowler_submit(request):
        session = web_oauth.require_session(request)
        if not ready_fn() or not rookie_builder.enabled():
            raise web.HTTPServiceUnavailable(text='Website bowler creation is not enabled')
        origin = request.headers.get('Origin')
        config = web_oauth.settings()
        if origin:
            expected = urlsplit(web_oauth.public_origin())
            if expected is None or origin != expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length > 4096:
            raise web.HTTPRequestEntityTooLarge(max_size=4096,actual_size=request.content_length or 0)
        if request.content_type != 'application/x-www-form-urlencoded':
            raise web.HTTPUnsupportedMediaType()
        data = await request.post()
        fields = {'csrf','name','handedness','sprite',*rookie_builder.STATS}
        if set(data)!=fields or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid bowler fields')
        csrf = data.get('csrf')
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        try:
            stats = {}
            for key in rookie_builder.STATS:
                v = data[key]
                if not isinstance(v,str) or not v.isascii() or not v.isdecimal() or len(v)>2:
                    raise ValueError('Enter whole numbers for each attribute.')
                stats[key]=int(v)
            await asyncio.to_thread(rookie_builder.create_web_rookie,session.discord_id,data['name'],
                                    data['handedness'],data['sprite'],stats)
        except rookie_builder.RookieConflict as exc:
            return rookie_response(session,data,str(exc),409)
        except ValueError as exc:
            return rookie_response(session,data,str(exc),400)
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Bowler registration temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/me')

    async def rookie_script(_request):
        return web.FileResponse(Path(__file__).with_name('rookie.js'),headers={'Content-Type':'application/javascript'})

    async def account_settings(request):
        session = web_oauth.require_session(request)
        if not ready_fn() or not web_account.enabled():
            raise web.HTTPServiceUnavailable(text='Interactive account settings are not enabled')
        try:
            pref = await asyncio.to_thread(web_account.preferences,session.discord_id)
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Account settings temporarily unavailable') from None
        return web.json_response({'preferences':pref,'csrf':session.csrf,'gameplay_enabled':False})

    async def save_account_settings(request):
        session = web_oauth.require_session(request)
        if not ready_fn() or not web_account.enabled():
            raise web.HTTPServiceUnavailable(text='Interactive account settings are not enabled')
        origin = request.headers.get('Origin')
        config = web_oauth.settings()
        if origin:
            expected = urlsplit(web_oauth.public_origin())
            if expected is None or origin != expected.scheme+'://'+expected.netloc:
                raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length > 2048:
            raise web.HTTPRequestEntityTooLarge(max_size=2048,actual_size=request.content_length or 0)
        if request.content_type != 'application/x-www-form-urlencoded':
            raise web.HTTPUnsupportedMediaType()
        data = await request.post()
        if set(data) != {'csrf','replay_mode','revision'} or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid settings fields')
        csrf = data.get('csrf')
        if not isinstance(csrf,str) or not hmac.compare_digest(session.csrf.encode(),csrf.encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        revision = data.get('revision','')
        if not isinstance(revision,str) or not revision.isascii() or not revision.isdecimal() or len(revision)>10:
            raise web.HTTPBadRequest(text='Invalid revision')
        try:
            await asyncio.to_thread(web_account.save_preferences,session.discord_id,data.get('replay_mode'),int(revision))
        except web_account.AccountConflict:
            raise web.HTTPConflict(text='Settings changed. Reload Player Hub and try again.') from None
        except ValueError:
            raise web.HTTPBadRequest(text='Invalid account preferences') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Account settings temporarily unavailable') from None
        raise web.HTTPSeeOther('/club/play')

    async def my_bowler(request):
        session = web_oauth.session_from_request(request)
        if not session:
            ready = ready_fn()
            msg = ('<div class="kicker">My Bowler</div><h1>YOUR PRIVATE CAREER</h1>' +
                   ('<div class="state">Connect your Discord account to access your own records. '
                    'No one can choose another player’s ID.</div>'
                    '<a class="button" href="/auth/discord/start">Sign in with Discord</a>'
                    if _login_available(ready) else
                    '<div class="state">Discord sign-in is not active yet. '
                    'Your existing character and progression remain safe.</div>'))
            return web.Response(text=_shell('My Bowler',msg,
                login_available=_login_available(ready)),content_type='text/html')
        data = web_club.personal_dashboard(session.discord_id) if ready_fn() else None
        csrf = _h(session.csrf)
        out = _personal_page(data, session)
        out += ('<section class="section"><form method="post" action="/auth/logout">'
                '<input type="hidden" name="csrf" value="' + csrf + '">'
                '<button class="pill" type="submit">Sign out of the Club</button></form></section>')
        return web.Response(text=_shell('My Bowler',out,session,
            login_available=_login_available(ready_fn())),content_type='text/html')

    AUTH_COOKIE='__Host-gs_player_form'

    def account_response(title,body,request,status=200,session=None):
        return web.Response(text=_shell(title,body,session,login_available=_login_available(ready_fn())),content_type='text/html',status=status)

    def auth_form(request,activate=False,notice='',status=200,token_override=''):
        import secrets
        csrf=secrets.token_urlsafe(24)
        token=(token_override or request.query.get('token','')) if activate else ''
        if not standalone_accounts.TOKEN.fullmatch(token):token=''
        fields=('<label>Invitation or reset token <input name="token" required maxlength="43" value="'+_h(token)+'" autocomplete="off"></label>' if activate else
                '<label>Player ID <input name="player" required maxlength="24" autocomplete="username"></label>')
        body=('<div class="kicker">Standalone player account</div><h1>'+('SET YOUR PASSWORD' if activate else 'PLAYER LOGIN')+'</h1>'+
              ('<p role="alert">'+_h(notice)+'</p>' if notice else '')+
              '<form class="card account-form" method="post" action="/auth/player/'+('activate' if activate else 'login')+'">'+
              '<input type="hidden" name="csrf" value="'+_h(csrf)+'">'+fields+
              '<label>Password <input type="password" name="password" required maxlength="256" '+('minlength="12" autocomplete="new-password"' if activate else 'autocomplete="current-password"')+'></label>'+
              '<button class="button" type="submit">'+('Activate account' if activate else 'Sign in')+'</button></form>'+
              '<p>No email required. Ask a club administrator for a private invitation or password reset link.</p>')
        response=account_response('Player account',body,request,status)
        if activate:response.text=response.text.replace('</head>','<script defer src="/auth/player/activate.js"></script></head>',1)
        response.set_cookie(AUTH_COOKIE,csrf,secure=True,httponly=True,samesite='Strict',path='/',max_age=600)
        return response

    async def local_form(request):
        if not ready_fn() or not standalone_accounts.enabled():raise web.HTTPServiceUnavailable(text='Player accounts unavailable')
        return auth_form(request,request.path.endswith('/activate'))

    async def account_post_data(request,fields,csrf):
        if request.headers.get('Origin')!=web_oauth.public_origin():
            raise web.HTTPForbidden(text='Invalid request origin')
        if request.content_length is None or request.content_length>4096:
            raise web.HTTPRequestEntityTooLarge(max_size=4096,actual_size=request.content_length or 0)
        if request.content_type!='application/x-www-form-urlencoded':raise web.HTTPUnsupportedMediaType()
        data=await request.post()
        if set(data)!=fields or any(len(data.getall(k))!=1 for k in data):
            raise web.HTTPBadRequest(text='Invalid account fields')
        if not isinstance(csrf,str) or not isinstance(data['csrf'],str) or not hmac.compare_digest(csrf.encode(),data['csrf'].encode()):
            raise web.HTTPForbidden(text='Invalid account request')
        return data

    async def local_submit(request):
        if not ready_fn() or not standalone_accounts.enabled():raise web.HTTPServiceUnavailable(text='Player accounts unavailable')
        activate=request.path.endswith('/activate')
        data=await account_post_data(request,{'csrf','password','token' if activate else 'player'},request.cookies.get(AUTH_COOKIE))
        try:
            if activate:
                await asyncio.to_thread(standalone_accounts.redeem,data['token'],data['password'])
                response=web.HTTPSeeOther('/auth/player/login')
            else:
                owner,player,epoch=await asyncio.to_thread(standalone_accounts.login,data['player'],data['password'])
                key,_=manager.new_local_session(owner,player,epoch)
                old=request.cookies.get(web_oauth.COOKIE_NAME)
                if old:manager.sessions.pop(old,None)
                response=web.HTTPSeeOther('/club/play')
                response.set_cookie(web_oauth.COOKIE_NAME,key,secure=True,httponly=True,samesite='Lax',path='/',max_age=web_oauth.SESSION_TTL)
            response.del_cookie(AUTH_COOKIE,path='/',secure=True,httponly=True,samesite='Strict')
            return response
        except standalone_accounts.AuthFailure as exc:
            return auth_form(request,activate,str(exc),400 if activate else 401,data.get('token','') if activate else '')
        except (standalone_accounts.AuthBusy,web_oauth.OAuthUnavailable):
            return auth_form(request,activate,'Sign-in capacity reached. Try again shortly.',429,data.get('token','') if activate else '')
        except (sqlite3.Error,web_account.AccountUnavailable,ValueError):
            raise web.HTTPServiceUnavailable(text='Player accounts temporarily unavailable') from None

    async def admin_form(request,session,notice='',link=''):
        body=('<div class="kicker">Account administrator</div><h1>PLAYER INVITATIONS</h1>'+
              ('<p role="status">'+_h(notice)+'</p>' if notice else '')+
              ('<section class="card"><h2>Private one-time link</h2><p>Copy and send to the intended player only. Expires in 24 hours.</p><textarea readonly rows="3">'+_h(link)+'</textarea></section>' if link else '')+
              '<form class="card account-form" method="post" action="/auth/player/admin"><input type="hidden" name="csrf" value="'+_h(session.csrf)+'">'+
              '<label>Unique player ID <input name="player" maxlength="24" required></label>'+
              '<label>Action <select name="operation"><option value="invite">Create new invitation</option><option value="reset">Reset existing password and revoke sessions</option><option value="revoke">Revoke outstanding invitation</option></select></label>'+
              '<button class="button" type="submit">Issue private link</button></form><p>Only one invitation per intended player. A reset immediately disables the old password and sessions.</p>')
        rows=await asyncio.to_thread(standalone_accounts.admin_accounts,session.discord_id)
        body+='<section class="section"><h2>Recent player accounts</h2>'+_table(('Player ID','Status','Locked','Discord linked'),[(r['player_id'],r['status'],'Yes' if r['locked'] else 'No','Yes' if r['linked'] else 'No') for r in rows])+'</section>'
        return account_response('Player administration',body,request,session=session)

    async def local_admin(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not standalone_accounts.enabled() or session.local_epoch is not None or not standalone_accounts.admin(session.discord_id):
            raise web.HTTPForbidden(text='Account administrator permission required')
        if request.method=='GET':return await admin_form(request,session)
        data=await account_post_data(request,{'csrf','player','operation'},session.csrf)
        if data['operation'] not in ('invite','reset','revoke'):raise web.HTTPBadRequest(text='Invalid account operation')
        try:
            if data['operation']=='revoke':
                await asyncio.to_thread(standalone_accounts.revoke_invitation,session.discord_id,data['player'])
                return await admin_form(request,session,'Outstanding invitation revoked.')
            token=await asyncio.to_thread(standalone_accounts.issue,session.discord_id,data['player'],data['operation']=='reset')
        except standalone_accounts.AuthFailure as exc:
            return await admin_form(request,session,str(exc))
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Player accounts temporarily unavailable') from None
        return await admin_form(request,session,'Link issued for player ID '+data['player'].lower()+'. Send that ID with the link.',web_oauth.public_origin()+'/auth/player/activate#token='+token)

    async def account_settings_page(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not standalone_accounts.enabled():raise web.HTTPServiceUnavailable(text='Player accounts unavailable')
        state=await asyncio.to_thread(standalone_accounts.account_status,session.discord_id)
        content='<div class="kicker">Account security</div><h1>ACCOUNT &amp; SIGN-IN</h1>'
        if state:
            content+='<p>Player ID: <strong>'+_h(state['player_id'])+'</strong> · '+('Discord linked' if state['linked'] else 'Standalone')+'</p>'
            if not state['linked'] and session.local_epoch is not None:
                content+=('<p>Link Discord before creating your standalone bowler. If Discord already owns a bowler, that career will be used. Two existing careers cannot be merged.</p>'
                    '<form method="post" action="/auth/player/link"><input type="hidden" name="csrf" value="'+_h(session.csrf)+'"><button class="button" type="submit">Verify and link Discord</button></form>')
            elif state['linked'] and session.local_epoch is None:
                content+=('<form method="post" action="/auth/player/linked-reset"><input type="hidden" name="csrf" value="'+_h(session.csrf)+'"><button class="button" type="submit">Reset linked player password</button></form>')
            elif state['linked']:
                content+='<p>To reset this password, sign in with Discord.</p>'
        else:
            content+='<p>This account uses Discord sign-in. A standalone invitation can be linked before its bowler is created.</p>'
        return account_response('Account security',content,request,session=session)

    async def begin_link(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not standalone_accounts.enabled() or session.local_epoch is None or not web_account.is_local_owner(web_account.owner_number(session.discord_id)):
            raise web.HTTPForbidden(text='Standalone account sign-in required')
        await account_post_data(request,{'csrf'},session.csrf)
        config=web_oauth.settings()
        if not config:raise web.HTTPServiceUnavailable(text='Discord linking unavailable')
        try:
            url,verifier=manager.begin(config,link_session=request.cookies.get(web_oauth.COOKIE_NAME))
        except web_oauth.OAuthUnavailable:raise web.HTTPServiceUnavailable(text='Login capacity reached') from None
        reply=web.HTTPSeeOther(url)
        reply.set_cookie(web_oauth.OAUTH_COOKIE,verifier,httponly=True,secure=True,samesite='Lax',path='/auth',max_age=web_oauth.STATE_TTL)
        return reply

    async def linked_reset(request):
        session=web_oauth.require_session(request)
        if not ready_fn() or not standalone_accounts.enabled() or session.local_epoch is not None:
            raise web.HTTPForbidden(text='Verified Discord sign-in required')
        await account_post_data(request,{'csrf'},session.csrf)
        try:
            token=await asyncio.to_thread(standalone_accounts.linked_reset,session.discord_id)
        except standalone_accounts.AuthFailure as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        link=web_oauth.public_origin()+'/auth/player/activate#token='+token
        return account_response('Reset player password','<h1>RESET PLAYER PASSWORD</h1><p>Your previous player password and password sessions are revoked.</p><a class="button" href="'+_h(link)+'">Set new password</a>',request,session=session)

    async def activation_script(_request):
        return web.FileResponse(Path(__file__).with_name('activation.js'),headers={'Content-Type':'application/javascript'})

    async def begin_login(request):
        config = web_oauth.settings()
        if config is None or not ready_fn():
            raise web.HTTPServiceUnavailable(text='Discord login is not available until setup and data migration are complete.')
        try:
            url, verifier = manager.begin(config)
        except web_oauth.OAuthUnavailable as err:
            raise web.HTTPServiceUnavailable(text=str(err)) from err
        reply = web.HTTPFound(url)
        reply.set_cookie(web_oauth.OAUTH_COOKIE, verifier, httponly=True, secure=True,
                         samesite='Lax', path='/auth', max_age=web_oauth.STATE_TTL)
        return reply

    async def callback(request):
        config = web_oauth.settings()
        if config is None or not ready_fn():
            raise web.HTTPServiceUnavailable(text='Discord login is not configured')
        state = request.query.get('state')
        code = request.query.get('code')
        verifier = request.cookies.get(web_oauth.OAUTH_COOKIE)
        try:
            link_session=manager.take_state(state, verifier)
            identity = await web_oauth.exchange_and_identify(config, code)
            old=request.cookies.get(web_oauth.COOKIE_NAME)
            if link_session is not None:
                local=web_oauth.session_from_request(request)
                if old!=link_session or local is None or local.local_epoch is None or manager.identify_session(old)!=local:
                    raise web_oauth.OAuthFailure('Link session expired')
                await asyncio.to_thread(standalone_accounts.link_discord,local.discord_id,local.local_epoch,identity['id'])
            if old:manager.sessions.pop(old,None)
            key, session = manager.new_session(identity)
        except standalone_accounts.AuthFailure as exc:
            raise web.HTTPConflict(text=str(exc)) from None
        except ValueError:
            raise web.HTTPForbidden(text='Invalid account identity') from None
        except (sqlite3.Error,web_account.AccountUnavailable):
            raise web.HTTPServiceUnavailable(text='Account linking temporarily unavailable') from None
        except web_oauth.OAuthUnavailable:
            raise web.HTTPServiceUnavailable(text='Discord login capacity reached') from None
        except web_oauth.OAuthFailure:
            raise web.HTTPForbidden(text='Discord sign-in expired or failed; please try again.') from None
        response = web.HTTPFound('/club/me')
        response.del_cookie(web_oauth.OAUTH_COOKIE,path='/auth', secure=True,
                            httponly=True,samesite='Lax')
        response.set_cookie(web_oauth.COOKIE_NAME,key,secure=True,httponly=True,
                            samesite='Lax',path='/',max_age=web_oauth.SESSION_TTL)
        return response

    async def logout(request):
        session=web_oauth.session_from_request(request)
        if session is None:raise web.HTTPForbidden(text='Unable to verify sign-out request')
        data=await account_post_data(request,{'csrf'},session.csrf)
        if not manager.logout(request.cookies.get(web_oauth.COOKIE_NAME), data.get('csrf')):
            raise web.HTTPForbidden(text='Unable to verify sign-out request')
        response = web.HTTPFound('/club')
        return web_oauth.remove_cookie(response)

    async def my_api(request):
        session = web_oauth.require_session(request)
        if not ready_fn():
            raise web.HTTPServiceUnavailable(text='Player database is not connected')
        return web.json_response({'display_name':session.display_name,
                                  'profile':web_club.personal_dashboard(session.discord_id)})

    async def competition_api(request):
        return web.json_response({'available':ready_fn(),
                                  'data':web_club.competition_dashboard() if ready_fn() else None})

    async def live_api(request):
        return web.json_response({'available':ready_fn(),
                                  'matches':web_club.live_competitive_matches() if ready_fn() else None})

    app.router.add_get('/club', club_home)
    app.router.add_get('/club/connection', connection_status)
    app.router.add_get('/api/v1/public/connection', connection_api)
    app.router.add_get('/club/me', my_bowler)
    app.router.add_get('/club/play', player_hub)
    app.router.add_get('/club/play/competitions', competition_centre)
    app.router.add_post('/club/play/competitions', competition_submit)
    app.router.add_get('/club/play/friendly', friendly_page)
    app.router.add_post('/club/play/friendly', friendly_submit)
    app.router.add_get('/club/play/friendly/fragment', friendly_fragment)
    app.router.add_get('/club/friendly.js', friendly_script)
    app.router.add_get('/club/play/practice', practice_page)
    app.router.add_post('/club/play/practice', practice_submit)
    app.router.add_get('/club/practice.js', practice_script)
    app.router.add_get('/club/play/career', career_page)
    app.router.add_get('/api/v1/me/career', career_api)
    app.router.add_get('/club/play/locker', locker_page)
    app.router.add_post('/club/play/locker', locker_submit)
    app.router.add_get('/club/play/create', create_bowler_page)
    app.router.add_post('/club/play/create', create_bowler_submit)
    app.router.add_get('/club/rookie.js', rookie_script)
    app.router.add_get('/api/v1/me/settings', account_settings)
    app.router.add_post('/club/play/settings', save_account_settings)
    app.router.add_get('/club/competitions', competitions)
    app.router.add_get('/club/live', live)
    app.router.add_get('/club/live/fragment', spectator_fragment)
    app.router.add_get('/club/competitions/fragment', spectator_fragment)
    app.router.add_get('/club/spectator.js', spectator_script)
    app.router.add_get('/auth/player/account', account_settings_page)
    app.router.add_post('/auth/player/link', begin_link)
    app.router.add_post('/auth/player/linked-reset', linked_reset)
    app.router.add_get('/auth/player/activate.js', activation_script)
    app.router.add_get('/auth/player/login', local_form)
    app.router.add_post('/auth/player/login', local_submit)
    app.router.add_get('/auth/player/activate', local_form)
    app.router.add_post('/auth/player/activate', local_submit)
    app.router.add_get('/auth/player/admin', local_admin)
    app.router.add_post('/auth/player/admin', local_admin)
    app.router.add_get('/auth/discord/start', begin_login)
    app.router.add_get('/auth/discord/callback', callback)
    app.router.add_post('/auth/logout', logout)
    app.router.add_get('/api/v1/me', my_api)
    app.router.add_get('/api/v1/public/competitions', competition_api)
    app.router.add_get('/api/v1/public/live', live_api)
