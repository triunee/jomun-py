#!/usr/bin/env python3
"""PreToolUse hook: 지켜야 할 파일을 고치거나 덮어쓰는 도구 호출을 막는다.

표준 라이브러리만 쓴다. exit 2 + stderr = 호출을 막고 그 문장을 Claude에게 보여 준다.
입력을 읽지 못하면 막지 않고 통과한다 (hook 오류가 작업을 멈추게 하지 않는다).
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ENV_RE = re.compile(r"(^|/)\.env(\.(?!example$)[^/]*)?$")

# (경로 정규식, 이유) — 이유가 곧 Claude가 읽는 안내다.
ALWAYS = [
    (ENV_RE, ".env는 다루지 않는다. 키는 사용자가 직접 넣는다 (.env.example만 수정 가능)"),
    (re.compile(r"^docs/[^/]+\.json$"),
     "팀이 저장한 결과 파일이다. 내 결과는 docs/ext/ 아래 새 파일로 저장한다"),
    (re.compile(r"^docs/evaluation\.md$"), "팀 평가 문서다. 내 기록은 docs/ext/에 새 문서로 쓴다"),
    (re.compile(r"^data/eval/(qa_golden\.jsonl|qa_heldout\.jsonl|cases\.json|heldout_cases\.json)$"),
     "기존 평가셋이다. 바꿔야 하면 새 이름의 파일을 만든다"),
]
# 커밋(봉인)된 뒤에는 고칠 수 없는 파일.
SEALED = [
    (re.compile(r"^data/eval/qa_heldout_v2\.jsonl$"),
     "봉인된 held-out이다. 고쳐야 하면 qa_heldout_v3.jsonl과 새 사전 등록 문서를 만든다"),
    (re.compile(r"^docs/ext/02_prereg\.md$"),
     "봉인된 사전 등록이다. 바꿔야 하면 새 사전 등록 문서(예: 02_prereg_v2.md)를 만든다"),
    (re.compile(r"^data/eval/qa_heldout_v3\.jsonl$"),
     "봉인된 held-out v3이다. 고쳐야 하면 qa_heldout_v4.jsonl과 새 사전 등록 문서를 만든다"),
    (re.compile(r"^docs/ext/06_prereg_v3\.md$"),
     "봉인된 사전 등록 v3이다. 바꿔야 하면 새 사전 등록 문서를 만든다"),
]

# Bash: 출력 경로를 주지 않으면 팀 결과 파일을 덮어쓰는 스크립트.
OVERWRITING_SCRIPTS = [
    (re.compile(r"(-m\s+scripts\.compare_bm25\b|python\S*\s+scripts/compare_bm25\.py)"),
     "scripts.compare_bm25는 --output이 없어 docs/bm25_compare.json을 덮어쓴다. "
     "출력 경로를 주는 scripts/ext_reproduce.py를 쓴다"),
    (re.compile(r"(-m\s+scripts\.compare_vectordb\b|python\S*\s+scripts/compare_vectordb\.py)(?!.*--output)"),
     "scripts.compare_vectordb는 --output 없이 돌리면 docs/vectordb_compare.json을 덮어쓴다. "
     "--output docs/ext/<파일>.json을 준다"),
]
ENV_TOKEN = re.compile(r"(^|[\s/'\"=<>|;&(])\.env(?!\.example)(\.[\w.-]+)?($|[\s'\";|&)>])")
ENV_OK = re.compile(r"^\s*(test\s+-[ef]\s+\.env|\[\s+-[ef]\s+\.env\s+\])\s*(&&|\|\||;|$)")
WRITE_VERBS = re.compile(r"(>|\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+-i|\btruncate\b|git\s+(checkout|restore)\b)")


def block(reason: str) -> None:
    print(f"차단: {reason}", file=sys.stderr)
    sys.exit(2)


def committed(root: Path, relative: str) -> bool:
    try:
        res = subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"HEAD:{relative}"],
                             capture_output=True, timeout=5)
        return res.returncode == 0
    except Exception:
        return False


def check_path(root: Path, base: Path, raw: str) -> None:
    path = Path(raw) if Path(raw).is_absolute() else base / raw
    try:
        relative = path.resolve().relative_to(root).as_posix()
    except ValueError:
        return  # 저장소 밖
    for pattern, reason in ALWAYS:
        if pattern.search(relative):
            block(f"{relative} — {reason}")
    for pattern, reason in SEALED:
        if pattern.search(relative) and committed(root, relative):
            block(f"{relative} — {reason}")


def check_bash(root: Path, command: str) -> None:
    if ENV_TOKEN.search(command) and not ENV_OK.search(command):
        block(".env를 읽거나 쓰는 명령이다. 존재 확인만 필요하면 `test -f .env`를 쓴다")
    for pattern, reason in OVERWRITING_SCRIPTS:
        if pattern.search(command):
            block(reason)
    if WRITE_VERBS.search(command):
        protected = [p for p, _ in ALWAYS[1:]] + [p for p, _ in SEALED]
        for token in re.findall(r"[\w./-]+", command):
            token = token.lstrip("./") if token.startswith("./") else token
            for pattern in protected:
                if pattern.search(token) and (pattern not in [p for p, _ in SEALED] or committed(root, token)):
                    block(f"{token} — 보호 파일을 셸 명령으로 바꾸려 한다. 새 파일을 docs/ext/ 아래에 만든다")


def repo_root() -> Path:
    """저장소 루트 = 이 스크립트가 든 저장소(.claude/hooks/의 두 단계 위).

    CLAUDE_PROJECT_DIR(폴더를 옮기면 옛 경로로 남는다)이나 작업 폴더(다른 git 저장소일 수 있다)에
    기대지 않는다. 둘 중 하나라도 틀리면 보호 파일이 "저장소 밖"으로 보여 모두 통과하기 때문이다.
    """
    return Path(__file__).resolve().parents[2]


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    root = repo_root()
    base = Path(payload.get("cwd") or root)
    tool = payload.get("tool_name", "")
    data = payload.get("tool_input") or {}
    if tool == "Bash":
        check_bash(root, data.get("command") or "")
        return 0
    raw = data.get("file_path") or data.get("notebook_path")
    if raw:
        check_path(root, base, raw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
