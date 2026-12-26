# 這三個檔案的來源

由 `tools/make_data.py` 產生，不是手寫的。

| 檔案 | 來源 | 授權 |
| --- | --- | --- |
| `fold.txt` | OpenCC 字典，經本專案的 `twobyteasr/locales/zh-Han*-subtitles.json`；另補了一小份日文新字體與印刷異體 | Apache-2.0，版權人見 OpenCC 的 AUTHORS；授權全文在本專案 `licenses/materials/opencc/1.4.2/` |
| `pinyin.txt` | pypinyin 0.55.0 的讀音，用 jieba 0.42.1 的詞頻判斷常用讀音 | MIT |
| `everyday.txt` | jieba 0.42.1 詞典裡出現 500 次以上、二到四字的詞 | MIT |

## MIT License

pypinyin：Copyright (c) 2016 mozillazg, 闲耘 <hotoo.cn@gmail.com>
jieba：Copyright (c) 2013 Sun Junyi

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
