---
name: hd-talking-head
description: 将用户提供的口播视频和文稿整理、剪辑、制作视觉素材并直接交付成片，按用户反馈局部返修。
---

# 口播视频直接交付

本目录是唯一的 Skill 与完整包，使用包内 `run.py`；用户素材和 Job 输出独立存放。保护原始素材及已交付文件。历史 Job 和成片不迁移、不重签、不重做。

## 唯一流程

每个新 Job 选型前，运行 `python3.12 run.py vendor_status` 对照第三方 Skill 的官方版本。第三方 Skill 源码统一放在本包 `vendor/`。本期要用的来源有新版时，从同一目录按[发布合同](references/release-contract.md#第三方来源更新)升级后使用。

已接通的动效要从[正式动效库](references/motion-capability-library.md)开放给新 Job。选中后按对应原生入口制作。

启动时只请用户选定本期的生图渠道和模型、生视频渠道和模型，已有本期明确选择时直接沿用。服务固定管理模型时按真实工具标明。画幅、帧率、开场和音频按下列制作约定执行，无需再作为配置确认。转写上传授权独立处理，新增生成次数及费用随整张清单确认。

1. 按[文稿与时间](references/stage-contracts.md#文稿与时间)校对实际口播，剪除口误和异常停顿，保留开场白、自然呼吸和原声音画时钟。在内容分析阶段从实际原话选好分布在全片的[身后大字候选词](references/subtitle-style-contract.md#人物身后大字)。
2. 按[动效数量与节奏](references/visual-quality-contract.md#动效数量与节奏)从剪后口播找出能独立拍清的变化，分别定贴片与 B-roll 的数量。选模板前先定本片统一的造型、材质与跨镜共用物件，并按[画面多样性](references/visual-quality-contract.md#画面多样性)安排各镜的场景、景别和动作。每项 `visual_task` 写出能看见的场景、人物或道具、触发、动作过程与结果。贴片用 `overlay_action`，有动作的 B-roll 用组件的 `scene_action`。先把主体、对照物和必要文字放进竖屏构图，短提示随对应物件或结果出现。按口播词锚安排起势、接触、落定和停留，需要补生中间关键帧的镜头在这一步列入生成清单，再匹配一次。在适配的候选里先最大化渠道、再最大化模板，最后校时。
3. 把完整动效清单和费用直接发在当前聊天正文，再请用户确认。逐条列编号、类型、时间、画面与动作、渠道、模板及新增生成。优先使用阶段返回的 `visual_list_markdown`。已有明确确认的本地清单可按[接续入口](references/stage-runner.md#接续已确认的本地清单)登记。新增付费调用先核对[当前授权](references/visual-assets-preflight.md#清单与授权)。
4. 首次制作按[动效创作要求](references/visual-quality-contract.md#动效创作要求)用镜头局部帧摆好起点、真实触发、过渡和可见结果。生图驱动的连续动作用[关键姿势与接触帧](references/visual-quality-contract.md#生图关键帧与动作衔接)补齐中间过程。对白气泡的文字在[最终画面平面单独横排居中](references/motion-text-readability.md#对白气泡)，随对应说话或反应出现。让观众看见点中对应按钮、手与物件接触、固定遮挡与后来揭示的先后。用关键道具或界面的近景定尺度，必要的[短提示](references/motion-text-readability.md#短提示与切镜)随对象出现并留足稳定读期。原生 Skill 使用[首次制作交接](references/native-motion-call-contract.md)的画幅、字号、本镜字幕和小窗安全区，贴片摆位沿用现有合成器。
5. 由 `run.py run_stage` 完成正式字幕、带编号的合成，发本 Job 的待确认视频供用户观看。按原编号[局部返修](references/visual-revision-reuse.md)。用户确认后在[统一交付目录](references/stage-runner.md#统一交付目录)发布一份 `成片.mp4` 和两张封面，收口同一任务的旧成片副本。

生产阶段的技术检查、交付和用户人工终验统一按[阶段合同](references/stage-contracts.md#制作交付与状态)。用户明确要求单独确认封面时，按[封面合同](references/cover-contract.md)展示并等待本期采用意见。

## 制作约定

- 默认 1080×1920、24fps；无透明通道的竖屏 AI 视频源可为 720×1280，输出仍为正式画布。采用实际来源与真实输出，不把放大结果称为原生 1080p。规划与生成时遵守[竖屏顶部安全区](references/visual-quality-contract.md#竖屏顶部安全区)。
- 正文 B-roll 是整屏主题画面。自绘动效和自建底板[优先用浅色](references/visual-quality-contract.md#动效创作要求)。字幕卡默认放在右下圆形小窗左侧，按卡片实绘高度与圆窗垂直居中。A-roll 与 B-roll 使用同一条口播字幕时钟。仅在完整原生流程强制烧录字幕时，核对其真实原话与词钟，并在该片段关闭母片的重复字幕；不能靠任意开关隐藏字幕。原声、字幕、画面、编号共用剪后音画时钟；封面偏移统一加入。
- 默认用 9:16 封面作首帧制作 1 秒无声动态开场，前 5 帧保留原封面。动态版默认把整张封面做成[分层轮廓剪纸](references/cover-contract.md#剪纸飞入片头)，各层错时飞入，人物落位后连续轻晃几下再收稳。正式口播在开场结束后开始。开场无字幕、头像或编号，默认无背景音乐和开屏音效。封面方向和文案来自原稿及本次清单。用户指定静态或本期关闭视频生成时按同一合同处理。
- 默认封面使用 Punk「超大标题图文穿插」。按[封面标题样式](references/cover-title-style.md)把主标题的看点做成一个看得懂的场景，再让大字与人物或道具发生具体互动。用[封面制作入口](references/cover-contract.md)分别编排两种画幅，将场景和标题一起首轮生成。用户指定的风格与文案优先。
- 交付封面包含成片所用 9:16 图和[独立满版构图的 3:4 图](references/cover-contract.md)。规划时将所需生成次数与费用列全；已有合格文件直接复用，整理目录不触发生图、不重做成片。缺少独立 3:4 时先按本期授权补齐，不以裁切 9:16 代替。归档入口和同名版本规则见[执行入口](references/stage-runner.md#统一交付目录)。
- 字幕只呈现真实口播。画内文字和专名按[动效文字排版](references/motion-text-readability.md)处理。
- 正式字幕组件沿用 TalkCraft 样式，按真实词钟点亮已确认的关键词。全画幅真人口播同步用[身后大字](references/subtitle-style-contract.md#人物身后大字)强调原话里 2～3 个字的关键词。在安排 B-roll 时给关键口播留出真人时窗。字形够大够长，两侧朝人物身后收透视，随相关口播停留约 2.4 秒。本期采用毛毡大字时，从首次合成使用同一[毛毡字样式](references/subtitle-style-contract.md#人物身后大字)。正式编号组件使用清单编号，首个编号牌距画面右边和下边各 24px，重叠时向上排列。片头与无动效时段留空。参见[正式合成](references/stage-runner.md#正式合成)。
- 清单确认前检查有效停留和相邻切换。紧邻的 B-roll 优先连成一组，小窗保持连续。中间有必要贴片时，先尝试把图文动作衔接进同一组，也可给确实需要全屏的真人动作留足时间。参见[视觉校时](references/visual-quality-contract.md)。
- 透明贴片与全屏 B-roll 使用实际支持的原生入口。所有透明贴片由合成器统一加[烟灰色半透明薄圆角动底板](references/native-motion-call-contract.md#贴片摆位)，每组按实际内容自动撑开。底板与内容同步完成一侧靠近、过正、另一侧靠近和缓收，按本镜时长演完整个过程。首次逐镜生成时自动放大偏小的独立图文组并水平居中，为脸、手势和字幕留出空间。
- 第三方动效只提供无声画面，最终保留用户口播；已授权的音效由母片统一合成。优先调用原生画面导出接口，执行与该输出有关的原生技术检查；不要求先制作完整有声影片，也不将未使用的配音、混音或音轨检查作为画面交付条件。

## 制作与维护入口

- 能力库和渠道专用说明从[渠道与模板](references/motion-capability-library.md)进入。整屏定格镜头在清单中选定 Lemo Animi 的原生材质，制作时直接调用[原生动作表和影片渲染入口](references/lemo-animi-integration.md)。用户为本期指定其他渠道时，按本期明确选择执行。来源类型、素材身份和真实选型见[B-roll 路由](references/broll-capability-router.md)。同一句口播保留多个合格画法，原生演示用于参考技法。第三方工程沿用其原生实现。
- [阶段执行](references/stage-runner.md)规定正式派发、连续制作、故障恢复和交付。默认用不带 `--stage` 的 `run.py run_stage`，返回真实工具动作或所缺输入时处理后继续。仅规划时不创建制作 Job。未经明确要求，仅交付到本项目目录。
- [局部返修](references/visual-revision-reuse.md)规定同 Job 的镜头与字幕复用，以及新旧交付的记录。返修逐项使用真实选中的原生渠道，必要时重选适合的模板并实际调用。第三方接入、样片和版本维护按[发布合同](references/release-contract.md)执行。
