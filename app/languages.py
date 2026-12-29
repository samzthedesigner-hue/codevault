from pathlib import PurePosixPath

EXTENSIONS = {
    ".py":"Python", ".pyi":"Python", ".js":"JavaScript", ".jsx":"JavaScript",
    ".mjs":"JavaScript", ".cjs":"JavaScript", ".ts":"TypeScript", ".tsx":"TypeScript",
    ".java":"Java", ".kt":"Kotlin", ".kts":"Kotlin", ".swift":"Swift",
    ".c":"C", ".h":"C/C++ Header", ".cc":"C++", ".cpp":"C++", ".cxx":"C++",
    ".hpp":"C++", ".hh":"C++", ".cs":"C#", ".go":"Go", ".rs":"Rust",
    ".php":"PHP", ".rb":"Ruby", ".html":"HTML", ".htm":"HTML", ".css":"CSS",
    ".scss":"SCSS", ".sass":"Sass", ".vue":"Vue", ".svelte":"Svelte",
    ".sh":"Shell", ".bash":"Shell", ".sql":"SQL", ".xml":"XML",
    ".json":"JSON", ".yaml":"YAML", ".yml":"YAML", ".toml":"TOML",
    ".dart":"Dart", ".ex":"Elixir", ".exs":"Elixir", ".erl":"Erlang",
    ".hs":"Haskell", ".lua":"Lua", ".pl":"Perl", ".r":"R",
    ".scala":"Scala", ".clj":"Clojure", ".groovy":"Groovy",
    ".gradle":"Gradle", ".mk":"Make", ".md":"Markdown", ".ipynb":"Jupyter Notebook"
}
IGNORE_DIRS = {".git","node_modules","vendor","__pycache__",".venv","venv","dist","build","target",".gradle"}
def language_for_path(path: str) -> str:
    return EXTENSIONS.get(PurePosixPath(path).suffix.lower(), "")
def should_ignore(path: str) -> bool:
    return any(part in IGNORE_DIRS for part in PurePosixPath(path).parts)
