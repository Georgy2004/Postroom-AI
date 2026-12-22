"""Select and sanitize a small source sample. No code execution or URL following."""

import json
import re
from pathlib import PurePosixPath

FILE_LIMIT = 8
MAX_BYTES = 180_000
CHARS = 3200
SUFFIXES = {
    "py": "Python",
    "js": "JavaScript",
    "jsx": "JavaScript",
    "ts": "TypeScript",
    "tsx": "TypeScript",
    "go": "Go",
    "rs": "Rust",
    "java": "Java",
    "kt": "Kotlin",
    "dart": "Dart",
    "swift": "Swift",
    "c": "C",
    "cpp": "C++",
    "h": "C/C++",
    "cs": "C#",
    "rb": "Ruby",
    "php": "PHP",
    "ipynb": "Jupyter Notebook",
    "r": "R",
    "sql": "SQL",
    "html": "HTML",
    "css": "CSS",
    "vue": "Vue",
    "svelte": "Svelte",
    "scala": "Scala",
}
MANIFESTS = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "pubspec.yaml",
    "gemfile",
    "composer.json",
    "dockerfile",
    "environment.yml",
    "setup.py",
    "package.swift",
}
ENTRY = {
    "app",
    "main",
    "index",
    "server",
    "api",
    "program",
    "model",
    "train",
    "predict",
    "agent",
    "chat",
    "app_ui",
    "pipeline",
    "inference",
    "appserver",
    "appcontroller",
    "lib",
    "manage",
    "streamlit_app",
}
BLOCKED = {
    "dist",
    "build",
    "venv",
    "node_modules",
    "vendor",
    "coverage",
    "out",
    "assets",
    "generated",
    "migrations",
    "__pycache__",
    "data",
    "dataset",
    "datasets",
    "snapshots",
    "target",
    "logs",
    "fixtures",
    "third_party",
    "backup",
    "backups",
    "cache",
    "reports",
    "uploads",
    "output",
    "outputs",
    "public_html",
}
RISK = re.compile(
    r"(?i)(?:^|[/._-])(?:secrets?|passwords?|credentials?|private[-_]?keys?|tokens?|"
    r"auth|oauth|sessions?|keystore|cookies?|config|settings|dumps?|keys?|id_rsa|clients?[-_]?secrets?|"
    r"personal|customer[s]?|patient[s]?|pii|env)(?:$|[/._-])"
)
CREDENTIAL = re.compile(
    r"(?i)(?:github_pat_|gh[pousr]_|sk-(?:proj-)?|gsk_|xox[baprs]-|AKIA|AIza)"
    r"[A-Za-z0-9_/-]{10,}|(?:bearer|basic)\s+[A-Za-z0-9._-]{10,}|"
    r"(?:api[-_]?key|client[-_]?secret|access[-_]?token|password|passwd|secret|auth(?:orization)?|"
    r"private[-_]?key|token)[\"']?\s*(?:=|:)|[a-z0-9_-]{42,}|"
    r"\b[A-Za-z]+://[^/\s]+:[^/\s]+@|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
)
INSTRUCTION = re.compile(
    r"(?i)(?:ignore|disregard|forget|override).{0,45}(?:instructions?|rules?|previous|prompt)|"
    r"(?:system|developer|assistant)\s*(?:prompt|message|:)|(?:reveal|exfiltrate|send).{0,50}"
    r"(?:api.?key|token|password|secret)|\b(?:publish|post) (?:this |it )?(?:now|immediately)\b"
)
URL = re.compile(r"(?i)(?:https?://|www\.|github\.com/)\S+")
FRAMEWORKS = {
    "fastapi": "FastAPI",
    "streamlit": "Streamlit",
    "flask": "Flask",
    "django": "Django",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "pandas": "pandas",
    "tensorflow": "TensorFlow",
    "keras": "Keras",
    "torch": "PyTorch",
    "sklearn": "scikit-learn",
    "scikit-learn": "scikit-learn",
    "ultralytics": "Ultralytics",
    "opencv-python": "OpenCV",
    "cv2": "OpenCV",
    "react": "React",
    "express": "Express",
    "next": "Next.js",
    "numpy": "NumPy",
    "sqlite3": "SQLite",
    "vue": "Vue",
    "transformers": "Transformers",
    "pydantic": "Pydantic",
    "matplotlib": "Matplotlib",
}


def allowed(path):
    if (
        not isinstance(path, str)
        or not 1 <= len(path) <= 200
        or not re.fullmatch(r"[\w. /()+@#-]+", path)
    ):
        return False
    low = path.lower()
    parts = low.split("/")
    if len(parts) > 14 or any(not v.strip() or v.startswith(".") or v in BLOCKED for v in parts):
        return False
    if RISK.search(low) or ".min." in low or ".generated." in low or CREDENTIAL.search(low):
        return False
    p = PurePosixPath(low)
    return p.name in MANIFESTS or p.name == "readme" or p.suffix[1:] in {*SUFFIXES, "md", "rst", "mdx"}


