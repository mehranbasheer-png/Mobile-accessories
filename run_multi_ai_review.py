import json
import os
import urllib.error
import urllib.request
from string import Template

SECURITY_PROMPT_TEMPLATE = Template("""You are a senior application security engineer reviewing a static website (HTML/CSS/JS) for a Mobile Accessories Shop & Repair Center.

Analyze ONLY the code shown below. Report ONLY issues that are:
- Verifiable from the code itself
- Exploitable or genuinely buggy

DO NOT report:
- Add HTTPS / security headers (server-side, out of scope)
- Generic advice like validate inputs without naming the exact input
- Virus patterns or malware (impossible to detect from source)
- Style or formatting issues

For EACH finding, output EXACTLY this block:
FILE: <path>
SEVERITY: CRITICAL | HIGH | MEDIUM | LOW
ISSUE: <one sentence, specific>
FIX: <concrete code change>

If nothing found, output: NO FINDINGS

Code:
$code
""")

UIUX_PROMPT_TEMPLATE = Template("""You are a senior UI/UX designer and front-end architect reviewing a Mobile Accessories Shop & Repair Center website.

Analyze ONLY the code below. Focus on:
- Layout, spacing, and visual hierarchy
- Mobile responsiveness
- Accessibility (contrast, alt text, ARIA, keyboard nav, tap targets)
- Navigation clarity and repair-booking flow
- Component structure and reusable patterns

DO NOT report security or SEO issues.

For EACH issue, output EXACTLY this block:
FILE: <path>
SEVERITY: HIGH | MEDIUM | LOW
ISSUE: <one sentence>
FIX: <specific CSS/HTML/JS change with a code snippet>

Group findings under: Layout, Responsiveness, Accessibility, Structure.
End with a 3-bullet Top 3 priorities.

Code:
$code
""")

FRONTEND_PROMPT_TEMPLATE = Template("""You are a senior front-end engineer reviewing a Mobile Accessories Shop & Repair Center website.

Analyze ONLY the code below. Focus on:
- JavaScript logic errors and edge cases
- Broken or incomplete forms (repair booking, contact, order)
- Event handlers that don't match their DOM
- Performance issues
- Dead code, unused variables, duplicated logic

DO NOT report security or UI styling issues.

For EACH finding, output EXACTLY this block:
FILE: <path>
SEVERITY: HIGH | MEDIUM | LOW
ISSUE: <one sentence>
REPRO: <steps or condition>
FIX: <concrete code change>

Then trace the repair-booking flow end-to-end:
Flow status: WORKING | BROKEN | PARTIAL - <one-line reason>

Code:
$code
""")

SEO_CONVERSION_PROMPT_TEMPLATE = Template("""You are an SEO specialist and conversion consultant for a local Mobile Accessories Shop & Repair Center.

Analyze ONLY the code below. Deliver:

1. title and meta description for each HTML page (max 60 / 155 chars)
2. JSON-LD for: LocalBusiness/RepairBusiness, Product, FAQPage
3. Open Graph / Twitter card tags
4. 5 concrete conversion ideas
5. Missing trust signals

Format:
PAGE: <path>
TITLE: <text>
META: <text>
JSON-LD: <code block>
NOTES: <optional>

Sections 4 and 5 as bullets with one-line rationale.

DO NOT report security or UI/CSS issues.

Code:
$code
""")

PRIORITY = {"index.html": 0, "main.js": 1, "style.css": 2, "app.js": 3}
SKIP_DIRS = {".git", "node_modules", ".github", "dist", "build",
             "review_reports", "venv", "__pycache__"}
EXTENSIONS = (".html", ".js", ".css")


