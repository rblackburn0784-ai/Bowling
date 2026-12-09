import os
import unittest
from unittest.mock import patch
from aiohttp.test_utils import TestClient, TestServer
from services import public_site
from services.web_broadcast import delivery, project
from services.web_broadcast_ui import render

EVENT={'bowler':'<Saint>','frame':2,'ball':1,'before':list(range(1,11)),
       'down':list(range(1,11)),'after':[],'strike_streak':3,'rng_state':'secret','owner_id':123}

class BroadcastProjection(unittest.TestCase):
    def test_real_pin_truth_and_no_private_fields(self):
        d=delivery(EVENT,'01_cardigan_classic')
        self.assertEqual(d['celebration'],'Turkey')
        self.assertEqual(d['after'],[])
        self.assertNotIn('rng_state',d)
        self.assertNotIn('owner_id',d)
    def test_invalid_pin_partition(self):
        self.assertIsNone(delivery({**EVENT,'after':[1]}))
        self.assertIsNone(delivery({**EVENT,'before':[True]}))
    def test_gutter_then_spare_not_strike(self):
        d=delivery({**EVENT,'ball':2,'spare':True,'strike_streak':0})
        self.assertEqual(d['celebration'],'Spare')
    def test_legacy_rack_has_no_fake_replay(self):
        d=project({}, {'bowler':{'name':'A'},'standing':[3,7]})
        self.assertIsNone(d['delivery'])
        self.assertNotIn('Replay saved delivery',render(d))
    def test_saved_replay_escapes_names_and_three_cameras(self):
        d=project({'broadcast_delivery':delivery(EVENT)}, {'bowler':{'name':'A'}})
        page=render(d)
        self.assertIn('&lt;Saint&gt;',page)
        self.assertIn('Replay saved delivery',page)
        self.assertEqual(page.count('data-pin='),30)
        self.assertNotIn('<Saint>',page)
    def test_bad_sprite_is_not_a_path(self):
        self.assertIsNone(delivery(EVENT,'../secret')['sprite'])

class BroadcastArt(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env=patch.dict(os.environ,{'BOWLING_DATA_READY':'0'})
        self.env.start()
        self.client=TestClient(TestServer(public_site.create_public_app(None)))
        await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close()
        self.env.stop()
    async def test_allowed_camera_assets(self):
        for name in ('lane','overhead','pit','standing','overhead-1'):
            r=await self.client.get('/art/broadcast/'+name+'.png')
            self.assertEqual(r.status,200)
            await r.read()
    async def test_sprite_sequence_and_allowlist(self):
        r=await self.client.get('/art/broadcast/sprite/01_cardigan_classic/5.png')
        self.assertEqual(r.status,200)
        await r.read()
        self.assertEqual((await self.client.get('/art/broadcast/secret.png')).status,404)
        self.assertEqual((await self.client.get('/art/broadcast/sprite/01_cardigan_classic/6.png')).status,404)
