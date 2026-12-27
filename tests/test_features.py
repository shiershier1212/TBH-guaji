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

    def test_map_failure_keeps_opening_and_storing(self):
        e=Engine(Settings(plague=True,store=True,interval=5))
        e.halt("污染度识别超时")
        self.assertTrue(e.guard_loot(e.message))
        a=e.step(self.chest(1,"瘟"),1)
        self.assertEqual((a.key,a.right),("open",True))
        e.sent(a,self.v)
        e.step(self.v,2)
        e.step(self.v,3)
        self.assertEqual(e.opened,1)
        self.assertEqual(e.step(self.v,4).key,"store")
        self.assertEqual(e.loot_guard,"map")

    def test_cube_failure_never_repeats_merge(self):
        e=Engine(Settings(gear=True,boss=True))
        e.state="filled"
        e.pending=Mock(key="merge")
        e.halt("无法确认合成")
        self.assertTrue(e.guard_loot(e.message))
        self.assertEqual(app.running_mode(e),"仅开箱中")
        full=with_items(self.v,Finding("full","满",(0,0,1,1),1))
        for v in (self.v,full,self.chest(None)):
            self.assertIsNone(e.step(v))
        for color in "浅蓝橙瘟":
            a=e.step(self.chest(2,color))
            self.assertEqual((a.key,a.right,a.data),("open",True,(color,2)))
            e.sent(a,self.v)
            e.step(full)
            self.assertFalse(e.halted)
        self.assertEqual(e.fused,0)

    def test_guard_excludes_manual_stop_and_shortcuts(self):
        for kwargs in (dict(once=True),dict(manual=True),dict(boxes_only=True)):
            self.assertFalse(Engine(**kwargs).guard_loot("操作失败"))
        self.assertFalse(Engine().guard_loot("F8 已停止"))

    def test_exhausted_retries_do_not_end_continuous_session(self):
        s=app.Session(Settings(plague=True,store=False))
        s.waiting=False
        m=Mock(session=s,epoch=1,live=True,frames=0,planned=None,factor=1,prefs=app.Preferences(retry_limit=0))
        m.retry_capture.side_effect=lambda reason:app.Monitor.retry_capture(m,reason)
        m.debug.get.return_value=False
        task=Mock()
        info=dict(raw=self.v.raw,mode="测试",stamp="06:24:04",window=(1,0,0,800,900))
        task.result.return_value=(app.SimpleNamespace(info=info),self.v.items)
        with patch.object(s,"process",side_effect=lambda *_:s.engine.halt("污染度识别超时")),patch.object(app,"save_error"):
            app.Monitor.poll(m,1,task)
        m.fault.assert_not_called()
        m.root.after.assert_called_with(2000,m.request,1)
        self.assertEqual(s.engine.step(self.chest(1),1).key,"open")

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
        monitor.session=app.Session(Settings(smart=True,quiet=True))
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
            monitor.session.quiet=None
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

    def market_html(self,results,query="a&b",appid=3678970):
        page={"eResult":1,"start":0,"total_count":len(results),"results":results}
        entry={"queryKey":["market_search",{"appid":appid,"strQuery":query}],
               "state":{"data":{"pages":[page]}}}
        payload={"renderContext":{"queryData":json.dumps({"queries":[entry]})}}
        return ('<script type="application/json" id="valve-ssr-data">'+json.dumps(payload)+'</script>').encode()

    def test_market_scope(self):
        from tbh.market import parse_page
        page=self.market_html([]).decode()
        self.assertEqual(parse_page(page,"a&b"),[])
        for invalid in ("<html>Error</html>",self.market_html([],appid=123).decode(),
                        self.market_html([],query="").decode()):
            with self.assertRaises(ValueError):
                parse_page(invalid,"a&b")

    def test_prices(self):
        data={"eResult":1,"results":[{"asset_description":{"appid":3678970,"name":"测试"},
              "strHash":"Test/1","strMinSellSubtotal":"HK$1.00","cSellOrders":4}]}
        market=Market()
        with patch("tbh.market.urlopen",return_value=BytesIO(self.market_html(data["results"]))) as request:
            rows,_=market.search("a&b")
            self.assertIn("q=a%26b",request.call_args.args[0].full_url)
            self.assertEqual(rows,[("测试","HK$1.00","4",link(item="Test/1"))])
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