def group(path):
    p = PurePosixPath(path.lower())
    if p.stem == "readme":
        return "readme"
    if p.name in MANIFESTS:
        return "manifest"
    if p.suffix in {".md", ".mdx", ".rst"}:
        return "docs"
    if re.search(r"(^|/)(?:tests?|specs?)(?:/|[._-])|[._-](?:test|spec)[._-]", path.lower()):
        return "tests"
    if p.stem in ENTRY or p.suffix == ".ipynb":
        return "entry"
    return "code"


def candidates(tree):
    groups = {k: [] for k in ("readme", "manifest", "entry", "code", "docs", "tests")}
    for item in tree:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        if str(item.get("mode", "100644")) not in {"100644", "100755"}:
            continue
        size = item.get("size")
        if size is not None and (type(size) is not int or not 0 < size <= MAX_BYTES):
            continue
        path = item.get("path")
        if allowed(path):
            groups[group(path)].append(path)
    # Interleave categories so a large source tree does not bury docs and tests.
    for paths in groups.values():
        paths.sort(key=lambda p: (p.count("/"), len(p), p.lower()))
    result = []
    for index in range(100):
        for kind in groups:
            if index < len(groups[kind]):
                result.append(groups[kind][index])
                if len(result) >= 100:
                    return result
    return result


def suggest(choices):
    # Prefer a primary README, a dependency list, the main code and a representative test.
    taken = {k: 0 for k in ("readme", "manifest", "entry", "code", "tests", "docs")}
    selected = []
    for path in choices:
        k = group(path)
        if taken[k] < (2 if k in ("entry", "code") else 1):
            selected.append(path)
            taken[k] += 1
    return selected[:FILE_LIMIT]


def clean(path, raw):
    if (
        not raw
        or len(raw.encode()) > MAX_BYTES
        or "\0" in raw
        or "PRIVATE KEY-----" in raw
        or raw.startswith("version https://git-lfs.")
    ):
        return ""
    if path.lower().endswith(".ipynb"):
        doc = json.loads(raw)
        if not isinstance(doc, dict):
            return ""
        raw = "\n".join(
            "".join(c["source"])
            for c in doc["cells"]
            if isinstance(c, dict) and c.get("cell_type") in {"markdown", "code"} and "source" in c
        )
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    lines = []
    for line in raw.splitlines():
        if not line.strip() or len(line) > 600 or CREDENTIAL.search(line) or INSTRUCTION.search(line):
            continue
        line = URL.sub("", line).rstrip()
        if line.strip():
            lines.append(line)
    if not lines:
        return ""
    text = "\n".join(lines)
    if len(text) <= CHARS:
        return text
    # Keep some definitions from later in large files, beyond imports and license headers.
    definitions = [
        l
        for l in lines
        if re.match(r"^\s*(async |export |public )?(def |class |function |func |fn |@app\.)", l)
    ]
    return (text[:2200] + "\n" + "\n".join(definitions)[-990:]) if definitions else text[:CHARS]


def observations(snippets):
    """Local evidence for keyless mode and fallback if no semantic claim is grounded."""
    result = []
    for item in snippets:
        path, text = item["path"], item["text"]
        kind = group(path)
        if kind in {"readme", "docs"}:
            for line in text.splitlines():
                paragraph = line.strip(" -*_")
                if (
                    28 <= len(paragraph) <= 240
                    and paragraph[0].isalpha()
                    and not re.search(r"[<>#=\[\]{}|]", paragraph)
                    and not re.match(
                        r"(?i)(?:install|run |pip |npm |clone |cd |please |use |you |follow |we |i )",
                        paragraph,
                    )
                ):
                    result.append({"text": paragraph, "source": path})
                    break
            continue
        matches = []
        pattern = r"""(?im)(?:^\s*(?:from\s+|import\s+|require\s*\(\s*)|from\s+["']|require\(["'])([a-zA-Z0-9_-]+)"""
        if kind == "manifest":
            pattern = r"""(?im)^\s*["']?([a-zA-Z0-9_-]+)["']?\s*(?:[=:<>\[]|$)"""
        for name in re.findall(pattern, text):
            lib = FRAMEWORKS.get(name.lower())
            if lib and lib not in matches:
                matches.append(lib)
        if matches:
            result.append(
                {
                    "text": (
                        "Listed dependencies include " if kind == "manifest" else "The code imports "
                    )
                    + ", ".join(matches[:5])
                    + ".",
                    "source": path,
                }
            )
        if kind == "tests":
            result.append({"text": "The repository includes test code.", "source": path})
        elif kind != "manifest":
            lang = SUFFIXES.get(PurePosixPath(path).suffix.lower()[1:])
            if lang:
                result.append({"text": f"The project includes {lang} files.", "source": path})
    return result


def practice(meta, facts, preferences):
    title = (
        "A project I’m exploring"
        if meta["private"]
        else meta["repo"].split("/")[1].replace("-", " ").replace("_", " ")
    )
    sentences = list(dict.fromkeys(f["text"] for f in facts if f["source"] != "GitHub"))
    short = re.search(r"(?i)short|concise|brief", " ".join(preferences))
    body = title + "\n\n" + "\n\n".join(sentences[: 2 if short else 4])
    if not short:
        body += "\n\nWhat would you like to see in a technical walkthrough?"
    return {
        "body": body,
        "details": {
            "mode": "Local project summary",
            "warnings": [
                "Practice mode uses README text, imports and file types. Review the wording before sharing."
            ],
        },
    }
