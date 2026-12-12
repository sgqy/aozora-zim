# 第三方资料

## 青空文库《外字注記辞書》

`src/aozora_zim/data/gaiji_descriptions.json` 是外字说明到字的对照表。它由青空文库外字注記辞書編集グループ编的《外字注記辞書》第八版訂正版（2011 年 8 月 6 日）生成。

- 原本：<https://www.aozora.gr.jp/gaiji_chuki/gaiji_chuki.pdf>
- 原本第 220 页（奥付）的利用条件：“この資料は自由に使ってください。加工・再配布に際しても編集者への連絡は必要ありません。”

条目由 [aozora-proof](https://github.com/sgqy/aozora-proof) 从 PDF 提取，再由 `scripts/make_gaiji_table.py` 整理。所用的提交号、PDF 和索引的 SHA-256，记在对照表的 `source` 和 `extracted_by` 字段里。这份对照表不是青空文库的正式配布物。
