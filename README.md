# pdf-missing-cjk

Finds PDFs whose Japanese, Chinese or Korean text can silently vanish when something else reads them.

A PDF can name a font such as MS-Gothic or SimSun without including it. On your computer the page looks normal, because the viewer borrows a similar font. A reader that has no such font may leave the text blank and report no error. For example, [some Gemini models returned no Japanese at all](https://github.com/googleapis/js-genai/issues/1864) from an invoice made this way, while the numbers came through.

## Check

```
python3 pdf_missing_cjk.py invoice.pdf
python3 pdf_missing_cjk.py ~/Documents
```

```
AT RISK  invoice.pdf
         not embedded: MS-Gothic   pages: 1
```

One Python file. No dependencies, no network access. `--json` prints machine-readable results. The exit code is 1 when a file is at risk, so it can guard an upload step.

## Fix (macOS)

```
swift flatten.swift invoice.pdf invoice-fixed.pdf
```

This redraws every page as an image, using the fonts on your Mac. The original is not changed. It needs Apple's command line tools (`xcode-select --install`).

Try it on one file first. It does not always help: in the report linked above, Google's reply was that images of the test page were read correctly, but the reporter found that a dense real invoice, sent as a 200 dpi image, came back with 1 of its 55 lines.

Look at the result before you use it:
- The text can no longer be selected or searched, and the file is usually larger.
- The substitute font has different widths, so digits can touch or overlap. A yen sign may be drawn as a backslash, as many PDF viewers do.

If you can make the PDF again, embedding the fonts when you export is better. Sending the PDF's text along with the PDF is another option, and is what the reporter did.

## If your program reads PDFs with pdf.js

Many of the same PDFs also need a *character map* (`90ms-RKSJ-H`, `GBK-EUC-H`, `UniJIS-UCS2-H`, ...) to turn their bytes into text. pdf.js has these maps in a separate folder and only uses them if you say where they are. Without them, `getTextContent()` still succeeds, but the Japanese, Chinese or Korean text is not in the result. The only sign is a console warning.

Measured with pdf.js 7.0.526, same file, with and without the maps:

| PDF | without | with |
|---|---|---|
| [A 77-page guide from Japan's METI](https://web.archive.org/web/20130120233837/http://www.meti.go.jp/policy/alcohol/1seizo-tebiki.pdf) | 476 characters | 45,868 characters |
| One-line test invoice, `90ms-RKSJ-H` | `Total 12,800` | `請求書 合計金額 株式会社Total 12,800` |

The fix is two options:

```js
getDocument({ data, cMapUrl: "<path or URL of pdfjs-dist/cmaps>/", cMapPacked: true })
```

The checker prints the maps a file needs (`needs character maps`). This line does not change the result or the exit code. Of 1,588 different PDFs on one Japanese user's Mac, 50 (3%) named such a map.

PDFs that use `Identity-H` with a Japanese, Chinese or Korean font and no `ToUnicode` table can have a similar problem. The checker does not report those, and they are common: in [a survey of public Japanese PDFs](https://github.com/neconeco0306/japanese-pdf-survey), 76 files lost half or more of their Japanese in pdf.js, and the checker printed `needs character maps` for only 20 of them. [cjk-pdf-repair](https://github.com/neconeco0306/cjk-pdf-repair) handles both kinds.

## What it does not tell you

- "At risk" does not mean every reader fails. Many substitute a font correctly. A font that is listed on the page but never used is reported too.
- "OK" only means that no CJK font is missing. Scanned pages, broken encodings and other problems are not checked.
- Files that need a password to open, and files it cannot parse, are reported as `UNKNOWN`. Exit code 2 means something was not checked, including a folder it was not allowed to open.

## How it was tested

On 1,024 different PDFs from one Japanese user's Mac, 65 (6%) were at risk, 948 were ok, and 11 were not really PDFs. macOS's own PDF library gave the same answer, except for two files where the font was inside an annotation, which that comparison did not look at. I have not tested the fixed files against Gemini myself.

`python3 test/test.py` runs the tests.

Written with an AI assistant (Claude). MIT license.

---

## 日本語

請求書などのPDFをAIに渡すと、**日本語だけが黙って消える**事があります。MSゴシックなどのフォントがPDFに入っていないのが原因です。自分のパソコンでは普通に見えるので、気づけません。

- 調べる: `python3 pdf_missing_cjk.py 請求書.pdf`(フォルダも指定できます)
- 直す(Mac): `swift flatten.swift 請求書.pdf 直した請求書.pdf`

PDFは外に送りません。直したPDFは画像になるので、文字の選択や検索はできなくなります。数字どうしが重なる事もあるので、使う前に目で確かめてください。細かい表では、画像にするとかえって読み落とすという報告もあります。作り直せるなら、フォントを埋め込んで書き出す方が確実です。

pdf.js を使うプログラムでは、`cMapUrl` を指定しないと、同じ種類のPDFの日本語が結果から抜けます(エラーにはならず、警告だけ出ます)。経済産業省の77ページの手引きでは、45,868字が476字になりました。直し方は上の英語の節の2つの設定です。
