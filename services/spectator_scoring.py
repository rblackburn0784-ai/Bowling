"""Read-only scoring projection of saved deliveries. No RNG or game writes."""
from services.scoring import frame_notation


def frame_card(frames):
    if not isinstance(frames, list) or len(frames) > 10:
        return None
    for i, f in enumerate(frames):
        if not isinstance(f, list) or not f or len(f) > (3 if i == 9 else 2):
            return None
        if any(type(n) is not int or not 0 <= n <= 10 for n in f):
            return None
        if i < 9:
            if len(f) == 2 and (f[0] == 10 or sum(f) > 10):
                return None
            if i < len(frames)-1 and len(f) == 1 and f[0] != 10:
                return None
        elif len(f) >= 2:
            if f[0] != 10 and (sum(f[:2]) > 10 or (len(f) == 3 and sum(f[:2]) != 10)):
                return None
            if f[0] == 10 and len(f) == 3 and f[1] < 10 and sum(f[1:]) > 10:
                return None
    rolls = [n for f in frames for n in f]
    pos = total = 0
    resolved = True
    output = []
    for i, f in enumerate(frames):
        points = None
        if i == 9:
            complete = len(f) == (3 if f[0] == 10 or (len(f) >= 2 and sum(f[:2]) == 10) else 2)
            if complete:
                points = sum(f)
        elif f[0] == 10:
            if len(rolls) >= pos + 3:
                points = sum(rolls[pos:pos+3])
        elif len(f) == 2:
            if sum(f) < 10:
                points = sum(f)
            elif len(rolls) >= pos + 3:
                points = 10 + rolls[pos+2]
        pos += len(f)
        if points is None:
            resolved = False
        if resolved:
            total += points
        output.append({'rolls': frame_notation(f), 'cumulative': total if resolved else None})
    return {'frames': output, 'confirmed_score': total}
