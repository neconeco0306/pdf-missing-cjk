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
