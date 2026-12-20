import ast
import io
import json
import sys
import tokenize
from pathlib import Path

type Comment = dict[str, str | tuple[int, int]]
type FileComments = dict[str, str | list[Comment]]


def find_comments(source: str) -> list[Comment]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        {"text": token.string, "start": token.start, "end": token.end}
        for token in tokens
        if token.type == tokenize.COMMENT
    ]


def comments_of(file: str) -> FileComments:
    source = Path(file).read_text(encoding="utf-8")
    try:
        ast.parse(source)
        return {"comments": find_comments(source)}
    except (SyntaxError, tokenize.TokenError) as error:
        return {"error": str(error)}


def same_tree(entry: dict[str, str]) -> bool:
    original = Path(entry["file"]).read_text(encoding="utf-8")
    try:
        stripped_tree = ast.dump(ast.parse(entry["stripped"]))
    except SyntaxError:
        return False
    return ast.dump(ast.parse(original)) == stripped_tree


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    payload = json.load(sys.stdin)
    if mode == "comments":
        result: list[FileComments] | list[bool] = [comments_of(file) for file in payload]
    elif mode == "verify":
        result = [same_tree(entry) for entry in payload]
    else:
        sys.stderr.write("usage: python_comments.py comments|verify < payload.json\n")
        return 2
    json.dump(result, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
