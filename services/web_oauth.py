"""Discord OAuth2 for the read-only Bowling Club (v2.9.8).

No OAuth credentials or access tokens are logged, persisted, added to URLs, or
sent back to browsers. Identity is verified by Discord's /users/@me endpoint.
One Railway replica is required: sessions are held in memory.
"""
import asyncio
import hmac
import os
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import aiohttp
from aiohttp import web

DISCORD_AUTHORIZE = 'https://discord.com/oauth2/authorize'
DISCORD_TOKEN = 'https://discord.com/api/v10/oauth2/token'
DISCORD_ME = 'https://discord.com/api/v10/users/@me'
COOKIE_NAME = '__Host-gs_session'
OAUTH_COOKIE = 'gs_oauth_verifier'
MAX_SESSIONS = 512
SESSION_TTL = 8 * 60 * 60
STATE_TTL = 10 * 60
SNOWFLAKE = re.compile(r'[0-9]{15,22}\Z')


@dataclass(frozen=True)
class UserSession:
    discord_id: str
    display_name: str
    csrf: str
    expires_at: float
    local_epoch: int | None = None


class OAuthUnavailable(RuntimeError):
    pass


class OAuthFailure(RuntimeError):
    pass


def settings():
    client_id = os.getenv('DISCORD_OAUTH_CLIENT_ID', '')
    client_secret = os.getenv('DISCORD_OAUTH_CLIENT_SECRET', '')
    redirect = os.getenv('DISCORD_OAUTH_REDIRECT_URI', '')
    if not (SNOWFLAKE.fullmatch(client_id) and client_secret and redirect):
        return None
    parts = urlsplit(redirect)
    # Redirect URI is configured once, never inferred from a Host header.
    if (parts.scheme != 'https' or not parts.netloc or parts.username or parts.password
            or parts.query or parts.fragment or parts.path != '/auth/discord/callback'):
        return None
    return {'client_id': client_id, 'client_secret': client_secret, 'redirect': redirect}


def public_origin():
    config=settings()
    if config:
        parts=urlsplit(config['redirect'])
        return parts.scheme+'://'+parts.netloc
    return 'https://gutter-saints-bowling-production.up.railway.app'


class OAuthManager:
    def __init__(self, now=None):
        self.now = now or time.monotonic
        self.pending = {}
        self.sessions = {}

    def _gc(self):
        stamp = self.now()
        self.pending = {k: v for k, v in self.pending.items() if v[1] > stamp}
        self.sessions = {k: v for k, v in self.sessions.items() if v.expires_at > stamp}

    def begin(self, config, link_session=None):
        self._gc()
        if len(self.pending) >= MAX_SESSIONS:
            raise OAuthUnavailable('Login capacity is currently reached')
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(32)
        self.pending[state] = (verifier, self.now() + STATE_TTL, link_session)
        url = DISCORD_AUTHORIZE + '?' + urlencode({
            'client_id': config['client_id'],
            'response_type': 'code',
            'scope': 'identify',
            'state': state,
            'redirect_uri': config['redirect'],
            'prompt': 'consent',
        })
        return url, verifier

    def take_state(self, state, verifier):
        self._gc()
        if (not isinstance(state, str) or len(state) > 200 or not isinstance(verifier, str)):
            raise OAuthFailure('Invalid OAuth state')
        entry = self.pending.get(state)
        if entry is None or not hmac.compare_digest(entry[0].encode(), verifier.encode()):
            raise OAuthFailure('Expired or invalid OAuth state')
        self.pending.pop(state,None)
        return entry[2] if len(entry)>2 else None

    def new_session(self, identity):
        self._gc()
        user_id = identity.get('id') if isinstance(identity, dict) else None
        from services.web_account import owner_number
        try:
            if owner_number(user_id)<=0 or str(owner_number(user_id))!=user_id:raise ValueError('Invalid Discord ID')
        except ValueError:
            raise OAuthFailure('Discord returned an invalid user identity') from None
        if len(self.sessions) >= MAX_SESSIONS:
            raise OAuthUnavailable('Login capacity is currently reached')
        nickname = identity.get('global_name') or identity.get('username') or 'Discord member'
        if not isinstance(nickname, str):
            nickname = 'Discord member'
        key = secrets.token_urlsafe(32)
        session = UserSession(user_id, nickname[:80], secrets.token_urlsafe(24),
                              self.now() + SESSION_TTL)
        self.sessions[key] = session
        return key, session

    def new_local_session(self, owner, player_id, epoch):
        from services.web_account import is_local_owner
        if not (is_local_owner(owner) or type(owner) is int and 0<owner<=2**63-1) or type(epoch) is not int or epoch<1:
            raise OAuthFailure('Invalid player identity')
        self._gc()
        if len(self.sessions)>=MAX_SESSIONS:
            raise OAuthUnavailable('Login capacity is currently reached')
        key=secrets.token_urlsafe(32)
        session=UserSession(str(owner),player_id,secrets.token_urlsafe(24),self.now()+SESSION_TTL,epoch)
        self.sessions[key]=session
        return key,session

    def identify_session(self, cookie):
        if not isinstance(cookie, str) or len(cookie) > 200:
            return None
        session = self.sessions.get(cookie)
        if session is None or session.expires_at <= self.now():
            self.sessions.pop(cookie, None)
            return None
        return session

    def logout(self, cookie, csrf):
        session = self.identify_session(cookie)
        if not session or not isinstance(csrf, str):
            return False
        if not hmac.compare_digest(session.csrf.encode(), csrf.encode()):
            return False
        self.sessions.pop(cookie, None)
        return True


async def exchange_and_identify(config, code):
    """Exchange one-time code server-side and read verified identity."""
    if not isinstance(code, str) or not 1 <= len(code) <= 1024:
        raise OAuthFailure('Missing or invalid authorization code')
    timeout = aiohttp.ClientTimeout(total=12)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as client:
            async with client.post(DISCORD_TOKEN, data={
                'client_id': config['client_id'],
                'client_secret': config['client_secret'],
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': config['redirect'],
            }, allow_redirects=False) as response:
                if response.status != 200:
                    raise OAuthFailure('Discord authorization did not complete')
                token_info = await response.json()
            token = token_info.get('access_token')
            if not isinstance(token, str) or not token or len(token) > 4096:
                raise OAuthFailure('Discord did not return an access token')
            async with client.get(DISCORD_ME,
                                  headers={'Authorization': 'Bearer ' + token},
                                  allow_redirects=False) as response:
                if response.status != 200:
                    raise OAuthFailure('Discord identity verification failed')
                user = await response.json()
        if not isinstance(user, dict) or not SNOWFLAKE.fullmatch(str(user.get('id', ''))):
            raise OAuthFailure('Discord supplied invalid account details')
        return user
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError) as exc:
        raise OAuthFailure('Unable to complete Discord authentication') from exc


def session_from_request(request):
    if 'verified_club_session' in request:
        return request['verified_club_session']
    manager = request.app['club_oauth']
    session=manager.identify_session(request.cookies.get(COOKIE_NAME))
    if session and session.local_epoch is not None:
        from services import standalone_accounts
        if not standalone_accounts.session_valid(session.discord_id,session.local_epoch):
            return None
    return session


def remove_cookie(response):
    response.del_cookie(COOKIE_NAME, path='/', secure=True, httponly=True, samesite='Lax')
    return response


def require_session(request):
    session = session_from_request(request)
    if session is None:
        raise web.HTTPUnauthorized(text='Sign in to view your bowler.')
    return session
