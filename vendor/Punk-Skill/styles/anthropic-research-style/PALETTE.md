# Anthropic 早期手绘品牌插图配色

本风格默认参考 Claude 早期品牌手绘插图。主题可以来自研究文章，配色不随今天的 Research 首页改变。

## 两个可直接核对的实例

- [Claude 3.5 Sonnet 发布页](https://www.anthropic.com/news/claude-3-5-sonnet)的[分享封面](https://assets.claude.com/969911a84d9b9a3c01a42960c6423300906c097b.png)使用大面积陶土橙、白色侧脸和黑色手绘线。网页图取样约为 `#D97859`。制作时可用[官方品牌指南](https://github.com/anthropics/skills/blob/main/skills/brand-guidelines/SKILL.md)的橙色 `#D97757`。
- [Anthropic 与 AWS 的金融服务指南，第 4 页](https://resources.anthropic.com/hubfs/ANTH-2551_Anthropic_AWS_FinServ_Agents_ebook_092325.pdf#page=4)使用整页灰调中蓝、黑线手势和白色控制面板。蓝色大底实测为 `#6A9BCC`，与品牌指南中的蓝色吻合。

## 每张只选一种彩色

[Anthropic 官方品牌指南](https://github.com/anthropics/skills/blob/main/skills/brand-guidelines/SKILL.md)列出三种强调色。单张封面的彩色只取其中一个；黑、白均可同时使用。

| 可选彩色 | 色号 |
| --- | --- |
| 陶土橙 | `#D97757` |
| 官方蓝 | `#6A9BCC` |
| 官方绿（橄榄绿） | `#788C5D` |

先锁定唯一彩色，再选底色。彩色满底时用黑线和白形；白底时用黑线与所选彩色；黑底时用白线与所选彩色。彩色可以成片铺开，也可以形成少量不规则局部色块。多张系列图可逐张换色，同一张图的主体、文字、阴影、装饰均不得引入第二种彩色。

编写生图提示词时只写本张选定的具体色号、黑、白和各自的位置，不把备选色表交给生图模型。交付前检查整张封面，发现额外彩色就修正。有字版和纯图版均遵循此规则。
