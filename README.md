# TBH 挂机助手

Windows 桌面助手。通过游戏画面识别宝箱、背包和魔方，支持右键全开、存材料、连续合成、3-10 连刷和瘟疫之地。

**[查看 Windows 下载与发布记录](https://github.com/shiershier1212/TBH-guaji/releases)** · [使用说明](docs/使用说明.md) · [更新记录](CHANGELOG.md)

## 第一次使用

1. 在 Releases 的 Assets 中下载以 `Windows-x64.exe` 结尾的文件，直接运行即可，无需安装 Python。若尚无发布版本或下载的是 Source code，请按下方步骤自行打包。
2. 打开游戏，保持游戏窗口可见。启动助手后先观察识别结果，确认画面缩放、物品来源和游戏内的等级过滤。
3. 勾选需要的任务。点击「立即整理一轮」执行一次，或点击「开始挂机」按设置重复执行。将游戏保持在前台，按 **F8** 停止助手。

## 免责声明

本项目是非官方工具。请自行核对游戏规则和账号风险，先锁好珍贵物品。自动操作会控制鼠标，可能违反游戏规则。合成不可撤销，选择「背包 + 仓库」会使用仓库物品。3-10 连刷可能用完钥匙，F8 不会结束游戏内已经开始的战斗。

![控制台](docs/控制台.png)

收至托盘后，左键恢复窗口，右键可开始挂机、整理一轮、停止或退出。普通模式每轮开始时会尝试将游戏切回前台，低打扰模式保留手动切换。

## 自动估价

打开游戏仓库的「装饰材料」，点击助手的「自动估价」。助手在本机读取当前可见的材料和数量，滚动后重新估算。仅支持这一分类，其他物品可用「手动查价」。行情取自 [TBHIndex](https://tbhindex.com/) 的批量最低挂售价，按美元显示，无法匹配的格子不计入小计。估价不控制鼠标、不上传截图、不交易。

## 恢复、通知与收益

- 在「设置与更新」中可输入任务报错后的重试次数（默认 3 次，0 次关闭），也可开关 Windows 通知。异常停止提醒默认开启，钥匙耗尽、瘟疫结束和每小时收益摘要可单独开启。
- 「收益统计」可按本次、今日、近七天或累计查看，支持比较各方案的效率和五类物品的合成回包组数。
- 默认启动时访问 GitHub Releases 检查正式版本，可关闭。发现新版后手动下载，校验 SHA256 通过后另存为 EXE。程序不会自动安装、替换或运行新版。

## 常见问题

- **不执行点击？** 启动后默认只观察。执行任务时请保持游戏在前台，停止移动鼠标，并检查是否启用了低打扰模式。
- **识别不准？** 先按 F8，检查战斗区右下角菜单开关是否可见。自动校准失败时手动选择画面比例。
- **哪里找日志？** EXE 版在 `%LOCALAPPDATA%\TBH-guaji\monitor.log`，源码版在 `logs/monitor.log`。提交反馈前检查日志和报错截图里的个人信息。

## 从源码打包

在 Windows x64 安装带 Tk 的 Python 3.14，确认终端能运行 `python --version`。完整解压源码，双击根目录的 **`build.bat`**。首次运行需要联网，脚本会创建或复用 `.venv`，安装依赖，运行测试，打包成功后打开 `dist/`。新包生成后会关闭本项目中的旧助手，清理根目录、`build/` 和 `dist/` 中的助手旧包，仅保留 `dist/TBH挂机助手.exe`。

也可以在项目根目录的 PowerShell 中逐步执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest -q
.\.venv\Scripts\python.exe build_exe.py
```

只想运行源码时，将安装命令中的 `requirements-build.txt` 换为 `requirements.txt`，安装后双击 `start.bat` 即可。

## 维护与发布

更新 `tbh/app.py` 中的 `VERSION` 和 [更新记录](CHANGELOG.md)，提交后推送同版本的 `v主版号.次版号.修订号` 标签。[发布工作流](.github/workflows/release.yml) 会校验版本、在 Windows 上运行测试并打包，成功后自动公开发布 EXE 和 SHA256 校验文件。仓库需启用 Actions，并允许工作流写入仓库内容。普通分支推送不会发布。

## 项目目录

| 目录 | 用途 |
| --- | --- |
| [tbh/](tbh/) | 助手源码，由根目录的 [app.py](app.py) 启动 |
| [images/](images/) | 随程序打包的识别模板，请保留原文件名 |
| [tests/](tests/) | 离线回归测试，回放截图放在 [fixtures/](tests/fixtures/) |
| [tools/](tools/) | 手动验证工具。运行 `python -m tools.background_menu` 会向游戏发送输入 |
| [docs/](docs/) | 界面说明、设计方案和文档插图 |
| `logs/` | 本地源码运行日志 |
| `build/`、`dist/` | 打包中间文件和生成的 EXE |

[游戏界面说明](docs/游戏界面说明.md) · [技术方案](docs/技术方案.md)

## 参考项目与致谢

感谢以下项目的作者和贡献者公开分享源码与设计思路。

| 项目 | 借鉴的设计 |
| --- | --- |
| [buguniaoOVO/TBHHelper](https://github.com/buguniaoOVO/TBHHelper) | 参考批量读取 TBHIndex 订单簿并按 Steam 市场名称匹配最低挂售价的做法。 |
| [nidea1/task-bar-trade-center](https://github.com/nidea1/task-bar-trade-center) | 参考多语言物品目录，核对装饰材料的中文名、英文名和品质。 |
| [FaithlessKnight/TaskbarHero-Harvest](https://github.com/FaithlessKnight/TaskbarHero-Harvest) | 在物品转移后核对操作结果。本助手会对比存材料前后的堆叠数量，无法确认变化时将结果记为未知。 |
| [Marcus-Xu-04/MAA-Task-Bar-Hero](https://github.com/Marcus-Xu-04/MAA-Task-Bar-Hero) | 按实际关卡状态安排任务。本助手会在点击后核对是否进入 3-10，战斗中优先领取橙色宝箱，返回 3-9 后再检查钥匙。 |
| [LucasSpinola/task-hero-auto](https://github.com/LucasSpinola/task-hero-auto) | 用户操作鼠标时暂停自动点击，并为开箱、存材料和合成提供独立快捷键。 |

更多调研细节见[开源助手对比与优化清单](docs/开源助手对比与优化清单.md)。其中的背包滚动扫描、物品品质识别等仍是待验证的方案。
