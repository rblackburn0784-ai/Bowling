"""Discord adapter for the single authoritative web_friendly service.

Discord IDs come from the interaction, never from a button field.
All delivery and invitation mutations remain in web_friendly.
"""
import os
from contextlib import closing
from services import web_account,web_friendly


def enabled():
    return web_friendly.enabled() and os.getenv('BOWLING_DISCORD_SHARED_FRIENDLY','0')=='1'


def require_enabled():
    if not enabled():
        raise web_account.AccountUnavailable('Shared Discord challenges are not enabled.')


def lobby(identity,database=None):
    require_enabled()
    return web_friendly.lobby(str(identity),database)


def invite(identity,opponent,lane,database=None):
    require_enabled()
    return web_friendly.invite(str(identity),opponent,lane,database)


def action(identity,match_id,revision,operation,database=None):
    require_enabled()
    return web_friendly.action(str(identity),match_id,revision,operation,database)


def notification_preference(identity,allow,database=None):
    require_enabled()
    owner=web_account.owner_number(str(identity))
    if type(allow) is not bool:
        raise ValueError('Invalid notification preference.')
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            if allow and not web_friendly._owned(con,owner):
                raise web_friendly.ChallengeConflict('Create your linked bowler first.')
            con.execute("""INSERT INTO shared_friendly_notification_preferences(owner_id,enabled)
                VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET enabled=excluded.enabled""",
                (owner,int(allow)))
    return allow


def claim_notifications(database=None):
    """At-most-once delivery attempts, no reminders, bounded opt-in DMs.

    A crash or Discord rejection after claiming is not retried; the invite
    remains in the player's private lobby. Claiming never changes a match.
    """
    require_enabled()
    with closing(web_account.connection(database,write=True)) as con:
        with con:
            con.execute('BEGIN IMMEDIATE')
            rows=con.execute("""SELECT m.match_id,m.guest_owner,m.host_name
                FROM web_friendly_matches m
                JOIN shared_friendly_notification_preferences p ON p.owner_id=m.guest_owner AND p.enabled=1
                WHERE m.status='pending' AND m.updated_at>datetime('now','-24 hours')
                AND NOT EXISTS (SELECT 1 FROM shared_friendly_notification_claims c WHERE c.match_id=m.match_id)
                AND NOT EXISTS (SELECT 1 FROM shared_friendly_notification_claims c WHERE c.recipient=m.guest_owner
                    AND c.claimed_at>datetime('now','-60 seconds'))
                ORDER BY m.created_at,m.match_id LIMIT 30""").fetchall()
            claimed=[]
            recipients=set()
            for row in rows:
                owner=row['guest_owner']
                if owner in recipients:
                    continue
                con.execute('INSERT INTO shared_friendly_notification_claims(match_id,recipient) VALUES(?,?)',
                            (row['match_id'],owner))
                recipients.add(owner)
                claimed.append({'recipient':owner,'challenger':row['host_name']})
                if len(claimed)>=5:
                    break
            return claimed
