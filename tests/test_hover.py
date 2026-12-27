"""Exercise post-click hover removal without touching the real desktop."""
import unittest
from dataclasses import replace
from unittest.mock import patch
from tbh import app
from tbh.automation import Settings, View
from tbh.vision import Finding
from tests.test_automation import snap


class HoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cube=snap("魔方-装备空槽")

    def setUp(self):
        def mock(name, result=None):
            p=patch("tbh.app."+name,return_value=result)
            self.addCleanup(p.stop)
            return p.start()
        mock("win32gui.GetForegroundWindow",7)
        self.hit=mock("win32gui.WindowFromPoint",7)
        self.ensure=mock("controls.ensure_front")
        self.click=mock("controls.click")
        self.cursor=mock("win32api.GetCursorPos",(10,10))
        self.move=mock("win32api.SetCursorPos")
        mock("time.sleep")
        self.s=app.Session(Settings(store=False,gear=True),manual=True)
        self.window=(7,-200,25,1200,1100)
        self.pic=app.SimpleNamespace(info=dict(window=self.window,raw=self.cube.g))
        self.items=[replace(i,value=app.BAG_STORE) if i.kind=="source" else i for i in self.cube.items]
        self.unknown=[replace(i,value="来源未知") if i.kind=="source" else i for i in self.items]

    def switch(self, takeover=False):
        plan=self.s.process(self.pic,self.items,1)
        self.assertEqual(plan[0].key,"source")
        x,y=plan[0].point
        dest=(x-200,y+25)
        self.click.return_value=dest
        self.cursor.side_effect=[(10,10),(60,60) if takeover else dest]
        self.s.commit(self.pic,self.items,1,plan)
        self.assertEqual(self.s.engine.pending.key,"source")

    def test_switch_then_wait_for_visible_source_without_second_click(self):
        self.switch()
        self.move.assert_called_once()
        self.assertGreater(self.s.settle_until,0)
        self.cursor.side_effect=None
        self.cursor.return_value=self.s.cursor
        self.s.process(self.pic,self.unknown,1)
        self.assertIsNotNone(self.s.engine.pending)
        self.s.process(self.pic,self.cube.items,1)
        self.assertIsNone(self.s.engine.pending)
        self.assertFalse(self.s.engine.halted)
        self.click.assert_called_once()

    def test_takeover_preserves_sent_action(self):
        self.switch(takeover=True)
        self.move.assert_not_called()
        self.assertTrue(self.s.pause_until)

    def test_obstructed_destination_is_skipped(self):
        self.hit.return_value=8
        self.switch()
        self.move.assert_not_called()

    def test_preexisting_tooltip(self):
        x,y,w,h=self.cube.find("source").box
        self.cursor.return_value=(x+w//2-200,y+h//2+25)
        self.assertIsNone(self.s.process(self.pic,self.unknown,1))
        self.move.assert_called_once()
        self.click.assert_not_called()
        self.assertFalse(self.s.engine.halted)

    def test_collapsed_panels_use_scaled_battle_ground(self):
        self.s.bound=self.window
        self.s.cursor=(10,10)
        v=View(self.cube.g,[Finding("toggle","菜单开关",(900,600,40,40),1,True)],.8)
        self.assertTrue(self.s.park_pointer(v))
        self.move.assert_called_once_with((520,793))

    def test_chest_preserves_feedback_coordinates(self):
        self.s=app.Session(Settings(store=False))
        chest=snap("宝箱-蓝色")
        items=chest.items+[Finding("toggle","菜单开关",(900,600,50,50),1,True)]
        self.pic.info["raw"]=chest.g
        plan=self.s.process(self.pic,items,1)
        self.assertTrue(plan[0].right)
        self.click.return_value=(10,10)
        self.s.commit(self.pic,items,1,plan)
        self.move.assert_called_once()
        self.assertEqual(self.s.feedback[1],plan[0].point)
