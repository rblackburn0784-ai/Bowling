"""Sanitized, read-only broadcast projection; no simulation or RNG."""
import re
import math
from services.ball_sprites import BALL_VARIANTS, resolve_ball_variant, path_points, point_on_path

PIN_SET = set(range(1, 11))
SPRITE = re.compile(r'[a-z0-9][a-z0-9_]{0,39}\Z')


def pins(value):
    if not isinstance(value, (list, tuple)) or any(type(x) is not int or x not in PIN_SET for x in value):
        return None
    if len(set(value)) != len(value):
        return None
    return sorted(value)


def sprite(value):
    return value if isinstance(value, str) and SPRITE.fullmatch(value) and value != 'none' else None


BALL_FILES = {name for names in BALL_VARIANTS.values() for name in names}


def motion(event, down):
    """Bounded visual geometry, never expose raw physics or RNG."""
    saved = event.get('motion')
    if isinstance(saved, dict):
        path = saved.get('path')
        order = saved.get('order')
        ball = saved.get('ball')
        if (isinstance(path, list) and len(path) == 13
                and all(isinstance(p, list) and len(p) == 3
                        and all(type(v) in (int,float) and math.isfinite(v) for v in p)
                        and 0 <= p[0] <= 100 and 0 <= p[1] <= 100 and 2 <= p[2] <= 12 for p in path)
                and isinstance(ball, str) and ball in BALL_FILES
                and pins(order) == sorted(down)):
            return {'path':path, 'order':order, 'ball':ball}
    physics = event.get('physics')
    if not isinstance(physics, dict):
        return None
    key = event.get('ball_key')
    if not isinstance(key, str):
        return None
    ball = resolve_ball_variant(key, event.get('bowler'))
    if ball not in BALL_FILES:
        return None
    try:
        pts = path_points(event)
        path = []
        for i in range(13):
            progress = i / 12
            x,y = point_on_path(pts, progress)
            fraction = max(0., min(1., (640-y)/295))
            t = max(0., min(1., (progress-.62)/.20))
            release = 195*(1-t*t*(3-2*t))
            px = (470+(x-340)*(1.3-.55*fraction)+release)/941*100
            py = (1515-994*fraction)/1672*100
            if not all(math.isfinite(v) for v in (px,py)):
                return None
            path.append([round(max(0,min(100,px)),2),round(py,2),round((82-44*fraction)/941*100,2)])
        order = physics.get('contact_order')
        if pins(order) != sorted(down):
            order = sorted(down, key=lambda n:(0 if n==1 else 1 if n<=3 else 2 if n<=6 else 3,n))
        return {'path':path,'order':list(order),'ball':ball}
    except (ValueError,TypeError,OverflowError,AttributeError):
        return None


def delivery(event, sprite_key=None):
    if not isinstance(event, dict):
        return None
    before, down, after = (pins(event.get(k)) for k in ('before', 'down', 'after'))
    if any(x is None for x in (before, down, after)):
        return None
    if set(down) & set(after) or set(before) != set(down) | set(after):
        return None
    frame, ball = event.get('frame'), event.get('ball')
    name = event.get('bowler')
    if type(frame) is not int or not 1 <= frame <= 10 or type(ball) is not int or not 1 <= ball <= (3 if frame == 10 else 2) or not isinstance(name, str):
        return None
    count = len(down)
    streak = event.get('strike_streak', 0)
    # The engine supplies spare/conversion flags. A fresh rack alone does
    # not distinguish a gutter-then-spare from a strike.
    celebration = ('Split conversion' if event.get('split_conversion') is True else
                   'Spare' if event.get('spare') is True else
                   'Turkey' if count == 10 and type(streak) is int and streak >= 3 else
                   'Strike' if count == 10 and (ball == 1 or (frame == 10 and type(streak) is int and streak > 0)) else
                   str(count) + ' pins')
    return {'bowler': name[:60], 'frame': frame, 'ball': ball, 'before': before,
            'down': down, 'after': after, 'pins': count, 'celebration': celebration,
            'sprite': sprite(sprite_key if sprite_key is not None else event.get('sprite')),
            'motion': motion(event, down)}


def project(payload, player):
    last = delivery(payload.get('broadcast_delivery'))
    if last:
        # Use the previously saved celebration label only from the bounded allowlist.
        original = payload['broadcast_delivery'].get('celebration')
        if original in ('Strike','Spare','Turkey','Split conversion'):
            last['celebration'] = original
        return {'delivery': last, 'standing': last['after'], 'bowler': last['bowler'],
                'sprite': last['sprite']}
    bowler = player['bowler']
    standing = pins(player.get('standing'))
    return {'delivery': None, 'standing': standing, 'bowler': bowler['name'][:60],
            'sprite': sprite(bowler.get('sprite_key'))}
