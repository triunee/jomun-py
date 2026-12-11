# 조문.py — 개인 확장 (ext/retrieval-heldout)

AI 기본법 QA `/ask`의 검색 단계를 팀 프로젝트(2026-10-07 ~ 10-08) 위에서 개인적으로 확장하는 포크입니다. 범위는 법률 QA의 **저장소(Qdrant, 이후 Neo4j)와 검색 단계**뿐입니다. LLM 답변·프롬프트, `/api/build`, Rule Engine, 특성 추출, 화면은 고치지 않습니다.

## 불변 규칙

어기면 그 결과는 무효로 봅니다. 일부는 `.claude/hooks/guard_files.py`와 `.claude/settings.json`이 자동으로 막습니다.

1. `main`에 커밋하지 않는다. 작업은 `ext/retrieval-heldout` 브랜치에서 한다. 원본 저장소(`upstream`)에는 push하지 않는다. *(deny 규칙)* `main`에는 사용자가 GitHub에서 포크 안 PR을 "Create a merge commit"으로 머지할 때만 확장이 들어간다(squash·rebase 금지: 봉인 문서가 커밋 해시를 인용함). 팀 프로젝트의 원래 상태는 브랜치 `team-main`과 태그 `team-final`(`23b1a57`)이 기준점이다.
2. held-out(`data/eval/qa_heldout_v2.jsonl`)과 사전 등록(`docs/ext/02_prereg.md`)은 봉인 커밋 뒤에 고치지 않는다. 고쳐야 하면 새 파일과 새 사전 등록을 만든다. *(hook: 커밋된 뒤에는 수정 차단)*
3. held-out 평가는 사전 등록에 적은 조건마다 한 번만 한다. 봉인 전에는 새 질문으로 검색을 돌리지 않는다.
4. 팀이 저장한 결과 파일(`docs/*.json`, `docs/evaluation.md`)과 기존 평가셋(`data/eval/qa_golden.jsonl`, `qa_heldout.jsonl`, `cases.json`, `heldout_cases.json`)은 덮어쓰지 않는다. 내 결과는 `docs/ext/`에 둔다. *(hook)*
5. 돌리지 않은 측정을 결과로 적지 않는다. 표의 칸은 측정값 / `미실행`으로 나눈다.
6. 팀 코드를 고치는 커밋과 확장 커밋을 섞지 않는다. 하네스 파일(`CLAUDE.md`, `.claude/`)도 별도 커밋 하나로 둔다.
7. `.env`와 API 키를 읽거나 적지 않는다. 키는 사용자가 `.env`에 직접 넣는다. *(deny 규칙 + hook)*

## 폴더 지도

| 위치 | 누구 것 | 내용 |
|---|---|---|
| `app/`, `scripts/*.py`(ext_ 아닌 것), `tests/`, `data/` | 팀 | 원래 코드와 데이터. 고칠 때는 별도 커밋 |
| `docs/*.json`, `docs/*.md` | 팀 | 팀이 저장한 결과·기획 문서. 수정 금지 |
| `scripts/ext_*.py` | 확장 | 재현·적재·평가 보조 스크립트 |
| `app/rag/graph_store.py` | 확장 (WP4) | Neo4j 확장 검색 |
| `data/eval/qa_heldout_v2.jsonl` | 확장 (WP2) | 봉인할 held-out 40문항 |
| `docs/ext/` | 확장 | 재현 표, Qdrant 구성, 사전 등록, 단계별 결과 |
| `CLAUDE.md`, `.claude/` | 확장 (하네스) | 규칙, 권한, hook, 명령, 서브에이전트 |

작업 순서와 각 묶음의 완료 기준은 개인 기획안(저장소 밖에 둠)의 5절을 따릅니다. WP0 → WP1 → WP2 → WP3 → WP4.

## 명령

```bash
source .venv/bin/activate
FEATURE_EXTRACTOR=heuristic python -m pytest -q   # 271개 (팀 261 + 확장). 키가 있으면 /api/build 스냅샷 1개가 건너뜀
docker compose -f docker-compose.qdrant.yml up -d qdrant   # Qdrant 서버 (WP1)
QDRANT_URL=http://localhost:6333 python -m scripts.ext_qdrant_ingest --collection ai_basic_law_qa --text-mode lead
python -m scripts.ingest                  # Chroma 1,769청크 (로컬 해싱 임베딩)
python -m scripts.ingest_qa               # Qdrant 395청크 (.env: OPENAI_API_KEY, QA_EMBEDDING_PROVIDER=openai)
python -m scripts.evaluate_qa --output docs/ext/<파일>.json
python -m scripts.compare_vectordb --output docs/ext/<파일>.json
```

