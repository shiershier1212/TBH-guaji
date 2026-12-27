import unittest
from unittest.mock import patch
from dataclasses import replace
from tbh.automation import View, Engine, Settings
from tbh.vision import IMAGES, read, analyze, Finding
from tbh import app


def snap(name):
    raw=read(IMAGES/(name+".png"))
    return View(raw,analyze(raw))


def with_items(v,*items):
    return View(v.g,v.items+list(items))


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=snap("魔方-装备空槽")
        cls.full=snap("宝箱-橙色满包").find("full")
        cls.toggle=Finding("toggle","菜单开关",(12,12,50,50),1,True)
        cls.stash=snap("材料仓库-一键存入")
        cls.filled=snap("魔方-装备自动填充后")
        cls.partial=snap("魔方-装备不足")
        cls.result=snap("魔方-合成结果")
        cls.amulet=snap("魔方-饰品空槽")
        cls.box=snap("宝箱-蓝色")

    def send(self,e,v,key):
        a=e.step(v)
        self.assertIsNotNone(a,e.message)
        self.assertEqual(a.key,key)
        e.sent(a,v)
        return a

    def test_open_and_verify(self):
        e=Engine(Settings(store=False))
        self.assertTrue(self.send(e,self.box,"open").right)
        for _ in range(2):
            self.assertIsNone(e.step(with_items(self.base,self.toggle)))
        self.assertEqual(e.opened,1)

    def test_button_opens_cleans_rechecks_then_stops(self):
        from unittest.mock import Mock
        cfg=Settings(gear=True,boss=True,smart=True,quiet=True)
        monitor=Mock(flags={k:Mock(get=Mock(return_value=v)) for k,v in app.asdict(cfg).items()})
        app.Monitor.arm(monitor,True)
        session=monitor.activate.call_args.args[0]
        self.assertIsNone(session.quiet)
        e=session.engine
        stash=with_items(self.stash,self.toggle)
        empty=with_items(self.base,self.toggle)
        self.assertTrue(self.send(e,self.box,"open").right)
        e.saw_open=True
        e.step(stash)
        self.send(e,stash,"store")
        e.step(stash)
        self.send(e,empty,"fill")
        for _ in range(4):
            e.step(empty)
        self.send(e,self.box,"open")
        e.saw_open=True
        e.step(empty)
        self.send(e,stash,"store")
        e.step(stash)
        e.step(stash)
        self.assertIsNone(e.step(empty))
        self.assertTrue(e.halted)
        self.assertEqual((e.opened,e.deposits,e.rounds,e.wake_at),(2,2,1,0))

    def test_once_ignores_boss_priority(self):
        e=Engine(Settings(boss=True),once=True)
        view=with_items(self.base,self.toggle,
            Finding("chest","蓝色宝箱",(10,10,60,60),1,6),
            Finding("chest","橙色宝箱",(90,10,60,60),1,1))
        self.assertEqual(self.send(e,view,"open").data,("蓝",6))

    def test_still_full_retries_once_with_right_click(self):
        e=Engine(Settings(),once=True)
        e.resume_boxes=True
        full=with_items(self.stash,self.full,self.toggle)
        self.assertTrue(self.send(e,full,"open").right)
        self.assertIsNone(e.step(full))
        self.assertTrue(e.halted)

    def test_once_full_then_retry(self):
        e=Engine(Settings(),once=True)
        stash=with_items(self.stash,self.toggle)
        self.send(e,self.box,"open")
        e.step(with_items(stash,self.full))
        self.send(e,stash,"store")
        e.step(stash)
        e.step(stash)
        self.assertTrue(self.send(e,self.box,"open").right)
        e.saw_open=True
        e.step(stash)
        self.send(e,stash,"store")
        for _ in range(3):
            e.step(stash)
        self.assertTrue(e.halted)
        self.assertEqual(e.deposits,2)

    def test_only_boxes_button_and_single_store_shortcut(self):
        from unittest.mock import Mock
        monitor=Mock(flags={k:Mock(get=Mock(return_value=v)) for k,v in app.asdict(Settings(store=False)).items()})
        app.Monitor.arm(monitor,True)
        e=monitor.activate.call_args.args[0].engine
        self.assertTrue(e.boxes_only)
        self.send(e,self.box,"open")
        stash=with_items(self.stash,self.toggle,*self.box.items)
        self.send(app.shortcut_session(2).engine,stash,"store")

    def test_ordinary_deposit_and_small_tail(self):
        e=Engine(Settings(store=True,gear=True))
        stash=with_items(self.stash,self.toggle)
        empty=with_items(self.base,self.toggle)
        self.send(e,stash,"store")
        e.step(stash)
        self.send(e,empty,"fill")
        for _ in range(4):
            e.step(empty)
        for count in (1,1):
            self.send(e,with_items(empty,Finding("chest","蓝色宝箱",(10,10,60,60),1,count)),"open")
            e.saw_open=True
            e.step(empty)
        self.send(e,stash,"store")
        for _ in range(3):
            e.step(stash)
        self.assertEqual((e.deposits,e.opened,e.state),(2,2,"rest"))
        self.assertEqual(e.batch.new_items,2)

    def test_reopen_after_merge_does_not_repeat_it(self):
        e=Engine(Settings(store=False,gear=True),True)
        self.send(e,self.base,"fill")
        e.step(self.filled)
        self.send(e,self.filled,"merge")
        hidden=View(self.base.g,[Finding("entry","魔方入口",(30,30,40,40),1)])
        self.send(e,hidden,"reopen")
        self.assertEqual(e.pending.key,"merge")
        self.assertIsNone(e.step(hidden))
        e.step(self.result)
        self.assertEqual(e.fused,1)
        self.send(e,self.result,"back")

    def test_extra_pass_budget(self):
        from tbh.scheduler import Round
        batch=Round()
        batch.finish_cleanup(False)
        batch.collect(8,False)
        self.assertFalse(batch.cleanup_due())
        batch.collect(1,False)
        self.assertTrue(batch.cleanup_due())
        batch.finish_cleanup(False)
        batch.collect(9,False)
        self.assertFalse(batch.cleanup_due())
        batch.collect(1,True)
        self.assertTrue(batch.cleanup_due())

    def test_full_to_store_to_merge(self):
        e=Engine(Settings(gear=True))
        f=with_items(self.stash,self.full)
        self.send(e,f,"store")
        e.step(f)
        self.assertEqual(e.deposits,1)
        v=with_items(self.base,self.full)
        self.send(e,v,"fill")
        filled=with_items(self.filled,self.full)
        e.step(filled)
        self.send(e,filled,"merge")
        e.step(self.result)
        self.assertEqual(e.fused,1)
        self.send(e,self.result,"back")
        e.step(self.base)
        self.send(e,self.base,"fill")
        for _ in range(4):
            e.step(self.base)
        self.assertEqual(e.state,"observe")
        self.assertFalse(e.halted)

    def test_boxes_then_cleanup_then_rest(self):
        e=Engine(Settings(gear=True))
        empty=with_items(self.base,self.toggle)
        for _ in range(2):
            self.assertTrue(self.send(e,self.box,"open").right)
            e.saw_open=True
            e.step(empty)
        stash=with_items(self.stash,self.toggle)
        self.send(e,stash,"store")
        e.step(stash)
        self.send(e,empty,"fill")
        for _ in range(4):
            e.step(empty)
        self.assertEqual(e.deposits,1)
        self.assertIsNone(e.step(empty,100))
        self.assertEqual(e.state,"rest")
        self.assertIsNone(e.step(self.box,699.99))
        self.assertEqual(e.step(self.box,700).key,"open")
        self.assertEqual(e.rounds,1)

    def test_full_then_one_drop_does_not_restart_cleanup(self):
        e=Engine(Settings(gear=True))
        empty=with_items(self.base,self.toggle)
        self.send(e,self.box,"open")
        e.step(with_items(self.stash,self.full))
        self.send(e,self.stash,"store")
        e.step(self.stash)
        self.send(e,empty,"fill")
        for _ in range(4):
            e.step(empty)
        self.send(e,self.box,"open")
        e.saw_open=True
        e.step(empty)
        stash=with_items(self.stash,self.toggle)
        self.send(e,stash,"store")
        for _ in range(3):
            e.step(stash)
        self.assertEqual(e.state,"rest")
        self.assertEqual(e.deposits,2)

    def test_manual_returns_existing_inputs_before_fresh_fill(self):
        for v in [self.filled,self.partial]:
            e=Engine(Settings(store=True,gear=True),True)
            self.send(e,self.stash,"store")
            e.step(self.stash)
            self.send(e,v,"back")
            self.assertIsNone(e.step(v))
            e.step(self.base)
            self.send(e,self.base,"fill")
            e.step(self.filled)
            self.send(e,self.filled,"merge")

    def test_manual_return_requires_empty_grid(self):
        e=Engine(Settings(store=False,gear=True),True)
        self.send(e,self.filled,"back")
        for _ in range(4):
            self.assertIsNone(e.step(self.filled))
        self.assertTrue(e.halted)

    def test_provenance(self):
        e=Engine(Settings(store=False,gear=True),True)
        self.send(e,self.base,"fill")
        e.step(self.filled)
        changed=View(self.filled.g,[replace(i,value="背包 + 仓库") if i.kind=="source" else i for i in self.filled.items])
        self.assertIsNone(e.step(changed))
        self.assertTrue(e.halted)

    def test_switch_accessory(self):
        e=Engine(Settings(store=False,gear=True,jewels=True),True)
        self.send(e,self.base,"fill")
        for _ in range(3):
            e.step(self.partial)
        self.send(e,self.partial,"back")
        e.step(self.base)
        self.send(e,self.base,"menu")
        import numpy as np
        from tbh.vision import template
        gray=np.pad(self.partial.g,((0,120),(0,0)))
        gray[544:887,70:351]=template("魔方-自动填充类型")
        menu=View(gray,self.partial.items)
        e.step(menu)
        self.assertEqual(self.send(e,menu,"select").data,"饰品")
        e.step(self.amulet)
        self.assertEqual(self.send(e,self.amulet,"fill").data,"饰品")

    def test_all_fill_types_in_game_order(self):
        import numpy as np
        from tbh.vision import template
        e=Engine(Settings(store=False,gear=True,materials=True,jewels=True,
                          reliquaries=True,relics=True),manual=True)
        self.assertEqual(e.types,["装备","材料","饰品","圣物匣","圣物"])
        gray=np.pad(self.base.g,((0,80),(0,0)))
        gray[544:887,70:351]=template("魔方-自动填充类型")
        menu=View(gray,self.base.items)
        current=self.base
        for i,name in enumerate(e.types):
            if i:
                self.send(e,current,"menu")
                e.step(menu)
                action=self.send(e,menu,"select")
                self.assertEqual(action.data,name)
                self.assertEqual(action.point[1],647+52*i)
                current=View(self.base.g,[replace(item,value=name) if item.kind=="type" else item
                                          for item in self.base.items])
                e.step(current)
            self.assertEqual(self.send(e,current,"fill").data,name)
            for _ in range(4):
                e.step(current)
        self.assertTrue(e.halted)

    def test_menu_requires_each_target_row(self):
        import numpy as np
        from tbh.vision import template
        gray=np.pad(self.base.g,((0,80),(0,0)))
        gray[544:887,70:351]=template("魔方-自动填充类型")
        menu=View(gray,self.base.items)
        self.assertIsNotNone(menu.option("圣物"))
        self.assertIsNotNone(menu.option("圣物匣"))
        gray[835:876]=gray[783:824].copy()
        self.assertIsNone(menu.option("圣物"))
        self.assertIsNone(View(gray[:818],self.base.items).option("圣物"))
        self.assertIsNone(menu.option("未知"))
        gray[629:665,165:201]=0
        self.assertIsNone(menu.option("装备"))

    def test_new_types_preserve_provenance_and_repeat(self):
        from unittest.mock import Mock
        from tbh.scheduler import wake_reason
        for key,name in [("materials","材料"),("reliquaries","圣物匣"),("relics","圣物")]:
            cfg=Settings(store=False,**{key:True})
            self.assertTrue(wake_reason(with_items(self.base,self.full,self.toggle),cfg))
            monitor=Mock(flags={k:Mock(get=Mock(return_value=v)) for k,v in app.asdict(cfg).items()})
            app.Monitor.arm(monitor,True)
            e=monitor.activate.call_args.args[0].engine
            self.assertFalse(e.boxes_only)
            self.assertEqual(e.types,[name])
            def typed(v):
                return View(v.g,[replace(i,value=name) if i.kind=="type" else i for i in v.items])
            empty=typed(self.base)
            filled=typed(self.filled)
            result=typed(self.result)
            self.send(e,with_items(empty,self.toggle),"fill")
            e.step(filled)
            self.assertEqual(self.send(e,filled,"merge").data,name)
            e.step(result)
            self.send(e,result,"back")
            e.step(empty)
            self.send(e,empty,"fill")
            mixed=View(filled.g,[replace(i,value="背包 + 仓库") if i.kind=="source" else i
                                 for i in filled.items])
            self.assertIsNone(e.step(mixed))
            self.assertTrue(e.halted)
            self.assertEqual(e.returned,1)
            self.assertEqual(getattr(e,key+"_groups"),1)

    def test_unknown_grid_recovers_without_click(self):
        e=Engine(Settings(store=False,gear=True),True)
        self.send(e,self.base,"fill")
        unknown=View(self.filled.g,[replace(i,value=None) if i.kind=="cube" else i for i in self.filled.items])
        for _ in range(6):
            self.assertIsNone(e.step(unknown))
            self.assertFalse(e.halted)
        e.step(self.filled)
        self.send(e,self.filled,"merge")
        for _ in range(8):
            self.assertIsNone(e.step(unknown))
        self.assertTrue(e.halted)

    def test_restart_returns_before_fresh_fill(self):
        e=Engine(Settings(store=False,gear=True))
        e.state="clean"
        self.send(e,self.filled,"back")
        e.step(self.base)
        self.send(e,self.base,"fill")
        e.step(self.filled)
        self.send(e,self.filled,"merge")
        e=Engine(Settings(store=False,gear=True))
        e.state="clean"
        changed=View(self.filled.g,[replace(i,value="背包 + 仓库") if i.kind=="source" else i for i in self.filled.items])
        self.send(e,changed,"back")
        self.assertIsNone(e.step(self.base))
        self.send(e,self.base,"fill")

    def test_existing_materials_clear_before_source_and_type(self):
        e=Engine(Settings(store=False,gear=True,materials=True),manual=True)
        def material(v,source):
            return View(v.g,[replace(i,value="材料") if i.kind=="type" else
                             replace(i,value=source) if i.kind=="source" else i for i in v.items])
        full=material(self.filled,"背包 + 仓库")
        empty=material(self.base,"背包 + 仓库")
        self.send(e,full,"back")
        self.assertIsNone(e.step(full))
        self.assertIsNone(e.step(empty))
        self.assertEqual((e.fused,e.returned),(0,0))
        self.send(e,empty,"source")
        bag=material(self.base,"仅背包")
        self.assertIsNone(e.step(bag))
        self.assertEqual(self.send(e,bag,"menu").data,"装备")

    def test_unknown_source_allows_return_only(self):
        e=Engine(Settings(store=False,gear=True),manual=True)
        def unknown(v):
            return View(v.g,[replace(i,value="来源未知") if i.kind=="source" else i
                             for i in v.items])
        self.send(e,unknown(self.partial),"back")
        self.assertIsNone(e.step(unknown(self.base)))
        self.assertIsNone(e.step(unknown(self.base)))
        self.assertTrue(e.halted)
        self.assertEqual(e.fused,0)

    def test_no_arrow_never_merges_existing_grid(self):
        e=Engine(Settings(store=False,gear=True),manual=True)
        with patch.object(self.filled,"back",return_value=None):
            self.assertIsNone(e.step(self.filled))
        self.assertTrue(e.halted)
        self.assertIn("左箭头",e.message)

    def test_timeout(self):
        e=Engine(Settings(store=False))
        self.send(e,self.box,"open")
        for _ in range(6):
            self.assertIsNone(e.step(self.box))
        self.assertTrue(e.halted)
        self.assertEqual(e.opened,0)

    def test_no_deposit_on_timer_or_unknown_screen(self):
        e=Engine()
        for t in (100,105,120):
            self.assertIsNone(e.step(self.stash,t))
            self.assertEqual(e.state,"observe")
        self.assertEqual(e.deposits,0)

    def test_saturated_chest(self):
        e=Engine(Settings(store=False))
        self.send(e,self.box,"open")
        e.saw_open=True
        e.step(self.box)
        self.assertEqual(e.opened,0)

    def test_continuous_merge_until_short(self):
        e=Engine(Settings(store=False,gear=True))
        full=with_items(self.base,self.full)
        self.send(e,full,"fill")
        result=snap("魔方-成品回包")
        for _ in range(5):
            e.step(self.filled)
            self.send(e,self.filled,"merge")
            e.step(result)
            a=self.send(e,result,"back")
            self.assertEqual(a.point,(163,477))
            e.step(self.base)
            self.send(e,self.base,"fill")
        for _ in range(3):
            e.step(self.partial)
        self.send(e,self.partial,"back")
        e.step(self.base)
        self.assertEqual(e.fused,5)
        self.send(e,self.box,"open")

    def test_return_after_transient_fusion_effect(self):
        e=Engine(Settings(store=False,gear=True),manual=True)
        self.send(e,self.base,"fill")
        e.step(self.filled)
        self.send(e,self.filled,"merge")
        with patch.object(self.result,"region",return_value=255-self.result.region()):
            e.step(self.result)
        self.assertIsNone(e.step(self.result))
        self.assertFalse(e.halted)
        self.send(e,self.result,"back")
        self.assertEqual(e.fused,1)

    def test_return_still_requires_filter_and_center(self):
        for method,value,reason in (("filter_mark",255-self.result.filter_mark(),"等级过滤"),
                                    ("center_only",False,"中心单件")):
            e=Engine(Settings(store=False,gear=True),manual=True)
            self.send(e,self.base,"fill")
            e.step(self.filled)
            self.send(e,self.filled,"merge")
            e.step(self.result)
            with patch.object(self.result,method,return_value=value):
                self.assertIsNone(e.step(self.result))
            self.assertTrue(e.halted)
            self.assertIn(reason,e.message)

    def test_return_timeout(self):
        e=Engine(Settings(store=False,gear=True),True)
        self.send(e,self.result,"back")
        for _ in range(4):
            self.assertIsNone(e.step(self.result))
        self.assertTrue(e.halted)

    def test_source_switch_only_if_empty(self):
        e=Engine(Settings(store=False,gear=True),True)
        v=View(self.base.g,[replace(i,value="背包 + 仓库") if i.kind=="source" else i for i in self.base.items])
        self.send(e,v,"source")
        e.step(self.base)
        self.send(e,self.base,"fill")

    def test_warehouse_opt_in_switch_and_merge(self):
        def mixed(v):
            return View(v.g,[replace(i,value="背包 + 仓库") if i.kind=="source" else i for i in v.items])
        for key in (3,4):
            self.assertEqual(app.shortcut_session(key).engine.settings.source,"仅背包")
            self.assertEqual(app.shortcut_session(key,use_warehouse=True).engine.settings.source,"背包 + 仓库")
        e=Engine(Settings(store=False,gear=True,use_warehouse=True),manual=True)
        self.assertEqual(self.send(e,self.base,"source").data,"背包 + 仓库")
        e.step(mixed(self.base))
        self.send(e,mixed(self.base),"fill")
        e.step(mixed(self.filled))
        self.send(e,mixed(self.filled),"merge")
        e.step(mixed(self.result))
        self.send(e,mixed(self.result),"back")
        e.step(mixed(self.base))
        self.assertEqual(e.returned,1)
        self.send(e,mixed(self.base),"fill")
        self.assertIsNone(e.step(self.filled))
        self.assertTrue(e.halted)

    def test_source_requires_known_empty_grid_and_feedback(self):
        cfg=Settings(store=False,gear=True,use_warehouse=True)
        unknown=View(self.base.g,[replace(i,value="来源未知") if i.kind=="source" else i
                                  for i in self.base.items])
        e=Engine(cfg,manual=True)
        self.assertIsNone(e.step(unknown))
        self.assertTrue(e.halted)
        for view in (self.filled,self.partial):
            e=Engine(cfg,manual=True)
            self.send(e,view,"back")
            self.assertIsNone(e.step(self.base))
            self.send(e,self.base,"source")
        e=Engine(cfg,manual=True)
        self.send(e,self.base,"source")
        for _ in range(4):
            self.assertIsNone(e.step(self.base))
        self.assertTrue(e.halted)

    def test_input_interlocks(self):
        from tbh import controls
        window=(11,10,10,900,900)
        with patch("tbh.controls.gui.GetForegroundWindow",return_value=12):
            with self.assertRaises(RuntimeError):
                controls.ensure_front(window,lambda:window)
        with patch("tbh.controls.gui.GetForegroundWindow",return_value=11),patch("tbh.controls.api.GetAsyncKeyState",return_value=0),patch("tbh.controls.gui.WindowFromPoint",return_value=12):
            with self.assertRaises(RuntimeError):
                controls.ensure_front(window,lambda:window,(400,400))
            with patch("tbh.controls.stop_key",return_value=True):
                with self.assertRaises(RuntimeError):
                    controls.ensure_front(window,lambda:window)

    def test_empty_gear_then_jewels(self):
        e=Engine(Settings(store=False,gear=True,jewels=True),True)
        self.send(e,self.base,"fill")
        for _ in range(4):
            e.step(self.base)
        self.assertEqual(self.send(e,self.base,"menu").data,"饰品")

    def test_expand(self):
        e=Engine(manual=True)
        hidden=View(self.base.g,[self.toggle])
        self.assertIsNone(e.step(hidden))
        self.send(e,hidden,"expand")
        e.step(self.stash)
        self.send(e,self.stash,"store")

    @patch("tbh.app.controls.ensure_front")
    @patch("tbh.app.win32gui.GetForegroundWindow",return_value=1)
    @patch("tbh.app.win32api.GetCursorPos",return_value=(100,100))
    @patch("tbh.app.time.monotonic",return_value=10.)
    @patch("tbh.app.controls.click",return_value=(200,200))
    def test_pointer_pause(self,click,clock,cursor,front,ensure):
        s=app.Session(Settings(store=False))
        args=(app.SimpleNamespace(info=dict(window=(1,0,0,900,900),raw=self.box.g)),self.box.items,1)
        plan=s.process(*args)
        cursor.return_value=(101,100)
        s.commit(*args,plan)
        click.assert_not_called()
        self.assertEqual(s.pause_until,10.5)
        self.assertIsNone(s.engine.pending)
        clock.return_value=10.6
        plan=s.process(*args)
        click.side_effect=app.controls.PointerMoved((200,200))
        s.commit(*args,plan)
        self.assertEqual(s.pause_until,12.6)
        self.assertIsNone(s.engine.pending)
        clock.return_value=12.
        cursor.return_value=(102,100)
        self.assertIsNone(s.process(*args))
        self.assertEqual(s.pause_until,14.)
        clock.return_value=14.1
        click.side_effect=None
        plan=s.process(*args)
        s.commit(*args,plan)
        pending=s.engine.pending
        self.assertEqual(pending.key,"open")
        cursor.return_value=(204,201)
        self.assertIsNone(s.process(*args))
        self.assertIs(s.engine.pending,pending)
        self.assertFalse(s.engine.halted)

    def test_recheck_and_focus(self):
        from PIL import Image
        import cv2 as cv
        def pic(v):
            p=Image.new("RGB",(1,1))
            p.info.update(window=(1,0,0,900,900),raw=cv.cvtColor(v.g,cv.COLOR_GRAY2BGR))
            return p
        with patch("tbh.app.win32gui.GetForegroundWindow",return_value=1),patch("tbh.app.win32api.GetCursorPos",return_value=(0,0)),patch("tbh.app.controls.ensure_front"),patch("tbh.app.controls.click") as mouse:
            mouse.return_value=(0,0)
            s=app.Session(Settings(store=False))
            plan=s.process(pic(self.box),self.box.items,1)
            s.commit(pic(self.base),self.base.items,1,plan)
            mouse.assert_not_called()
            self.assertIn("重新观察",s.note)
            s=app.Session(Settings(store=False))
            plan=s.process(pic(self.box),self.box.items,1)
            s.commit(pic(self.box),self.box.items,1,plan)
            mouse.assert_called_once()
            with patch("tbh.app.win32gui.GetForegroundWindow",return_value=2):
                s.process(pic(self.box),self.box.items,1)
            self.assertFalse(s.engine.halted)
            self.assertTrue(s.waiting)
            s.process(pic(self.base),self.base.items,1)
            self.assertFalse(s.waiting)
            mouse.assert_called_once()
