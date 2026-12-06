# core/downloader.py

import time

import requests

from core.constants import DEFAULT_REQUEST_HEADERS

# 失败后最多再试几次（不含第一次）
RETRY_TIMES = 2
# 每次重试之间等多久（秒）
RETRY_WAIT = 1.5


def download_sources(url_list: list[str], scope: str = "") -> tuple[list[str], list[dict]]:
    """
    [下载阶段]

    逐个下载规则源，返回两样东西：

      1. 所有源拼起来的原始行（交给解析阶段）
      2. 每个源的结果（交给日志）：成功与否、多少行、失败原因

    这里只负责"下载"和"整理结果"，不负责打印。
    打印由 Manager 统一调用 Logger 完成，这样下载器不用知道日志长什么样。
    """
    all_lines = []
    results = []
    total = len(url_list)

    for index, url in enumerate(url_list, 1):
        lines, error = _download_single_url(url)

        results.append(
            {
                "index": index,
                "total": total,
                "url": url,
                "ok": lines is not None,
                "lines": len(lines) if lines else 0,
                "error": error,
                "scope": scope,
            }
        )

        if lines:
            all_lines.extend(lines)

    return all_lines, results


def _decode(resp) -> str:
    """
    把响应体解成文本。

    依次尝试：utf-8-sig -> 响应头声明的编码 -> gb18030。
    为什么 utf-8-sig 排第一：它兼容无 BOM 的 UTF-8，同时会把 BOM 剥掉，
    否则 BOM 会粘在首行规则上，让第一行被当成"类型不支持"丢掉。
    为什么 utf-8 排第一：requests 对没有声明 charset 的 text/* 响应会
    给出 ISO-8859-1，而这个编码能解任何字节、永不抛错，放前面会让
    UTF-8 的内容静默变成乱码，后面的 gb18030 也就永远轮不到。
    "响应头声明优先"只对真正的多字节编码（GBK 之类）有意义，
    ISO-8859-1 系列除外。
    """
    body = resp.content
    latin_family = {"iso-8859-1", "latin-1", "latin1", "cp1252"}
    candidates = ["utf-8-sig"]

    declared = (resp.encoding or "").lower().replace("_", "-")
    if declared and declared not in latin_family:
        candidates.append(resp.encoding)

    candidates.append("gb18030")

    for encoding in candidates:
        try:
            return body.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue

    # 兜底：宽松解码。宁可出现几个替换字符，也不要整个源作废
    return body.decode("utf-8", errors="replace")


# 上游返回网页而不是规则文件时（Cloudflare 拦截页、托管平台的错误页等），
# HTTP 状态码可能仍是 200。这类内容按规则解析只会得到一堆垃圾行，
# 甚至可能混出几条像域名的文本，所以提前识别、按下载失败处理。
HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")

# 判断"开头像不像 HTML"时最多看多少个字节
HTML_SNIFF_BYTES = 512


def _looks_like_html(resp) -> bool:
    """判断响应体是网页，而不是规则文本。"""
    headers = getattr(resp, "headers", None) or {}
    content_type = str(headers.get("Content-Type") or "").lower()
    if any(marker in content_type for marker in HTML_CONTENT_TYPES):
        return True

    # 有些静态托管不给 Content-Type，退一步看正文开头
    head = resp.content[:HTML_SNIFF_BYTES]
    # BOM 会挡住开头的 <!doctype，先剥掉再嗅探
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    head = head.lstrip().lower()
    return head.startswith((b"<!doctype", b"<html"))


def _try_once(url: str) -> tuple[list[str] | None, str | None, bool]:
    """
    下载一次，返回 (行列表, 错误信息, 是否值得重试)。

    区分"值得重试"和"不值得"是重试有意义的前提：
    超时、连不上、服务端 5xx、被限流都可能是暂时的；
    而 404/403 说明资源本身不在了，再试多少次都一样。
    拿到网页也一样——内容不会自己变回规则文件，重试没有意义。
    """
    try:
        resp = requests.get(url, headers=DEFAULT_REQUEST_HEADERS, timeout=15)
        resp.raise_for_status()
        if _looks_like_html(resp):
            return None, "上游返回了网页，不是规则文件", False
        return _decode(resp).splitlines(), None, False

    except requests.exceptions.HTTPError as e:
        status = e.response.status_code if e.response is not None else 0
        retryable = status >= 500 or status == 429
        return None, f"HTTP {status}", retryable
    except requests.exceptions.Timeout:
        return None, "Timeout", True
    except requests.exceptions.ConnectionError:
        return None, "网络错误", True
    except requests.exceptions.RequestException:
        return None, "网络错误", False
    except Exception as e:  # noqa: BLE001 - 单源异常不该拖垮整批
        return None, f"Error: {e}", False


def _download_single_url(url: str) -> tuple[list[str] | None, str | None]:
    """
    下载单个 URL，返回 (行列表, 错误信息)。

    失败时行列表为 None，错误信息是中文短语（例如"网络错误"、"HTTP 404"）。
    可能自愈的失败会自动重试几次，最多一共尝试 RETRY_TIMES + 1 次。
    """
    last_error = "网络错误"

    for attempt in range(RETRY_TIMES + 1):
        lines, error, retryable = _try_once(url)
        if lines is not None:
            return lines, None

        last_error = error
        if not retryable or attempt == RETRY_TIMES:
            break

        time.sleep(RETRY_WAIT)

    return None, last_error
