"""v2.9.7 Railway foundation: web is read-only, bot launch is migration-gated."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from services import public_site
from services.public_site import create_public_app, migration_ready

class RailwayDataTests(unittest.TestCase):
    def test_migration_defaults_to_disabled_and_no_db_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'gutter_saints.db'
            with patch.object(public_site,'DB_PATH',db), patch.dict(os.environ,{'BOWLING_DATA_READY':'0'}):
                self.assertFalse(migration_ready())
                self.assertFalse(db.exists())
                self.assertEqual(public_site._public_totals(), {'bowlers':None,'games':None})

    def test_invalid_or_partial_db_cannot_enable_bot(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'gutter_saints.db'
            db.write_bytes(b'not a database')
            with patch.object(public_site,'DB_PATH',db), patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}):
                self.assertFalse(migration_ready())
            db.unlink()
            with sqlite3.connect(db) as con:
                con.execute('CREATE TABLE bowlers(id INTEGER)')
            with patch.object(public_site,'DB_PATH',db), patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}):
                self.assertFalse(migration_ready())

    def test_valid_imported_db_allows_read_only_statistics(self):
        from services.railway_migration import export_private, import_private
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / 'source.db'
            db = root / 'gutter_saints.db'
            with sqlite3.connect(src) as con:
                for table in ('bowlers', 'games', 'deliveries', 'bowler_stats', 'tournaments'):
                    con.execute('CREATE TABLE '+table+'(id INTEGER PRIMARY KEY, status TEXT)')
                con.execute("INSERT INTO bowlers VALUES (1, 'active')")
                con.execute("INSERT INTO games VALUES (1, 'completed')")
            export_private(src, root / 'transfer')
            with patch.dict(os.environ, {'BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0'}):
                import_private(root/'transfer'/'gutter_saints.db',
                               root/'transfer'/'manifest.json', db)
            with patch.object(public_site,'DB_PATH',db), patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}):
                self.assertTrue(migration_ready())
                self.assertEqual(public_site._public_totals(), {'bowlers':1,'games':1})
            self.assertTrue(db.exists())

    def test_railway_configuration_default_keeps_local_data_path(self):
        import config
        self.assertEqual(config.DB_PATH.name,'gutter_saints.db')
        self.assertEqual(config.DB_PATH.parent,config.DATA_DIR)

    def test_bot_module_is_import_safe_without_discord_token(self):
        import importlib
        with patch.dict(os.environ,{'DISCORD_TOKEN':''}):
            mod = importlib.import_module('bot')
            self.assertTrue(callable(mod.main))
            self.assertTrue(hasattr(mod,'bot'))


class PublicSiteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client=TestClient(TestServer(create_public_app(None)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_website_branding_and_20_character_gallery(self):
        with patch.dict(os.environ,{'BOWLING_DATA_READY':'0'}):
            response=await self.client.get('/')
            self.assertEqual(response.status,200)
            txt=await response.text()
            self.assertIn('GUTTER SAINTS',txt)
            self.assertIn('STRIKE LIKE',txt)
            self.assertIn('01 · Cardigan Classic',txt)
            self.assertIn('20 · Metallic Silver',txt)
            self.assertIn('not been imported',txt)
            self.assertEqual(txt.count('<article class="bowler">'),20)
            self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')

    async def test_health_probe_is_live_but_readiness_is_gated(self):
        with patch.dict(os.environ,{'BOWLING_DATA_READY':'0'}):
            health=await self.client.get('/healthz')
            self.assertEqual(health.status,200)
            self.assertEqual((await health.json())['version'],'2.9.8e1')
            ready=await self.client.get('/readyz')
            self.assertEqual(ready.status,503)
            overview=await self.client.get('/api/v1/public/overview')
            content=await overview.json()
            self.assertEqual(content['characters'],20)
            self.assertFalse(content['data_ready'])
            self.assertIsNone(content['totals']['bowlers'])

    async def test_character_art_is_served_without_path_traversal(self):
        good=await self.client.get('/art/sprites/01_cardigan_classic/1.png')
        self.assertEqual(good.status,200)
        self.assertIn('image/png',good.headers['Content-Type'])
        await good.read()
        cheer=await self.client.get('/art/sprites/20_metallic_silver/cheer.png')
        self.assertEqual(cheer.status,200)
        await cheer.read()
        wrong=await self.client.get('/art/sprites/01_cardigan_classic/2.png')
        self.assertEqual(wrong.status,404)
        unknown=await self.client.get('/art/sprites/does_not_exist/1.png')
        self.assertEqual(unknown.status,404)

    async def test_no_browser_gameplay_or_private_records_routes(self):
        for url in ('/api/v1/roll','/api/v1/players/1','/login','/api/v1/bowlers'):
            with self.subTest(url=url):
                response=await self.client.post(url)
                self.assertIn(response.status,(404,405))

if __name__=='__main__':
    unittest.main()
