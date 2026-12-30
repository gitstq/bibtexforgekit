# BibtexForgeKit

零依赖 Python 3 BibTeX 文献工具：解析、格式化、排序、校验、转简易引用文本，附 CLI。

[繁體中文](README.zh-TW.md) · [English](README.en.md)

## 功能

- 解析 `@article` / `@book` / `@inproceedings` 等条目；字段值支持花括号（可嵌套）、引号、数字、宏名与 `#` 拼接
- `@string` 宏展开（支持前向引用与月份宏 `jan`…`dec`）、`@preamble`、`@comment`；条目外文本忽略
- 格式化输出：字段按规范顺序对齐，可按 key / 年份 / 作者 / 标题排序
- 校验：各类型必填字段、重复 citation key（不区分大小写）、重复字段、年份/月份/DOI/页码格式、空字段、未知类型
- 转简易引用文本：完整式 `Jane Doe & John Smith (2020). The NASA Mission. …` 与文内式 `Doe & Smith (2020)`，自动清理 LaTeX 标记
- 全文搜索与统计（按类型计数、年份范围、重复 key）

## 快速开始

无需安装，Python 3.10+ 即可：

```bash
python3 bibtexforgekit.py check refs.bib          # 校验，有 error 时退出码为 1
python3 bibtexforgekit.py format refs.bib --sort year -o sorted.bib
python3 bibtexforgekit.py sort refs.bib --by key
python3 bibtexforgekit.py cite refs.bib           # 完整引用；--style short 为文内式
python3 bibtexforgekit.py list refs.bib           # 只列 citation key
python3 bibtexforgekit.py stats refs.bib          # JSON 统计
cat refs.bib | python3 bibtexforgekit.py check -  # 从 stdin 读
```

## 作为库使用

```python
import bibtexforgekit as bf

db = bf.parse(open("refs.bib", encoding="utf-8").read())
print(len(db), db.keys())
for issue in bf.validate(db):
    print(issue)
print(bf.to_citation(db.get("doe2020")))
print(bf.format_bibtex(db, sort_by="year"))
```

主要 API：`parse`、`parse_file`、`format_entry`、`format_bibtex`、`sort_entries`、`validate`、`find_duplicate_keys`、`authors`、`to_citation`、`clean_value`、`search_entries`、`database_stats`。解析失败抛 `BibtexParseError`（含行列号）。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 许可证

MIT，见 [LICENSE](LICENSE)。
