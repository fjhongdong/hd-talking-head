# Papercraft 立体纸艺

[Papercraft](https://github.com/xikhar/papercraft) 是独立创作渠道 `papercraft`。完整上游放在 `vendor/papercraft`，版本见[来源记录](papercraft-native-source.json)。新 Job 按统一流程检查版本。渲染使用随包的 Three.js、共享的 Python 3.12 Playwright、Chrome 与 FFmpeg，本地完成，无需调用生图或生视频服务。

## 从分镜选择

按动作选渠道。纸页翻起露出实物、纸盒展开成店铺、层叠零件拼出产品、翻牌显示状态变化都适合这个渠道。先写清谁让什么发生变化，何时接触、何时看见结果。把渠道、动作和出现时段写进八列分镜表对应的主画面或贴片栏。两种用途共用 `papercraft/popup-3d`，全片只计一个渠道、一个创作入口。

| 用途 | 能力库候选 | 实际输出 |
| --- | --- | --- |
| 整屏 B-roll | `papercraft:papercraft/popup-3d` | 原生 popup-3d 场景、灯光、微距镜头和 capture.py，H.264 MP4 |
| 独立透明贴片 | `overlay:papercraft/popup-3d` | 原生纸模型和铰链，透明 WebGL 画布逐帧采集，ProRes 4444 MOV |

两种输出均为 1080×1920、24 fps、无声。贴片在原生纸艺库上另设透明输出，跳过不透明地面与全屏后处理。无需抠色。保持实体和边缘的透明度，给主体独立布光。不要烘进字幕、人物小窗或底板。

## 正式制作

1. 同其他创作渠道，分镜确认后由父流程生成 `execute_native_skill` 任务。读取任务指定的[上游 Skill](../vendor/papercraft/skills/papercraft/SKILL.md)、`native_instructions`、口播原话、局部词锚、动作和时长。按每镜需要在任务的 `project_directory` 创作独立 `scene.js`，本地依赖素材放在同目录的 `assets/`。只用本镜获准素材。场景代码用原生纸艺库构造纸面、切边、折痕、铰链和接触动作。
2. 场景导出 `build({ THREE, kit, paper, motion, H, scene, camera, renderer, brief, alpha, seconds })`，返回按本镜秒数更新场景的函数。用 `brief.word_anchors` 对应口播词窗，以实物转动、折叠和遮挡体现动作。整屏的 `H` 是上游场景控制器，主体铺满竖屏，给顶部手机遮挡区、下方字幕和小窗留位。贴片的 `H` 为 `null`，使用独立相机和灯光，将主体和短文案横向排成一组，按整个动作的最大范围留边。落定结果保留到最后一帧。跨镜贴片共用一条连续时轴，交给父级添加底板及统一退场。
3. 运行任务给出的 `execute_argv`。入口为 `scripts/papercraft_native_adapter.py --execute --job-dir … --brief …`，自动渲染、记录结果，供正式合成读取。使用已确认分镜对应的真实任务目录和输入。两条路径共用原生入口，不将现成样片复用成新镜头。

## 独立试渲

在 Skill 根目录使用下面两条命令，可以直接预览花店样例。输出路径需空闲。正式任务仍使用上方的任务入口。

```sh
python3.12 scripts/papercraft_render.py --scene scripts/papercraft_examples/shop.js --brief scripts/papercraft_examples/broll.json --output /tmp/papercraft-shop.mp4
python3.12 scripts/papercraft_render.py --scene scripts/papercraft_examples/shop.js --brief scripts/papercraft_examples/overlay.json --output /tmp/papercraft-shop.mov
```
