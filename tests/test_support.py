import hashlib
import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import quote

from tbh import app, updates
from tbh.automation import Engine, Action
from tbh.history import History
from tbh.pages import hourly
from tbh.support import Preferences, Recovery


class SupportTests(unittest.TestCase):
    def test_retries_bounded_keep_pending_merge(self):
        s=app.Session(app.Settings())
        pending=Action("merge","合成",(1,1))
        s.engine.pending=pending
        m=Mock(session=s,planned=None,prefs=Preferences())
        for delay in [2000,5000,10000]:
            self.assertTrue(app.Monitor.retry_capture(m,"采集失败"))
            m.root.after.assert_called_with(delay,m.request,m.epoch)
            self.assertIs(s.engine.pending,pending)
        self.assertFalse(app.Monitor.retry_capture(m,"采集失败"))
        self.assertTrue(s.recovery.captured(s.engine))
        self.assertFalse(s.recovery.captured(s.engine))
        self.assertEqual(s.engine.recoveries,1)
        m.prefs.recover=False
        self.assertFalse(app.Monitor.retry_capture(m,"采集失败"))

    def test_unsubmitted_click_is_discarded(self):
        s=app.Session(app.Settings())
        previous=Engine()
        m=Mock(session=s,planned=(Mock(),previous,0),prefs=Preferences())
        app.Monitor.retry_capture(m,"复核采集失败")
        self.assertIsNone(m.planned)
        self.assertIs(s.engine,previous)

    def test_fault_notification_respects_manual_stop_and_switch(self):
        m=Mock(prefs=Preferences())
        app.Monitor.fault(m,"F8 已停止")
        m.notify.assert_not_called()
        app.Monitor.fault(m,"背包已满")
        m.notify.assert_called_once()
        m.prefs.notify=False
        app.Monitor.fault(m,"游戏窗口已关闭")
        m.notify.assert_called_once()

    def test_stall_and_key_alerts(self):
        r=Recovery()
        e=Engine()
        prefs=Preferences(keys=True)
        for _ in range(5):
            self.assertFalse(r.end_round(e,prefs))
        e.skipped.add("蓝")
        self.assertEqual([bool(r.end_round(e,prefs)) for _ in range(4)],[False,False,True,False])
        e.opened+=1
        e.message="钥匙已耗尽"
        self.assertTrue(r.end_round(e,prefs))
        self.assertEqual(r.stalled,0)
        e.skipped.clear()
        self.assertFalse(r.end_round(e,prefs))

    def test_hourly_deltas(self):
        r=Recovery()
        e=Engine()
        e.opened=7
        self.assertIsNone(r.report(3599,e))
        self.assertIn("开箱 7 次",r.report(3600,e))
        self.assertIsNone(r.report(3601,e))
        e.opened=9
        self.assertIn("开箱 2 次",r.report(7200,e))

    def test_preferences(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)/"support.json"
            prefs=Preferences(recover=False,plague=True,updates=False)
            prefs.save(p)
            self.assertEqual(Preferences.load(p),prefs)
            p.write_text('{"notify": "no", "keys":true}')
            self.assertEqual(Preferences.load(p),Preferences(keys=True))

    def test_legacy_statistics_and_profiles(self):
        with TemporaryDirectory() as folder:
            h=History(Path(folder))
            try:
                h.db.execute("DROP TABLE details")
                h.db.execute("INSERT INTO runs VALUES ('old','2025-01-01','2025',3,12,0,1,0,0,0,1,7200,3600)")
                h.db.commit()
            finally:
                h.db.close()
            h=History(Path(folder))
            try:
                old=h.profiles("累计")[0]
                self.assertEqual(hourly(old,"estimated"),"12.0")
                self.assertEqual(old["name"],"旧版记录")
                for name in ["A","B","A"]:
                    h.begin(name)
                    e=Engine()
                    e.gear_groups=e.returned=e.recoveries=1
                    h.update(e)
                    h.update(e,finish=True)
                totals,_=h.summary("累计")
                self.assertEqual((totals["gear_groups"],totals["returned"],totals["recoveries"]),(3,4,3))
                self.assertEqual({p["name"]:p["returned"] for p in h.profiles("累计")},
                                 {"旧版记录":1,"A":2,"B":1})
                self.assertEqual(hourly(h.summary("本次")[0],"returned"),"—")
            finally:
                h.db.close()


class UpdateTests(unittest.TestCase):
    def release(self,version="0.9.0",external=False):
        name="TBH挂机助手-v0.14.0-Windows-x64.exe"
        base="https://example.org/" if external else updates.RELEASES+"/download/v0.14.0/"
        data=dict(tag_name="v0.14.0",body="更新",assets=[
            dict(name=n,browser_download_url=base+quote(n)) for n in (name,name+".sha256")])
        with patch.object(updates,"fetch",return_value=BytesIO(json.dumps(data).encode())):
            return updates.latest(version)

    def test_version_and_origin(self):
        self.assertIsNone(self.release("0.14.0"))
        self.assertIsNone(self.release("0.15.0"))
        self.assertTrue(self.release().url)
        self.assertFalse(self.release(external=True).url)

    def test_verified_download_and_corruption(self):
        release=self.release()
        data=b"test file"
        digest=hashlib.sha256(data).hexdigest().encode()+b"  example.exe"
        with TemporaryDirectory() as folder:
            for payload in [b"corrupt",data]:
                responses=[BytesIO(digest),BytesIO(payload)]
                with patch.object(updates,"fetch",side_effect=responses):
                    if payload!=data:
                        with self.assertRaises(ValueError):
                            updates.download(release,folder)
                        self.assertFalse(list(Path(folder).iterdir()))
                    else:
                        self.assertEqual(updates.download(release,folder).read_bytes(),data)
                        with self.assertRaises(FileExistsError):
                            updates.download(release,folder)
