# BibtexForgeKit

零依賴 Python 3 BibTeX 文獻工具：解析、格式化、排序、校驗、轉簡易引用文字，附 CLI。

[简体中文](README.md) · [English](README.en.md)

## 功能

- 解析 `@article` / `@book` / `@inproceedings` 等條目；欄位值支援花括號（可巢狀）、引號、數字、巨集名稱與 `#` 串接
- `@string` 巨集展開（支援前向引用與月份巨集 `jan`…`dec`）、`@preamble`、`@comment`；條目外文字忽略
- 格式化輸出：欄位依規範順序對齊，可按 key / 年份 / 作者 / 標題排序
- 校驗：各類型必填欄位、重複 citation key（不分大小寫）、重複欄位、年份/月份/DOI/頁碼格式、空欄位、未知類型
- 轉簡易引用文字：完整式 `Jane Doe & John Smith (2020). The NASA Mission. …` 與文內式 `Doe & Smith (2020)`，自動清理 LaTeX 標記
- 全文搜尋與統計（按類型計數、年份範圍、重複 key）

## 快速開始

無需安裝，Python 3.10+ 即可：

```bash
python3 bibtexforgekit.py check refs.bib          # 校驗，有 error 時結束碼為 1
python3 bibtexforgekit.py format refs.bib --sort year -o sorted.bib
python3 bibtexforgekit.py sort refs.bib --by key
python3 bibtexforgekit.py cite refs.bib           # 完整引用；--style short 為文內式
python3 bibtexforgekit.py list refs.bib           # 只列 citation key
python3 bibtexforgekit.py stats refs.bib          # JSON 統計
cat refs.bib | python3 bibtexforgekit.py check -  # 從 stdin 讀
```

## 作為函式庫使用

```python
import bibtexforgekit as bf

db = bf.parse(open("refs.bib", encoding="utf-8").read())
print(len(db), db.keys())
for issue in bf.validate(db):
    print(issue)
print(bf.to_citation(db.get("doe2020")))
print(bf.format_bibtex(db, sort_by="year"))
```

主要 API：`parse`、`parse_file`、`format_entry`、`format_bibtex`、`sort_entries`、`validate`、`find_duplicate_keys`、`authors`、`to_citation`、`clean_value`、`search_entries`、`database_stats`。解析失敗拋 `BibtexParseError`（含行列號）。

## 測試

```bash
python3 -m unittest discover -s tests -v
```

## 授權

MIT，見 [LICENSE](LICENSE)。
