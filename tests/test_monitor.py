import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from pathlib import Path
from tbh import app


class LightweightMonitor(unittest.TestCase):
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
        monitor.session.pause_until=0
        engine=monitor.session.engine
        engine.state="rest"
        engine.wake_at=700
        with patch("tbh.app.time.monotonic",return_value=101):
            app.Monitor.request(monitor,3)
        monitor.show.assert_called_once_with("timer","09:59")
        monitor.worker.submit.assert_not_called()
        monitor.root.after.assert_called_once_with(1000,monitor.request,3)
