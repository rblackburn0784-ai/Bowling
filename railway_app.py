"""Railway process: lightweight public website and optional Discord bot worker.

The bot remains OFF until BOWLING_DATA_READY=1, RAILWAY_RUN_BOT=1,
DISCORD_TOKEN is configured, an existing valid SQLite DB is present,
and the private production cutover has been approved.
This prevents accidentally launching an empty second game while migrating.
"""
import asyncio
import logging
import os

from aiohttp import web
from bot import bot
from config import DB_PATH, DATA_DIR
from services.public_site import create_public_app, migration_ready
from services.worker_lock import DiscordWorkerLock
from services.production_cutover import approved
from services.fresh_start import bootstrap

log = logging.getLogger('gutter_saints.railway')

async def run():
    if os.getenv('BOWLING_FRESH_START') == '1':
        bootstrap(DB_PATH)
    app = create_public_app(bot)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    port = int(os.getenv('PORT', '8080'))
    if not 1 <= port <= 65535:
        raise ValueError('PORT must be a valid TCP port')
    site = web.TCPSite(runner, host='0.0.0.0', port=port)
    await site.start()
    log.info('Gutter Saints public site listening on port %s', port)

    bot_requested = os.getenv('RAILWAY_RUN_BOT', '0') == '1'
    has_token = bool(os.getenv('DISCORD_TOKEN'))
    migrated = migration_ready()
    try:
        if bot_requested and has_token and migrated and approved(DB_PATH):
            log.info('Starting ONE Discord gateway worker (persistent DB: %s)', DB_PATH)
            # The advisory lock stays held for the entire Discord gateway lifetime.
            with DiscordWorkerLock():
                if not migration_ready() or not approved(DB_PATH):
                    raise RuntimeError('Production cutover approval no longer valid')
                async with bot:
                    from services.scheduled_backups import backup_loop
                    backup_task=asyncio.create_task(backup_loop(bot))
                    try:
                        await bot.start(os.environ['DISCORD_TOKEN'])
                    finally:
                        backup_task.cancel()
                        await asyncio.gather(backup_task,return_exceptions=True)
        else:
            log.warning(
                'Discord worker disabled: RAILWAY_RUN_BOT=%s; token_configured=%s; migrated_db_ready=%s; cutover_approved=%s. '
                'Public web preview is available; player progression is untouched.',
                bot_requested, has_token, migrated, approved(DB_PATH))
            await asyncio.Event().wait()
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
