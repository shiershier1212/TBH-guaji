import json
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch
from urllib.error import HTTPError
from tbh import app
from tbh.automation import Settings,Engine
from tbh.history import History
from tbh.market import Market,parse,link
from tbh.scheduler import wake_reason
from tests.test_automation import snap,with_items
from tbh.vision import Finding


class NewFeatures(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v=with_items(snap("材料仓库-一键存入"),Finding("toggle","菜单开关",(1,1,1,1),1,True))

    def chest(self,n,color="蓝"):
        return with_items(self.v,Finding("chest",color+"色宝箱",(10,10,68,70),1,n))

    def test_wake(self):
        cfg=Settings(smart=True)
        self.assertFalse(wake_reason(self.chest(7),cfg))
        self.assertTrue(wake_reason(self.chest(8),cfg))
        self.assertFalse(wake_reason(self.chest(8),cfg,blocked={"蓝"}))
        self.assertTrue(wake_reason(self.chest(1,"橙"),cfg))
        self.assertTrue(wake_reason(with_items(self.v,Finding("full","满",(0,0,1,1),1)),cfg))
        with patch.object(self.v,"has_keys",return_value=True):
            self.assertFalse(wake_reason(self.v,cfg))
            self.assertTrue(wake_reason(self.v,Settings(smart=True,boss=True)))
            self.assertFalse(wake_reason(self.v,Settings(smart=True,boss=True),False))

    def test_foreground_probe_never_sends_input(self):
        monitor=Mock(epoch=1,live=True,frames=1,factor=1)
        monitor.debug.get.return_value=False
        monitor.session=app.Session(Settings(smart=True))
        engine=monitor.session.engine
        engine.rest(0)
        v=self.chest(9)
        task=Mock()
        task.result.return_value=(app.SimpleNamespace(info=dict(raw=v.g,probe=True,window=(22,0,0,1,1),
                                  mode="test",stamp="now")),v.items)
        with patch("tbh.app.controls.click") as click,patch("tbh.app.time.monotonic",return_value=8),patch("tbh.app.win32gui.GetForegroundWindow") as front:
            front.return_value=20
            app.Monitor.poll(monitor,1,task)
            self.assertEqual(engine.wake_at,600)
            front.return_value=22
            app.Monitor.poll(monitor,1,task)
            self.assertEqual(engine.wake_at,8)
            self.assertIsNone(engine.pending)
            click.assert_not_called()

    def test_legacy_preferences(self):
        with TemporaryDirectory() as folder,patch.object(app,"DATA_DIR",Path(folder)):
            cfg=Settings(gear=True,jewels=True,boss=True)
            old=app.asdict(cfg)
            old.pop("smart")
            (Path(folder)/"settings.json").write_text(json.dumps(dict(scale="80%",options=old)))
            self.assertEqual(app.preferences(),(cfg,"80%"))

    def test_estimate_after_count_change(self):
        e=Engine(Settings())
        v=self.chest(8,"橙")
        e.sent(e.step(v),v)
        self.assertEqual(e.estimated,0)
        e.step(self.chest(2,"橙"))
        self.assertEqual((e.opened,e.estimated,e.orange_opens),(1,6,1))

    def test_stats_midnight_and_reopen(self):
        with TemporaryDirectory() as folder,patch("tbh.history.datetime",wraps=datetime) as clock,patch("tbh.history.time.monotonic") as mono:
            clock.now.return_value=datetime(2026,1,1,23,59,50)
            mono.return_value=0
            db=History(Path(folder))
            db.begin()
            e=Engine()
            db.update(e,True)
            clock.now.return_value=datetime(2026,1,2,0,0,20)
            mono.return_value=30
            e.opened=3
            db.update(e)
            db.update(e,finish=True)
            db.db.close()
            db=History(Path(folder))
            try:
                totals,days=db.summary("本次")
                self.assertEqual(totals["opened"],3)
                self.assertEqual(totals["paused"],30)
                self.assertEqual([d["elapsed"] for d in days],[20,10])
                self.assertEqual(db.summary("今日")[0]["elapsed"],20)
                self.assertEqual(db.summary("近七天")[0]["elapsed"],30)
                db.begin()
                db.update(Engine(),finish=True)
                self.assertEqual(db.summary("本次")[0]["opened"],0)
                self.assertEqual(db.summary("累计")[0]["opened"],3)
            finally:
                db.db.close()

    def test_prices(self):
        data={"success":True,"results":[{"asset_description":{"appid":3678970},
              "hash_name":"Test/1","name":"测试","sell_price_text":"$1.00","sell_listings":4}]}
        market=Market()
        with patch("tbh.market.urlopen",return_value=BytesIO(json.dumps(data).encode())) as request:
            rows,_=market.search("a&b")
            self.assertIn("query=a%26b",request.call_args.args[0].full_url)
            self.assertEqual(rows,[("测试","$1.00","4",link(item="Test/1"))])
            self.assertIn("Test%2F1",rows[0][3])
            self.assertIn("缓存",market.search("a&b")[1])
            request.assert_called_once()
        data["results"][0]["asset_description"]["appid"]=123
        with self.assertRaises(ValueError):
            parse(data)
        with patch("tbh.market.time.monotonic",return_value=market.next_request+600),patch("tbh.market.urlopen",side_effect=TimeoutError):
            self.assertIn("旧缓存",market.search("a&b")[1])

    def test_rate_limit(self):
        client=Market()
        with patch("tbh.market.urlopen",side_effect=HTTPError("",429,"",{},None)) as call:
            with self.assertRaisesRegex(RuntimeError,"受限"):
                client.search("")
            with self.assertRaises(ValueError):
                client.search("x")
            call.assert_called_once()
