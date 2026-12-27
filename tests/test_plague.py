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
        active=scene(0)
        active[480:505,322:355]=(30,30,200)
        active[520:550,295:326]=(20,190,20)
        cls.active=view(active)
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

    def test_open_map_without_farm_and_waving_flag(self):
        e=Engine(Settings(store=False,plague=True))
        self.send(e,self.high,"plague_enter")
        frame=scene(442)
        frame[480:505,322:355]=(30,30,200)
        frame[520:550,295:326]=(20,190,20)
        active=view(frame)
        self.assertTrue(read_map(active).flag)
        e=Engine(Settings(store=False,plague=True))
        self.assertIsNone(e.step(active))
        self.assertEqual(e.plague_phase,"active")

    def test_return_scroll_accepts_inactive_farm(self):
        from tbh.automation import Action
        e=Engine(Settings(store=False,plague=True))
        e.plague_phase="return"
        e.plague_cleared=True
        for key in ("scroll","focus_map"):
            e.pending=Action(key,"定位",(0,0))
            self.assertTrue(e.verified(self.away))

    def test_two_chest_types_and_right_click(self):
        frame=cv.copyMakeBorder(read(IMAGES/"宝箱-瘟疫.png"),30,40,30,175,cv.BORDER_CONSTANT)
        other=read(IMAGES/"宝箱-浅色备用.png")
        frame[30:30+len(other),160:160+other.shape[1]]=other
        for scale in (.6,.8,1,1.25,1.5):
            v=view(frame,scale)
            boxes={i.label[:4]:i.value for i in v.items if i.kind=="chest" and i.score>=.87}
            self.assertEqual(boxes,{"瘟疫宝箱":1,"浅色宝箱":1})
            e=Engine(Settings(store=False))
            e.skipped.add("浅")
            a=e.step(v)
            self.assertEqual((a.key,a.right,a.data),("open",True,("瘟",1)))

    def test_entry_ignores_meter(self):
        damaged=scene(0)
        damaged[720:805]=0
        for scale in (.6,.8,1,1.25,1.5):
            for a in (scene(0),scene(442),damaged):
                v=view(a,scale)
                self.send(self.check(v),v,"plague_enter")

    def test_threshold_is_strict_and_only_for_entry(self):
        for scale in (.6,.8,1,1.25,1.5):
            v=view(scene(450),scale)
            for limit in (449,450,451):
                e=Engine(Settings(store=False,plague=True,plague_threshold=limit))
                if limit<450:
                    self.send(e,v,"plague_enter")
                    self.assertIsNone(e.step(self.active))
                    self.assertEqual(e.plague_phase,"active")
                else:
                    self.assertIsNone(e.step(v))
                    self.assertEqual(e.state,"rest")
        damaged=scene(500)
        damaged[720:805]=0
        for v in (view(damaged),self.empty):
            e=Engine(Settings(store=False,plague=True,plague_threshold=0))
            self.assertIsNone(e.step(v))
            self.assertEqual(e.state,"rest")
        self.send(Engine(Settings(plague=True,plague_threshold=499)),view(scene(500)),"plague_enter")
        self.send(Engine(Settings(plague=True,plague_threshold=441)),self.low,"plague_enter")

    def test_threshold_presets(self):
        from dataclasses import asdict
        from tbh.presets import parse_options
        cfg=asdict(Settings(plague=True))
        del cfg["plague_threshold"]
        self.assertEqual(parse_options(cfg).plague_threshold,-1)
        for n in (0,450,499):
            self.assertEqual(parse_options(dict(cfg,plague_threshold=n)).plague_threshold,n)
        for n in (-2,500,True,"450"):
            with self.assertRaises(ValueError):
                parse_options(dict(cfg,plague_threshold=n))

    def test_skip_wrong_strength_or_missing_node(self):
        for area in [(slice(356,396),slice(291,340)),(slice(510,565),slice(288,345))]:
            image=scene(500)
            image[area]=0
            v=view(image)
            e=self.check(v)
            self.assertIsNone(e.step(v))
            self.assertEqual(e.state,"rest")

    def test_flag_then_active_return(self):
        e=self.check(self.high)
        self.assertEqual(self.send(e,self.high,"plague_enter").point,(316,536))
        self.assertIsNone(e.step(self.high))
        self.assertIsNone(e.step(self.active))
        self.assertEqual(e.plague_phase,"active")
        self.assertIsNone(e.step(self.empty))
        self.assertIsNone(e.step(self.active))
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
            self.assertIsNone(e.step(self.active))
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
        self.assertIsNone(e.step(unknown,e.plague_sent_at+61))
        self.assertEqual(e.state,"rest")

    def test_off_single_round_and_shortcuts(self):
        for e in [Engine(Settings(store=False)),Engine(Settings(store=False,plague=True),once=True),
                  Engine(Settings(store=False,plague=True),boxes_only=True)]:
            self.assertIsNone(e.step(self.farm))
            self.assertTrue(e.halted or e.state=="rest")
