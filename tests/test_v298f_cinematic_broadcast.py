import unittest
from unittest.mock import patch
from aiohttp.test_utils import TestClient, TestServer
from services import public_site
from services.web_broadcast import delivery, project
from services.web_broadcast_ui import render

EVENT={'bowler':'Saint','frame':1,'ball':1,'before':list(range(1,11)),
       'down':[1,2,3], 'after':[4,5,6,7,8,9,10], 'ball_key':'solid',
       'physics':{'contact_order':[3,1,2],'impact_x':0.5,'miss':0.1,
                  'metrics':{'entry_angle':4},'private':'do-not-publish'}}

class MotionTests(unittest.TestCase):
    def test_motion_uses_bounded_engine_projection(self):
        d=delivery(EVENT)
        self.assertEqual(len(d['motion']['path']),13)
        self.assertEqual(d['motion']['order'],[3,1,2])
        self.assertTrue(d['motion']['ball'].startswith('solid_'))
        self.assertNotIn('physics',d)
        self.assertNotIn('private',str(d))
    def test_saved_motion_survives_projection(self):
        d=delivery(EVENT)
        result=project({'broadcast_delivery':d},{'bowler':{'name':'Other'}})
        self.assertEqual(result['delivery']['motion'],d['motion'])
    def test_invalid_order_falls_back_to_down_pins_only(self):
        d=delivery({**EVENT,'physics':{'contact_order':[10,1,2]}})
        self.assertEqual(d['motion']['order'],[1,2,3])
    def test_legacy_delivery_has_no_invented_ball_path(self):
        d=delivery({k:v for k,v in EVENT.items() if k!='physics'})
        self.assertIsNone(d['motion'])
    def test_bad_geometry_fails_closed(self):
        d=delivery({**EVENT,'physics':{'impact_x':float('inf')}})
        self.assertIsNone(d['motion'])
    def test_unsafe_saved_asset_is_rejected(self):
        d=delivery(EVENT)
        d['motion']['ball']='../../secret.png'
        self.assertIsNone(delivery(d)['motion'])
    def test_markup_has_controls_and_safe_motion(self):
        d=delivery(EVENT)
        page=render(project({'broadcast_delivery':d},{'bowler':{'name':'Other'}}))
        self.assertIn('broadcast-fullscreen',page)
        self.assertIn('cinematic-ball',page)
        self.assertIn('data-motion=',page)
        self.assertEqual(page.count('data-pin='),30)

class MotionAssets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client=TestClient(TestServer(public_site.create_public_app(None)))
        await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close()
    async def test_ball_allowlist(self):
        r=await self.client.get('/art/broadcast/ball-solid_blue.png')
        self.assertEqual(r.status,200)
        await r.read()
        self.assertEqual((await self.client.get('/art/broadcast/ball-secret.png')).status,404)
