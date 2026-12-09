"""Private Discord controller for the same persistent website friendly games."""
import asyncio
import sqlite3
import discord
from discord import app_commands
from discord.ext import commands,tasks
from services import shared_friendly,web_account,web_friendly
from services.lane_physics import PATTERNS

CLUB='https://gutter-saints-bowling-production.up.railway.app/club/play/friendly'
ERRORS=(sqlite3.Error,web_account.AccountUnavailable,ValueError)


def safe(value):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(value)))


def error_text(exc):
    if isinstance(exc,(web_account.AccountUnavailable,web_friendly.ChallengeConflict)):
        return safe(str(exc))
    return 'Shared challenges temporarily unavailable. Check your input and refresh the lobby.'


def selected_match(data,selected=None):
    return next((m for m in data['matches'] if m['match_id']==selected),
                data['matches'][0] if data['matches'] else None)


def lobby_embed(data,selected=None,notice=''):
    m=selected_match(data,selected)
    description='Same private match on Discord and the website. No XP, career rewards or standings.'
    if notice:
        description+='\n\n'+notice
    e=discord.Embed(title='🎳 Shared Friendly Challenges',description=description,colour=discord.Colour.blurple())
    if not data['bowler']:
        e.add_field(name='Create your bowler first',value='Use /menu or the website Rookie Builder.',inline=False)
    elif not m:
        e.add_field(name='No recent challenges',value='Invite another linked bowler to play.',inline=False)
    else:
        e.add_field(name='Match',value=safe(m['host'])+' vs '+safe(m['guest'])+' · '+m['status'].title()+'\n'+safe(PATTERNS[m['lane']]['name']),inline=False)
        game=m['game']
        if game:
            if m['status']=='complete':
                e.add_field(name='Result',value=('Winner: '+safe(game['winner']) if game['winner'] else 'Draw')+'\n'+
                            '\n'.join(safe(name)+': '+str(score) for name,score in game['scores'].items()),inline=False)
            else:
                e.add_field(name='Current turn',value=safe(game['turn'])+' · Frame '+str(game['frame'])+' · Ball '+str(game['ball'])+
                            ('\nYour turn' if m['can_bowl'] else '\nWaiting for opponent'),inline=False)
            for card in game['scorecards']:
                frames=' | '.join(str(f['rolls']) for f in card['frames']) or 'Not started'
                e.add_field(name=safe(card['name'])[:256],value=safe(frames)+'\nConfirmed score: '+str(card['confirmed_score']),inline=False)
            last=game['broadcast']['delivery']
            if last:
                e.add_field(name='Latest delivery',value=safe(last['bowler'])+' · '+safe(last['celebration'])+'\nPins standing: '+
                            (', '.join(map(str,last['after'])) or 'None'),inline=False)
    e.set_footer(text='Refresh for opponent actions • Reopen /shared_friendly after a restart')
    return e


async def private_defer(i):
    # Never overwrite a public main menu with private match data.
    flags=getattr(getattr(i,'message',None),'flags',None)
    if getattr(flags,'ephemeral',False):
        await i.response.defer()
    else:
        await i.response.defer(ephemeral=True,thinking=True)


async def render(i,selected=None,notice=''):
    try:
        data=await asyncio.to_thread(shared_friendly.lobby,i.user.id)
        await i.edit_original_response(content=None,embed=lobby_embed(data,selected,notice),
            attachments=[],view=FriendlyLobby(i.user.id,data,selected),
            allowed_mentions=discord.AllowedMentions.none())
    except ERRORS as exc:
        await i.edit_original_response(content=error_text(exc),embed=None,attachments=[],view=None,
            allowed_mentions=discord.AllowedMentions.none())


async def open_lobby(i):
    if not shared_friendly.enabled():
        return await i.response.send_message('Shared Discord challenges are not enabled.',ephemeral=True)
    await private_defer(i)
    await render(i)


async def perform(i,match,operation):
    # Capture the displayed revision, not a freshly fetched revision.
    await private_defer(i)
    try:
        result=await asyncio.to_thread(shared_friendly.action,i.user.id,match['match_id'],match['revision'],operation)
        await render(i,result['match_id'],'Saved: '+result['status'].title())
    except ERRORS as exc:
        await render(i,match['match_id'],error_text(exc))


