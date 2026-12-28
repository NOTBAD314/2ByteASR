"""智能建詞：從網頁與貼上的資料抓出詞，不混進雜訊；AI 只能整理、不能編造；失敗時說出真正原因，原本的候選一個都不少。"""
import json
from types import SimpleNamespace

import pytest
import requests

from twobyteasr.glossary import smart_glossary as smart

WIKI = """
<h1>某游戏 Wiki</h1><p>这里是首页说明，不是词。</p>
<h2>角色图鉴</h2><ul><li>胡桃、钟离</li><li><a href="/x">甘雨</a></li><li>胡桃</li><li>   </li></ul>
<h2>武器图鉴</h2><ul><li>护摩之杖；天空之刃</li></ul>
<table><tr><th>地点</th><th>说明</th></tr><tr><td>璃月港</td><td>很大的城市</td></tr><tr><td><a href="/y">轻策庄</a></td><td>山村</td></tr><tr><td> </td><td>空的</td></tr></table>
<ul><li>%s</li></ul>
""" % ("长" * 41)


def collected(html):
    return {row.term: row for row in smart.StructuredWikiSource().collect("某游戏", html)}


def test_a_page_gives_its_names_once_with_the_right_kind():
    found = collected(WIKI)
    kinds = {term: row.category for term, row in found.items()}
    assert kinds.items() >= {"胡桃": "character", "钟离": "character", "甘雨": "character", "护摩之杖": "weapon", "天空之刃": "weapon"}.items()
    assert {"璃月港", "轻策庄"} <= set(found) and not {"很大的城市", "山村", "空的", "", "说明"} & set(found)              # 表格只取第一欄
    assert all(len(term) <= 40 and row.source == "wiki" and row.status == smart.STATUS_CANDIDATE for term, row in found.items())
    rows = smart.StructuredWikiSource().collect("某游戏", WIKI)
    assert len({row.term for row in rows}) == len(rows)


@pytest.mark.parametrize("html", ["", None, "没有任何标签", "<ul><li>没有关", "<table><tr><td>没有关", "</li></td></a>", "<" * 200])
def test_a_broken_page_is_not_a_crash(html):
    rows = smart.StructuredWikiSource().collect("某游戏", html)
    assert isinstance(rows, list) and all(row.term and row.term in html for row in rows)


# --- AI 失敗的原因 ----------------------------------------------------------

def failed(status=None, category="", kind=RuntimeError, text="坏了"):
    if kind is requests.HTTPError:
        return requests.HTTPError(text, response=SimpleNamespace(status_code=status))
    error = kind(text)
    if status is not None:
        error.diagnostics = {"http_status": status}
    if category:
        error.category = category
    return error


@pytest.mark.parametrize("error, code, settings", [
    (failed(401), "unauthorized", True), (failed(403), "unauthorized", True), (failed(category="auth_error"), "unauthorized", True), (failed(401, kind=requests.HTTPError), "unauthorized", True),
    (failed(402), "no_balance", True), (failed(category="auth_config"), "missing_key", True),
    (failed(429), "rate_limited", False), (failed(category="rate_limited"), "rate_limited", False), (failed(429, "rate_limited", requests.HTTPError), "rate_limited", False),
    (failed(400), "unavailable", False), (failed(500), "unavailable", False), (failed(kind=requests.ConnectionError), "unavailable", False), (failed(kind=requests.Timeout), "unavailable", False), (failed(), "unavailable", False),
    (failed(200, "empty_content"), "bad_response", False), (failed(200, "structured_truncated"), "bad_response", False), (failed(category="response_json_error"), "bad_response", False),
    (failed(category="response_schema_error"), "bad_response", False), (failed(kind=ValueError), "bad_response", False), (failed(kind=KeyError), "bad_response", False),
])
def test_every_failure_is_called_by_its_real_name(error, code, settings):
    result = smart.classify_ai_error(error, dict(url="https://example.invalid/v1", model="m"))
    assert (result.code, result.needs_settings, result.endpoint, result.model) == (code, settings, "https://example.invalid/v1", "m")
    assert "基础建词仍可继续使用" in result.user_message
    assert smart.classify_ai_error(result) is result


def test_the_details_show_the_status_and_stay_short():
    assert smart.classify_ai_error(failed(503, text="服务\n  暂停")).detail == "HTTP 503：服务 暂停"
    assert smart.classify_ai_error(failed(503, text="HTTP 503 暂停")).detail == "HTTP 503 暂停"
    assert smart.classify_ai_error(failed(200, "empty_content", text="没有内容")).detail == "没有内容"             # 200 不是連線失敗
    assert len(smart.classify_ai_error(failed(500, text="长" * 900)).detail) == 240


# --- AI 整理 ----------------------------------------------------------------

