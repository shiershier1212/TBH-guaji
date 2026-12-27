import unittest
import cv2 as cv
from tbh import sanctuary
from tbh.automation import Engine,Settings,View
from tbh.vision import IMAGES,Finding,analyze,read
from tests.test_automation import snap,with_items


def scene(hover=False,scale=1):
    a=cv.copyMakeBorder(read(IMAGES/"传送门-资源圣所.png"),50,0,140,0,0)
    if hover:
        a[509:586,564:635]=read(IMAGES/"资源圣所-悬停.png")
        a[292:432,103:543]=read(IMAGES/"资源圣所-钥匙提示.png")
    a=cv.resize(a,None,fx=scale,fy=scale)
    return View(a,analyze(a,scale)+[Finding("toggle","菜单开关",(0,0,1,1),1,True)],scale)


class Sanctuary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node=scene()
        cls.hover=scene(True)
        a=cv.copyMakeBorder(cls.node.g,0,100,640,0,0)
        from tbh.vision import template
        a[:734,:608]=template("仓库-天界钥匙")
        cls.ready=View(a,analyze(cv.cvtColor(a,cv.COLOR_GRAY2BGR))+[cls.node.find("toggle")])
        cls.box=snap("宝箱-资源").find("chest")
        cls.stash=with_items(snap("材料仓库-一键存入"),cls.node.find("toggle"))

    def test_portal_and_keys(self):
        for scale in (.8,1,1.25,1.5):
            node=scene(False,scale)
            hover=scene(True,scale)
            self.assertEqual(sanctuary.portal(node)[0],"node")
            self.assertEqual(sanctuary.portal(hover)[0],"hover")
            a=cv.resize(read(IMAGES/"仓库-天界钥匙.png"),None,fx=scale,fy=scale)
            self.assertEqual(sanctuary.warehouse(View(a,analyze(a,scale),scale))[0],"available")
        self.assertEqual(sanctuary.portal(snap("传送门-折磨-第3章"))[0],"tab")

    def test_warehouse_navigation(self):
        e=Engine(Settings(sanctuary=True))
        self.assertEqual(e.step(self.stash,1).key,"key_tab")
        a=self.ready.g.copy()
        a[640:730,:600]=0
        v=View(a,self.ready.items)
        for i in range(5):
            act=e.step(v,3+i*2)
            self.assertEqual(act.key,"key_scroll")
            e.sent(act,v)
        self.assertIsNone(e.step(v,15))
        a[88:155,26:90]=0
        self.assertEqual(e.step(v,17).label,"选择仓库背包")

    def test_neighbors_cannot_authorize_entry(self):
        a=self.ready.g.copy()
        a[691:712,307:326]=0
        v=View(a,self.ready.items)
        self.assertEqual(sanctuary.warehouse(v)[0],"empty")
        self.assertIsNone(Engine(Settings(sanctuary=True)).step(v,1))
        a[648:720,260:332]=0
        self.assertEqual(sanctuary.warehouse(v)[0],"unknown")

    def test_scrolled_materials(self):
        from tbh.vision import material_changed
        grid=self.stash.materials()
        a,b=grid.copy(),grid.copy()
        a[:20]=grid[236:256]
        b[:20]=grid[236:256]
        b[:20,20:64]=a[:20,100:144]
        self.assertTrue(material_changed(a,b))
        self.assertFalse(material_changed(grid,a))

    def test_progress_icon_is_not_a_reward(self):
        card=read(IMAGES/"宝箱-资源.png")
        card[50:]=0
        self.assertFalse(any(i.kind=="chest" for i in analyze(card)))

    def test_cycle(self):
        e=Engine(Settings(sanctuary=True,store=False,gear=True,plague=True,boss=True))
        self.assertFalse(e.types)
        def send(v,t,key):
            a=e.step(v,t)
            self.assertIsNotNone(a,e.message)
            self.assertEqual(a.key,key)
            e.sent(a,v)
            return a
        send(self.stash,1,"key_tab")
        self.assertEqual(send(self.ready,2,"sanctuary_enter").point,(1239,548))
        for t in (3,20,90):
            self.assertIsNone(e.step(self.node,t))
        self.assertEqual(self.box.value,7)
        loot=with_items(self.node,self.box)
        self.assertIsNone(e.step(loot,100))
        self.assertIsNone(e.step(loot,104.9))
        self.assertTrue(send(loot,105,"open").right)
        e.step(self.node,106)
        e.step(self.node,107)
        self.assertEqual(e.sanctuary_phase,"store")
        send(self.stash,108,"store")
        e.step(self.stash,108.3)
        e.step(self.stash,108.7)
        e.step(self.stash,109)
        send(self.stash,110,"key_tab")
        send(self.ready,111,"sanctuary_enter")
        self.assertEqual((e.opened,e.deposits,e.fused),(1,1,0))

    def test_failed_store_and_shortcuts(self):
        cfg=Settings(sanctuary=True,gear=True)
        e=Engine(cfg)
        e.sanctuary_phase="store"
        e.skipped.add("仓库")
        self.assertIsNone(e.step(self.node))
        self.assertTrue(e.halted)
        for kw in [dict(once=True),dict(manual=True),dict(boxes_only=True)]:
            self.assertFalse(Engine(cfg,**kw).sanctuary_active)
