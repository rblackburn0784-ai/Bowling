"""HTML for a saved-delivery broadcast, using the established camera anchors."""
import html
import json
from pathlib import Path
from config import ROOT
from services.web_broadcast import PIN_SET
from services.bowler_sprites import has_sequence

OVERHEAD = {7:(29,30),8:(43,30),9:(57,30),10:(71,30),4:(36,42.3),5:(50,42.3),6:(64,42.3),2:(43,54.6),3:(57,54.6),1:(50,66.9)}
PIT = {7:(36.5,71.8),8:(45.5,71.8),9:(54.5,71.8),10:(63.5,71.8),4:(41,74.8),5:(50,74.8),6:(59,74.8),2:(45.5,77.7),3:(54.5,77.7),1:(50,80.7)}
HERO = {7:(40.8,28.9),8:(46.5,28.9),9:(52.4,28.9),10:(58.1,28.9),4:(43.7,29.9),5:(49.4,29.9),6:(55.3,29.9),2:(46.5,30.7),3:(52.3,30.7),1:(49.4,31.5)}
ASSET = {1:1,2:4,3:5,4:2,5:3,6:10,7:6,8:7,9:9,10:8}


def h(v):
    return html.escape(str(v), quote=True)


def panel(camera, positions, standing, before):
    labels = {'hero':'Lane camera','overhead':'Overhead pin deck','pit':'Pit camera'}
    background = {'hero':'lane','overhead':'overhead','pit':'pit'}[camera]
    result = ['<div class="broadcast-camera '+camera+'" aria-label="'+labels[camera]+'">',
              '<img class="camera-plate" src="/art/broadcast/'+background+'.png" alt="">',
              '<span class="camera-label">'+labels[camera]+'</span>']
    for n in sorted(PIN_SET, reverse=True):
        x,y = positions[n]
        asset = 'overhead-'+str(ASSET[n]) if camera=='overhead' else 'standing'
        result.append('<img alt="" data-pin="'+str(n)+'" data-before="'+str(int(n in before))+
                      '" data-after="'+str(int(n in standing))+'" class="deck-pin'+
                      (' pin-hidden' if n not in standing else '')+'" src="/art/broadcast/'+asset+
                      '.png" style="left:'+str(x)+'%;top:'+str(y)+'%">')
    return ''.join(result)


def render(data):
    if not data or data['standing'] is None:
        return ''
    last = data['delivery']
    standing = data['standing']
    before = last['before'] if last else standing
    key = data['sprite']
    key = key if key and has_sequence(key) else None
    sprite = ('<img class="broadcast-bowler" data-sprite="'+h(key)+'" src="/art/broadcast/sprite/'+
              h(key)+'/1.png" alt="">' if key else '')
    motion = last.get('motion') if last else None
    ball = ('<img class="cinematic-ball" alt="" hidden src="/art/broadcast/ball-'+
            h(motion['ball'][:-4])+'.png">' if motion else '')
    hero = panel('hero', HERO, standing, before) + sprite + ball + '</div>'
    overhead = panel('overhead', OVERHEAD, standing, before) + '</div>'
    pit = panel('pit', PIT, standing, before) + '</div>'
    title = ('Frame '+str(last['frame'])+' · Ball '+str(last['ball'])+' · '+last['celebration']
             if last else 'Current saved rack')
    replay = ('<button type="button" class="pill broadcast-replay">Replay saved delivery</button>'
              if last else '')
    meta = (' data-motion="'+h(json.dumps(motion,separators=(',',':')))+'"' if motion else '')
    cheer = bool(key and (ROOT/'assets'/'sprites'/key/'cheer.png').is_file() and last and last['celebration'] in ('Strike','Spare','Turkey','Split conversion'))
    return ('<section class="broadcast" aria-label="Saved match broadcast"'+meta+
            (' data-cheer="1"' if cheer else '')+'><div class="broadcast-header">'
            '<strong>'+h(data['bowler'])+' — '+h(title)+'</strong>'+replay+'<button type="button" class="pill broadcast-fullscreen" aria-pressed="false">Fullscreen</button></div>'
            '<div class="cinematic-banner" role="status" hidden>'+h(last['celebration'] if last else '')+'</div>'
            '<div class="broadcast-grid">'+hero+'<div class="broadcast-right">'+overhead+pit+'</div></div>'
            '<p class="muted">Pins standing: '+h(', '.join(map(str,standing)) or 'None')+
            ' · Saved '+('delivery' if last else 'rack')+'; replay is a visual reconstruction, not a new bowl.</p></section>')