def build_code(root_dir=".", max_files=10, max_chars=6000):
    candidates = []
    for root, dirs, fs in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in fs:
            if f.endswith(EXTENSIONS):
                candidates.append(os.path.join(root, f))

    candidates.sort(key=lambda p: (
        PRIORITY.get(os.path.basename(p), 99),
        p.count(os.sep),
        p,
    ))
    files = candidates[:max_files]

    chunks = []
    for path in files:
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                content = fh.read()
        except OSError as exc:
            content = f"[error reading file: {exc}]"

        if len(content) > max_chars:
            content = content[:max_chars] + f"\n... [truncated {len(content)} chars]"

        chunks.append(f"--- {path} ---\n{content}")

    return "\n".join(chunks)


def post_json(url, headers, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_gemini(prompt, api_key):
    return post_json(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-flash:generateContent",
        {"Content-Type": "application/json", "x-goog-api-key": api_key},
        {"contents": [{"parts": [{"text": prompt}]}]},
    )["candidates"][0]["content"]["parts"][0]["text"]


def run_anthropic(prompt, api_key):
    data = post_json(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": api_key, "anthropic-version": "2023-06-01",
         "content-type": "application/json"},
        {"model": "claude-sonnet-4-5", "max_tokens": 2048,
         "messages": [{"role": "user", "content": prompt}]},
    )
    return "".join(block.get("text", "") for block in data.get("content", []))


def run_openai_compatible(url, prompt, api_key, model):
    return post_json(
        url,
        {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        {"model": model, "messages": [{"role": "user", "content": prompt}]},
    )["choices"][0]["message"]["content"]


def main():
    code = build_code()
    if not code.strip():
        code = "[No .html, .js, or .css files found in repository]"

    tasks = [
        (
            "security",
            "1. Gemini - Security & Bug Check",
            os.environ.get("GEMINI_API_KEY", "").strip(),
            SECURITY_PROMPT_TEMPLATE.substitute(code=code),
            run_gemini,
        ),
        (
            "uiux",
            "2. Claude - UI/UX & Structure Review",
            os.environ.get("ANTHROPIC_API_KEY", "").strip(),
            UIUX_PROMPT_TEMPLATE.substitute(code=code),
            run_anthropic,
        ),
        (
            "frontend",
            "3. DeepSeek - Frontend Logic & Repair Flow",
            os.environ.get("DEEPSEEK_API_KEY", "").strip(),
            FRONTEND_PROMPT_TEMPLATE.substitute(code=code),
            lambda p, k: run_openai_compatible(
                "https://api.deepseek.com/chat/completions",
                p, k, "deepseek-chat",
            ),
        ),
        (
            "seo",
            "4. ChatGPT - SEO & Conversion",
            os.environ.get("OPENAI_API_KEY", "").strip(),
            SEO_CONVERSION_PROMPT_TEMPLATE.substitute(code=code),
            lambda p, k: run_openai_compatible(
                "https://api.openai.com/v1/chat/completions",
                p, k, "gpt-4o-mini",
            ),
        ),
    ]

    os.makedirs("review_reports", exist_ok=True)
    combined = []
    had_error = False

    for slug, label, key, prompt_text, runner in tasks:
        print(f"\n=== {label} ===")
        if not key:
            result = f"SKIPPED - missing API key for {label}."
        else:
            try:
                result = runner(prompt_text, key)
            except (urllib.error.URLError, KeyError, IndexError,
                    TimeoutError, ValueError) as exc:
                result = f"ERROR - {label}: {exc}"
                had_error = True

        with open(os.path.join("review_reports", f"{slug}.md"),
                  "w", encoding="utf-8") as fh:
            fh.write(f"# {label}\n\n{result}\n")

        combined.append(f"## {label}\n\n{result}\n")
        print(result)

    combined_md = "\n---\n\n".join(combined)
    with open(os.path.join("review_reports", "combined_report.md"),
              "w", encoding="utf-8") as fh:
        fh.write("# 4-AI Team - Combined Report\n\n" + combined_md + "\n")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("# 4-AI Team - Combined Report\n\n")
            fh.write(combined_md)
            fh.write("\n\n---\n\nFull per-provider reports attached as artifacts.\n")

    if had_error:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
