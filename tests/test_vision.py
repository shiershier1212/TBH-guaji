import unittest
import cv2 as cv
import numpy as np
from tbh.vision import IMAGES, analyze, read, advice


def sample(name):
    return read(IMAGES / (name+".png"))


def values(items,kind):
    return [i.value for i in items if i.kind==kind]


class VisionTests(unittest.TestCase):
    def test_menu_tooltip_preserves_button_center(self):
        from tbh.vision import detect_scale, SCALE_STEPS
        frame=np.zeros((900,1200,3),np.uint8)
        frame[690:761,1050:1174]=sample("菜单悬停")
        for percent in SCALE_STEPS:
            scale=percent/100
            raw=cv.resize(frame,None,fx=scale,fy=scale)
            self.assertEqual(detect_scale(raw),scale)
            button=next(i for i in analyze(raw,scale) if i.kind=="toggle")
            x,y,w,h=button.box
            self.assertTrue(button.value)
            self.assertAlmostEqual(x+w//2,1148*scale,delta=2)
            self.assertAlmostEqual(y+h//2,735*scale,delta=2)

    def test_shifted_menu_and_missing_individual_entry(self):
        from tbh.automation import Engine, View
        for x,y in ((1577,1232),(300,205)):
            frame=np.zeros((1784,1940,3),np.uint8)
            for left,top,name in [(1887,1579,"战斗区-菜单开关"),(1278,1232,"仓库入口"),
                                  (620,480,"材料仓库-一键存入"),(x,y,"魔方入口")]:
                image=sample(name)
                h,w=image.shape[:2]
                frame[top:top+h,left:left+w]=image
            items=analyze(frame,fast=True)
            action=Engine().enter(View(frame,items),"魔方")
            self.assertEqual(action.point,(x+w//2,y+h//2))

    def test_maintenance_overrides_visible_menu(self):
        frame=np.zeros((900,1200,3),np.uint8)
        for x,y,name in [(301,257,"服务器维护"),(600,690,"魔方入口")]:
            image=sample(name)
            h,w=image.shape[:2]
            frame[y:y+h,x:x+w]=image
        for scale in (.75,1,1.25):
            items=analyze(cv.resize(frame,None,fx=scale,fy=scale),scale,fast=True)
            self.assertEqual([i.kind for i in items],["maintenance"])
            self.assertIn("服务器维护",advice(items))

    def test_fast_scan_matches_full_scan(self):
        frame=np.zeros((1784,1940,3),np.uint8)
        for x,y,img in [(1887,1579,sample("战斗区-菜单开关")),
                        (973,1232,sample("魔方入口")),
                        (1298,480,sample("魔方-装备自动填充后")),
                        (1430,1447,sample("宝箱-蓝色"))]:
            h,w=img.shape[:2]
            frame[y:y+h,x:x+w]=img
        def signature(fast):
            return [(i.kind,i.label,i.box,i.value) for i in analyze(frame,fast=fast)]
        full=signature(False)
        self.assertTrue(any(i[0]=="cube" and i[-1]==9 for i in full))
        self.assertTrue(any(i[0]=="chest" for i in full))
        self.assertEqual(signature(True),full)

    def test_cube(self):
        for name,count,typ in [("魔方-装备空槽",0,"装备"),
                               ("魔方-装备不足",8,"装备"),("魔方-装备自动填充后",9,"装备"),
                               ("魔方-合成结果",1,"装备"),("魔方-饰品空槽",0,"饰品")]:
            a=sample(name)
            for scale in (1,.8):
                with self.subTest(name=name,scale=scale):
                    items=analyze(cv.resize(a,None,fx=scale,fy=scale),scale)
                    self.assertEqual(values(items,"cube"),[count])
                    self.assertEqual(values(items,"type"),[typ])
                    self.assertEqual(values(items,"source"),["仅背包"])

    def test_menu_icons_on_closed_fill_button(self):
        menu=sample("魔方-自动填充类型")
        for name,x,y in [("材料",113,155),("圣物匣",99,259),("圣物",113,311)]:
            frame=sample("魔方-装备空槽")
            frame[565:601,94:130]=menu[y-18:y+18,x-18:x+18]
            for scale in (.6,.8,1,1.25,1.5):
                with self.subTest(name=name,scale=scale):
                    image=cv.resize(frame,None,fx=scale,fy=scale)
                    self.assertEqual(values(analyze(image,scale),"type"),[name])
        frame[550:613,85:140]=0
        self.assertEqual(values(analyze(frame),"type"),[])

    def test_dark_item_and_obscured_cell(self):
        a=sample("魔方-装备自动填充后")
        x,y,_,_=next(i.box for i in analyze(a) if i.kind=="cell")
        a[y:y+40,x:x+64]=26
        self.assertEqual(values(analyze(a),"cube"),[9])
        a[y:y+64,x:x+64]=32
        items=analyze(a)
        self.assertEqual(values(items,"cube"),[None])
        self.assertIn("第 1 格",next(i.label for i in items if i.kind=="cube"))

    def test_sources(self):
        self.assertEqual(values(analyze(sample("魔方-背包加仓库")),"source"),["背包 + 仓库"])
        self.assertEqual(values(analyze(sample("魔方-仅背包")),"source"),["仅背包"])
        panel=sample("魔方-装备空槽")
        panel[628:689,68:195]=0
        self.assertIn("停止合成",advice(analyze(panel)))
        panel[628:689,68:195]=cv.resize(sample("魔方-背包加仓库"),(127,61))
        self.assertEqual(values(analyze(panel),"source"),["背包 + 仓库"])

    def test_tightly_cropped_sources(self):
        bag=sample("魔方-仅背包")[7:54,6:120]
        both=sample("魔方-背包加仓库")[2:]
        self.assertEqual(values(analyze(bag),"source"),["仅背包"])
        self.assertEqual(values(analyze(both),"source"),["背包 + 仓库"])
        self.assertNotIn("停止合成",advice(analyze(both),"背包 + 仓库"))
        both[:,:70]=0
        self.assertFalse(values(analyze(both),"source"))

    def test_occlusion(self):
        self.assertFalse(values(analyze(sample("魔方-功能下拉框")),"cube"))
        self.assertFalse(analyze(np.zeros((100,240,3),np.uint8)))
        self.assertFalse(values(analyze(sample("魔方-装备不足")[:500]),"cube"))

    def test_boxes(self):
        for key,n in [("宝箱-橙色",5),("宝箱-蓝色",2),("宝箱-浅色",2),("宝箱-浅色备用",1)]:
            self.assertEqual(values(analyze(sample(key)),"chest"),[n])
        for key in ("宝箱-橙色满包","宝箱-蓝色满包","宝箱-浅色满包"):
            self.assertEqual([i.kind for i in analyze(sample(key))],["full"])
        self.assertEqual([i.kind for i in analyze(sample("宝箱-点击后"))],["animation"])

    def test_overview(self):
        for scale in (1,.8):
            items=analyze(cv.resize(sample("游戏全景"),None,fx=scale,fy=scale),scale)
            self.assertEqual(values(items,"chest"),[6,2,2])
            self.assertEqual(len(values(items,"entry")),3)
            self.assertEqual([i.label for i in items if i.kind=="storage"],["材料页","仓库 < 背包"])

    def test_menu_toggle(self):
        a=sample("游戏全景")
        for scale in (1,.8):
            frame=cv.resize(a,None,fx=scale,fy=scale)
            items=analyze(frame,scale)
            self.assertEqual(values(items,"toggle"),[True])
            self.assertNotIn("展开",advice(items))
        a[:950]=0
        self.assertIn("展开",advice(analyze(a)))
        self.assertNotIn("展开",advice(analyze(sample("战斗区-菜单开关"))))
        a[:]=0
        self.assertNotIn("展开",advice(analyze(a)))

    def test_all_images(self):
        for path in IMAGES.glob("*.png"):
            with self.subTest(path=path):
                self.assertTrue(advice(analyze(read(path))))
