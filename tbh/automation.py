"""One observation -> at most one action. No direct access to Windows."""
from dataclasses import dataclass
import cv2 as cv
import numpy as np
import time
from .vision import template, best, material_changed, FILL_TYPES, BAG_ONLY, BAG_STORE
from .scheduler import Round
from . import sanctuary
from .plague import read_map, chapter, farm_target, pollution


@dataclass(frozen=True)
class Settings:
    store: bool = True
    gear: bool = False
    jewels: bool = False
    boss: bool = False
    smart: bool = False
    quiet: bool = False
    interval: int = 10
    materials: bool = False
    reliquaries: bool = False
    relics: bool = False
    plague: bool = False
    use_warehouse: bool = False
    sanctuary: bool = False
    plague_threshold: int = -1

    @property
    def source(self):
        return BAG_STORE if self.use_warehouse else BAG_ONLY

    @property
    def fill_types(self):
        return [name for key,name,_,_ in FILL_TYPES if getattr(self,key)]


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    point: tuple
    right: bool = False
    data: object = None


class View:
    def __init__(self, frame, items, scale=1):
        self.items = items
        self.raw = frame
        self.scale = scale
        self.g = frame if frame.ndim==2 else cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
        if scale != 1:
            self.g = cv.resize(self.g,None,fx=1/scale,fy=1/scale)
        self.origin = None
        panel = self.find("panel","魔方")
        if panel:
            x,y = self.xy(panel)
            self.origin = (x-255,y-26)

    def find(self, kind, name=None):
        return next((i for i in self.items if i.kind==kind and
                     (name is None or i.label==name)),None)

    def value(self,kind):
        item=self.find(kind)
        return item.value if item else None

    def xy(self,item):
        return tuple(round(n/self.scale) for n in item.box[:2])

    def action(self,key,label,item,**options):
        x,y,w,h=item.box
        return Action(key,label,(x+w//2,y+h//2),**options)

    def area(self,x,y,w,h):
        a,b=self.origin
        if a+x<0 or b+y<0:
            return np.empty((0,0),np.uint8)
        return self.g[b+y:b+y+h,a+x:a+x+w]

    def cube_action(self,key,label,x,y,data=None):
        a,b=self.origin
        return Action(key,label,(round((a+x)*self.scale),round((b+y)*self.scale)),data=data)

    def fusion_mode(self):
        return self.origin and best(self.area(143,106,135,63),
                                    template("魔方-装备空槽")[118:152,165:248])[0]>.86

    def filter_mark(self):
        a=self.area(407,116,133,42)
        return cv.resize(a,(48,16)) if a.size else None

    def materials(self):
        tab=self.find("storage","材料页")
        if tab:
            x,y=self.xy(tab)
            grid=self.g[y+218:y+602,x+152:x+552]
            if grid.shape==(384,400):
                return grid.copy()

    def option(self,desired):
        # Use two stable labels as anchors, then verify the requested icon
        # AND its full label. 圣物 and 圣物匣 must never match by prefix.
        menu=template("魔方-自动填充类型")
        area=self.area(66,622,313,273)
        s1,(x,y)=best(area,menu[88:119,127:190])
        s2,(u,v)=best(area,menu[192:223,127:190])
        if min(s1,s2)<.77 or abs(x-u)>9 or abs(v-y-104)>8:
            return None
        for _,name,cx,cy in FILL_TYPES:
            if name!=desired:
                continue
            left,top=x-127+cx-17,y+cy-103
            if left<0 or top<0:
                return None
            target=menu[cy-15:cy+16,cx-17:201]
            score,(tx,ty)=best(area,target)
            if score<.78 or abs(tx-left)>6 or abs(ty-top)>6:
                return None
            icon=menu[cy-15:cy+16,cx-17:cx+17]
            if best(area[ty:ty+31,tx:tx+34],icon)[0]<.75:
                return None
            return self.cube_action("select","选择"+name,66+tx+50,622+ty+15,name)
        return None

    def region(self):
        a=self.area(197,271,232,232)
        return cv.resize(a,(96,96)) if a.shape==(232,232) else None

    def center_only(self):
        return [i.value for i in self.items if i.kind=="cell"]==[0,0,0,0,1,0,0,0,0]

    def back(self,typ,label):
        t=template("魔方-成品回包")[457:497,144:183]
        score,(x,y)=best(self.area(125,430,74,90),t)
        if score>=.87 and abs(x-23)<=5 and abs(y-32)<=5:
            return self.cube_action("back",label,125+x+19,430+y+20,typ)

    def has_keys(self):
        self.keys_empty=False
        # Match the battle strip's 3-10 marker, cost, slash and white numerator.
        toggle=self.find("toggle")
        if not toggle or not toggle.value:
            return False
        x,y=self.xy(toggle)
        roi=self.g[max(0,y-135):y+150,max(0,x-800):max(0,x-450)]
        ref=template("战斗区首领钥匙")
        score,(a,b)=best(roi,ref[31:50,46:87])
        if a<46 or b<31:
            return False
        if score<.91:
            # Combat effects change the translucent background behind "3-10".
            # Require near-identical bright glyphs and a clear inline cost below.
            actual=roi[b:b+19,a:a+41]>205
            expected=ref[31:50,46:87]>205
            if score<.78 or (actual & expected).sum()<.90*(actual | expected).sum():
                return False
        patch=roi[b-31:b+119,a-46:a+84]
        if patch.shape!=ref.shape:
            return False
        # With fewer than 100 keys the cost stays on the same line.
        # Anchor on /1 and inspect the numerator only, never the cost.
        inline,(dx,dy)=best(patch[115:139,66:101],template("key-cost-inline"))
        if score<.91 and inline<.94:
            return False
        if inline>=.84:
            end,top=66+dx,115+dy
            row=patch[top:top+16]
            if dx<=8 and best(row[:,end-11:end+2],template("钥匙数字零"))[0]>=.68:
                self.keys_empty=True
                return False
            for right in (end,end-9):
                digit=row[1:15,right-9:right]
                if not 12<=int((digit>185).sum())<=68:
                    return False
                if best(row[:,right-11:right+2],template("钥匙数字零"))[0]<.68:
                    return True
            return False
        if best(patch[128:149,57:89],ref[131:145,70:80])[0]<.87:
            return False
        score,(u,v)=best(patch[107:126,72:104],ref[110:122,85:94])
        if score<.82:
            return False
        digits=patch[107+v:119+v,72+u-9:72+u]
        if not 10<=int((digits>185).sum())<=68:
            return False
        if u>=7:
            left=patch[107+v:119+v,72+u-18:72+u-9]
            return 10<=int((left>185).sum())<=68
        # Single remaining digit. Reject a white zero as well as red/blank.
        region=patch[106+v:121+v,72+u-12:72+u+1]
        return best(region,template("钥匙数字零"))[0]<.68

    def stage(self):
        panel=self.find("panel","传送门")
        if not panel:
            return None
        x,y=self.xy(panel)
        x-=227
        y-=12
        if x+175<0 or y<0:
            return None
        # A cropped portal screenshot may omit the left frame.
        area=self.g[y:y+750,x+175:x+490]
        ref=template("传送门-折磨-第3章")
        if best(area[90:241,:285],ref[98:232,185:446])[0]<.90:
            return None
        nodes=area[365:540,99:276]
        score,(mx,my)=best(nodes,ref[386:516,300:426])
        if score>.87:
            # The chapter tabs stay fixed while the level markers move.
            return "farm",x,y,(x+274+mx+9,y+365+my+21)
        if (best(nodes,template("首领战地图")[5:145,21:150])[0]>.87 or
                best(nodes,template("首领战返回悬停"))[0]>.88):
            return "boss",x,y
        # 3-7 and 3-6 move up together when the top of the map is hidden.
        # Either marker may be obscured by hover or the chapter banner.
        markers=[]
        for cx,cy in ((251,652),(315,700),(312,602)):
            tile=ref[cy-20:cy+21,cx-21:cx+96]
            score,(dx,dy)=best(area[345:745,13:260],tile)
            if score>.90 and abs(188+dx+21-cx)<=6 and 365+dy<cy-5:
                markers.append((x+188+dx+21,y+365+dy,cy))
        if markers:
            _,py,cy=markers[0]
            return "scroll",markers,py-y-cy

    def scroll_map(self,stage,attempt=1,target="3-9"):
        markers=stage[1]
        x,y,_=markers[(attempt-1)%len(markers)]
        ticks=max(1,min(4,(-stage[2]+59)//60))
        return Action("scroll",f"向上滚动 {ticks} 格查找 {target}（{attempt}/6）",
                      (round(x*self.scale),round(y*self.scale)),data=ticks)

    def enter_boss(self,stage):
        x,y=stage[3]
        return Action("boss","进入折磨 3-10",(round(x*self.scale),round(y*self.scale)))

    def ready(self):
        button=self.find("cube")
        return (button and button.value==9 and "蓝色" in button.label
                and best(self.area(381,548,167,70),
                         template("魔方-装备自动填充后")[560:602,402:525])[0]>.83)


def similar(a,b):
    return a is not None and b is not None and np.mean(cv.absdiff(a,b))<5


class Engine:
    def __init__(self,settings=Settings(),manual=False,boxes_only=False,*,once=False):
        self.settings=settings
        self.once=once
        self.boxes_only=boxes_only
        self.state="observe"
        self.pending=None
        self.waits=0
        self.halted=False
        self.message="等待游戏画面"
        self.need_clean=True
        self.batch=Round()
        self.missing=0
        self.grid_waits=0
        self.reopening=False
        self.reopen_waits=0
        self.manual=manual
        self.stored=False
        self.groups=0
        self.sanctuary_active=settings.sanctuary and not (manual or once or boxes_only)
        self.sanctuary_phase="ready"
        self.key_scrolls=0
        self.sanctuary_since=0.
        self.sanctuary_box_at=None
        self.types=[] if self.sanctuary_active else settings.fill_types
        self.blocked=False
        self.need_store=manual and settings.store
        self.index=0
        self.mark=None
        self.loaded=None
        self.result=None
        self.exhausted=False
        self.resume_boxes=False
        self.last_box=None
        self.dropdown=None
        self.wake_at=0.0
        self.rounds=0
        self.boss_active=False
        self.key_checks=0
        self.map_scrolls=0
        self.entry_failed=False
        self.saw_open=False
        self.opened=self.deposits=self.fused=0
        self.stored_at_open=0
        self.estimated=self.orange_opens=self.returned=self.boss_entries=0
        self.recoveries=self.plague_done=0
        for key, *_ in FILL_TYPES:
            setattr(self,key+"_groups",0)
        self.map_target="3-9"
        self.plague_phase="idle"
        self.plague_sent_at=0
        self.plague_waits=self.inactive_reads=0
        self.plague_note=""
        self.plague_cleared=False
        self.next_probe=0.
        self.key_probe=True
        self.store_before=None
        self.store_changes=0
        self.skipped=set()
        self.retry_at={}
        self.unclear=0
        self.warning=None
        self.clock=0.
        self.loot_guard=""
        self.map_retry_at=0.

    def guard_loot(self,reason):
        """After normal retries, retire the failed operation, never replay it."""
        if self.manual or self.once or self.boxes_only or reason in ("F8 已停止","游戏窗口已更换"):
            return False
        key=self.pending.key if self.pending else None
        map_failure=(not self.sanctuary_active and self.state in ("observe","rest") and not self.loot_guard
                     and not self.reopening and not self.dropdown and not self.blocked
                     and not self.resume_boxes and (self.settings.boss or self.settings.plague)
                     and key in (None,"传送门","plague_tab","chapter","farm","scroll","focus_map","boss")
                     and "魔方" not in reason)
        self.loot_guard="map" if map_failure else "only"
        self.map_retry_at=self.clock+self.settings.interval*60
        self.pending=None
        self.waits=self.grid_waits=0
        self.reopening=self.halted=self.boss_active=False
        self.warning=None
        self.state="observe"
        self.message="持续开箱 · "+reason
        return True

    def watch_boxes(self,v):
        if not v.value("toggle") or v.find("animation"):
            return self.wait("持续开箱 · 等待战斗区清晰可见")
        if v.find("full"):
            return self.wait("背包已满 · 腾出空间后自动继续开箱")
        targets=[i for i in v.items if i.kind=="chest" and i.value and i.score>=.87
                 and i.label[0] not in self.skipped]
        if targets:
            return self.open_box(max(targets,key=lambda i:i.value))
        return self.wait("持续开箱 · 等待宝箱掉落")

    def skip(self,task,reason):
        self.skipped.add(task)
        self.pending=None
        self.waits=0
        if task in ("蓝","浅","橙","瘟","资"):
            self.retry_at[task]=self.clock+15
        self.warning=reason+(" · 暂缓 15 秒" if task in self.retry_at else " · 本轮跳过")
        self.wait(self.warning)
        if task=="仓库":
            self.need_store=False
            self.store_before=None
        elif task=="魔方":
            self.finish()
            if self.manual:
                self.halt(self.warning)
        if self.manual and not self.halted and not self.types:
            self.halt(self.warning)

    def missing_view(self,reason):
        self.halt(reason)

    def halt(self,reason):
        self.halted=True
        self.message=reason

    def wait(self,reason):
        self.message=reason

    def sent(self,act,view):
        if act.key in ("key_tab","key_scroll","sanctuary_enter"):
            if act.key=="key_scroll":
                self.key_scrolls+=1
            elif act.key=="sanctuary_enter":
                self.sanctuary_phase="battle"
                self.sanctuary_box_at=None
                self.key_scrolls=0
            else:
                self.key_scrolls=0
            self.sanctuary_since=self.clock
            return self.wait(act.label)
        if act.key=="plague_enter":
            self.plague_phase="entering"
            self.plague_sent_at=self.clock
            self.message="已点击瘟疫之地，等待战斗确认"
            return
        if act.key=="reopen":
            self.reopening=True
            self.message="等待魔方重新打开"
            return
        self.saw_open=False
        self.pending=act
        self.waits=0
        self.message="等待反馈 · "+act.label
        if act.key=="scroll":
            self.map_scrolls+=1
            self.previous_stage=view.stage()
        if act.key=="store":
            self.deposits+=1
            self.store_before=view.materials()
        if act.key in ("fill","back","source"):
            self.mark=view.filter_mark()
        if act.key=="merge":
            self.loaded=view.region()

    def finish(self):
        self.batch.finish_cleanup(self.blocked)
        self.stored=False
        self.groups=self.index=0
        self.need_clean=False
        self.resume_boxes=self.blocked
        self.need_store=False
        self.state="observe"
        self.mark=None
        self.loaded=None
        self.result=None
        self.blocked=False
        if self.manual:
            self.halt("本轮整理结束")

    def next_type(self):
        self.index+=1
        self.state="clean"
        self.result=self.loaded=self.mark=None
        self.exhausted=False
        if self.index>=len(self.types):
            self.finish()

    def verified(self,v):
        a=self.pending
        key=a.key
        if key=="dungeon_tab":
            found=sanctuary.portal(v)
            return bool(found and found[0] in ("node","hover"))
        if key=="plague_tab":
            if read_map(v):
                self.plague_phase="check"
                return True
            return False
        if key=="chapter":
            if not chapter(v):
                return False
            self.plague_phase="return" if a.data=="cleared" else "done"
            self.plague_cleared=a.data=="cleared"
            self.plague_waits=0
            return True
        if key=="farm":
            stage=v.stage()
            return bool(stage and stage[0]=="farm")
        if key in ("focus_map","scroll"):
            stage=v.stage()
            if stage is None and self.plague_phase=="return" and self.plague_cleared:
                origin=chapter(v)
                return bool(origin and farm_target(v,origin))
            return stage is not None and (key=="focus_map" or stage[0]!="scroll" or stage[2]-self.previous_stage[2]>10)
        if key=="expand":
            return v.find("panel") or v.find("entry")
        if key in ("仓库","魔方","传送门"):
            return v.find("panel",key)
        if key=="tab":
            return v.find("storage","材料页")
        if key=="store":
            if not v.find("storage","材料页"):
                return False
            changed=material_changed(self.store_before,v.materials())
            if self.sanctuary_active and not changed and self.waits<2:
                return False
            self.stored=True
            self.batch.stored=True
            self.stored_at_open=self.opened
            self.need_store=False
            if changed:
                self.store_changes+=1
                self.store_feedback="材料堆叠数字已变化"
            else:
                self.store_feedback="未见材料数量变化，转移结果未知"
            self.store_before=None
            if self.sanctuary_active and self.sanctuary_phase=="store":
                self.sanctuary_phase="ready"
                self.sanctuary_box_at=None
                self.stored=False
                self.rounds+=1
            return True
        if key=="source":
            return (v.fusion_mode() and v.value("cube")==0 and
                    v.value("source")==self.settings.source and similar(self.mark,v.filter_mark()))
        if key=="menu":
            if v.origin and v.option(a.data):
                self.dropdown=a.data
                return True
            return False
        if key=="select":
            if v.origin and v.value("type")==a.data and not v.option(a.data):
                self.dropdown=None
                return True
            return False
        if key=="open":
            if v.find("full"):
                if self.loot_guard=="only":
                    self.message="背包已满 · 腾出空间后自动继续开箱"
                    return True
                if self.boxes_only:
                    self.halt("背包已满，单独开箱结束")
                    return True
                self.need_clean=True
                if self.resume_boxes:
                    self.halt("整理后仍无法开箱，请检查背包空间")
                else:
                    self.blocked=True
                    self.need_store=self.settings.store
                    self.state="clean"
                return True
            if v.find("animation"):
                return False
            name,old=a.data
            if name=="满" and not self.saw_open:
                if not v.value("toggle"):
                    return False
            box=next((i for i in v.items if i.kind=="chest" and i.label.startswith(name)),None)
            # Animation alone does not confirm a right-click collected loot.
            if box and (box.value is None or box.value>=old):
                return False
            if self.sanctuary_active and name=="资" and box is not None and box.value:
                return False
            if not box and (not v.value("toggle") or (not self.saw_open and self.waits<1)):
                return False
            self.batch.collect(old,self.boss_active or name=="橙")
            self.need_clean=self.batch.cleanup_due()
            self.opened+=1
            self.orange_opens+=int(name=="橙")
            self.estimated+=max(0,old-(box.value if box else 0))
            self.resume_boxes=False
            self.last_box=name
            if self.sanctuary_active and not self.loot_guard:
                self.sanctuary_phase="store"
                self.sanctuary_box_at=None
            return True
        # Clearing pre-existing items is not a merge or a product claim.
        # Re-evaluate the current source and fill type only after all slots empty.
        if key=="back" and self.state=="clean":
            if not v.fusion_mode() or v.value("cube")!=0:
                return False
            if not similar(self.mark,v.filter_mark()):
                return self.halt("退回物品后等级过滤发生变化，未填充")
            self.mark=None
            return True
        if not (v.fusion_mode() and v.value("source")==self.settings.source and
                v.value("type")==a.data and similar(self.mark,v.filter_mark())):
            return self.halt("合成条件发生变化，已停止")
        if key=="back":
            if v.value("cube")!=0:
                return False
            if self.state=="return":
                self.returned+=1
                for category,label,*_ in FILL_TYPES:
                    if label==a.data:
                        attr=category+"_groups"
                        setattr(self,attr,getattr(self,attr)+1)
            if self.exhausted:
                self.next_type()
            else:
                self.result=self.loaded=None
                self.state="clean"
            return True
        if key=="fill":
            if not v.value("cube"):
                if self.waits>=3 and v.value("cube")==0:
                    self.next_type()
                    return True
                return False
            if v.value("cube")<9 and self.waits<2:
                return False
            self.loaded=v.region()
            self.result=None
            self.state="filled"
            return True
        if key=="merge":
            if not v.center_only():
                return False
            self.fused+=1
            self.groups+=1
            self.result=v.region()
            self.result_changes=0
            self.loaded=None
            self.state="return"
            return True
        return False

    def rest(self,now,reason=""):
        self.rounds+=1
        self.state="rest"
        self.wake_at=now+self.settings.interval*60
        self.next_probe=now+5
        self.key_probe=not reason or "钥匙已耗尽" in reason
        self.wait(f"第 {self.rounds} 回合结束 · {reason}{self.settings.interval} 分钟后继续")

    def run_sanctuary(self,v,now):
        def action(key,label,point):
            return Action(key,label,tuple(round(n*v.scale) for n in point))

        phase=self.sanctuary_phase
        if phase=="store" or v.find("full"):
            if "仓库" in self.skipped:
                return self.halt("存材料未确认，暂停资源圣所入场")
            if phase!="store":
                if now<self.sanctuary_since+5:
                    return self.wait("背包已满，等待材料入库")
                self.sanctuary_since=now
            return self.deposit(v)
        if not v.value("toggle") or v.find("animation"):
            self.sanctuary_box_at=None
            return self.wait("资源圣所 · 等待战斗区清晰可见")
        box=next((i for i in v.items if i.kind=="chest" and i.label.startswith("资源宝箱")),None)
        if box:
            if self.sanctuary_box_at is None:
                self.sanctuary_box_at=now
            if now-self.sanctuary_box_at<5:
                return self.wait("资源圣所 · 战后等待 5 秒再开箱")
            if not box.value or box.score<.87 or "资" in self.skipped:
                return self.wait("复核资源宝箱，暂不进入下一场")
            return self.open_box(box)
        self.sanctuary_box_at=None
        if phase=="battle":
            return self.wait("资源圣所 · 等待战斗结束和资源宝箱，不重复入场")
        check,target=sanctuary.warehouse(v)
        if check=="open":
            return self.enter(v,"仓库")
        if check in ("bag","souls","scroll"):
            if now-self.sanctuary_since<1 and self.sanctuary_since:
                return self.wait("等待仓库画面稳定")
            if check=="scroll":
                if self.key_scrolls>=5:
                    return self.wait("未找到天界钥匙，请检查仓库列表")
                return action("key_scroll","下滚查找天界钥匙",target)
            return action("key_tab","选择仓库背包" if check=="bag" else "打开灵魂石页",target)
        if check!="available":
            return self.wait("资源圣所 · 天界第二格未见钥匙数量" if check=="empty"
                             else "资源圣所 · 仓库钥匙未确认，暂停入场")
        if not v.find("panel","传送门"):
            return self.enter(v,"传送门")
        found=sanctuary.portal(v)
        if not found:
            return self.wait("等待确认地下城和资源圣所入口")
        kind,point=found
        if kind=="tab":
            return action("dungeon_tab","打开紫色地下城标签",point)
        return action("sanctuary_enter","进入右侧资源圣所",point)


    def check_plague(self,v,now):
        def click(key,label,point,data=None):
            return Action(key,label,tuple(round(n*v.scale) for n in point),data=data)

        if not v.find("panel","传送门"):
            if v.origin and v.value("cube")!=0:
                return self.halt("魔方非空，未切换瘟疫地图")
            if v.find("entry","传送门入口"):
                return self.enter(v,"传送门")
            return self.wait_plague("等待传送门入口")
        stage=v.stage()
        if self.plague_phase in ("idle","check") and not (stage and stage[0]=="boss"):
            origin=chapter(v)
            if origin:
                x,y=origin
                ref=template("传送门-折磨-第3章")
                score,(dx,dy)=best(v.g[y+170:y+230,x+395:x+510],ref[179:222,403:500])
                if score<.88:
                    return self.rest(now,"未确认瘟疫标签 · ")
                return click("plague_tab","打开瘟疫之地",(x+395+dx+48,y+170+dy+21))
        if stage and stage[0]=="scroll" and self.plague_phase in ("return","active","entering"):
            if self.map_scrolls>=6:
                return self.halt("未能定位 3-9")
            self.map_target="3-9"
            return v.scroll_map(stage,self.map_scrolls+1,self.map_target)
        if stage and stage[0]=="boss":
            if self.plague_phase=="idle" and self.settings.boss:
                return self.check_boss(v,now)
            return self.halt("当前仍在 3-10，未切换瘟疫之地")
        if stage and stage[0]=="farm":
            if self.plague_phase in ("return","active","entering"):
                if self.plague_cleared or self.plague_phase=="active":
                    self.plague_done+=1
                self.plague_phase="done"
                self.map_scrolls=0
                return self.wait("已确认返回 3-9"+(" · "+self.plague_note if self.plague_note else ""))
        info=read_map(v)
        if self.plague_phase=="return":
            origin=chapter(v)
            if origin:
                target=farm_target(v,origin)
                if target and self.plague_cleared:
                    return click("farm","瘟疫结束，返回 3-9",target)
            return self.wait_plague("等待确认 3-9 或可返回的关卡")
        if not info:
            self.inactive_reads=0
            return self.wait_plague("等待确认瘟疫地图")
        if info.flag:
            self.plague_phase="active"
            self.inactive_reads=self.plague_waits=0
            return self.wait("瘟疫之地战斗中 · 等待战斗结束")
        if self.plague_phase=="active":
            if not info.node:
                self.inactive_reads=0
                return self.wait_plague("等待确认瘟疫战斗标记")
            self.inactive_reads+=1
            if self.inactive_reads<2:
                return self.wait("复核瘟疫战斗是否结束")
            self.plague_note="瘟疫战斗已结束"
            return self.chapter_tab(v,info,"瘟疫结束，核对 3-9","cleared")
        if self.plague_phase=="entering":
            if now-self.plague_sent_at<60:
                return self.wait("等待瘟疫战斗标记，不重复入场")
            self.plague_note="未确认进入瘟疫之地，本轮跳过"
        elif not info.intensity20:
            self.plague_note="未确认瘟疫强度 20，本轮跳过"
        elif info.node:
            limit=self.settings.plague_threshold
            value=pollution(v,info) if limit>=0 else None
            if limit<0 or (value is not None and value>limit):
                label="进入折磨瘟疫之地" if limit<0 else f"污染度 {value} > {limit}，进入瘟疫之地"
                return click("plague_enter",label,(info.x+316,info.y+536))
            self.plague_note=("污染度读数不清，本轮跳过" if value is None
                              else f"污染度 {value} 未高于 {limit}，本轮跳过")
        else:
            self.plague_note="未确认瘟疫入口，本轮跳过"
        if not self.settings.boss:
            self.plague_phase="done"
            return self.rest(now,self.plague_note+" · ")
        return self.chapter_tab(v,info,self.plague_note,"skip")

    def chapter_tab(self,v,info,label,reason):
        x,y=info.x,info.y
        ref=template("瘟疫之地-折磨-强度20")
        if best(v.g[y+171:y+232,x+265:x+397],ref[179:221,274:390])[0]<.88:
            return self.halt("第三章标签未确认，未点击")
        return Action("chapter",label, (round((x+331)*v.scale),round((y+202)*v.scale)),data=reason)

    def wait_plague(self,message):
        self.plague_waits+=1
        if self.plague_waits>=20:
            return self.halt(message+" · 识别超时")
        return self.wait(message)

    def check_boss(self,v,now):
        if not self.settings.boss:
            self.boss_active=False
            return self.rest(now,"首领连刷已关闭 · ")
        if not v.find("panel","传送门"):
            if v.origin and v.value("cube")!=0:
                return self.rest(now,"魔方非空 · ")
            if v.find("entry","传送门入口"):
                return self.enter(v,"传送门")
            return self.rest(now,"未找到传送门 · ")
        stage=v.stage()
        if not stage:
            if self.boss_active:
                return self.wait("等待 3-10 地图可见")
            return self.rest(now,"未确认折磨第三章 · ")
        if stage[0]=="scroll":
            if self.map_scrolls>=6:
                return self.halt("向上滚动后仍未确认 3-10")
            self.map_target="3-10"
            return v.scroll_map(stage,self.map_scrolls+1,self.map_target)
        self.map_scrolls=0
        if stage[0]=="boss":
            self.boss_active=True
            self.key_checks=0
            return self.wait("3-10 连刷中 · 优先领取橙色宝箱")
        self.boss_active=False
        if v.has_keys() and not self.entry_failed:
            self.key_checks=0
            return v.enter_boss(stage)
        self.key_checks+=1
        if self.key_checks<3 and not self.entry_failed:
            return self.wait("3-9 · 复查钥匙数量")
        reason=("未确认进入 3-10" if self.entry_failed else
                "钥匙已耗尽" if getattr(v,"keys_empty",False) else "未确认可用钥匙")
        return self.rest(now,reason+" · ")

    def step(self,v,now=None):
        self.warning=None
        if self.halted:
            return
        if now is None:
            now=time.monotonic()
        self.clock=now
        for name,deadline in list(self.retry_at.items()):
            if now>=deadline:
                self.skipped.discard(name)
                del self.retry_at[name]
        # Preserve the original pending action, never replay a merge after focus loss.
        if self.reopening:
            if not v.origin:
                self.reopen_waits+=1
                if self.reopen_waits>=6:
                    return self.halt("未能重新打开魔方，保留当前物品")
                return self.wait("等待魔方重新打开")
            self.reopening=False
            self.recoveries+=1
            self.reopen_waits=0
        if not v.origin and (self.state in ("filled","return") or
                             (self.pending and self.pending.key in ("fill","merge","back"))):
            entry=v.find("entry","魔方入口")
            if entry:
                return v.action("reopen","重新打开魔方并核对原操作",entry)
            return self.missing_view("魔方面板丢失，找不到入口")
        if (v.origin and v.value("cube") is None and not self.dropdown
                and ((self.pending and self.pending.key in ("fill","merge","back"))
                     or (not self.pending and self.state in ("clean","filled","return")
                         and not self.need_store and self.index<len(self.types)))):
            self.grid_waits+=1
            label=v.find("cube")
            detail=label.label if label else "自动填充区域被遮挡"
            if self.grid_waits>=8:
                if not self.pending and self.state=="clean" and self.mark is None and not self.manual:
                    self.grid_waits=0
                    return self.skip("魔方","魔方识别超时 · "+detail)
                return self.halt("魔方识别超时 · "+detail)
            return self.wait(f"等待魔方画面稳定 · {detail} ({self.grid_waits}/8)")
        self.grid_waits=0
        if self.pending and self.pending.key=="boss":
            stage=v.stage()
            if stage and stage[0]=="boss":
                self.boss_active=True
                self.boss_entries+=1
                self.pending=None
                self.waits=0
            else:
                self.waits+=1
                if self.waits<10:
                    return self.wait("等待进入 3-10")
                self.entry_failed=True
                self.pending=None
                return self.wait("未确认进入 3-10，本轮不重复点击")
        if self.pending:
            if not self.verified(v):
                if self.halted:
                    return
                self.waits+=1
                if self.waits >= (10 if self.pending.key=="merge" else 4):
                    key=self.pending.key
                    if key=="back" and self.state=="clean":
                        return self.halt("未确认魔方已清空，请检查背包空间和九宫格")
                    if key=="open" and self.pending.data[0]!="满" and v.value("toggle"):
                        return self.skip(self.pending.data[0],self.pending.label+"结果未确认")
                    if key in ("仓库","tab","store"):
                        return self.skip("仓库",self.pending.label+"结果未确认")
                    if key=="魔方":
                        return self.skip("魔方","魔方未打开")
                    if key=="scroll":
                        # A stationary map is safe to retry only after locating a marker
                        # again. The session rechecks this same decision before input.
                        stage=v.stage()
                        if stage and stage[0]=="scroll":
                            if self.map_scrolls>=6:
                                return self.halt(f"已上滚 6 次，地图仍未显示 {self.map_target}，请检查传送门")
                            self.pending=None
                            self.waits=0
                            if self.map_scrolls in (1,3):
                                # Restore wheel focus on blank parchment, away from level buttons.
                                x,y=v.xy(v.find("panel","传送门"))
                                return Action("focus_map","滚动未生效，聚焦地图空白处",
                                              (round((x-74)*v.scale),round((y+530)*v.scale)))
                            return v.scroll_map(stage,self.map_scrolls+1,self.map_target)
                    if (key in ("传送门","scroll") and not self.boss_active
                            and self.plague_phase in ("idle","done")):
                        self.pending=None
                        return self.rest(now,"未确认"+("地图移动" if key=="scroll" else "传送门打开")+" · ")
                    return self.halt("未确认操作结果 · "+self.pending.label+"，不会重复点击")
                return self.wait("等待反馈 · "+self.pending.label)
            if self.pending.key=="focus_map":
                self.pending=None
                stage=v.stage()
                if stage and stage[0]=="scroll":
                    return v.scroll_map(stage,self.map_scrolls+1,self.map_target)
                return self.wait("已重新定位地图")
            done=self.store_feedback if self.pending.key=="store" else self.pending.label
            self.pending=None
            if self.halted:
                return
            return self.wait("已检查 · "+done)

        if self.state=="rest":
            if now<self.wake_at:
                return self.wait("回合结束 · 休息中")
            self.state="observe"
            self.need_clean=True
            self.batch=Round()
            self.skipped.clear()
            self.retry_at.clear()
            self.unclear=0
            self.key_checks=0
            self.map_scrolls=0
            self.entry_failed=False
            self.plague_phase="idle"
            self.plague_waits=self.inactive_reads=0
            self.plague_cleared=False
            self.plague_note=""
            self.resume_boxes=False
        if self.loot_guard=="only":
            if self.sanctuary_active:
                box=next((i for i in v.items if i.kind=="chest" and i.label.startswith("资源宝箱")),None)
                if box and self.sanctuary_box_at is None:
                    self.sanctuary_box_at=now
                if not box:
                    self.sanctuary_box_at=None
                elif now-self.sanctuary_box_at<5:
                    return self.wait("等待资源箱解锁")
            return self.watch_boxes(v)
        if self.loot_guard=="map" and self.state=="observe" and now>=self.map_retry_at:
            self.loot_guard=""
            self.plague_phase="idle"
            self.plague_waits=self.inactive_reads=self.map_scrolls=self.key_checks=0
            self.plague_cleared=False
            self.plague_note=""
            self.entry_failed=False
        if self.sanctuary_active:
            return self.run_sanctuary(v,now)
        if not self.loot_guard and self.settings.boss and not (self.manual or self.once):
            stage=v.stage()
            if stage and stage[0]!="scroll":
                self.boss_active=stage[0]=="boss"
            # Between groups the grid is empty. Collect new boss loot without
            # disturbing a loaded cube or interrupting a pending operation.
            if (self.state=="clean" and self.boss_active and not self.dropdown
                    and not self.need_store and not v.find("full") and not v.find("animation")
                    and v.value("cube")==0 and v.value("toggle")):
                orange=next((i for i in v.items if i.kind=="chest" and i.label.startswith("橙")
                             and "橙" not in self.skipped and i.value and i.score>=.87),None)
                if orange:
                    return self.open_box(orange)
        if self.state=="observe":
            if self.manual:
                self.state="clean"
            elif v.find("animation"):
                return self.wait("等待开箱动画结束")
            elif v.find("full"):
                if self.boxes_only:
                    return self.halt("背包已满，单独开箱结束")
                if self.resume_boxes:
                    if v.value("toggle"):
                        return v.action("open","整理后尝试右键全开",v.find("full"),right=True,data=("满",1))
                    return self.wait("等待战斗区可见")
                self.blocked=True
                self.need_store=self.settings.store
                self.state="clean"
            else:
                self.resume_boxes=False
                boxes=[i for i in v.items if i.kind=="chest" and i.label[0] not in self.skipped]
                targets=[i for i in boxes if i.value and i.score>=.87]
                if targets:
                    b=max(targets,key=lambda i:(self.settings.boss and not self.once and i.label.startswith("橙"),
                                                 i.value,i.label[0]!=self.last_box))
                    return self.open_box(b)
                if not v.value("toggle"):
                    return self.wait("等待战斗区和宝箱清晰可见")
                uncertain=[i for i in boxes if i.value!=0]
                if uncertain:
                    self.unclear+=1
                    if self.unclear<3:
                        return self.wait("复查宝箱数量")
                    self.unclear=0
                    return self.skip(uncertain[0].label[0],uncertain[0].label+"识别不清")
                self.unclear=0
                if self.boxes_only:
                    return self.halt("单独开箱结束"+(" · 部分宝箱跳过" if self.skipped else ""))
                fresh_loot=self.opened>self.stored_at_open
                can_store=self.settings.store and "仓库" not in self.skipped
                fighting=self.boss_active and self.plague_phase in ("idle","done")
                if fighting and not (fresh_loot and can_store):
                    return self.check_boss(v,now)
                self.need_store=can_store and (fresh_loot or (not self.batch.stored and
                    bool(v.find("panel","仓库") or v.find("entry","仓库入口")
                         or (not v.find("panel") and not v.find("entry") and (self.once or not (self.settings.boss or self.settings.plague))))))
                if self.need_store and (not self.need_clean or fighting):
                    self.state="deposit_only"
                elif self.need_store or (self.need_clean and self.types and "魔方" not in self.skipped):
                    self.state="clean"
                elif self.once:
                    self.rounds+=1
                    return self.halt("本轮整理结束"+(" · 部分任务跳过" if self.skipped else ""))
                elif self.loot_guard=="map":
                    return self.wait("持续开箱 · 等待下一轮重试地图")
                elif self.settings.plague and self.plague_phase!="done":
                    return self.check_plague(v,now)
                elif self.settings.boss:
                    return self.check_boss(v,now)
                else:
                    return self.rest(now,self.plague_note+" · " if self.plague_note else "")

        if not v.find("panel") and not v.find("entry"):
            toggle=v.find("toggle")
            if toggle and toggle.value:
                self.missing+=1
                if self.missing>=2:
                    return v.action("expand","展开菜单",toggle)
                return self.wait("复核菜单是否收起")
            return self.missing_view("找不到战斗区和菜单")
        self.missing=0
        if self.need_store and not self.stored and "仓库" not in self.skipped:
            return self.deposit(v)
        if self.state=="deposit_only":
            # Preserve the count toward nine items and any deferred boss cleanup.
            self.stored=False
            self.state="observe"
            return
        if self.index>=len(self.types) or "魔方" in self.skipped:
            if self.blocked and not self.stored:
                return self.halt("背包已满，未启用整理")
            return self.finish()
        if not v.origin:
            if self.state in ("filled","return"):
                return self.halt("填充后魔方面板丢失")
            return self.enter(v,"魔方")
        if not v.fusion_mode():
            return self.halt("请将魔方功能切换到合成")
        typ=self.types[self.index]
        if self.dropdown:
            return v.option(self.dropdown) or self.halt("类型菜单已变化")
        n=v.value("cube")
        if n is None:
            return self.halt("无法确认九宫格")
        if n and self.state=="clean":
            if self.mark is not None and not similar(self.mark,v.filter_mark()):
                return self.halt("等级过滤发生变化")
            return (v.back(v.value("type"),f"退回魔方已有的 {n} 件物品") or
                    self.halt("魔方内有物品，未识别到退回左箭头"))
        actual=v.value("source")
        expected=self.settings.source
        if actual not in (BAG_ONLY,BAG_STORE):
            return self.halt("未识别魔方来源按钮，未填充或合成")
        if actual!=expected:
            if self.state=="clean" and n==0 and self.mark is None:
                return v.action("source","切换为"+expected,v.find("source"),data=expected)
            return self.halt(f"当前来源为{actual}，目标为{expected}，未切换或合成")
        if self.state=="return":
            if not v.center_only():
                return self.halt("成品不再是中心单件，未点击回包")
            if v.value("type")!=typ:
                return self.halt("填充类型发生变化，未点击回包")
            if not similar(self.mark,v.filter_mark()):
                return self.halt("等级过滤发生变化，未点击回包")
            # The first center-only frame can still contain the fusion effect.
            # Only returning to the bag is allowed while checking the result.
            current=v.region()
            if current is None:
                return self.halt("成品区域不完整，未点击回包")
            if not similar(self.result,current):
                if self.result_changes>=6:
                    return self.halt("成品画面持续变化，未点击回包")
                self.result=current
                self.result_changes+=1
                return self.wait("等待合成特效结束，复核中心成品")
            return v.back(typ,"成品放回背包") or self.halt("找不到成品左箭头")
        if self.state=="filled":
            if (not similar(self.loaded,v.region()) or not similar(self.mark,v.filter_mark())
                    or v.value("type")!=typ):
                return self.halt("填充内容或过滤设置变化")
            if v.ready():
                return v.action("merge","合成"+typ,v.find("cube"),data=typ)
            if n==9:
                return self.halt("合成按钮未就绪")
            self.exhausted=True
            return v.back(typ,"不足 9 件，退回剩余物品") or self.halt("找不到退回左箭头")
        if v.value("type")!=typ:
            if not v.value("type"):
                return self.halt("未知填充类型")
            return v.cube_action("menu","展开类型菜单",324,583,typ)
        if self.mark is not None and not similar(self.mark,v.filter_mark()):
            return self.halt("等级过滤发生变化")
        self.state="clean"
        return v.cube_action("fill","自动填充"+typ,209,583,typ)

    def open_box(self,b):
        x,y,w,h=b.box
        return Action("open","全开"+b.label[:4],
                      (x+w//2,y+h//3),True,(b.label[0],b.value))

    def deposit(self,v):
        if not v.find("panel") and not v.find("entry"):
            toggle=v.find("toggle")
            if toggle and toggle.value:
                self.missing+=1
                if self.missing>=2:
                    return v.action("expand","展开菜单",toggle)
                return self.wait("复核菜单是否收起")
            return self.missing_view("未找到游戏面板和菜单")
        self.missing=0
        panel=v.find("panel","仓库")
        if not panel:
            return self.enter(v,"仓库")
        if not v.find("storage","材料页"):
            x,y=v.xy(panel)
            return Action("tab","选择材料页",(round((x-192)*v.scale),round((y+110)*v.scale)))
        button=v.find("storage","仓库 < 背包")
        if not button:
            return self.skip("仓库","存入按钮未确认")
        return v.action("store","存入背包材料",button)

    def enter(self,v,name):
        entry=v.find("entry",name+"入口")
        if not entry:
            if name in ("仓库","魔方"):
                return self.skip(name,"未找到"+name+"入口")
            return self.halt("未找到"+name+"入口")
        return v.action(name,"打开"+name,entry)
