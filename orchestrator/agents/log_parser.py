import re
from typing import Any, Dict, List, Optional

# Paths that point into libraries/dependencies rather than the user's own repo —
# no point fetching these from GitHub, they'll never be in their source.
_IGNORE_SUBSTRINGS = [
    "site-packages", "node_modules", "dist-packages", "venv/", ".venv/",
    "lib/python", "/usr/lib/", "<frozen", "internal/", "vendor/",
    "appdata/local/programs/python", "program files/", ".cargo/registry",
    "rustlib/", "/usr/local/lib/", "node:internal/",
]

# Stack-trace and compiler-error location patterns:
# Each tuple is (compiled_regex, language_hint, extractor_fn)
_LOCATION_PATTERNS = [
    # Python traceback / SyntaxError: File "path/to/file.py", line 12, in func
    (
        re.compile(r'File "([^"]+)", line (\d+)(?:, in ([\w.<>]+))?'),
        "python",
        lambda m: (m.group(1), int(m.group(2)), None, m.group(3)),
    ),
    # Python pytest / flake8 / mypy / ruff colon format: path/test_app.py:12: AssertionError
    (
        re.compile(r'([A-Za-z]:\\[^:\r\n]+\.py|[^\s:(]+\.py):(\d+)(?::(\d+))?:'),
        "python",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None, None),
    ),
    # TypeScript compiler (tsc): src/App.tsx(12,5): error TS2322
    (
        re.compile(r'([^\s:(]+\.(?:ts|tsx|js|jsx|mjs|cjs))\((\d+),(\d+)\):\s*error\s+TS\d+'),
        "typescript",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # Vite / Rollup / oxlint space+paren colon format: vite.config.js (2:29)
    (
        re.compile(r'([^\s:(]+\.(?:js|jsx|ts|tsx|mjs|cjs|vue|svelte))\s*\((\d+):(\d+)\)'),
        "javascript",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # TypeScript / Vite / esbuild colon format: src/App.tsx:12:5 - error TS2322 or ERROR: ...
    (
        re.compile(r'([^\s:(]+\.(?:ts|tsx|js|jsx|mjs|cjs)):(\d+):(\d+)\s*(?:-\s*error|\s*error)'),
        "typescript",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # JS / TS / Node stack trace: at fn (path/file.js:12:5) or at path/file.js:12:5
    (
        re.compile(r'at\s+(?:([\w.$<>]+)\s+\()?([A-Za-z]:\\[^:()]+|[.\w/\\@-]+\.(?:js|ts|jsx|tsx|mjs|cjs)):(\d+):(\d+)\)?'),
        "javascript",
        lambda m: (m.group(2), int(m.group(3)), int(m.group(4)), m.group(1)),
    ),
    # Bundler / Webpack / ESLint: ERROR in ./src/index.js 10:15 or path/file.js:10:15
    (
        re.compile(r'(?:ERROR in\s+)?([.\w/\\@-]+\.(?:js|ts|jsx|tsx|css|scss))(?::(\d+):(\d+)|\s+(\d+):(\d+))'),
        "javascript",
        lambda m: (m.group(1), int(m.group(2) or m.group(4)), int(m.group(3) or m.group(5)), None),
    ),
    # Rust compiler / cargo: --> src/main.rs:14:9
    (
        re.compile(r'-->\s*([^\s:]+\.rs):(\d+):(\d+)'),
        "rust",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # Java Maven compiler: [ERROR] /path/File.java:[12,5] ... or C:\path\File.java:[12,5]
    (
        re.compile(r'([A-Za-z]:\\[^:\[\]\r\n]+\.java|[^\s:\[\]]+\.java):\[(\d+),(\d+)\]'),
        "java",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # Java stack trace: at com.pkg.Cls.method(Main.java:42)
    (
        re.compile(r'at\s+([\w.$<>]+)\(([\w.$-]+\.java):(\d+)\)'),
        "java",
        lambda m: (m.group(2), int(m.group(3)), None, m.group(1)),
    ),
    # Java compiler (javac / gradle): Main.java:10: error: ...
    (
        re.compile(r'([A-Za-z]:\\[^:\r\n]+\.java|[^\s:]+\.java):(\d+):\s*(?:error|warning):'),
        "java",
        lambda m: (m.group(1), int(m.group(2)), None, None),
    ),
    # C / C++ (gcc / clang / g++): main.cpp:10:5: error: ...
    (
        re.compile(r'([^\s:]+\.(?:c|cpp|cc|cxx|h|hpp)):(\d+):(\d+):\s*(?:fatal\s+)?(?:error|warning):'),
        "cpp",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # C# / .NET stack trace & msbuild
    (
        re.compile(r'in\s+([A-Za-z]:\\[^:]+|[^\s:]+\.cs):line\s+(\d+)'),
        "csharp",
        lambda m: (m.group(1), int(m.group(2)), None, None),
    ),
    (
        re.compile(r'([^\s(]+\.cs)\((\d+),(\d+)\):\s*error\s+CS\d+'),
        "csharp",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)), None),
    ),
    # Go compiler & runtime: pkg/server.go:42:10 or server.go:42
    (
        re.compile(r'([A-Za-z]:\\[^:]+\.go|[\w./\\-]+\.go):(\d+)(?::(\d+))?'),
        "go",
        lambda m: (m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None, None),
    ),
    # Ruby: app/models/user.rb:15:in `save'
    (
        re.compile(r'([\w./\\-]+\.rb):(\d+)(?::in\b)?'),
        "ruby",
        lambda m: (m.group(1), int(m.group(2)), None, None),
    ),
    # PHP: in /app/index.php on line 12 or index.php:12
    (
        re.compile(r'in\s+([^\s:]+\.php)(?:\s+on line\s+|:)(\d+)'),
        "php",
        lambda m: (m.group(1), int(m.group(2)), None, None),
    ),
]

# Fallback: any bare-looking source file path mentioned anywhere in the log,
# used only if none of the stack-trace / compiler patterns above matched anything.
_GENERIC_PATTERN = re.compile(
    r'\b([\w][\w./\\-]*\.(?:py|js|ts|jsx|tsx|mjs|cjs|java|go|rb|rs|php|cs|cpp|cc|c|h|hpp))\b'
)

# ── Kubernetes / container-specific signal extractors ──────────────────────

_K8S_OOM_PATTERN = re.compile(
    r'\bOOMKilled\b|\bexit code 137\b|\bOut.?Of.?Memory\b|\bMemoryError\b',
    re.IGNORECASE,
)
_K8S_CRASH_PATTERN = re.compile(
    r'\bCrashLoopBackOff\b|\bCrashLoop\b',
    re.IGNORECASE,
)
_K8S_EXIT_PATTERN = re.compile(r'exit(?:ed)? (?:code|status) (\d+)', re.IGNORECASE)
_K8S_POD_PATTERN = re.compile(
    r'pod[/ ]+([\w.-]+)',
    re.IGNORECASE,
)
_NPM_ERR_PATTERN = re.compile(
    r'npm ERR!|npm run \w+ failed|Exit status \d+|ELIFECYCLE',
    re.IGNORECASE,
)

# ── Compilation / runtime code / dependency signal extractors ──────────────

_COMPILE_ERROR_PATTERN = re.compile(
    r'\b(?:SyntaxError|IndentationError|TabError|Parsing error|Compilation failed|COMPILATION ERROR)\b'
    r'|error\s+TS\d+'
    r'|error\[E\d+\]'
    r'|error\s+CS\d+'
    r'|\bFailed to compile\b'
    r'|\bModule build failed\b'
    r'|\bUnexpected token\b'
    r'|\bmissing return statement\b'
    r'|\bcannot find symbol\b'
    r'|\bincompatible types:'
    r'|\breached end of file while parsing\b'
    r'|\'\;\' expected'
    r'|\bfatal error:'
    r'|\.java:\[\d+,\d+\]'
    r'|\.\w+:\d+(?::\d+)?:\s*error:',
    re.IGNORECASE,
)

_DEPENDENCY_ERROR_PATTERN = re.compile(
    r'\bModuleNotFoundError\b'
    r'|\bImportError\b'
    r'|Cannot find module\b'
    r'|Cannot find package\b'
    r'|Can\'t resolve\b'
    r'|ERR_MODULE_NOT_FOUND'
    r'|No matching distribution found'
    r'|package\s+\S+\s+does not exist'
    r'|ERESOLVE\b',
    re.IGNORECASE,
)

_RUNTIME_CODE_ERROR_PATTERN = re.compile(
    r'Traceback \(most recent call last\)'
    r'|\b(?:TypeError|ReferenceError|NameError|AttributeError|KeyError|IndexError|'
    r'ValueError|ZeroDivisionError|RuntimeError|FileNotFoundError|RecursionError|'
    r'AssertionError|UnboundLocalError|JSONDecodeError|NullPointerException|'
    r'ArrayIndexOutOfBoundsException|ClassCastException|Segmentation fault)\b'
    r'|\bpanic:\s*'
    r'|\bUnhandledPromiseRejection\b',
    re.IGNORECASE,
)

_MISSING_MODULE_PATTERNS = [
    re.compile(r"ModuleNotFoundError:\s*No module named ['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"ImportError:\s*cannot import name ['\"]([^'\"]+)['\"] from ['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"Cannot find module ['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"Cannot find package ['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"Can't resolve ['\"]([^'\"]+)['\"]", re.IGNORECASE),
]


def _normalize_path(raw_path: str) -> str:
    """Normalizes slashes and strips leading './' while preserving structure."""
    path = raw_path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _is_ignored_path(normalized_path: str) -> bool:
    lowered = normalized_path.lower()
    return any(bad in lowered for bad in _IGNORE_SUBSTRINGS)


def extract_error_locations(log_text: str, max_locations: int = 8) -> List[Dict[str, Any]]:
    """
    Extracts structured error locations (file path, line number, column, function,
    language hint) from compilation outputs, linters, bundlers, and runtime stack traces.
    """
    locations: List[Dict[str, Any]] = []
    seen = set()

    for pattern, lang, extractor in _LOCATION_PATTERNS:
        for match in pattern.finditer(log_text):
            raw_path, line_no, col_no, func_name = extractor(match)
            norm_path = _normalize_path(raw_path)
            if not norm_path or _is_ignored_path(norm_path):
                continue

            dedup_key = (norm_path, line_no)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            locations.append({
                "file_path": norm_path,
                "line": line_no,
                "column": col_no,
                "function": func_name,
                "language": lang,
            })
            if len(locations) >= max_locations:
                return locations

    return locations


def extract_file_paths(log_text: str, max_files: int = 5) -> list:
    """
    Scans a stack trace / compiler output / deploy log for real file paths,
    so the GitHub agent can fetch the files actually implicated in the error.

    Returns an ordered, de-duplicated list of up to `max_files` paths,
    with library/dependency paths filtered out.
    """
    locations = extract_error_locations(log_text, max_locations=max_files * 2)
    cleaned = []
    seen = set()

    for loc in locations:
        path = loc["file_path"]
        if path in seen:
            continue
        seen.add(path)
        cleaned.append(path)
        if len(cleaned) >= max_files:
            return cleaned

    if not cleaned:
        for raw_path in _GENERIC_PATTERN.findall(log_text):
            path = _normalize_path(raw_path)
            if not path or _is_ignored_path(path) or path in seen:
                continue
            seen.add(path)
            cleaned.append(path)
            if len(cleaned) >= max_files:
                break

    return cleaned


def extract_missing_modules(log_text: str) -> List[str]:
    """Extracts missing module/package names from ImportError / ModuleNotFoundError / bundler errors."""
    modules: List[str] = []
    seen = set()
    for pattern in _MISSING_MODULE_PATTERNS:
        for match in pattern.finditer(log_text):
            # ImportError has (symbol, package) — prefer package for dependency checks
            mod = match.group(2) if match.lastindex and match.lastindex >= 2 else match.group(1)
            mod = mod.strip()
            if mod and mod not in seen:
                seen.add(mod)
                modules.append(mod)
    return modules


def detect_error_type(log_text: str) -> dict:
    """
    Analyses a log or error output for high-level error category signals to guide
    agent specialisation decisions (covering both deployment and local code/compile errors).
    """
    is_oom = bool(_K8S_OOM_PATTERN.search(log_text))
    is_crashloop = bool(_K8S_CRASH_PATTERN.search(log_text))
    is_npm_failure = bool(_NPM_ERR_PATTERN.search(log_text))
    is_compile_error = bool(_COMPILE_ERROR_PATTERN.search(log_text))
    is_dependency_error = bool(_DEPENDENCY_ERROR_PATTERN.search(log_text))
    is_runtime_code_error = bool(_RUNTIME_CODE_ERROR_PATTERN.search(log_text))

    raw_exit_codes = _K8S_EXIT_PATTERN.findall(log_text)
    exit_codes = list({int(c) for c in raw_exit_codes})

    pod_matches = _K8S_POD_PATTERN.findall(log_text)
    pod_names = list(dict.fromkeys(pod_matches))[:5]

    locations = extract_error_locations(log_text)
    missing_modules = extract_missing_modules(log_text)

    is_deployment_error = bool(
        is_oom
        or is_crashloop
        or is_npm_failure
        or re.search(r'\b(?:docker|dockerfile|kubernetes|k8s|helm|kubectl|deployment|rollout|container)\b', log_text, re.IGNORECASE)
    )

    if is_oom or is_crashloop:
        primary_category = "deployment"
    elif is_dependency_error:
        primary_category = "dependency"
    elif is_compile_error:
        primary_category = "compilation"
    elif is_runtime_code_error:
        primary_category = "runtime_code"
    elif is_deployment_error:
        primary_category = "deployment"
    else:
        primary_category = "general"

    return {
        "is_oom": is_oom,
        "is_crashloop": is_crashloop,
        "is_npm_failure": is_npm_failure,
        "is_compile_error": is_compile_error,
        "is_dependency_error": is_dependency_error,
        "is_runtime_code_error": is_runtime_code_error,
        "is_deployment_error": is_deployment_error,
        "primary_category": primary_category,
        "exit_codes": exit_codes,
        "pod_names": pod_names,
        "missing_modules": missing_modules,
        "locations": locations,
    }
