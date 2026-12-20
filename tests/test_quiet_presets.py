import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch

from tbh import app
from tbh import controls
from tbh.automation import Settings,Action
from tbh.presets import Presets,CUSTOM
from tests.test_automation import snap


class QuietTests(TestCase):
    def setUp(self):
        self.api=Mock()
        self.api.GetLastInputInfo.return_value=100
        self.api.GetTickCount.return_value=30100
        self.api.GetCursorPos.return_value=(30,40)
        self.api.GetAsyncKeyState.return_value=0
        self.enterContext(patch.object(controls,"api",self.api))
        self.front=self.enterContext(patch.object(controls.gui,"GetForegroundWindow",return_value=123))
        self.guard=controls.QuietInput()
        self.window=(123,0,0,1940,1784)

    def test_idle_boundary_and_keyboard_takeover(self):
        self.api.GetTickCount.return_value=30099
        with self.assertRaises(controls.Inactive):
            self.guard.check()
        self.api.GetTickCount.return_value=30100
        self.guard.check()
        self.api.GetLastInputInfo.return_value=30100
        self.guard.own_input()
        self.guard.check()
        self.api.GetLastInputInfo.return_value=30101
        self.api.GetTickCount.return_value=30102
        with self.assertRaises(controls.Inactive):
            self.guard.check()
        self.assertIsNone(self.guard.origin)
        self.api.GetTickCount.return_value=60101
        self.guard.check()

    def test_rollover(self):
        self.api.GetLastInputInfo.return_value=0xffffffff-1000
        self.api.GetTickCount.return_value=100
        with self.assertRaises(controls.Inactive):
            self.guard.check()

    def test_pointer_restore_only_when_untouched(self):
        for case in ("mouse","keyboard","focus","F8","idle"):
            self.api.GetCursorPos.return_value=(30,40)
            self.api.GetTickCount.return_value=100000
            self.guard.check()
            self.api.GetCursorPos.return_value=(90,100) if case!="mouse" else (95,100)
            self.front.return_value=999 if case=="focus" else 123
            self.api.GetAsyncKeyState.return_value=0x8000 if case=="F8" else 0
            if case=="keyboard":
                self.api.GetLastInputInfo.return_value=200
            self.guard.restore(self.window,(90,100))
            if case!="idle":
                self.api.SetCursorPos.assert_not_called()
        self.api.SetCursorPos.assert_called_once_with((30,40))

    def test_keyboard_between_plan_and_commit(self):
        s=app.Session(Settings(quiet=True))
        v=snap("PixPin_2026-12-19_21-47-46")
        pic=app.SimpleNamespace(info=dict(window=self.window,raw=v.g))
        with patch.object(app.controls,"ensure_front"),patch.object(app.controls,"click") as click:
            planned=s.process(pic,v.items,1)
            self.assertIsNotNone(planned)
            self.api.GetLastInputInfo.return_value=30000
            with self.assertRaises(controls.Inactive):
                s.commit(pic,v.items,1,planned)
            m=Mock(session=s,planned=planned)
            app.Monitor.pause_input(m,"用户接管")
            self.assertIsNone(m.planned)
            click.assert_not_called()

    def test_pending_merge_survives_pause(self):
        s=app.Session(Settings(gear=True,quiet=True))
        s.quiet.check()
        action=Action("merge","合成装备",(1,1))
        s.engine.pending=action
        m=Mock(session=s,planned=None)
        app.Monitor.pause_input(m,"窗口失焦")
        self.assertIs(s.engine.pending,action)
        self.assertIsNone(s.quiet.origin)

    def test_no_focus_stealing_or_manual_wait(self):
        with patch.object(app.win32gui,"SetForegroundWindow") as focus,patch.object(app,"target",return_value=self.window):
            app.Monitor.activate(Mock(),app.Session(Settings(quiet=True)))
            focus.assert_not_called()
        self.assertIsNone(app.Session(Settings(quiet=True),manual=True).quiet)
        self.assertIsNone(app.shortcut_session(3).quiet)


class PresetTests(TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory()))
        self.cfg=Settings(boss=True,gear=True,smart=True,quiet=True)
        self.p=Presets(self.folder,self.cfg)

    def test_migration_and_restart(self):
        self.assertEqual(self.p.saved["我的日常"],self.cfg)
        self.p.add("夜间",self.cfg)
        again=Presets(self.folder,Settings())
        self.assertEqual(again.match(self.cfg,"夜间"),"夜间")
        again.remove("夜间")
        self.assertNotIn("夜间",Presets(self.folder,self.cfg).entries())
        self.assertEqual(again.match(Settings(jewels=True)),CUSTOM)

    def test_export_import_and_conflict(self):
        file=self.folder/"out.json"
        self.p.export(file,"我的方案",self.cfg)
        self.p.import_file(file)
        with self.assertRaises(ValueError):
            self.p.import_file(file)
        self.assertEqual(self.p.saved["我的方案"],self.cfg)
        self.assertNotIn("scale",file.read_text(encoding="utf8"))

    def test_invalid_profiles(self):
        for contents in ({"quiet":"on"},{"boss":1},{"use_warehouse":1},{"command":"test"}):
            options={**app.asdict(self.cfg),**contents}
            file=self.folder/"bad.json"
            file.write_text(json.dumps(dict(name="x",options=options)))
            with self.assertRaises(ValueError):
                self.p.import_file(file)
        self.assertNotIn("x",self.p.saved)
        self.p.path.write_text("broken")
        damaged=Presets(self.folder,Settings())
        with self.assertRaises(ValueError):
            damaged.add("新",self.cfg)
        self.assertEqual(self.p.path.read_text(),"broken")

    def test_settings_010(self):
        with patch.object(app,"DATA_DIR",self.folder):
            options=app.asdict(self.cfg)
            options.pop("quiet")
            (self.folder/"settings.json").write_text(json.dumps(dict(scale="125%",options=options)))
            self.assertEqual(app.preferences(),(Settings(**options),"125%"))

    def test_old_left_click_setting_is_ignored(self):
        options=app.asdict(self.cfg)
        options.pop("interval")
        for key in ("materials","reliquaries","relics","plague","use_warehouse"):
            options.pop(key)
        options["all_at_once"]=False
        self.p.path.write_text(json.dumps({"legacy":options}),encoding="utf8")
        self.assertEqual(Presets(self.folder,Settings()).saved["legacy"],self.cfg)
        with patch.object(app,"DATA_DIR",self.folder):
            (self.folder/"settings.json").write_text(json.dumps(dict(scale="80%",options=options)),encoding="utf8")
            self.assertEqual(app.preferences(),(self.cfg,"80%"))

    def test_interval_validation_and_round_trip(self):
        for bad in (0,1441,True,"20",2.5):
            with self.assertRaises(ValueError):
                app.parse_options({**app.asdict(self.cfg),"interval":bad})
        cfg=Settings(interval=37,smart=True,materials=True,reliquaries=True,relics=True,plague=True,use_warehouse=True)
        self.p.add("custom",cfg)
        self.assertEqual(Presets(self.folder,Settings()).saved["custom"],cfg)
        engine=app.Engine(cfg)
        engine.rest(123)
        self.assertEqual(engine.wake_at,123+37*60)
        self.assertIn("37 分钟",engine.message)
