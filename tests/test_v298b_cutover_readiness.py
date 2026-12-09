"""v2.9.8e1 — migration readiness, safe preview UI and private cutover rehearsal."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from services import cutover_readiness, public_site
from services import railway_migration as migration


class PrivateCutoverControls(unittest.TestCase):
    def test_public_status_is_preview_without_real_data(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{
            'BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0','DISCORD_TOKEN':'super-secret',
        }):
            path=Path(directory)/'gutter_saints.db'
            result=cutover_readiness.public_status(db_path=path)
            self.assertEqual(result['version'],'2.9.8e1')
            self.assertEqual(result['phase'],'preview')
            self.assertTrue(result['checks']['website'])
            self.assertFalse(result['checks']['player_records'])
            self.assertFalse(result['checks']['account_sign_in'])
            self.assertFalse(result['checks']['discord_gateway'])
            self.assertNotIn('super-secret',json.dumps(result))
            self.assertNotIn(str(directory),json.dumps(result))
            self.assertFalse(path.exists())

    def test_operator_status_only_lists_booleans_without_token(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{
            'BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0',
            'DISCORD_TOKEN':'never-echo-this-token',
        }):
            result=cutover_readiness.operator_status(
                db_path=Path(directory)/'gutter_saints.db')
            self.assertFalse(result['database_verified'])
            self.assertTrue(result['bot_token_configured'])
            self.assertFalse(result['technical_gates_ready'])
            self.assertEqual(len(result['manual_checks_required']),4)
            self.assertNotIn('never-echo-this-token',json.dumps(result))

    def test_rehearsal_uses_only_synthetic_data_and_removes_it(self):
        with tempfile.TemporaryDirectory() as directory:
            real_path=Path(directory)/'gutter_saints.db'
            with patch.object(cutover_readiness,'DB_PATH',real_path), \
                 patch.dict(os.environ,{
                     'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'0'
                 }):
                result=cutover_readiness.rehearsal()
                self.assertEqual(result['result'],'PASS')
                self.assertTrue(result['snapshot_recovered'])
                self.assertTrue(result['duplicate_import_refused'])
                self.assertFalse(result['existing_player_data_touched'])
                self.assertFalse(real_path.exists())

    def test_rehearsal_refuses_when_database_is_live(self):
        for key in ('RAILWAY_RUN_BOT','BOWLING_DATA_READY'):
            with self.subTest(key=key), patch.dict(os.environ,{
                'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'0',key:'1'
            }):
                with self.assertRaisesRegex(migration.MigrationError,'Disable'):
                    cutover_readiness.rehearsal()

    def test_operator_cli_reports_preview_without_activating_bot(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{
            'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'0'
        }):
            target=Path(directory)/'gutter_saints.db'
            self.assertEqual(cutover_readiness.main(['status','--database',str(target)]),0)
            self.assertFalse(target.exists())

    def test_cli_drill_passes_with_disconnected_worker(self):
        with patch.dict(os.environ,{'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'0'}):
            self.assertEqual(cutover_readiness.main(['drill']),0)

    def test_verified_database_state_requires_actual_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            raw=root/'source.db'
            dest=root/'gutter_saints.db'
            with sqlite3.connect(raw) as con:
                for table in migration.CORE_TABLES:
                    con.execute('CREATE TABLE "'+table+'" (id INTEGER PRIMARY KEY)')
                con.execute('INSERT INTO bowlers VALUES (1)')
            with patch.dict(os.environ,{
                'BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0'
            }):
                migration.export_private(raw,root/'transfer')
                migration.import_private(root/'transfer'/'gutter_saints.db',
                                         root/'transfer'/'manifest.json',dest)
            with patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}), \
                 patch('services.cutover_readiness.web_oauth.settings',
                       return_value={'configured':True}):
                report=cutover_readiness.public_status(db_path=dest)
                self.assertTrue(report['checks']['player_records'])
                self.assertTrue(report['checks']['account_sign_in'])
                self.assertFalse(report['checks']['discord_gateway'])
            migration.receipt_path(dest).unlink()
            with patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}):
                self.assertFalse(cutover_readiness.public_status(db_path=dest)['checks']['player_records'])

    def test_public_status_does_not_publish_bowler_counts(self):
        result=cutover_readiness.public_status()
        self.assertNotIn('player_count',json.dumps(result))
        self.assertNotIn('migration_receipt',json.dumps(result))
        self.assertNotIn('token',json.dumps(result).lower())


class ConnectionPages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env=patch.dict(os.environ,{
            'BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0',
            'DISCORD_OAUTH_CLIENT_ID':'','DISCORD_OAUTH_CLIENT_SECRET':'',
            'DISCORD_OAUTH_REDIRECT_URI':'',
        })
        self.env.start()
        self.client=TestClient(TestServer(public_site.create_public_app(None)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.env.stop()

    async def test_connection_page_is_mobile_readable_and_available_from_club(self):
        club=await self.client.get('/club')
        self.assertEqual(club.status,200)
        home=await club.text()
        self.assertIn('href="/club/connection"',home)
        page=await self.client.get('/club/connection')
        self.assertEqual(page.status,200)
        text=await page.text()
        self.assertIn('CONNECTION STATUS',text)
        self.assertIn('Player records',text)
        self.assertIn('Discord sign-in',text)
        self.assertIn('Hosted Discord game',text)
        self.assertIn('Pending',text)
        self.assertIn('Preview',text)
        self.assertIn('aria-current="page"',text)
        self.assertIn('viewport',text)
        self.assertEqual(page.headers.get('Cache-Control'),'no-store')

    async def test_public_status_api_never_returns_db_location_or_secret(self):
        r=await self.client.get('/api/v1/public/connection')
        self.assertEqual(r.status,200)
        data=await r.json()
        self.assertEqual(data['version'],'2.9.8e1')
        self.assertEqual(data['phase'],'preview')
        self.assertFalse(data['checks']['player_records'])
        self.assertFalse(data['checks']['account_sign_in'])
        self.assertEqual(r.headers.get('Cache-Control'),'no-store')
        self.assertNotIn('DISCORD_TOKEN',json.dumps(data))
        self.assertNotIn('/data/gutter_saints.db',json.dumps(data))

    async def test_public_site_has_no_cutover_upload_or_mutation_routes(self):
        for url in ('/api/v1/public/connection','/club/connection',
                    '/api/v1/import','/admin/cutover','/club/transfer'):
            with self.subTest(url=url):
                response=await self.client.post(url,data={'database':'forged'})
                self.assertIn(response.status,(404,405))
        me=await self.client.get('/api/v1/me')
        self.assertEqual(me.status,401)

    async def test_website_version_and_discord_readiness_remain_separate(self):
        h=await self.client.get('/healthz')
        self.assertEqual(h.status,200)
        self.assertEqual((await h.json())['version'],'2.9.8e1')
        r=await self.client.get('/readyz')
        self.assertEqual(r.status,503)
        self.assertFalse((await r.json())['data_ready'])


if __name__ == '__main__':
    unittest.main()
