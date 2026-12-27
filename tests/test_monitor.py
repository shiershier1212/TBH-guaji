import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from pathlib import Path
from tbh import app


class LightweightMonitor(unittest.TestCase):
    def test_maintenance_cancels_uncommitted_click(self):
        s=app.Session(app.Settings())
        previous=app.Engine(app.Settings())
        monitor=Mock(session=s,epoch=1,live=False,factor=1,planned=(Mock(),previous,0))
        monitor.debug.get.return_value=False
        task=Mock()
        task.result.return_value=(Mock(info={}),[Mock(kind="maintenance")])
        app.Monitor.poll(monitor,1,task)
        self.assertIsNone(monitor.planned)
        self.assertIs(s.engine,previous)
        monitor.fault.assert_called_once_with("服务器维护 · 已停止挂机")
        monitor.retry_capture.assert_not_called()
        monitor.root.after.assert_not_called()

    def test_activity_labels(self):
        s=app.Session(app.Settings())
        self.assertEqual(app.running_mode(s.engine),"正在挂机")
        self.assertEqual(app.running_mode(app.shortcut_session(1).engine),"单独开箱中")
        self.assertEqual(app.running_mode(app.shortcut_session(2).engine),"单轮整理中")
        self.assertEqual(app.waiting_mode("等待游戏回到前台"),"等待游戏窗口")
        self.assertEqual(app.waiting_mode("低打扰 · 等待键鼠空闲 22 秒"),"等待键鼠空闲")
        self.assertEqual(app.waiting_mode("画面移动"),"已暂停")

    def test_tray_only_shows_strip_for_active_session(self):
        monitor=Mock(session=app.Session(app.Settings()),prefs=app.Preferences())
        monitor.labels={k:Mock() for k in ("mode","timer","status","clock_title")}
        for key,value in zip(monitor.labels,("等待下一轮","09:59","休息中","下轮倒计时")):
            monitor.labels[key].cget.return_value=value
        app.Monitor.sync_status(monitor)
        self.assertTrue(monitor.tray.status.call_args.args[-1])
        self.assertIn("09:59",monitor.tray.status.call_args.args[1])
        monitor.prefs.status_strip=False
        app.Monitor.sync_status(monitor)
        self.assertFalse(monitor.tray.status.call_args.args[-1])
        monitor.session=None
        monitor.prefs.status_strip=True
        app.Monitor.sync_status(monitor)
        self.assertFalse(monitor.tray.status.call_args.args[-1])

    def test_strip_stop_button(self):
        from tbh.tray import Tray,c,gui
        t=Tray(None)
        try:
            t.visible=True
            with patch.object(gui,"Shell_NotifyIcon"):
                t.status("正在挂机","等待掉落","#66CC88",True)
            button=t.stop_button
            self.assertTrue(gui.GetWindowLong(t.strip,c.GWL_EXSTYLE)&c.WS_EX_TRANSPARENT)
            self.assertFalse(gui.GetWindowLong(button,c.GWL_EXSTYLE)&c.WS_EX_TRANSPARENT)
            self.assertEqual(gui.SendMessage(button,c.WM_MOUSEACTIVATE,0,0),c.MA_NOACTIVATE)
            gui.UpdateWindow(button)
            gui.SendMessage(button,c.WM_LBUTTONUP,0,0)
            self.assertEqual(t.request_stop,"状态栏已停止挂机")
            m=Mock(epoch=1,tray=t)
            task=Mock()
            app.Monitor.poll(m,1,task)
            m.stop.assert_called_once_with("状态栏已停止挂机")
            task.result.assert_not_called()
            t.hide_status()
            self.assertFalse(gui.IsWindow(button))
        finally:
            t.visible=False
            t.close()

    def test_tray_buttons_and_menu(self):
        from tbh.tray import Tray, c, gui
        t=Tray(None)
        try:
            t.dispatch(t.hwnd,t.callback,1,c.WM_RBUTTONUP)
            self.assertTrue(t.request_menu)
            self.assertFalse(t.request_restore)
            t.visible=True
            with patch.object(gui,"SetForegroundWindow"),patch.object(gui,"TrackPopupMenu") as select:
                select.return_value=3
                self.assertEqual(t.popup(False),"start")
                self.assertIsNone(t.popup(True))
                select.return_value=5
                self.assertEqual(t.popup(True),"stop")
                self.assertIsNone(t.popup(False))
                select.return_value=0
                self.assertIsNone(t.popup(False))
            self.assertFalse(t.request_menu)
            t.dispatch(t.hwnd,t.callback,1,c.WM_LBUTTONUP)
            self.assertTrue(t.request_restore)
        finally:
            t.visible=False
            t.close()

    @patch("tbh.app.controls.stop_key",return_value=False)
    def test_tray_commands(self,_):
        m=Mock(session=None)
        app.Monitor.tray_action(m,"start")
        m.arm.assert_called_once_with(False)
        app.Monitor.tray_action(m,"once")
        m.arm.assert_called_with(True)
        m.session=Mock()
        app.Monitor.tray_action(m,"start")
        self.assertEqual(m.arm.call_count,2)
        app.Monitor.tray_action(m,"stop")
        m.stop.assert_called_once()
        self.assertTrue(app.Monitor.tray_action(m,"exit"))
        m.close.assert_called_once()

    def test_minimized_game_restored_and_verified_before_capture(self):
        s=app.Session(app.Settings())
        m=Mock(session=s,epoch=1)
        with patch.object(app,"game_handle",return_value=12),patch.object(app.win32gui,"IsIconic",side_effect=[True,False]),patch.object(app.win32gui,"GetForegroundWindow",return_value=12),patch.object(app.win32gui,"SetForegroundWindow") as focus,patch.object(app.win32gui,"PostMessage") as restore:
            self.assertFalse(app.Monitor.focus_round(m,s))
            restore.assert_called_once_with(12,app.win32con.WM_SYSCOMMAND,app.win32con.SC_RESTORE,0)
            m.root.after.assert_called_once_with(700,m.request,1)
            self.assertTrue(app.Monitor.focus_round(m,s))
            focus.assert_called_once_with(12)
            self.assertIsNone(s.focus_requested)

    def test_denied_focus_has_bounded_retries(self):
        s=app.Session(app.Settings())
        s.engine.rest(0)
        s.engine.wake_at=0
        m=Mock(session=s,epoch=1,planned=None,prefs=app.Preferences(retry_limit=1))
        m.focus_round.side_effect=lambda session:app.Monitor.focus_round(m,session)
        m.retry_capture.side_effect=lambda msg:app.Monitor.retry_capture(m,msg)
        with patch.object(app.controls,"stop_key",return_value=False),patch.object(app,"game_handle",return_value=12),patch.object(app.win32gui,"IsIconic",return_value=False),patch.object(app.win32gui,"GetForegroundWindow",return_value=55),patch.object(app.win32gui,"SetForegroundWindow") as focus:
            with patch.object(app,"switch_game_window") as switch:
                for _ in range(6):
                    app.Monitor.request(m,1)
                self.assertEqual(switch.call_count,2)
            self.assertEqual(focus.call_count,2)
            m.worker.submit.assert_not_called()
            m.fault.assert_not_called()
            m.root.after.assert_called_with(30000,m.request,1)

    def test_switch_fallback_rechecks_foreground(self):
        s=app.Session(app.Settings())
        m=Mock(session=s,epoch=1)
        with patch.object(app,"game_handle",return_value=12), patch.object(app.win32gui,"IsIconic",return_value=False), patch.object(app.win32gui,"GetForegroundWindow",side_effect=[55,55,12]), patch.object(app.win32gui,"SetForegroundWindow",side_effect=app.win32gui.error()), patch.object(app,"switch_game_window") as switch:
            self.assertFalse(app.Monitor.focus_round(m,s))
            self.assertFalse(app.Monitor.focus_round(m,s))
            switch.assert_called_once_with(12)
            self.assertTrue(app.Monitor.focus_round(m,s))
            self.assertIsNone(s.focus_requested)
            self.assertFalse(s.focus_switched)

    def test_preferences(self):
        with TemporaryDirectory() as tmp, patch.object(app,"DATA_DIR",Path(tmp)):
            cfg=app.Settings(gear=True,jewels=True,boss=True)
            app.preferences(cfg,"90%")
            self.assertEqual(app.preferences(),(cfg,"90%"))
            (Path(tmp)/"settings.json").write_text("[]")
            with self.assertLogs("monitor",level="WARNING"):
                self.assertFalse(app.preferences()[0].boss)

    def test_focus_loss_cancels_unsent_plan(self):
        s=app.Session(app.Settings(gear=True))
        before=app.copy.deepcopy(s.engine)
        s.engine.exhausted=True
        m=Mock(session=s,planned=(Mock(),before,0))
        app.Monitor.pause_input(m,"切出游戏")
        self.assertIsNone(m.planned)
        self.assertIs(s.engine,before)
        self.assertFalse(s.engine.exhausted)
        self.assertFalse(s.engine.halted)
        self.assertTrue(s.waiting)
    def test_halt_saves_original_game_pixels_without_preview(self):
        raw=app.read(app.IMAGES/"魔方入口.png")
        info=dict(raw=raw,mode="窗口采集",stamp="12:00:00",window=(1,0,0,100,100))
        monitor=Mock(epoch=3,live=True,frames=1,planned=None,factor=1)
        monitor.debug.get.return_value=False
        monitor.retry_capture.return_value=False
        monitor.session.process.return_value=None
        engine=monitor.session.engine
        engine.state="clean"
        engine.halted=True
        engine.message="魔方识别超时 · 格子未知 · 第 7,8,9 格"
        task=Mock()
        task.result.return_value=(app.SimpleNamespace(info=info),[])
        with TemporaryDirectory() as tmp, patch.object(app,"ERROR_DIR",Path(tmp)):
            app.Monitor.poll(monitor,3,task)
            png,=Path(tmp).glob("*.png")
            self.assertTrue(app.np.array_equal(raw,app.read(png)))
            self.assertIn(engine.message,png.with_suffix(".txt").read_text(encoding="utf8"))
            engine.message="本轮整理结束"
            app.Monitor.poll(monitor,3,task)
            self.assertEqual(len(list(Path(tmp).glob("*.png"))),1)

    def test_capture_failure_never_saves_desktop(self):
        with (TemporaryDirectory() as tmp, patch.object(app,"ERROR_DIR",Path(tmp)),
              patch.object(app,"target",side_effect=RuntimeError("窗口不可用")),
              self.assertLogs("monitor",level="WARNING")):
            app.save_error("采集失败",dict(mode="前台采集",raw=app.np.ones((20,20,3))),[],1,"观察")
            self.assertFalse(list(Path(tmp).glob("*.png")))
            self.assertIn("窗口不可用",next(Path(tmp).glob("*.txt")).read_text(encoding="utf8"))

    def test_capture_does_not_render(self):
        path=next(app.IMAGES.glob("魔方入口.png"))
        with patch.object(app.Image,"fromarray",side_effect=AssertionError):
            frame,items=app.fetch(path,1)
        raw=frame.info["raw"].copy()
        self.assertEqual(app.render_preview(frame.info,items).size,raw.shape[1::-1])
        self.assertTrue((frame.info["raw"]==raw).all())

    def test_rest_skips_capture(self):
        monitor=Mock(epoch=3)
        monitor.session.waiting_for_focus=False
        monitor.session.retry_until=0
        monitor.session.pause_until=0
        engine=monitor.session.engine
        engine.state="rest"
        engine.wake_at=700
        with patch("tbh.app.time.monotonic",return_value=101):
            app.Monitor.request(monitor,3)
        monitor.rest_status.assert_called_once()
        monitor.show.assert_called_once_with("timer","09:59")
        monitor.worker.submit.assert_not_called()
        monitor.root.after.assert_called_once_with(1000,monitor.request,3)
