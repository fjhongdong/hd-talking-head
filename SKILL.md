---
name: hd-talking-head
description: 将用户提供的口播视频和文稿整理、剪辑、制作视觉素材并直接交付成片，按用户反馈局部返修。
---

# 口播视频直接交付

本目录是唯一的 Skill 与完整包，使用包内 `run.py`；用户素材和 Job 输出独立存放。保护原始素材及已交付文件。历史 Job 和成片不迁移、不重签、不重做。

## 唯一流程

每个新 Job 选型前，运行 `python3.12 run.py vendor_status` 对照第三方 Skill 的官方版本。第三方 Skill 源码统一放在本包 `vendor/`。本期要用的来源有新版时，从同一目录按[发布合同](references/release-contract.md#第三方来源更新)升级后使用。

已接通的动效要从[正式动效库](references/motion-capability-library.md)开放给新 Job。选中后按对应原生入口制作。

[Papercraft 立体纸艺](references/papercraft-integration.md) 作为独立渠道参与选型，整屏 B-roll 和透明贴片都可直接调用。

启动时只请用户选定本期的生图渠道和模型、生视频渠道和模型，已有本期明确选择时直接沿用。服务固定管理模型时按真实工具标明。画幅、帧率、开场和音频按下列制作约定执行，无需再作为配置确认。转写上传授权独立处理，新增生成次数及费用随全片分镜表确认。

1. 按[文稿与时间](references/stage-contracts.md#文稿与时间)校对实际口播，剪除口误。首次粗剪从原声自动缩短异常长停顿，包括被转写并进词里的停顿和带稳定底噪的停顿，保留开场白、完整发音、自然换气和原声音画时钟。在内容分析阶段从实际原话选好分布在全片的[身后大字候选词](references/subtitle-style-contract.md#人物身后大字)。
2. 按[八列全片分镜](references/storyboard-contract.md)编排。一句实际口播一行，实际片头从第 01 镜计，独立尾段继续编号。先安排贴片、身后大字和 B-roll。对每处动效先用 `visual_evidence` 定下[观众能看见的关系](references/visual-quality-contract.md#先把关系画出来)。贴片在分镜写清哪个对象如何被作用，以及动作结束后观众能看见什么结果，再选能做到这组动作的原生渠道与模板。连续 B-roll 与贴片在起始镜写覆盖范围，后续镜写本句承接或变化。主画面切换时要保留的贴片使用独立层，给出入场和退场时间。每镜明确关键词、屏显、节奏及接下一镜的方式。
3. 封面实图完成前即可用 `run.py run_stage --storyboard` 编译制作输入，把返回的 `storyboard_markdown` 八列全表和表尾用量直接发在当前聊天确认。确认后立即制作正文；片头须等用户确认本期最终采用的 9:16 封面实图，详见[封面合同](references/cover-contract.md)。AI 动效、本地合成和资料复用写在对应镜头。表内同一次生成的跨镜引用只计一次。新增付费调用按[当前授权](references/visual-assets-preflight.md#清单与授权)执行。
4. 首次制作从同一分镜分别取得生图或生视频提示词、原生动作依据、画幅与安全区，再用镜头局部帧摆好起点、真实触发和可见结果。生图驱动的连续动作用[关键姿势与接触帧](references/visual-quality-contract.md#生图关键帧与动作衔接)补齐中间过程。靠遮挡、手势、接触点、同一对象的状态变化说明关系。决定含义的实物或屏内证据占主要视区，必要时切同一对象的近景。用[短提示](references/motion-text-readability.md#短提示与切镜)贴近所指物件，并按成片底色设对比与稳定读期。对白气泡从分镜安排说话人、出场词和停留，母片直接生成[独立横排气泡](references/motion-text-readability.md#对白气泡)，原生底图给它留位。
5. 由 `run.py run_stage` 完成正式字幕和带编号的合成，发本 Job 的待确认视频供用户观看。按分镜号[局部返修](references/visual-revision-reuse.md)。用户采用当前成片后，在同一轮用该条原话确认这份视频并[自动正式导出](references/stage-runner.md#统一交付目录)。作品目录只留一份 `成片.mp4` 和两张封面。导出后直接发成片和所在目录链接。

生产阶段的技术检查、交付和用户人工终验统一按[阶段合同](references/stage-contracts.md#制作交付与状态)。

## 制作约定

- 默认 1080×1920、24fps；无透明通道的竖屏 AI 视频源可为 720×1280，输出仍为正式画布。采用实际来源与真实输出，不把放大结果称为原生 1080p。规划与生成时遵守[竖屏顶部安全区](references/visual-quality-contract.md#竖屏顶部安全区)。
- 正文 B-roll 是整屏主题画面。自绘动效和自建底板[优先用浅色](references/visual-quality-contract.md#动效创作要求)。字幕卡默认放在右下圆形小窗左侧，按卡片实绘高度与圆窗垂直居中。A-roll 与 B-roll 使用同一条口播字幕轨。新分镜选用能输出无字幕画面的 B-roll 模板，由母片统一出字。用户指定含原生烧录字幕的素材时，按[原生调用合同](references/native-motion-call-contract.md)对齐词钟。原声、字幕、画面、编号共用剪后音画时钟；封面偏移统一加入。
- 默认用 9:16 封面作首帧制作 1 秒无声动态开场，前 5 帧保留原封面。动态版默认把整张封面做成[分层轮廓剪纸](references/cover-contract.md#剪纸飞入片头)，各层错时飞入，人物落位后连续轻晃几下再收稳。正式口播在开场结束后开始。开场保留右下角分镜号，默认无字幕、头像、背景音乐和开屏音效。封面方向和文案来自原稿及本次清单。用户指定静态或本期关闭视频生成时按同一合同处理。
- 默认封面使用 Punk「超大标题图文穿插」。按[封面标题样式](references/cover-title-style.md)把主标题的看点做成一个看得懂的场景，再让大字与人物或道具发生具体互动。用[封面制作入口](references/cover-contract.md)分别编排两种画幅，将场景和标题一起首轮生成。用户指定的风格与文案优先。
- 交付封面包含成片所用 9:16 图和[独立满版构图的 3:4 图](references/cover-contract.md)。规划时将所需生成次数与费用列全；已有合格文件直接复用，整理目录不触发生图、不重做成片。缺少独立 3:4 时先按本期授权补齐，不以裁切 9:16 代替。归档入口和同名版本规则见[执行入口](references/stage-runner.md#统一交付目录)。
- 正文首剪采用[B 版缝线毛毡字幕](references/subtitle-style-contract.md#统一口播字幕)。真人与 B-roll 统一用 80px 奶油白描边字和柔影。关键词用独立的红色缝线毛毡贴，按口播弹起回稳，文字始终横平。先为弹跳留宽，按完整短语换行和分屏，省略断句标点。画内文字和专名按[动效文字排版](references/motion-text-readability.md)处理。
- TalkCraft 按真实词钟合成已确认的字幕和关键词。全画幅真人口播同步用[身后大字](references/subtitle-style-contract.md#人物身后大字)强调原话里 2～3 个字的关键词。在安排 B-roll 时给关键口播留出真人时窗。大字在人物两侧向中间收透视，随相关口播停留约 2.4 秒。分镜先给关键词的辨识笔画留位。普通白字按人物轮廓和贴片排版。本期采用[毛毡大字](references/subtitle-style-contract.md#人物身后大字)时，首剪就按屏宽均分字位，左右等大，保留人物自然遮挡。右下角按全片分镜号在真实分句边界换号。同一动效跨多镜时持续播放，分镜号照常切换。参见[正式合成](references/stage-runner.md#正式合成)。
- 清单确认前检查有效停留和相邻切换。紧邻的 B-roll 优先连成一组，小窗保持连续。中间有必要贴片时，先尝试把图文动作衔接进同一组，也可给确实需要全屏的真人动作留足时间。参见[视觉校时](references/visual-quality-contract.md)。
- 透明贴片与全屏 B-roll 使用实际支持的原生入口。所有透明贴片由合成器统一加[烟灰色半透明薄圆角动底板](references/native-motion-call-contract.md#贴片摆位)，每组按实际内容自动撑开。底板与内容同步完成一侧靠近、过正、另一侧靠近和缓收。自由贴片在上方安全带内按比例整体定尺并水平居中；固定指向的标注保留目标坐标。
- 第三方动效只提供无声画面，最终保留用户口播；已授权的音效由母片统一合成。优先调用原生画面导出接口，执行与该输出有关的原生技术检查；不要求先制作完整有声影片，也不将未使用的配音、混音或音轨检查作为画面交付条件。

## 制作与维护入口

- 能力库和渠道专用说明从[渠道与模板](references/motion-capability-library.md)进入。整屏定格镜头在清单中选定 Lemo Animi 的原生材质，制作时直接调用[原生动作表和影片渲染入口](references/lemo-animi-integration.md)。用户为本期指定其他渠道时，按本期明确选择执行。来源类型、素材身份和真实选型见[B-roll 路由](references/broll-capability-router.md)。同一句口播保留多个合格画法，原生演示用于参考技法。第三方工程沿用其原生实现。
- [阶段执行](references/stage-runner.md)规定正式派发、连续制作、故障恢复和交付。默认用不带 `--stage` 的 `run.py run_stage`，返回真实工具动作或所缺输入时处理后继续。仅规划时不创建制作 Job。未经明确要求，仅交付到本项目目录。
- [局部返修](references/visual-revision-reuse.md)规定同 Job 的镜头与字幕复用，以及新旧交付的记录。返修逐项使用真实选中的原生渠道，必要时重选适合的模板并实际调用。第三方接入、样片和版本维护按[发布合同](references/release-contract.md)执行。
