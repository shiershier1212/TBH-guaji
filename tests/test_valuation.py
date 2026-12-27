import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tbh.valuation import parse_quotes, quotes, scan
from tbh.vision import read, IMAGES


class ValuationTests(unittest.TestCase):
    def test_visible_only(self):
        for name in ("仓库面板","材料仓库-一键存入"):
            rows=scan(read(IMAGES/(name+".png")))
            self.assertEqual([count for grade,_,_,count in rows if grade=="稀有"],
                             [213,157,178,219,156])
            self.assertIn(("传奇","第 5 格","",5),rows)
            self.assertIn(("普通","小红宝石","Minor Ruby",None),rows)
            self.assertNotIn("Diamond",[key for _,_,key,_ in rows])

    def test_missing_title_or_icon(self):
        frame=read(IMAGES/"仓库面板.png")
        frame[545:559,197:245]=0
        self.assertIn(("稀有","第 1 格","",213),scan(frame))
        frame[255:299]=0
        self.assertIsNone(scan(frame))

    def test_market(self):
        row=dict(market_hash_name="Ruby",lowest_sell_order=.03,
                 orderbook_updated_at="2026-12-20T13:37:58.553Z")
        return_data=json.dumps(dict(items=[row,dict(row,market_hash_name="Other",lowest_sell_order=None),
                                          dict(row,market_hash_name="Bad",lowest_sell_order=-1)]))
        book=parse_quotes(return_data)
        self.assertEqual(list(book),["Ruby"])
        self.assertEqual(book["Ruby"][0],3)

    @patch("tbh.valuation.urlopen")
    def test_cache_and_offline(self,request):
        raw=b'{"items":[{"market_hash_name":"Ruby","lowest_sell_order":0.03,"orderbook_updated_at":"2026-12-20T13:37:58Z"}]}'
        request.return_value.__enter__.return_value.read.return_value=raw
        with TemporaryDirectory() as folder:
            path=Path(folder)
            fresh,_=quotes(path)
            self.assertEqual(quotes(path),(fresh,"缓存"))
            request.assert_called_once()
            os.utime(path/"orderbook.json",(1,1))
            request.side_effect=OSError()
            self.assertEqual(quotes(path),(fresh,"联网失败，使用旧缓存"))
            (path/"orderbook.json").write_bytes(b"broken")
            with self.assertRaises(RuntimeError):
                quotes(path)
