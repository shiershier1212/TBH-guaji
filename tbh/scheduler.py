"""Round policy. Item counts are estimates, never authorization to merge."""
from dataclasses import dataclass


def wake_reason(view, settings, key_probe=True, blocked=()):
    """Rest probes only request a fresh round. No click is authorized here."""
    if not view.value("toggle") or view.find("animation"):
        return ""
    if view.find("full") and (settings.store or settings.fill_types):
        return "背包已满"
    for item in view.items:
        if item.kind!="chest" or item.score<.87 or not item.value or item.label[:1] in blocked:
            continue
        if item.label.startswith("橙"):
            return "首领宝箱待领"
        if item.value>=8:
            return "普通宝箱接近满格"
    if settings.boss:
        stage=view.stage()
        if stage and stage[0]=="boss":
            return "检测到 3-10 战斗"
        if key_probe and view.has_keys():
            return "检测到可用钥匙"
    return ""


@dataclass
class Round:
    stored: bool = False
    cleaned: bool = False
    new_items: int = 0
    extra_pass: bool = False
    boss_loot: bool = False

    def collect(self, count, boss):
        self.new_items += count
        self.boss_loot |= boss

    def cleanup_due(self):
        return (not self.cleaned or self.boss_loot or
                (self.new_items >= 9 and not self.extra_pass))

    def finish_cleanup(self, blocked):
        if self.cleaned and not blocked and not self.boss_loot:
            self.extra_pass = True
        self.cleaned = True
        self.new_items = 0
        self.boss_loot = False


def delay_ms(engine):
    if engine.grid_waits:
        return 350
    if engine.reopening:
        return 200
    if engine.pending:
        if engine.pending.key in ("plague_tab","farm","chapter"):
            return 450
        if engine.pending.key=="store":
            return 350
        return 220 if engine.pending.key in ("merge", "scroll", "boss") else 125
    if engine.loot_guard and engine.state=="observe":
        return 2000
    if engine.message.startswith("已检查"):
        return 10
    if engine.plague_phase in ("entering","active") and engine.state=="observe":
        return 1000
    if engine.boss_active:
        return 330
    if engine.key_checks or engine.state != "observe":
        return 140
    return 350
