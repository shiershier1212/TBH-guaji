"""Secondary windows share the Tk event loop but never the game worker."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import webbrowser
import customtkinter as ui
from .market import Market,link
from . import valuation
from .vision import FILL_TYPES

BG="#101115"
PANEL="#1b1d23"
MUTED="#adb3c2"
GREEN="#64d9b1"
GOLD="#ffbf56"
FONT="Microsoft YaHei UI"


def label(parent,text,size=13,color=MUTED,bold=False,**kw):
    return ui.CTkLabel(parent,text=text,text_color=color,font=(FONT,size,"bold" if bold else "normal"),
                       anchor="w",**kw)


def button(parent,text,command):
    return ui.CTkButton(parent,text=text,command=command,width=104,height=32,
                        fg_color="#28463f",hover_color="#355b51",font=(FONT,13))


def hourly(total,field):
    active=total["elapsed"]-total["paused"]
    return f'{total[field]*3600/active:.1f}' if active>=60 else "—"


def duration(seconds):
    n=int(seconds)
    return f"{n//3600:02}:{n//60%60:02}:{n%60:02}"


class Pages:
    def __init__(self,root,history,capture=None):
        self.capture=capture
        self.reader=ThreadPoolExecutor(max_workers=1)
        self.pricing=ThreadPoolExecutor(max_workers=1)
        self.root=root
        self.history=history
        self.windows={}
        self.market=Market()
        self.network=ThreadPoolExecutor(max_workers=1)
        self.future=None

    def open(self,name):
        w=self.windows.get(name)
        if w and w.winfo_exists():
            w.deiconify()
            w.lift()
            return
        w=self.windows[name]=ui.CTkToplevel(self.root,fg_color=BG)
        w.title("TBH   /   "+name)
        w.geometry("780x580")
        w.minsize(680,480)
        label(w,name,21,"white",True).pack(anchor="w",padx=24,pady=(20,12))
        if name=="收益统计":
            self.stats(w)
        elif name=="自动估价":
            self.auto_prices(w)
        else:
            self.prices(w)
        w.after(150,w.lift)

    def stats(self,w):
        bar=ui.CTkFrame(w,fg_color="transparent")
        bar.pack(fill="x",padx=24)
        body=ui.CTkScrollableFrame(w,fg_color=BG)
        body.pack(fill="both",expand=True,padx=18,pady=12)
        note=label(w,"效率扣除暂停，包含回合休息。满 1 分钟后显示。领取件数为估算，旧版记录没有分类明细。",12)
        note.pack(pady=(0,14))
        def draw(scope):
            for child in body.winfo_children():
                child.destroy()
            try:
                t,days=self.history.summary(scope)
                profiles=self.history.profiles(scope)
            except (RuntimeError,sqlite3.Error) as exc:
                label(body,"统计不可用 · "+str(exc),13,GOLD).pack()
                return
            cells=[("运行时长",duration(t["elapsed"])),("暂停等待",duration(t["paused"])),
                   ("完成回合",t["rounds"]),("估算件 / 小时",hourly(t,"estimated")),
                   ("开箱操作",t["opened"]),("估算领取件数",t["estimated"]),
                   ("合成成品回包",t["returned"]),("材料变化 / 尝试",f"{t['store_changes']} / {t['deposits']}"),
                   ("开箱操作 / 小时",hourly(t,"opened")),("回包组 / 小时",hourly(t,"returned")),
                   ("瘟疫结束返回",t["plague_done"]),("成功恢复",t["recoveries"])]
            grid=ui.CTkFrame(body,fg_color="transparent")
            grid.pack(fill="x")
            for i,(title,value) in enumerate(cells):
                grid.columnconfigure(i%4,weight=1,uniform="k")
                tile=ui.CTkFrame(grid,fg_color=PANEL,corner_radius=10)
                tile.grid(row=i//4,column=i%4,sticky="ew",padx=4,pady=4)
                label(tile,title).pack(anchor="w",padx=13,pady=(8,0))
                label(tile,str(value),19,GREEN,True).pack(anchor="w",padx=13,pady=(0,10))
            detail="    ".join(f"{name} {t[key+'_groups']} 组" for key,name,*_ in FILL_TYPES)
            label(body,"成品回包    "+detail,13,"white",True).pack(anchor="w",padx=6,pady=(10,0))
            label(body,f"已确认进入 3-10 共 {t['boss_entries']} 次     ·     橙箱操作 {t['orange_opens']} 次     ·     连刷场次和钥匙消耗未计入",12,GOLD).pack(anchor="w",padx=6,pady=8)
            if profiles:
                label(body,"方案对比    /    同名方案合并统计",14,"white",True).pack(anchor="w",padx=6)
                for p in profiles:
                    active=duration(p["elapsed"]-p["paused"])
                    text=f"{p['name']}    ·    有效 {active}    ·    估算 {hourly(p,'estimated')} 件/时    ·    回包 {hourly(p,'returned')} 组/时"
                    label(body,text,13,wraplength=600,justify="left").pack(anchor="w",padx=6,pady=2)
            label(body,"每天估算领取件数    /    最近 7 个有记录的日期",14,"white",True).pack(anchor="w",padx=6)
            if not days:
                label(body,"尚无记录，开始挂机或单项任务后自动统计").pack(pady=18)
            peak=max([1]+[d["estimated"] for d in days])
            for d in days:
                row=ui.CTkFrame(body,fg_color="transparent")
                row.pack(fill="x",padx=6)
                label(row,d["day"],width=100).pack(side="left")
                label(row,f"{d['estimated']} 件   ·   回包 {d['returned']} 组",width=175).pack(side="right")
                strip=ui.CTkProgressBar(row,height=8,progress_color=GREEN,fg_color=PANEL)
                strip.pack(side="left",fill="x",expand=True,padx=(0,18))
                strip.set(d["estimated"]/peak)
        scope=ui.CTkSegmentedButton(bar,values=["本次","今日","近七天","累计"],command=draw,
                     selected_color="#28463f",font=(FONT,14),height=32)
        scope.pack(side="left")
        button(bar,"刷新",lambda:draw(scope.get())).pack(side="right")
        scope.set("今日")
        draw("今日")

    def auto_prices(self,w):
        bar=ui.CTkFrame(w,fg_color="transparent")
        bar.pack(fill="x",padx=24)
        total=label(bar,"等待仓库画面",18,GREEN,True)
        total.pack(side="left")
        button(bar,"手动查价 ↗",lambda:self.open("Steam 查价")).pack(side="right")
        note=label(w,"打开游戏仓库的「装饰材料」，滚动列表可自动更新当前画面。")
        note.pack(anchor="w",padx=24,pady=10)
        table=ui.CTkScrollableFrame(w,fg_color=PANEL)
        table.pack(fill="both",expand=True,padx=24)
        table.columnconfigure(1,weight=1)
        source=label(w,"正在获取 TBHIndex 最低挂售价…",12,GOLD)
        source.pack(anchor="w",padx=24,pady=(8,0))
        label(w,"仅统计当前可见且名称、数量、价格都能确认的格子。美元挂牌价未扣手续费，点击物品名可核对 Steam。",12,
              wraplength=620,justify="left").pack(anchor="w",padx=24,pady=(0,12))
        book={}
        previous=None
        def draw(rows,error=""):
            nonlocal previous
            state=(rows,error)
            if state==previous:
                return
            previous=state
            for child in table.winfo_children():
                child.destroy()
            if not rows:
                total.configure(text="等待仓库画面" if rows is None else "尚未识别到材料")
                label(table,error or "请将「装饰材料」标题和物品数量完整显示在游戏窗口内。").grid(padx=12,pady=24)
                return
            for j,title in enumerate(("品质","装饰材料","数量","单价 $","小计 $","报价时间")):
                label(table,title).grid(row=0,column=j,padx=9,pady=5,sticky="w")
            cents=matched=0
            for i,(grade,name,key,count) in enumerate(rows,1):
                price,stamp=book.get(key,(None,"—"))
                amount=None
                if price and count:
                    amount=price*count
                    cents+=amount
                    matched+=1
                fields=(grade,name if key else name+" · 未匹配",str(count or "未知"),
                        f"{price/100:.2f}" if price else "—",f"{amount/100:.2f}" if amount else "—",stamp)
                for j,value in enumerate(fields):
                    cell=label(table,value,13,GREEN if j==4 and amount else "white" if j==1 else MUTED)
                    cell.grid(row=i,column=j,sticky="w",padx=9,pady=2)
                    if j==1 and key:
                        cell.configure(cursor="hand2")
                        cell.bind("<Button-1>",lambda e,k=key:webbrowser.open(link(item=k)))
            total.configure(text=(f"当前画面  US$ {cents/100:,.2f}" if matched else "暂无可计价材料")
                            +f"    ·    已计入 {matched} / {len(rows)} 格")

        def refresh():
            job=self.pricing.submit(valuation.quotes,self.history.path.parent)
            def finish():
                nonlocal book,previous
                if not job.done():
                    w.after(150,finish)
                    return
                try:
                    book,status=job.result()
                    source.configure(text=f"TBHIndex  ·  最低挂售价  ·  {status}  ·  报价时间为本地时间")
                except Exception as exc:
                    book={}
                    source.configure(text=f"{exc}，1 分钟后重试")
                previous=None
                w.after(300000 if book else 60000,refresh)
            finish()

        def watch():
            if w.state()=="iconic":
                w.after(1000,watch)
                return
            job=self.reader.submit(lambda:valuation.scan(self.capture()))
            def finish():
                if not job.done():
                    w.after(100,finish)
                    return
                try:
                    rows=job.result()
                except Exception as exc:
                    draw(None,str(exc)[:65])
                else:
                    draw(rows)
                w.after(1200,watch)
            finish()
        refresh()
        watch()

    def prices(self,w):
        bar=ui.CTkFrame(w,fg_color="transparent")
        bar.pack(fill="x",padx=24)
        query=ui.CTkEntry(bar,placeholder_text="输入市场名称，如 Soulstone，留空查热门",height=34,font=(FONT,14))
        query.pack(side="left",fill="x",expand=True)
        status=label(w,"输入英文物品名或直接查询热门。起价按 Steam 返回的币种显示，不换算。")
        status.pack(anchor="w",padx=24,pady=10)
        rows=ui.CTkScrollableFrame(w,fg_color=PANEL)
        rows.pack(fill="both",expand=True,padx=24,pady=(0,12))
        rows.columnconfigure(0,weight=1)
        label(w,"每次最多展示 10 条，缓存 5 分钟。价格仅供参考，点击详情会打开 Steam 官方网页。",12).pack(pady=(0,12))
        def paint(items):
            for child in rows.winfo_children():
                child.destroy()
            for i,title in enumerate(["市场物品","市场起价","在售数量",""]):
                label(rows,title).grid(row=0,column=i,padx=12,pady=6,sticky="w")
            for i,(name,price,count,url) in enumerate(items,1):
                label(rows,name,14,"white",wraplength=286,justify="left").grid(row=i,column=0,padx=12,sticky="w")
                label(rows,price,14,GREEN,True).grid(row=i,column=1,padx=12,sticky="w")
                label(rows,count).grid(row=i,column=2,padx=12,sticky="w")
                button(rows,"查看详情 ↗",lambda path=url:webbrowser.open(path)).grid(row=i,column=3,padx=12,pady=5)
        def search(*_):
            if self.future and not self.future.done():
                status.configure(text="上一次查询仍在进行")
                return
            q=query.get().strip()
            paint([])
            status.configure(text="正在查询 Steam 市场…")
            go.configure(state="disabled")
            query.configure(state="disabled")
            future=self.future=self.network.submit(self.market.search,q)
            def done():
                if not future.done():
                    w.after(100,done)
                    return
                query.configure(state="normal")
                go.configure(state="normal")
                try:
                    items,stamp=future.result()
                    paint(items)
                    status.configure(text=(f"显示 {len(items)} 条" if items else "未找到物品，请尝试英文名或清空关键词")+"    ·    "+stamp)
                except Exception as exc:
                    status.configure(text=str(exc)[:90])
            done()
        go=button(bar,"查询",search)
        go.pack(side="left",padx=10)
        button(bar,"官方市场 ↗",lambda:webbrowser.open(link(query.get().strip()))).pack(side="left")
        query.bind("<Return>",search)
        paint([])
