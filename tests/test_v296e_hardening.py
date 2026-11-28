"""v2.9.6e final pre-hosting security and navigation regression gates."""
import base64
import pickle
import random
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from services.safe_snapshots import restore_rng_state
from services.ui_limits import CONTENT_LIMIT, EMBED_DESCRIPTION_LIMIT, clip_discord_text, bound_embed
from services.menu_navigation import edit_panel, modal_panel
from cogs import friendly_challenges


class RestrictedSnapshotTests(unittest.TestCase):
    def test_real_random_snapshot_is_bitwise_compatible(self):
        for seed in (0, 1, 42, 100000000):
            rng = random.Random(seed)
            rng.gauss(0, 1)
            before = rng.getstate()
            encoded = base64.b64encode(pickle.dumps(before)).decode('ascii')
            restored_state = restore_rng_state(encoded)
            self.assertEqual(before, restored_state)
            other = random.Random()
            other.setstate(restored_state)
            self.assertEqual([rng.random() for _ in range(40)], [other.random() for _ in range(40)])

    def test_rejects_pickle_global_execution_before_evaluation(self):
        class Dangerous:
            def __reduce__(self):
                return (eval, ('1+1',))
        encoded = base64.b64encode(pickle.dumps(Dangerous())).decode('ascii')
        with self.assertRaises(ValueError):
            restore_rng_state(encoded)

    def test_rejects_corrupted_and_oversized_states(self):
        for bad in ('garbage!', 'A' * 18001, base64.b64encode(pickle.dumps(('hi',))).decode()):
            with self.subTest(bad=bad[:10]), self.assertRaises(ValueError):
                restore_rng_state(bad)

    def test_saved_game_preserves_rng_and_physics_version(self):
        from models.bowler import Bowler
        from services.game_engine import GameSession
        from services.v25 import session_dict, session_from_dict
        b = Bowler(1, 'Test', 10, 'R', 1, 15, 15, 15, 15, 15, 15)
        for physics in ('2.9.6', '2.9.3', '2.9.0', '2.8.5t'):
            with self.subTest(physics=physics):
                game = GameSession([b], seed=42)
                game.physics_version = physics
                game.bowl()
                saved = session_dict(game)
                recovered = session_from_dict(saved)
                self.assertEqual(recovered.physics_version, physics)
                self.assertEqual(recovered.rng.getstate(), game.rng.getstate())
                self.assertEqual(recovered.scores(), game.scores())


class MessageLimitsTests(unittest.IsolatedAsyncioTestCase):
    async def test_message_and_embed_limits_under_long_player_input(self):
        import discord
        content = '🎳 Bowlers\n' + ('• ' + 'X' * 90 + '\n') * 200
        self.assertLessEqual(len(clip_discord_text(content).encode('utf-16-le')) // 2, CONTENT_LIMIT)
        self.assertLessEqual(len(clip_discord_text('🎳' * 2000).encode('utf-16-le')) // 2, CONTENT_LIMIT)
        self.assertIn('omitted', clip_discord_text(content))
        self.assertEqual(clip_discord_text('Short'), 'Short')
        embed = discord.Embed(title='My Competition', description='Y' * 9000)
        self.assertLessEqual(len(bound_embed(embed).description.encode('utf-16-le')) // 2, EMBED_DESCRIPTION_LIMIT)

    async def test_navigation_reuses_message_and_clears_old_image(self):
        from discord import Embed
        response = SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock())
        i = SimpleNamespace(response=response)
        await edit_panel(i, embed=Embed(title='My Bowler'), file=object())
        self.assertEqual(len(response.edit_message.call_args.kwargs['attachments']), 1)
        await edit_panel(i, content='Long\n' + '👀' * 3000)
        kw = response.edit_message.call_args.kwargs
        self.assertLessEqual(len(kw['content'].encode('utf-16-le')) // 2, 1900)
        self.assertEqual(kw['attachments'], [])
        self.assertIsNone(kw['embed'])
        response.send_message.assert_not_called()

    async def test_equipment_requires_owner_before_mutation(self):
        from unittest.mock import patch
        from cogs.menu import BallSelect
        response = SimpleNamespace(edit_message=AsyncMock(),send_message=AsyncMock())
        i = SimpleNamespace(response=response,user=SimpleNamespace(id=101))
        select = BallSelect(8)
        select._values = ['hybrid']
        with patch('cogs.menu.get_bowler_by_owner',return_value=SimpleNamespace(id=9)), \
             patch('cogs.menu.set_bowler_ball') as update:
            await select.callback(i)
            update.assert_not_called()
            response.send_message.assert_awaited_once()

    async def test_menus_have_expiry_except_recovery_registration(self):
        from cogs.menu import PublicMenu
        temporary = PublicMenu()
        persistent = PublicMenu(persistent=True)
        self.assertEqual(temporary.timeout,900)
        self.assertIsNone(persistent.timeout)
        self.assertTrue(all(item.custom_id for item in persistent.children))

    async def test_modal_no_message_fallback_is_ephemeral_and_bounded(self):
        response = SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock())
        i = SimpleNamespace(response=response, message=None)
        await modal_panel(i, content='Z' * 5000)
        self.assertLessEqual(len(response.send_message.call_args.kwargs['content']), 1900)
        self.assertTrue(response.send_message.call_args.kwargs['ephemeral'])


class ChallengeAbuseTests(unittest.TestCase):
    def test_one_outstanding_challenge_per_challenger_and_guild(self):
        existing = friendly_challenges.PENDING.copy()
        try:
            friendly_challenges.PENDING.clear()
            self.assertFalse(friendly_challenges.has_pending_challenge(10, 42))
            friendly_challenges.PENDING.add((10, 42, 91))
            self.assertTrue(friendly_challenges.has_pending_challenge(10, 42))
            self.assertFalse(friendly_challenges.has_pending_challenge(11, 42))
            self.assertFalse(friendly_challenges.has_pending_challenge(10, 43))
        finally:
            friendly_challenges.PENDING.clear()
            friendly_challenges.PENDING.update(existing)


if __name__ == '__main__':
    unittest.main()