class InviteModal(discord.ui.Modal,title='Invite a bowler'):
    opponent=discord.ui.TextInput(label='Opponent bowler name',max_length=32)
    lane=discord.ui.TextInput(label='Lane: house/fresh/oily/dry/transition/sport/heavy',default='house',max_length=12)
    def __init__(self,owner):
        super().__init__()
        self.owner=owner

    async def on_submit(self,i):
        if i.user.id!=self.owner:
            return await i.response.send_message('Not your lobby.',ephemeral=True)
        await private_defer(i)
        try:
            result=await asyncio.to_thread(shared_friendly.invite,i.user.id,self.opponent.value,self.lane.value.strip().lower())
            await render(i,result['match_id'],'Challenge sent.')
        except ERRORS as exc:
            await render(i,notice=error_text(exc))


class FriendlyLobby(discord.ui.View):
    def __init__(self,owner,data,selected=None):
        super().__init__(timeout=600)
        self.owner=owner
        self.match=selected_match(data,selected)
        if data['matches']:
            picker=discord.ui.Select(placeholder='Select a recent challenge',row=0,
                options=[discord.SelectOption(label=(m['host']+' vs '+m['guest'])[:100],
                    description=m['status'].title(),value=m['match_id'],default=m is self.match)
                    for m in data['matches'][:16]])
            async def choose(i):
                await private_defer(i)
                await render(i,picker.values[0])
            picker.callback=choose
            self.add_item(picker)
        if self.match:
            for flag,op,label,style in (
                ('can_accept','accept','Accept',discord.ButtonStyle.success),
                ('can_decline','decline','Decline',discord.ButtonStyle.danger),
                ('can_cancel','cancel','Cancel invite',discord.ButtonStyle.secondary),
                ('can_bowl','bowl','BOWL',discord.ButtonStyle.success),
                ('can_abandon','abandon','Abandon',discord.ButtonStyle.danger)):
                if self.match[flag]:
                    button=discord.ui.Button(label=label,style=style,row=1)
                    async def callback(i,operation=op,match=self.match):
                        await perform(i,match,operation)
                    button.callback=callback
                    self.add_item(button)
        invite=discord.ui.Button(label='Invite bowler',style=discord.ButtonStyle.primary,row=2,disabled=not data['bowler'])
        async def compose(i):
            await i.response.send_modal(InviteModal(self.owner))
        invite.callback=compose
        self.add_item(invite)
        self.add_item(discord.ui.Button(label='Website lobby',url=CLUB,row=2))

    async def interaction_check(self,i):
        if i.user.id==self.owner:
            return True
        await i.response.send_message('Not your lobby.',ephemeral=True)
        return False

    @discord.ui.button(label='Refresh',style=discord.ButtonStyle.secondary,row=2)
    async def refresh(self,i,button):
        await private_defer(i)
        await render(i,self.match['match_id'] if self.match else None)

    @discord.ui.button(label='Main menu',style=discord.ButtonStyle.secondary,row=2)
    async def home(self,i,button):
        from services.menu_navigation import menu_home
        await menu_home(i)


class SharedFriendly(commands.Cog):
    def __init__(self,bot):
        self.bot=bot

    async def cog_load(self):
        self.notify.start()

    def cog_unload(self):
        self.notify.cancel()

    @app_commands.command(name='shared_friendly',description='Open your private cross-platform friendly challenge lobby')
    async def shared_friendly(self,i:discord.Interaction):
        await open_lobby(i)

    @app_commands.command(name='friendly_notifications',description='Opt in or out of private Discord challenge invitation DMs')
    async def notification_settings(self,i:discord.Interaction,enabled:bool):
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            await asyncio.to_thread(shared_friendly.notification_preference,i.user.id,enabled)
            await i.edit_original_response(content='Challenge invitation DMs '+('enabled.' if enabled else 'disabled.'))
        except ERRORS as exc:
            await i.edit_original_response(content=error_text(exc))

    @tasks.loop(seconds=30)
    async def notify(self):
        if not shared_friendly.enabled() or not self.bot.is_ready():
            return
        try:
            notices=await asyncio.to_thread(shared_friendly.claim_notifications)
        except ERRORS:
            return
        for notice in notices:
            try:
                user=self.bot.get_user(notice['recipient']) or await self.bot.fetch_user(notice['recipient'])
                await user.send('🎳 '+safe(notice['challenger'])+' invited you to a private friendly bowling match. '
                    'Open /shared_friendly in the Bowling server or '+CLUB+' to respond. '
                    'Use /friendly_notifications enabled:False to stop invitation DMs.',
                    allowed_mentions=discord.AllowedMentions.none())
            except (discord.HTTPException,asyncio.TimeoutError):
                pass

    @notify.before_loop
    async def before_notify(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(SharedFriendly(bot))
