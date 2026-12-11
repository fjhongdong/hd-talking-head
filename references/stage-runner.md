# 阶段执行与续做

按 [SKILL.md](../SKILL.md) 的唯一流程和[阶段合同](stage-contracts.md)执行。使用包内 `run.py` 与已有实际入口，传入本 Job 真实素材、词时钟、所选渠道及经用户确认的完整清单和费用。片头按[封面合同](cover-contract.md)等待用户确认实际 9:16 封面。

## 默认连续执行

```bash
python3.12 <skill-root>/run.py run_stage --job-context <workspace>/job-context.json --input-json <本次实际输入.json>
```

默认不传 `--stage`。入口在同次运行内继续已具备输入的机器阶段，直到交付或返回真实所缺输入、授权及工具动作。`input-json.stages` 可按阶段分别提供输入；没有新输入时省略 `--input-json`。单阶段排错、限定返修范围，或当前分支等待时推进已满足依赖的独立机器分支，可显式使用 `--stage`；不要把它作为正常制作的逐阶段交接方式。显式阶段仍检查状态、真实依赖、启动身份和授权，不能仅因未排在第一位就拒绝。例如 inspect 完成后可先处理口播，全片分镜确认后即可制作正文；片头等待 9:16 封面实图确认，preview 仍须片头和正文全部齐备。连续执行不等于跳过授权，也不等于自动重试外部请求。

一次响应可以同时包含生成、查询、模板输入准备及原生制作动作；宿主推进所有相互独立且已就绪的项，不因一项图片仍在生成而停住其他动效。每项只等待自己的真实依赖。已有输入损坏时先修本 Skill 或该输入，不能标成“尚未准备”以跳过；最终合成前核对全部实际产物及其授权对应关系。

顺序为全局授权检查、逐项只读检查、构造完整响应、最后签发生成／上传动作、直接返回。全局授权不成立时停止全部派发；单项坏输入或产物只阻断本项及依赖项，返回明确原因，同时保留其他可执行动作。多项签发时，后项失败不得吞掉先前已签发动作，也不得把已签发请求回滚后自动重发。原生检查、Job 重载、整段编译和可能失败的响应构造应放在签发之前。断电或输出中断造成结果不明时，沿现有查询和阻断流程处理。

续做响应的 `errors` 列表标明局部失败的 `segment_id`、`component_id` 和原因，生成步骤可另带 `step_id`；宿主继续处理同批其他有效 `actions`，先修复报错分支再继续该分支。存在错误、待执行动作或未完成依赖时，不进入最终编译或完成状态。全局授权错误仍整体停止，不作为局部错误吞掉。

队列状态查询不构建缺少未来输入的请求。GBRO 图片完成而首尾帧未准备时，返回原生准备动作；已有准备记录损坏时按真实错误处理。同镜头部分组件未准备时，仅计算已准备目标的实际布局，不补造兄弟绑定，也不提前整段编译。

同次运行内复用依赖未变化的源码、输入和原生媒体检查结果，结束后丢弃。源码条件包含本次选中渠道实际还原目录中的文件、目录和链接，不能只依赖压缩发布库存。首次仍完整核验，后续复查已有依赖库存；变化后重新检查。当前授权、所选路由与预期产物身份每次核对。

`operation_timing` 沿用本次阶段耗时，并记录输入检查、源码库存复查及复用的次数和耗时。不把用户等待、并行任务的重叠时长或后续 Skill 开发时间累加为渲染耗时；局部检查省时不等于整片提速，后者须以新任务从清单确认到交付的实际总时间判断。

### 零时长词语

若 Scribe 的孤立零时长词语阻断导入，先从本地源音频确定每个词的起止秒数。运行 `run_stage --stage speech_cleanup`，沿用 `--video-use-result` 和 `--invocation-json`，用 `--input-json` 提供 `stages.speech_cleanup.word_timing_review`。单词传对象，多词传对象列表。每个对象包含 `source_sha256`、`result_sha256`、Scribe `words` 中从零起算的 `event_index`、原始 `text`，以及本地复核的 `start` 和 `end`。导入后用原有 `--cleanup-plan` 决定每个词的保留或裁剪。原始响应继续用于溯源。

### 全片分镜确认

从已完成的口播整理和剪辑时间轴编排[八列全片分镜](storyboard-contract.md)。使用 `--storyboard <Job内文件.json>`，或在同一次连续运行的 `input-json.stages.visual_direction.storyboard` 传分镜文件引用或对象。返回 `storyboard_markdown` 后，直接在聊天正文发全部镜头及表尾用量。分镜表可在封面实图完成前确认。确认回复绑定当前 Job、revision 和实际阶段附件；确认后立即制作正文。片头另按[封面合同](cover-contract.md)确认实际 9:16 封面。正式制作继续消费同一版分镜记录。

### 封面实图确认与片头开工

