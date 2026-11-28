"""Discord text limits for dynamically generated menu panels.
Avoid HTTP 400 errors from long player names, records and gazette text.
"""
CONTENT_LIMIT=1900
EMBED_DESCRIPTION_LIMIT=3900
ELLIPSIS='\n\n… Additional entries omitted to fit Discord’s display limit.'

def _discord_units(text):
    """Count UTF-16 code units; astral emoji use two Discord units."""
    return sum(2 if ord(character) > 0xFFFF else 1 for character in text)


def clip_discord_text(text, limit=CONTENT_LIMIT):
    if text is None:
        return None
    if _discord_units(text) <= limit:
        return text
    allowance = limit - _discord_units(ELLIPSIS)
    if allowance < 16:
        raise ValueError('Display limit is too short')
    length = 0
    chars = []
    for character in text:
        units = 2 if ord(character) > 0xFFFF else 1
        if length + units > allowance:
            break
        chars.append(character)
        length += units
    prefix = ''.join(chars)
    split = prefix.rfind('\n')
    if split > len(prefix) // 2:
        prefix = prefix[:split]
    return prefix.rstrip() + ELLIPSIS

def bound_embed(embed):
    if embed is None:
        return None
    desc=getattr(embed,'description',None)
    if desc:
        embed.description=clip_discord_text(desc,EMBED_DESCRIPTION_LIMIT)
    return embed
