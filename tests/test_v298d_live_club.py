import unittest
from unittest.mock import patch
import os
from aiohttp.test_utils import TestClient, TestServer
from services.spectator_scoring import frame_card
from services import public_site, web_club_ui

class Scores(unittest.TestCase):
    def test_strike_bonus_pending(self):
        card = frame_card([[10],[7]])
        self.assertEqual(card['confirmed_score'],0)
        self.assertIsNone(card['frames'][0]['cumulative'])
    def test_strike_and_spare(self):
        card = frame_card([[10],[7,3],[8,1]])
        self.assertEqual([f['cumulative'] for f in card['frames']],[20,38,47])
    def test_perfect(self):
        self.assertEqual(frame_card([[10]]*9+[[10,10,10]])['confirmed_score'],300)
    def test_all_spares(self):
        self.assertEqual(frame_card([[5,5]]*9+[[5,5,5]])['confirmed_score'],150)
    def test_tenth_pending(self):
        self.assertEqual(frame_card([[0,0]]*9+[[10,7]])['confirmed_score'],0)
        self.assertIsNone(frame_card([[0,0]]*9+[[10,7]])['frames'][-1]['cumulative'])
    def test_illegal_frames(self):
        for f in ([[10,1]],[[4,7]],[[4],[2,3]],[[True]],[[0,0]]*9+[[10,8,4]]):
            self.assertIsNone(frame_card(f))
    def test_scorecard_names_escaped(self):
        result = web_club_ui._scorecard({'scorecards':[{'name':'<script>',**frame_card([[9,0]])}]})
        self.assertIn('&lt;script&gt;',result)
        self.assertNotIn('<script>',result)

class SpectatorRoutes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'BOWLING_DATA_READY':'0'})
        self.env.start()
        self.client = TestClient(TestServer(public_site.create_public_app(None)))
        await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close()
        self.env.stop()
    async def test_pages_poll_even_in_preview_without_meta_refresh(self):
        for path in ('/club/live','/club/competitions'):
            r=await self.client.get(path)
            body=await r.text()
            self.assertIn('/club/spectator.js',body)
            self.assertIn('Pause updates',body)
            self.assertNotIn('http-equiv="refresh"',body)
            self.assertIn("script-src 'self'",r.headers['Content-Security-Policy'])
    async def test_fragments_read_only_and_uncached(self):
        for path in ('/club/live/fragment','/club/competitions/fragment'):
            r=await self.client.get(path)
            self.assertEqual(r.status,200)
            self.assertFalse((await r.json())['available'])
            self.assertEqual(r.headers['Cache-Control'],'no-store')
            self.assertEqual((await self.client.post(path)).status,405)
    async def test_script_served(self):
        r=await self.client.get('/club/spectator.js')
        self.assertEqual(r.status,200)
        self.assertIn('javascript',r.headers['Content-Type'])
        self.assertIn('visibilitychange',await r.text())
