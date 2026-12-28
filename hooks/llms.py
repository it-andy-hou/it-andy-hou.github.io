# mkdocs hook: 生成面向 AI 的内容通道
#
# 构建期自动产出三个文件到 site/ 根目录:
#   - llms.txt       AI 入口索引 (llmstxt.org 规范)
#   - llms-full.txt  全站正文合并单文件 (纯 Markdown)
#   - robots.txt     爬虫策略 (欢迎所有爬虫)
#
# 仅依赖标准库; 在 mkdocs.yml 中通过 `hooks:` 注册。
import re
from datetime import datetime, timezone

# 每次构建收集的页面记录 (on_config 时清空, 兼容 serve 重复构建)
PAGES = []

_SITE_DESC = "关于效率工具、折腾记录与技术思考的个人博客。"

# URL 前缀 -> llms.txt 分组
_GROUPS = [
    ("blog/", "博客"),
    ("tools/", "工具"),
    ("DevVault/", "DevVault"),
    ("ScriptBox/", "ScriptBox"),
    ("note/", "笔记"),
    ("travel/", "旅行"),
    ("video/", "影视"),
]
_DEFAULT_GROUP = "页面"
_GROUP_ORDER = ["博客", "工具", "DevVault", "ScriptBox", "笔记", "旅行", "影视", "页面"]

# 聚合/分页/错误页对 AI 无增量价值, 跳过不收录
_SKIP_RE = re.compile(r"^(blog/(archive|category|page)/|404)")

_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)


def _classify(url):
    for prefix, group in _GROUPS:
        if url.startswith(prefix):
            return group
    return _DEFAULT_GROUP


def _first_paragraph(text):
    """取第一个正文段落并剥离 Markdown 语法符号, 作为摘要."""
    text = _CODE_BLOCK_RE.sub("", text)
    for line in text.splitlines():
        line = line.strip()
        # 跳过空行/标题/图片/注解块/引用/表格/列表/HTML 注释等
        if not line or line.startswith(("#", "!", "!!!", ">", "|", "-", "<")):
            continue
        line = re.sub(r"!\[.*?\]\(.*?\)", "", line)  # 图片
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # 链接保留文字
        line = re.sub(r"<[^>]+>", "", line)  # HTML 标签
        line = re.sub(r"[*_`]", "", line)  # 强调/行内代码
        line = line.strip()
        if len(line) >= 8:
            return line[:200] + ("..." if len(line) > 200 else "")
    return ""


def _abs_url(site_url, url):
    site_url = site_url.rstrip("/")
    return f"{site_url}/" if not url else f"{site_url}/{url}"


def _fmt_date(value):
    """front matter 中的 date 可能已被 yaml 解析为 date 对象, 统一转字符串."""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    return str(value or "")


def on_config(config):
    PAGES.clear()
    return config


def on_page_markdown(markdown, *, page, config, **kwargs):
    url = page.url or ""
    if _SKIP_RE.match(url):
        return markdown

    # mkdocs 在调用本钩子前已把 front matter 剥离并解析进 page.meta
    meta = dict(page.meta or {})
    date = _fmt_date(meta.get("date"))

    # 摘要优先级: front matter description > <!-- more --> 前正文 > 首段
    summary = str(meta.get("description") or "")
    if not summary:
        summary = _first_paragraph(markdown.split("<!-- more -->")[0])

    body = markdown.replace("<!-- more -->", "").strip()
    # 条目已输出 "# {标题}" 头, 剥离正文开头重复的 H1 (本站页面惯例首行为 H1)
    body_lines = body.splitlines()
    if body_lines and body_lines[0].lstrip().startswith("# "):
        body_lines = body_lines[1:]
        body = "\n".join(body_lines).strip()
    title = page.title or url
    if url == "blog/":
        title = "博客"

    PAGES.append({
        "title": title,
        "url": _abs_url(config["site_url"], url),
        "group": _classify(url),
        "is_post": url.startswith("blog/") and bool(date),
        "date": date,
        "summary": summary,
        "body": body,
    })
    return markdown


def _ordered_items():
    """按 分组约定顺序 + 博客文章日期倒序 返回 [(分组名, [页面记录])]."""
    posts = sorted(
        (p for p in PAGES if p["is_post"]),
        key=lambda p: p["date"],
        reverse=True,
    )
    sections = {}
    for p in PAGES:
        if not p["is_post"]:
            sections.setdefault(p["group"], []).append(p)
    for items in sections.values():
        items.sort(key=lambda p: p["url"])
    # 博客组 = 博客首页等非文章页 + 按日期倒序的文章
    blog = sections.pop("博客", []) + posts
    ordered = []
    if blog:
        ordered.append(("博客", blog))
    for group in _GROUP_ORDER[1:]:
        if group in sections:
            ordered.append((group, sections.pop(group)))
    ordered.extend(sections.items())  # 兜底未知分组
    return ordered


def _entry(p):
    date = f" ({p['date']})" if p["is_post"] else ""
    if p["summary"]:
        return f"- [{p['title']}]({p['url']}): {p['summary']}{date}"
    return f"- [{p['title']}]({p['url']}){date}"


def on_post_build(config, **kwargs):
    if not PAGES:
        return
    site_url = config["site_url"].rstrip("/")
    site_dir = config["site_dir"]
    ordered = _ordered_items()

    # ---- llms.txt (AI 入口索引) ----
    lines = [
        f"# {config['site_name']}",
        "",
        f"> {_SITE_DESC}",
        "",
        f"站内搜索索引（JSON，机器可读）: {site_url}/search/search_index.json",
        f"站点地图: {site_url}/sitemap.xml",
        f"全站完整正文（单文件，纯 Markdown）: {site_url}/llms-full.txt",
    ]
    for group, items in ordered:
        lines += ["", f"## {group}", ""]
        lines += [_entry(p) for p in items]
    with open(f"{site_dir}/llms.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # ---- llms-full.txt (全站正文单文件) ----
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    full = [
        f"# {config['site_name']} 全站正文",
        "",
        f"> {_SITE_DESC}",
        f"> 生成时间: {now} | 站点: {site_url}/ | 索引: {site_url}/llms.txt",
    ]
    for _, items in ordered:
        for p in items:
            full += [
                "",
                "---",
                "",
                f"# {p['title']}",
                "",
                f"> 来源: {p['url']}",
                "",
                p["body"],
            ]
    with open(f"{site_dir}/llms-full.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(full) + "\n")

    # ---- robots.txt (欢迎所有爬虫, 含 AI 爬虫) ----
    robots = f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n"
    with open(f"{site_dir}/robots.txt", "w", encoding="utf-8") as f:
        f.write(robots)
