# Anthropic Research 风格 · 纯图版

```yaml
id: anthropic-research-style-text-free
name: Anthropic Research 风格 · 纯图版
variant_of: anthropic-research-style
text_policy: none
input_modes: [text]
subjects: [concept, essay, research, technology, knowledge, system]
outputs: [cover, poster]
default_ratio: "5:2"
required_fields: [主题, 画幅比例]
optional_fields: [核心观点, 情绪, 用途]
source: styles/anthropic-research-style-text-free/STYLE.md
style_anchors:
  - "参考 Claude 早期手绘插图。每张只用黑、白和一种彩色。陶土橙、官方蓝、官方绿各自独立使用。可选彩色满底配黑白图形，或黑底、白底叠加同一种彩色。"
cover_shape_adaptation:
  - "横幅用不对称的路径组织宽阔的背景空间，竖幅可将路径折叠为紧凑图形。"
must_preserve:
  - "单一隐喻，无字画面，保留原风格的用色和材质。"
avoid_when_applying_to_cover:
  - "可读文字、伪文字、字标、编号、水印、标题占位框。"
```
