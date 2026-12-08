"""Query intent and literal-answer markers; no retrieval state."""

import re

TITLE_QUESTION = re.compile(r"哪[支首本]|曲名|篇名|书名|诗名|叫什么|什么名字|什么曲文")
QUOTE_QUESTION = re.compile(
    r"原话|原句|最后.{0,6}(?:说|喊|叫|道|问)|(?:说|喊|骂|叫)了什么|"
    r"(?:说|喊|骂)的.{0,12}(?:话|句子)是(?:什么|哪句)|哪句话|怎么说的|临终.{0,6}(?:说|喊|叫)"
)
MEANING_QUESTION = re.compile(
    r"表达(?:了)?什么(?:意思)?|是什么意思|说明什么|意味着什么|含义|为什么.{0,8}(?:喜欢|爱|反对|选择|看重)"
)
TITLE_MARK = re.compile(r"《[^》]+》")
QUOTE_MARK = re.compile(r"[“\"][^”\"]{2,}[”\"]|「[^」]{2,}」|『[^』]{2,}』")

TABLE_REFERENCE = re.compile(r"(?:table|tab\.?)\s*\d|表\s*\d|表格|table", re.I)
FIGURE_REFERENCE = re.compile(r"(?:figure|fig\.?)\s*\d|图\s*\d|图注|figure|fig\.", re.I)
METHOD_REFERENCE = re.compile(
    r"制备|工艺|表征|合成|退火|烧结|实验方法|实验步骤|实验设计|表征手段|"
    r"characteri[sz]|synthesis|anneal|sinter|experimental\s+(?:method|section|setup|procedure)|"
    r"methodology",
    re.I,
)
LIMITATION_REFERENCE = re.compile(
    r"局限|不足之处|主要不足|研究限制|未来展望|展望|"
    r"limitation|limitations|future work|outlook",
    re.I,
)
METHOD_SECTION = re.compile(
    r"method|experimental|material|characteri[sz]|实验|方法|材料|表征|工艺|制备",
    re.I,
)
LIMITATION_SECTION = re.compile(
    r"limitation|scope|conclusion|outlook|discussion|局限|结论|讨论|展望",
    re.I,
)
METHOD_CONTENT = re.compile(
    r"EBSD|SEM|TEM|XRD|APT|GDOES|nanoindent|characteri[sz]|experiment|"
    r"实验|测试|表征|方法|电子显微|衍射",
    re.I,
)
LIMITATION_CONTENT = re.compile(
    r"limitation|limitations|scope|conclusion|outlook|future work|"
    r"局限|不足|限制|展望|后续",
    re.I,
)


def structure_intent(question: str) -> str:
    """Cheap, deterministic intent used only to re-rank structural chunks."""
    if TABLE_REFERENCE.search(question):
        return "table"
    if FIGURE_REFERENCE.search(question):
        return "figure"
    if LIMITATION_REFERENCE.search(question):
        return "limitation"
    if METHOD_REFERENCE.search(question):
        return "method"
    return "general"


def question_type(question: str) -> str:
    if MEANING_QUESTION.search(question):
        return "meaning"
    if QUOTE_QUESTION.search(question):
        return "quote"
    if TITLE_QUESTION.search(question):
        return "title"
    return "general"


def contains_title(text: str) -> bool:
    return bool(TITLE_MARK.search(text))


def contains_quote(text: str) -> bool:
    return bool(QUOTE_MARK.search(text))
