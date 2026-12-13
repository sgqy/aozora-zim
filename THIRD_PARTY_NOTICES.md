# Third-party material

## 外字注記辞書 (Aozora Bunko)

`src/aozora_zim/data/gaiji_descriptions.json` maps the descriptions of gaiji to characters. It is made from the 外字注記辞書, 第八版訂正版 (2011-08-06), edited by the 青空文庫外字注記辞書編集グループ.

- Source: <https://www.aozora.gr.jp/gaiji_chuki/gaiji_chuki.pdf>
- Terms, on page 220 (奥付) of the source: 「この資料は自由に使ってください。加工・再配布に際しても編集者への連絡は必要ありません。」 (Use this material freely. To change or redistribute it, you need not contact the editors.)

[aozora-proof](https://github.com/sgqy/aozora-proof) extracted the entries from the PDF, and `scripts/make_gaiji_table.py` arranged them. The commit used, and the SHA-256 of the PDF and of the index, are in the `source` and `extracted_by` fields of the table. The table is not an official release of Aozora Bunko.

## t2hs.rb and aozora2html

`src/aozora_zim/t2hs.py` is a port to Python of t2hs.rb 0.3.1, the converter of the txt2xhtml tool of 青空文庫, as [aozorahack/aozora2html](https://github.com/aozorahack/aozora2html) added it in its first commit (`t2hs.rb` in 251dafb, 2015-06-05). Its tables of accented letters and of decorations come from aozora2html, and most cases in `tests/test_t2hs.py` come from the tests of aozora2html.

- Both are under CC0 1.0: "To the extent possible under law, 青空文庫 has waived all copyright and related or neighboring rights to txt2xhtml", and the same for aozora2html. See the README and LICENSE of aozora2html.
- The port is not an official release of 青空文庫 or of aozorahack.

## Noto Serif JP and Noto Sans JP

A build downloads these fonts from the [google/fonts](https://github.com/google/fonts) repository, at a fixed commit and checked against their SHA-256 (`src/aozora_zim/fonts.py`). Each ZIM holds one weight (400) of each, cut down to the characters of its pages, as `_/fonts/serif.woff2` and `_/fonts/sans.woff2`. The cut-down fonts keep the name table of the originals, with its copyright and licence notices.

- Noto Serif JP: Copyright 2012 Google Inc. All Rights Reserved.
- Noto Sans JP: Copyright 2014-2021 Adobe (http://www.adobe.com/), with Reserved Font Name 'Source'.

Both are under the SIL Open Font License 1.1. [src/aozora_zim/assets/OFL.txt](src/aozora_zim/assets/OFL.txt) has both notices and the licence; each ZIM holds it as `_/fonts/OFL.txt` and on its about page.

## Creative Commons licence texts

`src/aozora_zim/data/legalcode/` holds the legal code of CC BY 2.1 JP, CC BY-SA 2.1 JP, CC BY 4.0, CC BY-SA 4.0 and CC0 1.0: the Japanese text of each, and the English text of the 4.0 licences and CC0. `scripts/fetch_legalcode.py` took them from creativecommons.org on 2026-12-12 and kept the text with its title, order, numbering and emphasis, in plain markup. `sources.json` gives the URL and the SHA-256 of each page. A ZIM holds the texts of the licences its works and its catalog data use, as `license/<name>`.

- Creative Commons dedicates its legal code to the public domain under CC0 1.0: see <https://creativecommons.org/policies/> and the notice at the foot of each licence.
- For the 2.1 JP texts, Creative Commons Japan states that it claims neither copyright nor moral rights in the licence texts: see <https://creativecommons.jp/policies/>.
- The CC logos are trademarks of Creative Commons and are not under CC0. No logo, font or style sheet of creativecommons.org is used.