实际封面阶段完成后，读取返回的 `cover` 文件身份和 `confirm_opening_cover`；也可用 `run_stage --stage cover` 重新取得。向用户展示该 9:16 实图，收到采用原话后，通过 `run_stage --stage cover --review-json <确认文件.json>` 提交确认文件。文件包含当前 `job_id`、`job_dir`、封面阶段当前的 `artifacts` 数组、返回的精确 `cover` 对象（`path`、`sha256`、`bytes`）和用户原话 `user_confirmation`，以及 `stage: "cover"`。封面改版后对新版重复确认。

片头开工前执行 `run_stage --check-opening --job-context <workspace>/job-context.json`，读取已确认的准确封面身份。付费片头请求的 `input_files` 加入这条实际封面记录；动态合成的 `opening.cover_sha256` 填对应的 `sha256`。正文可通过现有 `--stage` 分支提前推进。

## 查询、返修与终验

以下命令均通过包内入口执行，`<job-dir>` 取本 Job 的实际目录：

```bash
python3.12 <skill-root>/run.py job status --job <job-dir>
python3.12 <skill-root>/run.py job revise --job <job-dir> --stage visual_assets --reason <本次反馈> --shot <分镜号>
python3.12 <skill-root>/run.py run_stage --job-context <workspace>/job-context.json --review-json <本版真实用户反馈.json>
```

`--shot` 可重复。分镜号解析到其原生场景，共享素材的多个镜头归入同一返修范围。制作继续使用 `run_stage`；不提供通用人工 `approve`、手工 `ready/complete` 或第二套初始化入口。终验 JSON 标识本 Job、`stage=delivery`、用户看到的当前成片与交付 manifest，以及实际用户原话。默认入口和显式 `--stage delivery` 使用同一处理逻辑；旧版反馈拒绝，不静默丢弃。

交付身份来自当前阶段登记的 `12-delivery/delivery-manifest.json` 文件 SHA。待确认视频用 `delivered/<身份>/final.mp4`，回执位于 `manifests/delivery/<身份>/delivered.json` 与 `accepted.json`。看片和定稿都使用当次返回的 `delivery_file`。每个交付身份由对应的实际用户反馈确认。查询只读当前阶段身份。

## 正式合成

从同一 Job 连续执行 `subtitles → preview → delivery`。字幕阶段用本包的 TalkCraft 适配组件生成[统一口播字幕](subtitle-style-contract.md#统一口播字幕)，按剪后词钟分屏、按完整短语分行、按实际原话点亮已确认的关键词。B-roll 字幕避开小窗，原生必带字幕的例外仍按 [原生调用合同](native-motion-call-contract.md) 处理。

预览阶段直接使用已确认分镜的成片时间显示右下角镜号。实际片头从第 01 镜计，正文字幕和原声按片头时长偏移。分镜里安排的 B-roll 对白由母片按正文帧钟生成与合成。发布使用正式预览文件。原生单段输出及手动试拼保存在 Job 内；正式合成缺少绑定或文件时，定位并修复受影响阶段，从 `run_stage` 续跑，复用已有合格产物。

## 统一交付目录

待确认时发 Job 内的 `delivery_file` 和现有封面路径。用户看过当前整条成片后回复「确认」「可以」「就用这版」「先保持这样」等采用意见，同一轮把这条原话和用户实际观看的版本交给 `run_stage` 的 delivery 确认入口。该入口登记确认并立即导出，采用回复已包含本地导出授权。封面、分镜、用量和局部画面确认继续按各自阶段推进。

正式入口发布到 `<skill-root 的父目录>/素材与作品/<视频标题>/`，目录内是一份 `成片.mp4`、一张 `封面_9x16.png` 和一张 `封面_3x4.png`。标题取本期已登记封面标题，并清理文件名中的路径字符。导出完成后直接发 `delivery_file` 和 `delivery_directory` 的链接。收到新改动要求时，继续按用户实际采用的整条版本来定稿。

新的确认版发布成功后，同一 Job 已登记且文件身份匹配的旧视频移到系统废纸篓，重复导出的旧副本一并收口。交付回执、原始素材和制作工程仍供后续返修使用。返修中的看片地址使用 Job 内当前视频。成片导出统一使用 `成片.mp4`。

独立 3:4 从本工作区中匹配当前 Job 和封面标题的原生完成记录取得。多个候选须明确选择。归档入口复用已完成的图片。已有成片只整理文件，可显式指定已完成的 3:4 封面：

```bash
python3.12 <skill-root>/run.py export_delivery --job <job-dir> --cover-3x4 <已完成独立3:4封面.png>
```

`--cover-3x4` 在只有一个本期匹配产物时可省略。相同确认版重复整理直接复用。确认新版时，同一 Job 的旧交付副本随新成片发布收口。同名目录中的其他作品按独立作品转入 `video-jobs/交付历史/<视频标题>/`。当前交付位置登记在 Job 的 `manifests/delivery-export.json`。