def tidy(answer, terms=("胡桃", "钟离", "你好啊")):
    asked = []

    class Provider:
        def __init__(self, endpoint, sender=None):
            pass

        def structured_complete(self, messages, schema, **options):
            asked.append(json.loads(messages[-1]["content"].split("：", 1)[1]))
            if isinstance(answer, Exception):
                raise answer
            return answer

    from twobyteasr.providers import ai_providers
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ai_providers, "OpenAICompatibleProvider", Provider)
        candidates = [smart.GlossaryCandidate(term, "other", ("旧别名",), source="wiki", source_url="u", confidence=.6) for term in terms]
        result, error = smart.ai_enhance(dict(api_key="k"), candidates)
    return candidates, result, error, asked


def test_the_ai_can_sort_and_drop_but_never_add():
    _before, result, error, asked = tidy(dict(
        classify=[dict(term="胡桃", category="角色"), dict(term="编造的人", category="角色"), dict(term="钟离", category="其它"), "坏的"],
        aliases=[dict(term="钟离", alias="中离"), dict(term="钟离", alias="中离"), dict(term="钟离", alias="钟离"), dict(term="没有的", alias="x"), dict(term="胡桃", alias=" "), None],
        noise=["你好啊", "不在里面"]))
    assert error is None and asked == [[{"term": "胡桃"}, {"term": "钟离"}, {"term": "你好啊"}]]
    assert [(row.term, row.category, row.aliases, row.source) for row in result] == [("胡桃", "character", ("旧别名",), "wiki"), ("钟离", "other", ("旧别名", "中离"), "wiki/ai")]
    assert all(row.status == smart.STATUS_CANDIDATE and (row.confidence, row.source_url) == (.6, "u") for row in result)           # 不會自己變成「已確認」


@pytest.mark.parametrize("answer, code", [(failed(401), "unauthorized"), (failed(kind=ValueError), "bad_response"), (failed(kind=requests.Timeout), "unavailable")])
def test_a_failed_ai_leaves_every_candidate(answer, code):
    before, result, error, _asked = tidy(answer)
    assert result == before and error.code == code


def test_a_very_long_list_loses_nothing_that_was_not_asked_about():
    terms = [f"词条{number}号" for number in range(150)]
    before, result, error, asked = tidy(dict(classify=[], aliases=[], noise=[terms[3]]), terms)
    assert error is None and len(asked[0]) == 120 and [row.term for row in result] == [term for term in terms if term != terms[3]]


# --- 抓網頁 -----------------------------------------------------------------

class Web:
    """假的網站：網址 → (狀態碼, 轉址或內容)。"""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, url, **options):
        assert options["allow_redirects"] is False and options["timeout"]
        self.asked.append(url)
        status, value = self.pages[url]
        response = SimpleNamespace(status_code=status, text=value if status == 200 else "", headers={"Location": value, "content-type": "text/html"} if status != 200 else {"content-type": "text/html"})

        def check():
            if status >= 400 or status in {301, 302}:
                raise requests.HTTPError(str(status), response=response)

        response.raise_for_status = check
        return response


@pytest.fixture
def anywhere(monkeypatch):
    checked = []

    def safe(url):
        checked.append(url)
        return ("inside" not in url), "拒绝访问"

    monkeypatch.setattr(smart, "is_safe_web_url", safe)
    return checked


def test_a_moved_page_is_followed_and_every_step_is_checked(anywhere):
    web = Web({"https://a.test/1": (302, "/2"), "https://a.test/2": (301, "https://b.test/3"), "https://b.test/3": (200, "内容")})
    receipts, steps = [], []
    assert smart.fetch_web_text(" https://a.test/1 ", requests_module=web, receipt=receipts.append, before_request=lambda: steps.append(1)) == "内容"
    assert web.asked == anywhere == ["https://a.test/1", "https://a.test/2", "https://b.test/3"] and len(steps) == 3
    assert [(row["url"], row["status"]) for row in receipts] == [("https://a.test/1", 302), ("https://a.test/2", 301), ("https://b.test/3", 200)]
    assert receipts[-1]["body_chars"] == 2 and receipts[-1]["content_type"] == "text/html"


def test_a_page_cannot_lead_to_the_inside_or_go_round_for_ever(anywhere):
    web = Web({"https://a.test/1": (302, "http://inside.test/secret")})
    with pytest.raises(ValueError, match="拒绝访问"):
        smart.fetch_web_text("https://a.test/1", requests_module=web)
    assert web.asked == ["https://a.test/1"]
    web = Web({"https://a.test/1": (302, "/1")})
    with pytest.raises(ValueError, match="重定向次数过多"):
        smart.fetch_web_text("https://a.test/1", requests_module=web, max_redirects=3)
    assert len(web.asked) == 4
    for page in ((302, ""), (404, ""), (500, "")):
        with pytest.raises(requests.HTTPError):
            smart.fetch_web_text("https://a.test/1", requests_module=Web({"https://a.test/1": page}))


def test_stopping_between_two_steps_asks_for_nothing_more(anywhere):
    web, steps = Web({"https://a.test/1": (302, "/2"), "https://a.test/2": (200, "内容")}), []

    def stop():
        steps.append(1)
        if len(steps) == 2:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        smart.fetch_web_text("https://a.test/1", requests_module=web, before_request=stop)
    assert web.asked == ["https://a.test/1"]
