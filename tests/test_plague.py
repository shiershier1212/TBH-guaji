"""Offline composites only. Never opens the game or sends input."""
import unittest
from unittest.mock import patch
import cv2 as cv
from tbh.automation import Engine, Settings, View
from tbh.plague import read_map
from tbh.vision import Finding, IMAGES, read, analyze


def scene(value):
    # Recompose the numerator with glyphs from the supplied 442 / 500 sample.
    ref=read(IMAGES/"瘟疫之地-折磨-强度20.png")
    a=ref.copy()
    a[769:803,58:570]=ref[769:803,520:521]
    a[769:803,58:58+round(value*512/500)]=ref[769:803,155:156]
    if value==0:
        a[775:797,275:288]=ref[775:797,338:351]
        a[775:797,293:352]=ref[775:797,307:366]
    else:
        a[775:797,307:366]=ref[775:797,307:366]
        for k,n in enumerate(str(value)):
            # Only the ones place lacks a 9 sample. Use another numeric glyph.
            x={"4":261,"5":324,"0":338,"2":288,"9":288}[n]
            a[775:797,261+14*k:274+14*k]=ref[775:797,x:x+13]
    return a


def view(frame,scale=1):
    a=cv.resize(frame,None,fx=scale,fy=scale)
    return View(a,analyze(a,scale)+[Finding("toggle","菜单开关",(0,0,50,50),1,True)],scale)


class PlagueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        farm=read(IMAGES/"传送门-折磨-第3章.png")
        cls.farm=view(farm)
        cls.high=view(scene(450))
        cls.low=view(read(IMAGES/"瘟疫之地-折磨-强度20.png"))
        cls.empty=view(scene(0))
        farm[428:521,288:431]=read(IMAGES/"首领战地图.png")[51:144,10:153]
        cls.away=view(farm)

    def send(self,e,v,key):
        act=e.step(v)
        self.assertIsNotNone(act,e.message)
        self.assertEqual(act.key,key)
        e.sent(act,v)
        return act

    def check(self,v,boss=False):
        e=Engine(Settings(store=False,plague=True,boss=boss))
        self.send(e,self.farm,"plague_tab")
        self.assertIsNone(e.step(v))
        return e

    def test_threshold_and_readback(self):
        self.assertEqual(read_map(self.low).level,"low")
        for scale in (.6,.8,1,1.25,1.5):
            with self.subTest(scale=scale):
                self.assertNotEqual(read_map(view(scene(449),scale)).level,"ready")
                self.assertEqual(read_map(view(scene(450),scale)).level,"ready")
                self.assertEqual(read_map(view(scene(500),scale)).level,"ready")
                self.assertEqual(read_map(view(scene(0),scale)).level,"empty")

    def test_skip_low_wrong_strength_and_damaged_counter(self):
        for area in [(slice(356,396),slice(291,340)),(slice(770,801),slice(243,370)),
                     (slice(510,565),slice(288,345))]:
            image=scene(500)
            image[area]=0
            v=view(image)
            self.assertEqual(self.check(v).step(v).key,"chapter")
        e=self.check(self.low)
        self.send(e,self.low,"chapter")
        for _ in range(3):
            self.assertIsNone(e.step(self.farm))
        self.assertEqual(e.state,"rest")

    def test_battle_until_empty_then_active_return(self):
        e=self.check(self.high)
        self.assertEqual(self.send(e,self.high,"plague_enter").point,(316,536))
        self.assertIsNone(e.step(self.high))
        self.assertIsNone(e.step(self.low))
        self.assertEqual(e.plague_phase,"active")
        self.assertIsNone(e.step(self.empty))
        self.assertIsNone(e.step(self.low))
        self.assertIsNone(e.step(self.empty))
        self.send(e,self.empty,"chapter")
        self.assertIsNone(e.step(self.away))
        self.assertEqual(self.send(e,self.away,"farm").point,(334,489))
        for _ in range(3):
            self.assertIsNone(e.step(self.farm))
        self.assertEqual(e.state,"rest")
        self.assertEqual(e.plague_done,1)

    def test_auto_return_before_boss(self):
        with patch.object(self.farm,"has_keys",return_value=True):
            e=self.check(self.high,True)
            self.send(e,self.high,"plague_enter")
            self.assertIsNone(e.step(self.low))
            self.assertIsNone(e.step(self.farm))
            self.assertEqual(e.step(self.farm).key,"boss")

    def test_unknown_after_entry_never_reenters_or_returns(self):
        e=self.check(self.high)
        self.send(e,self.high,"plague_enter")
        a=scene(0)
        a[769:803,58:570]=0
        unknown=view(a)
        for _ in range(22):
            self.assertIsNone(e.step(unknown))
        self.assertTrue(e.halted)

    def test_off_single_round_and_shortcuts(self):
        for e in [Engine(Settings(store=False)),Engine(Settings(store=False,plague=True),once=True),
                  Engine(Settings(store=False,plague=True),boxes_only=True)]:
            self.assertIsNone(e.step(self.farm))
            self.assertTrue(e.halted or e.state=="rest")
