# 示例

- `sample-harbour.txt`：两章的虚构英文短文，用来跑通 `init` / `next --mode readable`；
- `golden-unit.json`：一个合格的单元草稿，用来说明字段与风格。

`golden-unit.json` 是一个合格的单元草稿，用来说明：

- 句译按 `i` 与原文一一对应，不合并、不拆分；
- 导读两段式：先情境、后钩子，不给答案；
- `hints` 只收词典解释不了的（短语、语境义），0 条也合法；
- 测验两题，答案位置错开，`feedback.zh` 说明依据；
- 语法 `pointIds` 取自共享语法库，`excerpt` 逐字来自原文，`focus` 只指认本句。

它对应一个虚构的 4 句小单元，不对应任何真实书稿。生成时把它和 `worksheet` 返回的
`prompt` 一起给模型，作为风格与字段的参照。
