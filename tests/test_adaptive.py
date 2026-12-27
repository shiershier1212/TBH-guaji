import unittest
from unittest.mock import patch
from types import SimpleNamespace
import cv2 as cv
import numpy as np
from tbh import app
from tbh.automation import Engine, Settings, View
from tbh.vision import Finding, SCALE_STEPS, detect_scale, read, IMAGES, analyze
from tests.test_automation import snap, with_items


class AdaptiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.marker=Finding("toggle","菜单开关",(850,830,51,49),1,True)
        cls.stash=with_items(snap("材料仓库-一键存入"),cls.marker)
        cls.blue=Finding("chest","蓝色宝箱",(10,20,68,70),1,4)
        cls.white=Finding("chest","浅色宝箱",(90,20,68,70),1,1)
        cls.cube=with_items(snap("魔方-装备空槽"),cls.marker)

    def test_scales(self):
        raw=read(IMAGES/"游戏全景.png")
        for p in SCALE_STEPS:
            with self.subTest(p=p):
                scaled=cv.resize(raw,None,fx=p/100,fy=p/100)
                self.assertEqual(detect_scale(scaled),p/100)
                self.assertTrue(any(i.kind=="toggle" and i.value for i in analyze(scaled,p/100,fast=True)))
        self.assertIsNone(detect_scale(np.zeros_like(raw)))

    def test_chest_timeout_and_cooldown(self):
        e=Engine(Settings())
        view=with_items(self.stash,self.blue,self.white)
        a=e.step(view,0)
        e.sent(a,view)
        e.saw_open=True
        for _ in range(4):
            e.step(view,1)
        self.assertFalse(e.halted)
        self.assertEqual(e.opened,0)
        self.assertEqual(e.step(view,2).data[0],"浅")
        self.assertEqual(e.step(view,16).data[0],"蓝")

    def test_unreadable_chest_yields_to_store(self):
        v=with_items(self.stash,Finding("chest","蓝色宝箱",(10,20,68,70),1,None))
        e=Engine()
        for _ in range(3):
            self.assertIsNone(e.step(v))
        self.assertEqual(e.step(v).key,"store")

    def test_store_failure_yields_to_cube(self):
        e=Engine(Settings(gear=True),manual=True)
        e.sent(e.step(self.stash),self.stash)
        for _ in range(4):
            e.step(self.cube)
        self.assertEqual(e.step(self.cube).key,"fill")
        self.assertEqual(e.store_changes,0)

    def test_store_detection(self):
        for mode in ("same","digits","obstructed"):
            with self.subTest(mode=mode):
                e=Engine()
                e.sent(e.step(self.stash),self.stash)
                frame=self.stash.g.copy()
                if mode!="same":
                    frame[552:574,199:241]=frame[552:574,279:321]
                if mode=="obstructed":
                    frame[400:580,185:450]=0
                e.step(View(frame,self.stash.items))
                self.assertEqual(e.store_changes,int(mode=="digits"))
                self.assertEqual(e.deposits,1)

    def test_shortcuts(self):
        for key,expected in enumerate([[],[],["装备"],["饰品"]],1):
            e=app.shortcut_session(key).engine
            self.assertEqual(e.types,expected)
            self.assertEqual(e.settings.store,key==2)
            self.assertFalse(e.settings.boss)
            self.assertEqual(e.manual,key!=1)
        e=app.shortcut_session(1).engine
        v=with_items(self.stash,self.blue)
        a=e.step(v)
        self.assertTrue(a.right)
        e.sent(a,v)
        e.step(with_items(self.stash,Finding("full","满",(20,20,30,30),1)))
        self.assertTrue(e.halted)
        self.assertEqual(e.deposits,0)

    def test_scroll_must_move(self):
        from tests.test_boss import replay
        v=with_items(replay("第三章下半段"),self.marker)
        e=Engine(Settings(boss=True))
        e.sent(e.step(v),v)
        for _ in range(3):
            self.assertIsNone(e.step(v))
            self.assertEqual(e.pending.key,"scroll")
        retry=e.step(v)
        self.assertEqual(retry.key,"focus_map")
        self.assertEqual(e.rounds,0)
        self.assertFalse(e.boss_active)

    @patch("tbh.app.controls.click")
    @patch("tbh.app.controls.ensure_front")
    @patch("tbh.app.win32gui.GetForegroundWindow",return_value=1)
    def test_resize_cancels_plan(self,front,ensure,click):
        s=app.Session(Settings())
        pic=SimpleNamespace(info=dict(raw=self.stash.g,window=(1,0,0,900,900)))
        plan=s.process(pic,self.stash.items,1)
        pic.info["window"]=(1,0,0,1100,1100)
        s.commit(pic,self.stash.items,1.25,plan)
        self.assertIsNone(s.process(pic,self.stash.items,1.25))
        click.assert_not_called()
        self.assertFalse(s.engine.halted)
        self.assertEqual(s.scale,1.25)
