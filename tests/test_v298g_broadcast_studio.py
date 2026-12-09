import sqlite3
import unittest
from services.web_broadcast_studio import match_key,presentation,finals
from services.web_club_ui import _studio_match,_studio_finals,_spectator

UID='a'*32

class StudioTests(unittest.TestCase):
    def test_opaque_stable_identity(self):
        self.assertEqual(len(match_key(UID)),24)
        self.assertNotEqual(match_key(UID),UID)
        self.assertEqual(match_key('channel-id'),'')
    def test_roster_is_safe_and_bounded(self):
        p=presentation({'session_uid':UID,'ball_count':3,'players':[{'bowler':{
            'name':'<Bowler>','team_name':'Saints','owner_id':123,'sprite_key':'../secret'}}]})
        self.assertEqual(p['delivery_no'],3)
        self.assertIsNone(p['roster'][0]['sprite'])
        self.assertNotIn('owner_id',str(p))
    def test_opening_and_roster_escaping(self):
        m={'bowlers':['<Bowler>'],'frame':1,'lane':'house','delivery_no':0,
           'match_key':match_key(UID),'roster':[{'name':'<Bowler>','team':'Saints'}]}
        html=_studio_match(m)
        self.assertIn('MATCH INTRODUCTION',html)
        self.assertIn('&lt;Bowler&gt;',html)
        self.assertNotIn('<Bowler>',html)
        self.assertIn('data-delivery-no="0"',html)
    def test_autoplay_control_only_live(self):
        self.assertIn('id="auto-replay"',_spectator('content',live=True))
        self.assertNotIn('id="auto-replay"',_spectator('content'))
    def test_final_banner_and_no_duplicate_active(self):
        d={'match_key':match_key(UID),'finished_at':'2026-12-09','high_game':300,
           'perfect':['<Saint>'],'scores':[{'name':'<Saint>','team':'','score':300,'sprite':None}]}
        html=_studio_finals([d])
        self.assertIn('PERFECT GAME',html)
        self.assertIn('&lt;Saint&gt;',html)
        self.assertEqual(_studio_finals([d],{d['match_key']}),'')
    def test_only_committed_public_games(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript("""
        CREATE TABLE games(id,session_uid,status,finished_at);
        CREATE TABLE fixture_games(game_id,fixture_id,status);
        CREATE TABLE fixtures(id,competition_id);
        CREATE TABLE competitions(id,state);
        CREATE TABLE game_results(game_id,tournament_id);
        CREATE TABLE tournaments(id,status);
        CREATE TABLE game_bowlers(game_id,bowler_id,team_id,position,score);
        CREATE TABLE bowlers(id,name,sprite_key);
        CREATE TABLE teams(id,name);
        INSERT INTO competitions VALUES(1,'active'),(2,'draft');
        INSERT INTO fixtures VALUES(1,1),(2,2);
        INSERT INTO fixture_games VALUES(1,1,'complete'),(2,2,'complete'),(4,1,'scheduled');
        INSERT INTO bowlers VALUES(1,'Saint',NULL);
        INSERT INTO game_bowlers VALUES(1,1,NULL,1,300),(2,1,NULL,1,200),(3,1,NULL,1,240),(4,1,NULL,1,220);
        """)
        for i in range(1,5):
            db.execute("INSERT INTO games VALUES(?,?, 'complete',datetime('now'))",(i,str(i)*32))
        result=finals(db)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['perfect'],['Saint'])
        self.assertNotIn('session_uid',str(result))
