from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from tbh.automation import Engine, Settings, View
from tbh.vision import Finding, IMAGES, read, analyze


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def replay(name):
    raw=read(FIXTURES/(name+".png"))
    return View(raw,analyze(raw))


class BossTests(unittest.TestCase):
    def test_inline_keys(self):
        raw=np.zeros((300,900,3),np.uint8)
        patch=raw[76:226,103:233]
        patch[:]=read(FIXTURES/"钥匙单行14.png")
        marker=Finding("toggle","菜单开关",(800,135,51,49),1,True)
        def available():
            return View(raw,[marker]).has_keys()
        self.assertTrue(available())  # 14/1
        zero=read(IMAGES/"钥匙数字零.png")
        patch[121:133,68:77]=zero
        self.assertTrue(available())  # 10/1
        patch[119:135,55:68]=0
        self.assertFalse(available())  # 0/1
        patch[119:135,68:77]=0
        self.assertFalse(available())  # missing numerator
        patch[119:135,68:77]=read(FIXTURES/"钥匙单行14.png")[119:135,59:68]
        self.assertTrue(available())  # 1/1
        patch[119:135,77:96]=0
        self.assertFalse(available())

    def test_scroll_before_entering_boss(self):
        lower=replay("第三章下半段")
        farm=replay("返回3-9实测")
        for v in (lower,farm):
            v.items.append(Finding("toggle","菜单开关",(0,0,50,50),1,True))
        self.assertIsNone(Engine().step(lower))
        e=Engine(Settings(boss=True))
        with patch.object(View,"has_keys",return_value=True):
            action=e.step(lower)
            self.assertEqual(action.key,"scroll")
            self.assertEqual(action.point,(245,424))
            e.sent(action,lower)
            self.assertIsNone(e.step(farm))
            self.assertEqual(e.step(farm).key,"boss")

    def test_scroll_limit_and_wrong_chapter(self):
        lower=replay("第三章下半段")
        e=Engine(Settings(boss=True))
        for _ in range(6):
            a=e.check_boss(lower,1)
            self.assertEqual(a.key,"scroll")
            e.sent(a,lower)
            self.assertIsNone(e.step(lower))
        self.assertIsNone(e.check_boss(lower,2))
        self.assertTrue(e.halted)
        lower.g[180:250]=0
        self.assertIsNone(lower.stage())

    def test_keys(self):
        raw=np.zeros((300,900,3),np.uint8)
        raw[76:226,103:233]=read(IMAGES/"战斗区首领钥匙.png")
        marker=Finding("toggle","菜单开关",(800,135,51,49),1,True)
        self.assertTrue(View(raw,[marker]).has_keys())
        raw[185:201,151:202]=0
        self.assertFalse(View(raw,[marker]).has_keys())
        raw[76:226,103:233]=read(FIXTURES/"keys-zero.png")
        v=View(raw,[marker])
        self.assertFalse(v.has_keys())
        self.assertTrue(v.keys_empty)

    def test_round(self):
        farm=replay("返回3-9实测")
        boss=replay("首领战实测")
        changed=replay("首领战钥匙减少")
        marker=Finding("toggle","菜单开关",(0,0,50,50),1,True)
        for v in (farm,boss,changed):
            v.items.append(marker)
        e=Engine(Settings(boss=True))
        with patch.object(farm,"has_keys",return_value=True):
            action=e.step(farm)
            self.assertEqual(action.key,"boss")
            self.assertEqual(action.point,(325,420))
            e.sent(action,farm)
            self.assertIsNone(e.step(boss,11))
            self.assertTrue(e.boss_active)
            for now in (12,17,90,780):
                self.assertIsNone(e.step(changed,now))
                self.assertNotEqual(e.state,"rest")
            chests=replay("首领宝箱实测")
            boss.items.extend(i for i in chests.items if i.kind=="chest")
            loot=e.step(boss,781)
            self.assertTrue(loot.right)
            self.assertEqual(loot.data,("橙",1))
            e.sent(loot,boss)
            e.saw_open=True
            e.step(farm,782)
            self.assertEqual(e.step(farm,783).key,"boss")

    def test_no_keys_or_wrong_map(self):
        farm=replay("返回3-9实测")
        farm.items.append(Finding("toggle","菜单开关",(0,0,50,50),1,True))
        e=Engine(Settings(boss=True))
        for _ in range(3):
            self.assertIsNone(e.step(farm))
        self.assertEqual(e.state,"rest")
        with patch.object(farm,"has_keys",return_value=True):
            self.assertIsNone(Engine().step(farm))
            farm.g[100:260]=0
            self.assertIsNone(Engine(Settings(boss=True)).step(farm))

    def test_loot_during_cleanup(self):
        v=replay("首领宝箱实测")
        v.items=[i for i in v.items if i.kind!="toggle"]
        v.items.extend([Finding("toggle","菜单开关",(0,0,50,50),1,True),
                        Finding("cube","0/9",(0,0,50,50),1,0)])
        e=Engine(Settings(gear=True,boss=True))
        e.state="clean"
        e.boss_active=True
        self.assertEqual(e.step(v).data,("橙",1))
