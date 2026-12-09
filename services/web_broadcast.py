"""Sanitized, read-only broadcast projection; no simulation or RNG."""
import re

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
            'sprite': sprite(sprite_key if sprite_key is not None else event.get('sprite'))}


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
