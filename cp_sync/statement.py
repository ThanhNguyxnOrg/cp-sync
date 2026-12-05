import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter
from soupsieve import match

MATH_SCRIPT = 'script[type^="math/tex"]'
MATH_RENDER = ".MathJax_SVG, .MathJax, .MathJax_Display, .MathJax_SVG_Display, mjx-container, .katex"
MATH_SOURCE = 'annotation[encoding="application/x-tex"], [data-tex], [alttext], svg[alt], svg[aria-label]'
MATH_ROOT = f"{MATH_RENDER}, math, [data-tex]"
HACKERRANK_SECTIONS = ("problem_statement", "input_format", "constraints", "output_format")
TEX_DELIMITERS = re.compile(r"(?<!\\)(\$\$?)(?!\$)((?:\\.|[^$\\])+?)\1(?!\$)", re.S)
CODEFORCES_MATH = re.compile(r"\$\$\$(.+?)\$\$\$", re.S)


class StatementConverter(MarkdownConverter):
    def convert_cpsyncmath(self, el, text, parent_tags):
        tex = el.get_text()
        return f"\n\n$$\n{tex}\n$$\n\n" if el.has_attr("display") else f"${tex}$"

    def convert_cpsyncexample(self, el, text, parent_tags):
        sample = el.get_text()
        fence = "`" * max(3, max(map(len, re.findall(r"`+", sample)), default=0) + 1)
        return f"\n\n{fence}\n{sample}\n{fence}\n\n"


def math_text(node):
    return (node.get("data-tex") or node.get("alttext") or node.get("alt") or node.get("aria-label")
            or node.get_text()).strip()


def statement_markdown(content, url="", *, inline_math=None):
    soup = content if not isinstance(content, str) else BeautifulSoup(content, "html.parser")

    def replace_math(node, tex, display=False):
        if not tex:
            replacement = soup.new_tag("a", href=url) if url else soup.new_tag("em")
            replacement.string = "formula on the original problem"
        else:
            replacement = soup.new_tag("cpsyncmath")
            if display:
                replacement["display"] = ""
            replacement.string = tex
        node.replace_with(replacement)

    for node in soup.select(MATH_SCRIPT):
        if node.parent is None:
            continue
        if any(match(MATH_ROOT, parent) for parent in node.parents):
            continue
        frame = soup.find(id=f"{node['id']}-Frame") if node.get("id") else None
        if frame:
            frame.decompose()
        replace_math(node, node.get_text() or str(node.string or ""),
                     bool(re.search(r"mode\s*=\s*display", node["type"])))

    for node in soup.select(MATH_ROOT):
        if node.parent is None or node.name is None:
            continue
        candidates = node.select(f"{MATH_SCRIPT}, {MATH_SOURCE}")
        tex = next((value for source in [node, *candidates]
                    if (source is not node or source.has_attr("data-tex") or source.has_attr("alttext"))
                    and (value := math_text(source))), "")
        display = (node.get("display") in ("block", "true") or
                   bool(set(node.get("class", ())) & {"MathJax_Display", "MathJax_SVG_Display"}))
        replace_math(node, tex, display)

    for node in soup.select("head, style, script, svg, noscript, template, .MathJax_Preview, "
                            ".MJX_Assistive_MathML, mjx-assistive-mml"):
        if node.parent is not None:
            node.decompose()
    replace_code_indices(soup)
    if inline_math:
        for node in soup.find_all(string=inline_math):
            if node.find_parent(("pre", "code", "cpsyncmath", "cpsyncexample")):
                continue
            segments = []
            start = 0
            for formula in inline_math.finditer(node):
                math = soup.new_tag("cpsyncmath")
                math.string = formula[1].strip()
                segments.extend((node[start:formula.start()], math))
                start = formula.end()
            node.replace_with(*segments, node[start:])
    for node in soup.select("a[href], img[src]"):
        field = "href" if node.name == "a" else "src"
        destination = urljoin(url, node[field])
        if urlsplit(destination).scheme.lower() in ("", "http", "https", "mailto"):
            node[field] = destination
        else:
            node.unwrap() if node.name == "a" else node.decompose()
    return StatementConverter(heading_style="ATX", sup_symbol="<sup>", sub_symbol="<sub>",
                              table_infer_header=True).convert_soup(soup).strip()


def replace_code_indices(soup):
    for index in soup.select("code sup, code sub, pre sup, pre sub"):
        marker = "^" if index.name == "sup" else "_"
        index.replace_with(f"{marker}({index.get_text()})")


def hackerrank_markdown(html, url, original=None):
    soup = BeautifulSoup(html, "html.parser")
    for section in HACKERRANK_SECTIONS:
        for rendered in soup.select(f".challenge_{section}_body"):
            frames = rendered.select(".MathJax_SVG")
            raw = (original or {}).get(section)
            if frames and isinstance(raw, str):
                expressions = TEX_DELIMITERS.findall(raw)
                if len(frames) == len(expressions) and not rendered.select_one(f"{MATH_SCRIPT}, {MATH_SOURCE}"):
                    for frame, (delimiter, expression) in zip(frames, expressions, strict=True):
                        frame["data-tex"] = expression.strip()
                        if delimiter == "$$":
                            frame["display"] = "block"
    for heading in soup.select('div[class*="challenge_"][class*="_title"]'):
        heading.name = "h2"
        for strong in heading.find_all("strong"):
            strong.unwrap()
    return statement_markdown(soup, url)


def codeforces_markdown(html, url):
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select(".problem-statement > .header, .input-output-copier"):
        node.decompose()
    for heading in soup.select(".section-title"):
        heading.name = "h2"
    for heading in soup.select(".sample-test .input > .title, .sample-test .output > .title"):
        heading.name = "h3"
    replace_code_indices(soup)
    for sample in soup.select(".sample-test pre"):
        for br in sample.find_all("br"):
            br.replace_with("\n")
        if lines := sample.select(".test-example-line"):
            text = "\n".join(line.get_text().rstrip() for line in lines)
        else:
            text = "\n".join(line.rstrip() for line in sample.get_text().strip("\r\n").splitlines())
        sample.name = "cpsyncexample"
        sample.string = text
    return statement_markdown(soup, url, inline_math=CODEFORCES_MATH)
