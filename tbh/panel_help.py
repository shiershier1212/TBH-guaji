"""Inline help for the monitor. Help never invokes the associated control."""
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk


HELP = {
    "挂机方案": "选择方案只会加载设置，不会启动任务。修改选项不会覆盖原方案，可在方案管理中另存、导入或导出。窗口缩放独立保存。",
    "存入材料": "满包或每批宝箱开完后尝试存入材料。整理后又开了宝箱，会再存一次。勾选材料合成时先存再合。仅背包模式只合剩余材料，背包 + 仓库模式可能消耗刚存入的材料。",
    "物品来源": "默认仅背包。选择背包 + 仓库后，所有勾选类型都可能消耗仓库物品，合成不可撤销。设置随方案保存，也适用于单轮整理和合成快捷键。\n只在空槽时切换，保留等级过滤。来源不明时停止。",
    "魔方填充": "按装备、材料、饰品、圣物匣、圣物的顺序处理勾选项。先点左箭头退回已有物品，确认九格清空后按所选来源填充，保留等级过滤。每 9 件合成一次，成品回包后继续，不足 9 件退回余料。\n合成不可撤销，请先锁好珍贵物品。无法确认来源或类型时停止。",
    "回合间隔": "从一轮结束开始计时，默认 10 分钟。自定义可填 1～1440 分钟。间隔随方案保存。\n开启智能调度后，可能提前开始下一轮。",
    "智能调度": "休息时约每 5 秒检查一次。发现橙箱、普通宝箱达到 8 格，或满包且启用了整理时，可提前开始。\n开启首领连刷后也会检查钥匙和战斗状态。",
    "低打扰": "仅在游戏位于前台且键鼠连续空闲 30 秒后操作，不主动切换窗口。有新输入时让出鼠标。\n单轮整理和快捷键不等待空闲。",
    "资源圣所": "仅在开始挂机时生效。优先独立刷右侧资源圣所，保持当前阶段，每场检查仓库背包 → 灵魂石 → 天界第二格的钥匙。每场等资源箱出现约 5 秒，右键全开并存材料，再进入下一场。不合成、不切到其他副本。钥匙不足或无法确认时暂停入场。",
    "瘟疫之地": "每轮整理后，确认折磨难度、强度 20 和入口后，污染度高于设定值才挑战。填 0–499，留空不限。填 450 时，从 451 开始挑战，入场后不再判断污染度。\n战斗结束后核对 3-9，必要时主动返回。优先于 3-10。F8 只停止助手。",
    "3-10 首领连刷": "整理后检查关卡和钥匙，符合条件才进入 3-10。会消耗全部可用钥匙。\nF8 只停止助手，游戏可能仍在连刷。要保留钥匙请自行切回 3-9。",
    "开始挂机": "按当前方案循环开箱和整理。普通模式每轮开始会尝试恢复游戏窗口并操作鼠标，低打扰模式等待空闲。\n启用瘟疫之地会消耗污染度，3-10 连刷会用尽钥匙。按 F8 停止助手。",
    "立即整理一轮": "先右键全开，满包或清箱后按勾选项整理，再复查宝箱。完成即停，不进瘟疫之地或 3-10。\n会尝试切回游戏并操作鼠标，不等待空闲 30 秒。",
}


class PanelHelp:
    def __init__(self, root):
        self.root = root
        size = round(root.winfo_fpixels("12p"))
        ring = Image.new("RGBA", (size*3, size*3))
        ImageDraw.Draw(ring).ellipse((1, 1, size*3-2, size*3-2), outline="#aab1bf", width=3)
        self.ring = ImageTk.PhotoImage(ring.resize((size, size), Image.Resampling.LANCZOS), master=root)
        self.active = self.pending = None
        self.pinned = False
        self.popup = tk.Frame(root, bg="#2a2d36", highlightthickness=1,
                              highlightbackground="#636877")
        self.title = tk.Label(self.popup, font=("Microsoft YaHei UI", 11, "bold"),
                              bg="#2a2d36", fg="#ffbf56")
        self.title.grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
        tk.Button(self.popup, text="×", command=self.hide, bg="#2a2d36",
                  fg="#dedfe4", relief="flat", cursor="hand2").grid(row=0, column=1, padx=8)
        self.body = tk.Label(self.popup, justify="left", bg="#2a2d36", fg="#f4f3f0",
                             font=("Microsoft YaHei UI", 10))
        self.body.grid(row=1, column=0, columnspan=2, padx=12, pady=(6, 12))
        self.popup.columnconfigure(0, weight=1)
        root.bind("<Escape>", self.hide, add="+")
        root.bind("<Button-1>", self.outside, add="+")
        root.bind("<Unmap>", lambda e: self.hide() if e.widget is root else None, add="+")

    def icon(self, parent, name):
        icon = tk.Button(parent, text="?", font=("Segoe UI", 8, "bold"),
                         bg="#1b1d23", fg="#bdc4d1", activebackground="#343843",
                         activeforeground="#ffbf56", relief="flat", bd=0,
                         image=self.ring, compound="center", padx=4, pady=3, cursor="hand2", takefocus=True)
        icon.configure(command=lambda: self.toggle(icon, name))
        icon.bind("<Enter>", lambda e: self.hover(icon, name))
        icon.bind("<Leave>", lambda e: self.leave(icon))
        return icon

    def outside(self, event):
        if (self.active and event.widget is not self.active
                and not str(event.widget).startswith(str(self.popup))):
            self.hide()

    def hover(self, icon, name):
        if not self.pinned:
            self.hide()
            self.active = icon
            self.pending = self.root.after(350, self.show, icon, name)

    def leave(self, icon):
        if not self.pinned and self.active is icon:
            self.hide()

    def toggle(self, icon, name):
        close = self.active is icon and self.pinned
        self.hide()
        if not close:
            self.pinned = True
            self.show(icon, name)

    def show(self, icon, name):
        self.pending = None
        self.active = icon
        icon.configure(fg="#ffbf56")
        self.title.configure(text=name)
        self.body.configure(text=HELP[name], wraplength=int(self.root.winfo_fpixels("3.4i")))
        self.popup.update_idletasks()
        x = icon.winfo_rootx() - self.root.winfo_rootx()
        y = icon.winfo_rooty() - self.root.winfo_rooty()
        h = self.popup.winfo_reqheight()
        top = y-h-20 if y > h+24 else y+icon.winfo_height()+20
        left = min(x-90, self.root.winfo_width()-self.popup.winfo_reqwidth()-12)
        self.popup.place(x=max(8, left), y=top)
        self.popup.lift()

    def hide(self, event=None):
        if self.pending:
            self.root.after_cancel(self.pending)
        if self.active:
            self.active.configure(fg="#bdc4d1")
        self.active = self.pending = None
        self.pinned = False
        self.popup.place_forget()
