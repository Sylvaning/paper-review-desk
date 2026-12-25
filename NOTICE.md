# 第三方组件 / Third-party components

| 组件 | 版本 | 许可 | 位置 |
|---|---|---|---|
| [scientific-project-viewer](https://github.com/deathcats4/scientific-project-viewer) | 1.5.2（c0cafab） | MIT | `paper_review_desk/vendor/scientific_project_viewer/` |
| [PaperDiff](https://github.com/maniac8/PaperDiff) 的 OMML 公式模块 | 51042e6 | MIT | 同上，`scripts/paperdiff_omml.py` |
| [KaTeX](https://github.com/KaTeX/KaTeX) | 0.16.47 | MIT | `paper_review_desk/static/vendor/katex/` |
| [Lucide](https://github.com/lucide-icons/lucide) | 0.468.0 | ISC（部分图标 MIT，源自 Feather） | `paper_review_desk/static/vendor/lucide/` |

各组件的许可证原文随文件一起保存。第三方文件未作修改，本项目对审阅引擎的调整全部在
`paper_review_desk/engine.py` 中，运行时生效。

The third-party files are unmodified. Adjustments to the review engine are applied
at run time in `paper_review_desk/engine.py`.