- `scripts.compare_bm25`에는 `--output`이 없어 그대로 돌리면 `docs/bm25_compare.json`을 덮어씁니다. 출력 경로를 따로 주는 확장 스크립트를 씁니다. `compare_vectordb`도 `--output` 없이 돌리지 않습니다. *(hook이 막음)*
- Qdrant 로컬 모드는 한 프로세스만 저장소를 엽니다. 적재·평가 중에는 API 서버를 띄우지 않습니다.
- `/check`: pytest와 재현 스크립트를 돌려 통과 / 실패 / 미실행 표로 보고합니다 (Sonnet).
- `metric-verifier` 서브에이전트: 결과 JSON의 순위 목록과 `gold_ids`만으로 지표를 다시 계산해 대조합니다 (읽기 전용).

## 진행 순서

1. 관련 코드와 기획안의 해당 묶음을 읽고, 지금 구조를 5줄 이내로 요약한다.
2. 작은 단위로 바꾼다. 개인 포크라 팀 코드(`app/`, `ext_`가 아닌 `scripts/`, `tests/`)도 묻지 않고 고쳐도 된다. 다만 팀 코드 커밋은 따로 만들고(규칙 6), 팀 테스트를 고칠 때는 왜 바꿨는지 테스트 주석과 보고에 적는다. 기능이 깨진 것을 테스트를 고쳐 덮지 않는다.
3. 단위마다 테스트나 재현 스크립트로 확인한다. 검증을 끝에 몰아서 하지 않는다.
4. 아래 형식으로 보고하고, 묶음이 끝나면 진행 기록을 저장소 밖 개인 노트에 남긴다.

## 멈추고 물어볼 때

아래 상황에서는 진행하지 말고 사용자에게 묻는다.

- 팀 테스트가 깨졌는데 기능 쪽 문제인지 테스트 쪽 문제인지 판단이 서지 않을 때
- 재현 수치나 held-out 결과가 예상과 크게 다르거나, 원인을 모르는 차이가 남을 때
- 임베딩 API 호출이 계획보다 많아지거나 429·인증 오류가 날 때
- push, `docker compose`, 의존성 추가, 컬렉션 삭제처럼 되돌리기 어렵거나 밖으로 나가는 일이 필요할 때
- 범위가 LLM 답변·프롬프트, `/api/build`, 화면으로 번질 때
- 끝 기준이 애매할 때

멈출 때는 `멈춘 이유 / 선택지(안전한 우회, 승인 후 진행, 범위에서 제외) / 추천 하나`로 보고한다.

## 완료 기준과 보고

- 테스트가 통과하고, 결과 수치는 `docs/ext/`의 JSON에서만 옮겨 적는다.
- 새 수치를 문서에 적기 전에 `metric-verifier`로 한 번 대조한다.
- 보고는 항상 네 칸으로 한다. 검증 칸은 통과 / 실패 / 미실행으로 나누고, 추정은 "추정"이라고 적는다.

```
완료한 것:
검증한 것:
남은 위험:
다음 행동:
```

## 모델 사용

결과 품질이 달라지는 판단은 Opus, 정해진 절차를 실행·요약하는 일은 Sonnet.

| Opus (세션 모델) | Sonnet |
|---|---|
| held-out 질문·정답 작성, 사전 등록, 컬렉션·그래프 설계, 결과 해석, `metric-verifier` | pytest·적재·평가 실행과 요약(`/check`), 재현 표 채우기 |

출력이 긴 실행(pytest, 적재, 평가)은 Sonnet 서브에이전트나 `/check`로 넘겨 세션 문맥을 아낍니다.

## 커밋

- 커밋과 push는 사용자가 요청할 때만 합니다.
- 커밋 메시지 앞에 묶음을 적습니다. 예: `ext(wp0): ...`, `harness: ...`
