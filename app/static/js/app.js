// app.js — 화면 전환과 서비스 점검 · 법률 질문 화면
//
// 주소: (없음)/#check 서비스 점검 입력 │ #ask 법률 질문 입력 │ #result 결과 │ #library[:조문ID] 법령 찾기
// 결과는 sessionStorage에 두고 history.state.id로 찾는다. 새로고침과 뒤로 가기에서도 결과가 남는다.
(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => document.querySelectorAll(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // 결과 화면에 나오는 순서이기도 하다
  const STATUS = {
    REQUIRED: { name: "필수 검토", cls: "required" },
    REVIEW: { name: "추가 확인 필요", cls: "review" },
    CONDITIONAL: { name: "조건부", cls: "conditional" },
    SHOULD: { name: "노력 의무", cls: "review" },
    MATCH: { name: "관련 영역", cls: "review" },
    OPPORTUNITY: { name: "활용 가능", cls: "reference" },
    INFO: { name: "참고", cls: "reference" },
    OUT_OF_SCOPE: { name: "적용 범위 밖", cls: "reference" },
  };
  const MODES = {
    build: {
      hash: "#check", limit: 500, submit: "점검하기", loading: "점검하는 중…",
      title: "<strong>어떤 AI 서비스</strong>를 만들고 있나요?",
      lead: "서비스를 설명하면 AI 기본법에서 검토할 의무와 할 일을 정리해 드려요.",
      placeholder: "누가 쓰는지, AI가 무엇을 판단하거나 만드는지 적어 주세요.",
      empty: "서비스 설명을 입력해 주세요.", label: "점검한 서비스", edit: "설명 고치기",
      examples: [
        ["채용 서류 평가", "AI가 채용 서류를 점수화하고 인사담당자가 최종 결정하는 서비스"],
        ["마케팅 이미지 생성", "생성형 AI로 쇼핑몰 마케팅 이미지를 제작해 주는 서비스"],
        ["해외 기업의 번역 앱", "국내 영업소가 없는 해외 기업이 한국 이용자에게 제공하는 LLM 기반 번역 앱"],
      ],
    },
    ask: {
      hash: "#ask", limit: 1000, submit: "질문하기", loading: "답변을 찾는 중…",
      title: "<strong>AI 기본법</strong>에서 무엇이 궁금한가요?",
      lead: "궁금한 내용을 물어보면 근거 조문과 함께 답해 드려요.",
      placeholder: "예: 생성형 AI를 쓴다는 사실을 이용자에게 언제 알려야 하나요?",
      empty: "질문을 두 글자 이상 입력해 주세요.", label: "질문", edit: "질문 고치기",
      examples: [
        ["고지 의무", "생성형 AI 고지 의무가 궁금해요"],
        ["고영향 AI", "고영향 AI가 무엇인가요?"],
        ["국내대리인", "국내대리인은 언제 지정해야 하나요?"],
      ],
    },
  };

  const state = { mode: "build", rec: null, busy: false, attachment: "", attachmentName: "", graph: null, graphLoading: null, doc: "", note: "" };

  // ── 공통 ───────────────────────────────────────
  const records = (item) => (Array.isArray(item?.records) ? item.records : []);
  const status = (item) => STATUS[item.status] || STATUS.INFO;
  const badge = (item) => `<span class="status-badge status-${status(item).cls}">${status(item).name}</span>`;
  const countOf = (result, key) => result.items.filter((i) => i.status === key).length;
  const sourceName = (item) => {
    const r = records(item)[0];
    return r ? `${r.doc_short || ""} ${r.ref_label || ""}`.trim() : item.label;
  };
  // 판정 근거 문장에 섞인 내부 상태 이름을 화면용 한국어로 바꾼다
  const WORDS = { REQUIRED: "필수 검토", CONDITIONAL: "조건부", REVIEW: "추가 확인 필요", SHOULD: "노력 의무", MUST: "의무", MAY: "선택",
    INDIRECT: "간접 제재", DIRECT: "직접 제재", EXTERNAL: "데이터 범위 밖", TREAT_AS: "간주" };
  const plain = (s) => String(s ?? "").replace(/\s*\(penalty: NONE\)/g, "")
    .replace(/(?<![A-Za-z_])[A-Z][A-Z_]+(?![A-Za-z_])/g, (w) => WORDS[w] || w);

  function toast(message) {
    const t = $("#toast");
    t.textContent = message;
    t.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove("show"), 3600);
  }

  async function api(path, body) {
    let res;
    try {
      res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch {
      throw new Error("서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
      error.status = res.status;
      throw error;
    }
    return data;
  }

  // ── 결과 보관 ───────────────────────────────────
  const STORE = "jomun:results";
  function loadAll() {
    try { return JSON.parse(sessionStorage.getItem(STORE)) || []; } catch { return []; }
  }
  function save(rec) {
    const list = [rec, ...loadAll().filter((r) => r.id !== rec.id)].slice(0, 8);
    while (list.length) {
      try { sessionStorage.setItem(STORE, JSON.stringify(list)); return; } catch { list.pop(); }   // 용량이 차면 오래된 것부터 버린다
    }
  }

  // ── 화면 전환 ───────────────────────────────────
  function navigate(hash, st = null) {
    history.pushState(st, "", hash);
    route();
    window.scrollTo(0, 0);
  }

  function route() {
    const [name, ...rest] = decodeURIComponent(location.hash.slice(1)).split(":");
    let view = "home";
    if (name === "library") view = "library";
    if (name === "result") {
      const id = history.state?.id;
      const rec = state.rec?.id === id ? state.rec : loadAll().find((r) => r.id === id);
      if (rec) { state.rec = rec; state.note = ""; view = "results"; }
      else history.replaceState(null, "", MODES.build.hash);
    }
    $("#home-view").hidden = view !== "home";
    $("#results-view").hidden = view !== "results";
    $("#library").hidden = view !== "library";
    if (view === "home") setMode(name === "ask" ? "ask" : "build");
    if (view === "results") renderResult();
    if (view === "library") rest.length ? showLibraryGraph(rest.join(":")) : showLibraryList();
    const active = view === "home" ? state.mode : view === "results" ? state.rec.mode : "library";
    $$("[data-nav]").forEach((a) => (a.dataset.nav === active ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  }

  // ── 첫 화면 ─────────────────────────────────────
  const payload = () => $("#home-input").value.trim() + state.attachment;

  function setMode(mode) {
    state.mode = mode;
    const m = MODES[mode];
    $("#home-title").innerHTML = m.title;
    $("#home-lead").textContent = m.lead;
    $("#home-input").placeholder = m.placeholder;
    $("#home-submit").textContent = state.busy ? m.loading : m.submit;
    $$(".mode-switch [data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
    $("#examples").innerHTML = m.examples.map(([t, q], i) => `<button type="button" data-example="${i}"><b>${esc(t)}</b>${esc(q)}</button>`).join("");
    showError("");
    renderAttachment();
  }

  function updateInput() {
    const n = payload().length, limit = MODES[state.mode].limit, over = n > limit;
    const count = $("#home-count");
    count.textContent = `${n} / ${limit}자`;
    count.classList.toggle("over", over);
    const q = $("#home-input").value;
    const question = /(무엇|뭐|뜻|정의|궁금|제\s*\d+\s*조|[나까가]요\s*\?)/.test(q) && !/(우리|저희|회사|만들|개발|운영|제공하|서비스)/.test(q);
    $("#mode-hint").hidden = state.mode !== "build" || !question;
  }

  function showError(message) {
    $("#home-error").textContent = message;
    $("#home-error").hidden = !message;
  }

  function renderAttachment() {
    const el = $("#attachment");
    el.hidden = !state.attachment;
    el.innerHTML = state.attachment ? `<span>${esc(state.attachmentName)}</span><button type="button" data-remove-attachment>첨부 제거</button>` : "";
    updateInput();
  }

  function clearAttachment() {
    state.attachment = state.attachmentName = "";
    $("#text-file").value = "";
    renderAttachment();
  }

  async function attachFile(file) {
    if (!file) return;
    const content = file.size > 2000 ? null : await file.text();
    if (content === null || content.length > 450) { showError("텍스트 첨부는 450자 이내만 지원합니다."); $("#text-file").value = ""; return; }
    state.attachment = `\n첨부 파일 ${file.name}: ${content}`;
    state.attachmentName = file.name;
    showError("");
    renderAttachment();
  }

  function setBusy(busy) {
    state.busy = busy;
    const m = MODES[state.mode], b = $("#home-submit");
    b.disabled = busy;
    b.textContent = busy ? m.loading : m.submit;
    $$("#examples button, .answer-options button").forEach((x) => (x.disabled = busy));
  }

  async function submit() {
    if (state.busy) return;
    const mode = state.mode, m = MODES[mode], query = $("#home-input").value.trim(), text = payload();
    if (query.length < (mode === "ask" ? 2 : 1)) { showError(m.empty); $("#home-input").focus(); return; }
    if (text.length > m.limit) { showError(`${m.limit}자까지 입력할 수 있어요. 지금은 ${text.length}자예요.`); return; }
    showError("");
    setBusy(true);
    try {
      const rec = { id: `${Date.now()}`, mode, query, attachment: state.attachment, attachmentName: state.attachmentName, answers: {}, questions: [], checks: [], notice: "" };
      if (mode === "build") {
        rec.result = await api("/api/build", { spec: text, answers: {} });
        collectQuestions(rec);
      } else await askLaw(rec, text);
      save(rec);
      state.rec = rec;
      navigate("#result", { id: rec.id });
    } catch (e) {
      showError(e.message);
    } finally {
      setBusy(false);
    }
  }

  // 답변을 만들지 못하면 조문 원문 검색으로 대신하고, 그 사실을 결과 화면에 계속 남긴다
  async function askLaw(rec, question) {
    let notice = "";
    try {
      rec.result = await api("/ask", { question });
      if (rec.result.sources?.length) return;
      notice = rec.result.answer;
    } catch (e) {
      if (e.status !== 502 && e.status !== 503) throw e;
      notice = "지금은 답변 생성 기능에 연결할 수 없어요.";
    }
    rec.result = await api("/api/law-search", { question });
    rec.notice = rec.result.sources?.length ? `${notice} 대신 질문과 관련된 조문 원문을 찾았어요. 적용 여부는 판단하지 않은 결과예요.` : rec.result.answer;
  }

  // ── 결과 (공통) ─────────────────────────────────
  function renderResult() {
    const rec = state.rec, m = MODES[rec.mode];
    $("#query-label").textContent = m.label;
    $("#query-text").textContent = rec.query + (rec.attachmentName ? ` (첨부: ${rec.attachmentName})` : "");
    $("#edit-query").textContent = m.edit;
    rec.mode === "build" ? renderBuild() : renderAnswer();
  }

  // ── 서비스 점검 결과 ─────────────────────────────
  function collectQuestions(rec) {
    for (const item of rec.result.items) {
      const q = item.question;
      if (q?.options?.length && !rec.questions.some((x) => x.id === q.id)) rec.questions.push({ id: q.id, text: q.text, help: q.help, options: q.options });
    }
  }

  // 답을 고르면 판정에서 질문이 사라지기도 하므로, 답한 질문은 따로 남겨 두고 바꿀 수 있게 한다
  function visibleQuestions(rec) {
    const live = new Set(rec.result.items.map((i) => i.question?.id).filter(Boolean));
    return rec.questions.filter((q) => live.has(q.id) || rec.answers[q.id]);
  }

  function selectedItem(rec) {
    const items = rec.result.items;
    return items.find((i) => i.key === rec.selected)
      || Object.keys(STATUS).map((s) => items.find((i) => i.status === s)).find(Boolean) || items[0];
  }

  function renderBuild() {
    const rec = state.rec, items = rec.result.items, required = countOf(rec.result, "REQUIRED");
    const questions = visibleQuestions(rec), open = questions.filter((q) => !rec.answers[q.id]).length;
    const groups = Object.keys(STATUS).map((s) => [s, items.filter((i) => i.status === s)]).filter(([, list]) => list.length);
    const lead = open ? `아래 질문 ${open}개에 답하면 판정이 더 분명해져요.`
      : countOf(rec.result, "CONDITIONAL") ? "조건부 항목은 조건에 해당하는지 확인해 주세요." : "아래 항목에서 근거와 할 일을 확인해 주세요.";
    const current = selectedItem(rec);
    $("#result-body").innerHTML = `
      <section class="summary">
        <h1>${required ? `지금 바로 검토할 의무는 <em>${required}건</em>이에요` : "지금 정보로는 필수 검토 항목이 없어요"}</h1>
        <p>${lead}</p>
        <p class="change-note" role="status">${esc(state.note)}</p>
        <ul class="counts">${groups.map(([s, list]) => `<li class="status-badge status-${STATUS[s].cls}">${STATUS[s].name} ${list.length}</li>`).join("")}</ul>
        ${questions.length ? `<div class="questions">${questions.map((q, i) => renderQuestion(q, i, rec.answers[q.id])).join("")}</div>` : ""}
      </section>
      <div class="results-grid">
        <section class="panel item-list" id="item-list" aria-label="점검 항목">${groups.map(([s, list]) => `
          <h2><span class="status-badge status-${STATUS[s].cls}">${STATUS[s].name}</span><span>${list.length}건</span></h2>
          ${list.map((i) => `<button class="item-row" type="button" data-item="${esc(i.key)}" ${i === current ? 'aria-current="true"' : ""}><strong>${esc(i.summary)}</strong><small>${esc(sourceName(i))}</small></button>`).join("")}`).join("")}
        </section>
        <section class="panel guide" id="guide" aria-label="선택한 항목" tabindex="-1">${current ? renderGuide(current) : ""}</section>
      </div>`;
  }

  function renderQuestion(q, index, answer) {
    return `<fieldset class="question ${answer ? "answered" : ""}">
      <legend><span>질문 ${index + 1}</span> ${esc(q.text)}</legend>
      <div class="answer-options">${q.options.map((o) => `<button type="button" data-question="${esc(q.id)}" data-answer="${esc(o.value)}" aria-pressed="${answer === o.value}">${esc(o.label)}</button>`).join("")}</div>
      ${q.help ? `<details><summary>왜 묻나요?</summary><p>${esc(q.help)}</p></details>` : ""}
      ${answer ? `<button class="text-button" type="button" data-question="${esc(q.id)}" data-answer="">답변 취소</button>` : ""}
    </fieldset>`;
  }

  function todoOf(item) {
    if (item.checklist?.length) return item.checklist;
    return (state.rec.result.todo || []).filter((t) => t.key === item.key).map((t) => `${t.title}: ${t.desc}`);
  }

  function renderGuide(item) {
    const rec = state.rec, todo = todoOf(item), notes = (item.notes || []).filter(Boolean), recs = records(item);
    const asks = item.question && !rec.answers[item.question.id];
    return `
      <button class="text-button back-to-list" type="button" data-back-to-list>← 항목 목록으로</button>
      ${badge(item)}
      <h2>${esc(item.summary)}</h2>
      <p class="law-source">${esc(sourceName(item))}</p>
      ${asks ? '<p class="guide-note">위 질문에 답하면 이 항목의 판정이 정해져요.</p>' : ""}
      ${todo.length ? `<div class="guide-head"><h3>할 일</h3><button class="outline-button" type="button" data-copy>할 일 복사</button></div>
      <ul class="checklist">${todo.map((c, i) => `<li><label><input type="checkbox" data-check="${i}" ${rec.checks.includes(`${item.key}:${i}`) ? "checked" : ""}><span>${esc(plain(c))}</span></label></li>`).join("")}</ul>` : ""}
      ${notes.length ? `<details class="fold" ${todo.length ? "" : "open"}><summary>이렇게 판정한 이유</summary><ul>${notes.map((n) => `<li>${esc(plain(n))}</li>`).join("")}</ul></details>` : ""}
      ${recs.map((r, i) => `<details class="fold" ${i ? "" : "open"}><summary>${i ? "함께 볼 조문" : "조문 원문"} <small>${esc(r.doc_short)} ${esc(r.ref_label || r.title)}</small></summary><p class="law-text">${esc(r.text || "표시할 조문 원문이 없습니다.")}</p></details>`).join("")}
      ${recs.length ? `<details class="fold" data-graph><summary>연결된 조문 보기</summary><div class="graph-slot"></div></details>` : ""}`;
  }

  async function answerQuestion(id, value) {
    if (state.busy) return;
    const rec = state.rec, answers = { ...rec.answers };
    value ? (answers[id] = value) : delete answers[id];
    if (id === "domestic_office" && value !== "no") delete answers.threshold;   // 국내 영업소가 있으면 묻지 않는 후속 질문
    const before = countOf(rec.result, "REQUIRED");
    setBusy(true);
    try {
      rec.result = await api("/api/build", { spec: rec.query + rec.attachment, answers });
      rec.answers = answers;
      collectQuestions(rec);
      save(rec);
      if (state.rec !== rec || $("#results-view").hidden) return;
      const after = countOf(rec.result, "REQUIRED");
      state.note = `답변을 반영했어요. ${before === after ? `필수 검토는 그대로 ${after}건이에요.` : `필수 검토가 ${before}건에서 ${after}건으로 바뀌었어요.`}`;
      renderBuild();
      const target = [...$$("[data-question]")].find((b) => b.dataset.question === id && (!value || b.dataset.answer === value));
      target?.focus({ preventScroll: true });
    } catch (e) {
      toast(e.message);
    } finally {
      setBusy(false);
    }
  }

  function selectItem(key) {
    state.rec.selected = key;
    save(state.rec);
    $$("[data-item]").forEach((b) => (b.dataset.item === key ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")));
    const guide = $("#guide");
    guide.innerHTML = renderGuide(selectedItem(state.rec));
    if (matchMedia("(max-width: 950px)").matches) {   // 한 줄 배치에서는 상세가 목록 아래에 있어 직접 옮겨 준다
      guide.scrollIntoView({ block: "start" });
      guide.focus({ preventScroll: true });
    }
  }

  async function copyTodo() {
    const item = selectedItem(state.rec);
    const text = [`${item.summary} (${sourceName(item)})`, ...todoOf(item).map((c) => `- [ ] ${plain(c)}`)].join("\n");
    try { await navigator.clipboard.writeText(text); toast("할 일을 복사했어요."); }
    catch { toast("복사하지 못했어요. 할 일을 직접 선택해 복사해 주세요."); }
  }

  // ── 법률 질문 결과 ───────────────────────────────
  // 답변의 [S3] 표기를 오른쪽 근거 목록의 순번으로 바꾼다
  function withRefs(text, sources) {
    return esc(text).replace(/\s*\[S(\d+)\]/g, (all, n) => {
      const i = sources.findIndex((s) => s.source_id === `S${n}`);
      return i < 0 ? all : `<button class="ref" type="button" data-ref="${i}" aria-label="근거 ${i + 1} 보기">${i + 1}</button>`;
    });
  }

  function renderAnswerText(text, sources) {
    return String(text || "").split(/\n+/).map((s) => s.trim()).filter(Boolean).map((block) => {
      const head = block.match(/^\W{0,4}(조문의 의미|개발 시 확인할 조건 또는 작업|개발 시 확인할 조건|개발 시 확인할 작업)\W{0,4}?(?:[:：]\s*\**\s*|\**$)/);
      const body = head ? block.slice(head[0].length).trim() : block;
      const title = head ? `<h2>${head[1]}</h2>` : "";
      const parts = body.split(/(?:^|\s)(?=\d{1,2}\)\s)/).filter(Boolean);
      const first = parts.findIndex((p) => /^1\)\s/.test(p));
      const listed = first >= 0 && parts.slice(first).length > 1 && parts.slice(first).every((p, i) => p.startsWith(`${i + 1}) `));
      if (!listed) return title + (body ? `<p>${withRefs(body, sources)}</p>` : "");
      const intro = parts.slice(0, first).join(" ");
      return `${title}${intro ? `<p>${withRefs(intro, sources)}</p>` : ""}<ol>${parts.slice(first).map((p) => `<li>${withRefs(p.replace(/^\d+\)\s/, ""), sources)}</li>`).join("")}</ol>`;
    }).join("");
  }

  function renderAnswer() {
    const { result, notice } = state.rec, sources = result.sources || [];
    $("#result-body").innerHTML = `<div class="answer-grid">
      <section class="panel answer" aria-label="답변">
        <h1>${notice ? (sources.length ? "관련 조문을 찾았어요" : "관련 조문을 찾지 못했어요") : "답변"}</h1>
        ${notice ? `<p class="guide-note">${esc(notice)}</p>` : renderAnswerText(result.answer, sources)}
        ${result.mode === "service" ? "" : '<p class="next-step">내 서비스에 적용되는지 알고 싶다면 <a href="#check">서비스 점검하기</a></p>'}
      </section>
      <section class="panel sources-panel" aria-label="근거 조문">
        <h2>근거 조문 ${sources.length}개</h2>
        ${sources.map((s, i) => `<article class="source-card" id="source-${i}" tabindex="-1">
          <h3><span class="ref">${i + 1}</span>${esc(s.document)} ${esc(s.article)}</h3>
          <p class="law-text">${esc(s.content)}</p>
          <a href="#library:${encodeURIComponent(s.chunk_id)}" data-graph-link="${esc(s.chunk_id)}" hidden>관계도에서 보기</a>
        </article>`).join("") || '<p class="muted">표시할 조문이 없습니다. 법령 이름이나 핵심 용어로 다시 질문해 주세요.</p>'}
      </section></div>`;
    ensureGraph().then((g) => {
      const ids = new Set(g.nodes.map((n) => n.id));
      $$("[data-graph-link]").forEach((a) => (a.hidden = !ids.has(a.dataset.graphLink)));
    }).catch(() => {});
  }

  function showSource(i) {
    const card = $(`#source-${i}`);
    $$(".source-card").forEach((c) => c.classList.toggle("on", c === card));
    card.scrollIntoView({ block: "nearest" });
    card.focus({ preventScroll: true });
  }

  // ── 연결된 조문 (작은 관계도) ─────────────────────
  async function ensureGraph() {
    if (state.graph) return state.graph;
    state.graphLoading ||= fetch("/api/graph")
      .then((r) => { if (!r.ok) throw new Error("관계도를 불러오지 못했습니다."); return r.json(); })
      .then((data) => (state.graph = data))
      .finally(() => (state.graphLoading = null));
    return state.graphLoading;
  }

  function graphSelection(item) {
    const { nodes, edges } = state.graph, byId = new Map(nodes.map((n) => [n.id, n]));
    const recs = records(item), root = byId.get(recs[0]?.id);
    if (!root) return null;
    const relevant = new Set(recs.map((r) => r.id)), seen = new Set([root.id]), found = [];
    const add = (node) => { if (node && !seen.has(node.id)) { seen.add(node.id); found.push(node); } };
    edges.forEach((e) => { if (e.source === root.id) add(byId.get(e.target)); else if (e.target === root.id) add(byId.get(e.source)); });
    found.sort((a, b) => Number(relevant.has(b.id)) - Number(relevant.has(a.id)) || Number(b.kind === "provision") - Number(a.kind === "provision") || a.id.localeCompare(b.id));
    recs.forEach((r) => add(byId.get(r.id)));
    return { root, neighbors: found.slice(0, 6) };
  }

  const shorten = (value, max) => { const t = String(value || "").trim(); return t.length > max ? `${t.slice(0, max - 1)}…` : t; };
  function wrap(value, max) {
    const text = String(value || "").trim().replace(/\s+/g, " ");
    if (text.length <= max) return [text, ""];
    const space = text.lastIndexOf(" ", max), cut = space >= max - 4 ? space : max;
    return [text.slice(0, cut).trim(), shorten(text.slice(cut), max)];
  }

  function graphPreview(item) {
    const g = graphSelection(item);
    if (!g || !g.neighbors.length) return '<p class="muted">이 조문에 연결된 조문이 없습니다.</p>';
    const height = Math.ceil(g.neighbors.length / 2) * 112 + 22, mid = height / 2;
    const cards = g.neighbors.map((n, i) => {
      const left = i % 2 === 0, x = left ? 6 : 596, y = 25 + Math.floor(i / 2) * 112, d = wrap(n.summary || n.doc_short || "", 15);
      const line = left ? `M 224 ${y + 42} C 280 ${y + 42}, 290 ${mid}, 315 ${mid}` : `M 505 ${mid} C 540 ${mid}, 556 ${y + 42}, 596 ${y + 42}`;
      return `<path d="${line}" class="link"/><g class="graph-node" data-node="${esc(n.id)}" role="link" tabindex="0" aria-label="${esc(n.doc_short || "")} ${esc(n.label || n.title)}">
        <rect x="${x}" y="${y}" width="218" height="84" rx="12"/>
        <text x="${x + 16}" y="${y + 28}" class="t">${esc(shorten(n.label || n.title, 13))}</text>
        <text x="${x + 16}" y="${y + 51}">${esc(d[0])}</text><text x="${x + 16}" y="${y + 69}">${esc(d[1])}</text></g>`;
    }).join("");
    const d = wrap(g.root.summary, 14);
    return `<div class="graph-stage"><svg viewBox="0 0 820 ${height}" role="group" aria-label="연결된 조문 ${g.neighbors.length}개">${cards}
      <g class="root"><rect x="315" y="${mid - 55}" width="190" height="110" rx="15"/>
      <text x="410" y="${mid - 24}">${esc(shorten(g.root.doc_short, 15))}</text><text x="410" y="${mid + 1}" class="t">${esc(shorten(g.root.label || g.root.title, 11))}</text>
      <text x="410" y="${mid + 25}">${esc(d[0])}</text><text x="410" y="${mid + 42}">${esc(d[1])}</text></g></svg></div>
      <a href="#library:${encodeURIComponent(g.root.id)}">전체 관계도에서 보기</a>`;
  }

  async function openGraph(details) {
    const slot = details.querySelector(".graph-slot"), item = selectedItem(state.rec);
    if (!details.open || slot.innerHTML) return;
    slot.innerHTML = '<p class="muted">불러오는 중입니다.</p>';
    try { await ensureGraph(); slot.innerHTML = graphPreview(item); }
    catch (e) { slot.innerHTML = ""; details.open = false; toast(e.message); }
  }

  // ── 법령 찾기 ───────────────────────────────────
  function libraryTab(list) {
    $("#library-list-view").hidden = !list;
    $("#library-graph-view").hidden = list;
    [["#library-list-tab", list], ["#library-graph-tab", !list]].forEach(([id, on]) => { $(id).classList.toggle("active", on); $(id).setAttribute("aria-pressed", String(on)); });
  }

  async function showLibraryList() {
    libraryTab(true);
    const view = $("#library-list-view");
    if (view.querySelector("#article-search")) return;
    view.innerHTML = '<p class="muted">조문을 불러오는 중입니다.</p>';
    try {
      const g = await ensureGraph();
      const docs = g.docs.filter((d) => d.count);
      view.innerHTML = `<input id="article-search" class="article-search" type="search" aria-label="조문 검색" placeholder="예: 고지, 과태료, 제31조" autocomplete="off">
        <div class="doc-filter" role="group" aria-label="문서 고르기"><button type="button" data-doc-filter="" aria-pressed="true">전체</button>${docs.map((d) => `<button type="button" data-doc-filter="${esc(d.id)}" aria-pressed="false">${esc(d.short)}</button>`).join("")}</div>
        <p class="muted" id="article-count" role="status"></p><div id="article-list"></div>`;
      state.doc = "";
      renderArticleList();
    } catch (e) { view.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  }

  function renderArticleList() {
    const norm = (v) => String(v || "").toLowerCase().replace(/\s/g, ""), key = norm($("#article-search").value);
    const head = (x) => (key && [x.doc_short + x.label, x.title, x.summary].some((v) => norm(v).includes(key)) ? 0 : 1);
    const rows = state.graph.nodes.filter((x) => x.kind === "provision" && (!state.doc || x.doc === state.doc)
      && (!key || head(x) === 0 || norm(x.text).includes(key))).sort((a, b) => head(a) - head(b));
    $("#article-count").textContent = `조문 ${rows.length}개`;
    $("#article-list").innerHTML = rows.map((x) => `<details class="article-row"><summary><b>${esc(x.summary || x.title)}</b><small>${esc(x.doc_short)} ${esc(x.label)}</small></summary>
      <p class="law-text">${esc(x.text)}</p><a href="#library:${encodeURIComponent(x.id)}">관계도에서 보기</a></details>`).join("")
      || '<p class="empty-state">찾는 조문이 없어요. 다른 낱말로 검색해 보세요.</p>';
  }

  function showLibraryGraph(id) {
    libraryTab(false);   // 관계도는 보이는 상태에서 처음 그려야 글자 폭을 잴 수 있다
    window.JomunLibrary?.open().then(() => id && window.JomunLibrary.focus(id));
  }

  // ── 이벤트 ─────────────────────────────────────
  function bind() {
    const input = $("#home-input");
    $("#go-home").addEventListener("click", () => navigate(MODES.build.hash));
    window.addEventListener("popstate", route);
    document.addEventListener("click", (e) => {   // 화면 안 링크: 같은 주소를 다시 눌러도 동작하고, 옮기면 맨 위에서 시작한다
      const a = e.target.closest('a[href^="#"]');
      if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      navigate(a.getAttribute("href"));
    });

    $("#home-form").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
    input.addEventListener("input", () => { showError(""); updateInput(); });
    input.addEventListener("keydown", (e) => {   // 한글 조합 중의 Enter와 터치 자판의 줄바꿈은 그대로 둔다
      if (e.key !== "Enter" || e.shiftKey || e.isComposing || matchMedia("(pointer: coarse)").matches) return;
      e.preventDefault();
      submit();
    });
    $("#home-view").addEventListener("click", (e) => {
      const mode = e.target.closest("[data-mode]"), example = e.target.closest("[data-example]");
      if (mode && !state.busy) { history.replaceState(null, "", MODES[mode.dataset.mode].hash); route(); input.focus(); }
      if (example && !state.busy) { input.value = MODES[state.mode].examples[example.dataset.example][1]; clearAttachment(); submit(); }
      if (e.target.closest("[data-remove-attachment]")) clearAttachment();
    });
    $("#attach").addEventListener("click", () => $("#text-file").click());
    $("#text-file").addEventListener("change", (e) => attachFile(e.target.files?.[0]));

    $("#edit-query").addEventListener("click", () => {
      const rec = state.rec;
      input.value = rec.query;
      state.attachment = rec.attachment;
      state.attachmentName = rec.attachmentName;
      navigate(MODES[rec.mode].hash);
      input.focus();
    });
    const body = $("#result-body");
    body.addEventListener("click", (e) => {
      const on = (sel) => e.target.closest(sel);
      const q = on("[data-question]"), item = on("[data-item]"), ref = on("[data-ref]"), node = on("[data-node]");
      if (q) answerQuestion(q.dataset.question, q.dataset.answer);
      else if (item) selectItem(item.dataset.item);
      else if (ref) showSource(ref.dataset.ref);
      else if (node) navigate(`#library:${encodeURIComponent(node.dataset.node)}`);
      else if (on("[data-copy]")) copyTodo();
      else if (on("[data-back-to-list]")) $("#item-list").scrollIntoView({ block: "start" });
    });
    body.addEventListener("keydown", (e) => {
      const node = e.target.closest("[data-node]");
      if (node && e.key === "Enter") navigate(`#library:${encodeURIComponent(node.dataset.node)}`);
    });
    body.addEventListener("change", (e) => {
      if (!e.target.dataset.check) return;
      const rec = state.rec, key = `${selectedItem(rec).key}:${e.target.dataset.check}`;
      rec.checks = e.target.checked ? [...rec.checks, key] : rec.checks.filter((k) => k !== key);
      save(rec);
    });
    body.addEventListener("toggle", (e) => { if (e.target.matches("[data-graph]")) openGraph(e.target); }, true);

    $("#library-list-tab").addEventListener("click", showLibraryList);
    $("#library-graph-tab").addEventListener("click", () => showLibraryGraph());
    $("#library-list-view").addEventListener("input", (e) => { if (e.target.id === "article-search") renderArticleList(); });
    $("#library-list-view").addEventListener("click", (e) => {
      const b = e.target.closest("[data-doc-filter]");
      if (!b) return;
      state.doc = b.dataset.docFilter;
      $$("[data-doc-filter]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      renderArticleList();
    });
  }

  bind();
  route();
})();
