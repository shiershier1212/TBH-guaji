import unittest
from unittest.mock import patch
from dataclasses import replace
from automation import View, Engine, Settings
from vision import IMAGES, read, analyze, Finding
import app


def snap(name):
    raw=read(IMAGES/(name+".png"))
    return View(raw,analyze(raw))


def with_items(v,*items):
    return View(v.g,v.items+list(items))


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=snap("PixPin_2026-12-19_21-49-50")
        cls.full=snap("PixPin_2026-12-19_21-48-17").find("full")
        cls.toggle=Finding("toggle","菜单开关",(12,12,50,50),1,True)
        cls.stash=snap("材料仓库-一键存入")
        cls.filled=snap("魔方-装备自动填充后")
        cls.partial=snap("魔方-装备不足")
        cls.result=snap("魔方-合成结果")
        cls.amulet=snap("魔方-饰品空槽")
        cls.box=snap("PixPin_2026-12-19_21-47-46")

    def send(self,e,v,key):
        a=e.step(v)
        self.assertIsNotNone(a,e.message)
        self.assertEqual(a.key,key)
        e.sent(a,v)
        return a

    def test_open_and_verify(self):
        for right in (False,True):
            e=Engine(Settings(store=False,all_at_once=right))
            self.assertEqual(self.send(e,self.box,"open").right,right)
            for _ in range(2):
                self.assertIsNone(e.step(with_items(self.base,self.toggle)))
            self.assertEqual(e.opened,1)

    def test_button_opens_cleans_rechecks_then_stops(self):
        from unittest.mock import Mock
        cfg=Settings(gear=True,all_at_once=True,boss=True,smart=True,quiet=True)
        monitor=Mock(flags=[Mock(get=Mock(return_value=v)) for v in app.asdict(cfg).values()])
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
        self.assertIsNone(e.step(empty))
        self.assertTrue(e.halted)
        self.assertEqual((e.opened,e.deposits,e.rounds,e.wake_at),(2,1,1,0))

    def test_once_full_then_retry(self):
        e=Engine(Settings(),once=True)
        stash=with_items(self.stash,self.toggle)
        self.send(e,self.box,"open")
        e.step(with_items(stash,self.full))
        self.send(e,stash,"store")
        e.step(stash)
        e.step(stash)
        self.assertFalse(self.send(e,self.box,"open").right)
        e.saw_open=True
        e.step(stash)
        e.step(stash)
        self.assertTrue(e.halted)
        self.assertEqual(e.deposits,1)

    def test_only_boxes_button_and_single_store_shortcut(self):
        from unittest.mock import Mock
        monitor=Mock(flags=[Mock(get=Mock(return_value=False)) for _ in app.asdict(Settings())])
        app.Monitor.arm(monitor,True)
        e=monitor.activate.call_args.args[0].engine
        self.assertTrue(e.boxes_only)
        self.send(e,self.box,"open")
        stash=with_items(self.stash,self.toggle,*self.box.items)
        self.send(app.shortcut_session(2,True).engine,stash,"store")

    def test_ordinary_deposit_and_small_tail(self):
        e=Engine(Settings(store=True,gear=True,all_at_once=True))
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
        self.assertIsNone(e.step(stash))
        self.assertEqual((e.deposits,e.opened,e.state),(1,2,"rest"))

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
        from scheduler import Round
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
        e=Engine(Settings(gear=True,all_at_once=True))
        empty=with_items(self.base,self.toggle)
        for _ in range(2):
            self.assertTrue(self.send(e,self.box,"open").right)
            e.saw_open=True
            e.step(empty)
        self.send(e,empty,"fill")
        for _ in range(4):
            e.step(empty)
        self.assertEqual(e.deposits,0)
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
        e.step(empty)
        self.assertEqual(e.state,"rest")
        self.assertEqual(e.deposits,1)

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
        from vision import template
        gray=np.pad(self.partial.g,((0,120),(0,0)))
        gray[544:887,70:351]=template("魔方-自动填充类型")
        menu=View(gray,self.partial.items)
        e.step(menu)
        self.assertEqual(self.send(e,menu,"select").data,"饰品")
        e.step(self.amulet)
        self.assertEqual(self.send(e,self.amulet,"fill").data,"饰品")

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
        self.assertIsNone(e.step(changed))
        self.assertTrue(e.halted)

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
        self.assertEqual(e.opened,1)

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

    def test_input_interlocks(self):
        import controls
        window=(11,10,10,900,900)
        with patch("controls.gui.GetForegroundWindow",return_value=12):
            with self.assertRaises(RuntimeError):
                controls.ensure_front(window,lambda:window)
        with patch("controls.gui.GetForegroundWindow",return_value=11),patch("controls.api.GetAsyncKeyState",return_value=0),patch("controls.gui.WindowFromPoint",return_value=12):
            with self.assertRaises(RuntimeError):
                controls.ensure_front(window,lambda:window,(400,400))
            with patch("controls.stop_key",return_value=True):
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

    @patch("app.controls.ensure_front")
    @patch("app.win32gui.GetForegroundWindow",return_value=1)
    @patch("app.win32api.GetCursorPos",return_value=(100,100))
    @patch("app.time.monotonic",return_value=10.)
    @patch("app.controls.click",return_value=(200,200))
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
        with patch("app.win32gui.GetForegroundWindow",return_value=1),patch("app.win32api.GetCursorPos",return_value=(0,0)),patch("app.controls.ensure_front"),patch("app.controls.click") as mouse:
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
            with patch("app.win32gui.GetForegroundWindow",return_value=2):
                s.process(pic(self.box),self.box.items,1)
            self.assertFalse(s.engine.halted)
            self.assertTrue(s.waiting)
            s.process(pic(self.base),self.base.items,1)
            self.assertFalse(s.waiting)
            mouse.assert_called_once()
