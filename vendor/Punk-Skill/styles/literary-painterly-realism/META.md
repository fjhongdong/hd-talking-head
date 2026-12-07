# 文学写实油画

```yaml
id: literary-painterly-realism
name: 文学写实油画
input_modes: [text]
subjects: [essay, culture, concept, still_life, object, scene, architecture, landscape]
outputs: [cover, poster]
text_policy: none
default_ratio: auto
required_fields: [文章或标题]
source: styles/literary-painterly-realism/STYLE.md
style_anchors:
  - Thin, understated oil paint with natural photographic observation and depth.
cover_shape_adaptation:
  - Choose the frame for the subject, light and space unless an explicit output format is given.
must_preserve:
  - An original, unpeopled and wordless full-scene painting grounded in the article.
avoid_when_applying_to_cover:
  - Human figures, body parts, reflected faces, period costumes, religious iconography and devotional compositions.
  - Stock images, image search, sampled subjects, collage, conspicuous impasto, digital sharpening, CGI, dramatic lighting, watermarks, frames and logos.
```
