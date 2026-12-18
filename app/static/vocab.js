// 원문에서 단어를 드래그해서 고르면
// 1) 그 문장의 번역을 열고, 번역문에서 같은 뜻 부분을 블럭(<mark>)으로 표시한다 (Azure 단어 정렬).
// 2) 고른 단어 옆에 "단어장에 저장" 버튼을 띄운다.
// 저장과 권한 확인은 서버(POST /vocab)가 한다. 비회원에게는 가입 안내만 보여준다.
(() => {
  const container = document.querySelector(".lines[data-vocab-url]");
  if (!container) return;

  const { vocabUrl, vocabPage, linkId, signupUrl, loginUrl, alignUrl } = container.dataset;
  const loggedIn = container.dataset.loggedIn === "true";
  const MAX_WORD = 100;

  const popup = document.createElement("div");
  popup.className = "vocab-popup card";
  popup.setAttribute("role", "dialog");
  popup.setAttribute("aria-label", "단어");
  popup.hidden = true;
  document.body.appendChild(popup);

  let current = null; // { key, word, line, start, end, rect, meaning }
  let marked = null; // 블럭 표시한 번역문 요소

  function el(tag, text, attrs = {}) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }

  // --- 선택한 단어 ---

  function readSelection() {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
    const range = selection.getRangeAt(0);
    const original = range.startContainer.parentElement?.closest(".original");
    const endOriginal = range.endContainer.parentElement?.closest(".original");
    // 한 문장 안에서 고른 것만 받는다.
    if (!original || original !== endOriginal || !container.contains(original)) return null;

    const raw = range.toString();
    const word = raw.replace(/\s+/g, " ").trim();
    if (!word || word.length > MAX_WORD) return null;

    // 문장 안에서 몇 번째 글자부터인지 (앞뒤 공백은 뺀다)
    const before = document.createRange();
    before.setStart(original, 0);
    before.setEnd(range.startContainer, range.startOffset);
    const lead = raw.length - raw.trimStart().length;
    const start = before.toString().length + lead;
    const end = start + raw.trim().length; // 끝은 포함하지 않는다
    const line = original.closest(".line");
    return {
      key: `${line.dataset.index}:${start}:${end}`,
      word,
      line,
      start,
      end,
      rect: range.getBoundingClientRect(),
    };
  }

  // --- 번역문에서 같은 뜻 찾기 ---

  // "0:2-0:1 4:8-3:5" → [{ s0, s1, t0, t1 }] (끝 포함)
  function parseAlignment(text) {
    return (text || "")
      .split(" ")
      .map((pair) => pair.match(/^(\d+):(\d+)-(\d+):(\d+)$/))
      .filter(Boolean)
      .map((m) => ({ s0: +m[1], s1: +m[2], t0: +m[3], t1: +m[4] }));
  }

  // 고른 원문 범위 [start, end)와 겹치는 번역문 범위들. 사이가 공백뿐이면 하나로 합친다.
  function targetRanges(alignment, start, end, translated) {
    const ranges = parseAlignment(alignment)
      .filter((a) => a.s0 < end && a.s1 >= start)
      .map((a) => [a.t0, a.t1 + 1])
      .sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const [a, b] of ranges) {
      const last = merged[merged.length - 1];
      if (last && translated.slice(last[1], a).trim() === "") last[1] = Math.max(last[1], b);
      else merged.push([a, b]);
    }
    return merged.filter(([a, b]) => a < b && b <= translated.length);
  }

  function clearMarks() {
    if (marked) marked.textContent = marked.textContent; // <mark>를 없애고 글자만 남긴다
    marked = null;
  }

  function markRanges(translatedEl, ranges) {
    const text = translatedEl.textContent;
    const nodes = [];
    let pos = 0;
    for (const [a, b] of ranges) {
      if (a > pos) nodes.push(document.createTextNode(text.slice(pos, a)));
      nodes.push(el("mark", text.slice(a, b), { class: "word-mark" }));
      pos = b;
    }
    if (pos < text.length) nodes.push(document.createTextNode(text.slice(pos)));
    translatedEl.replaceChildren(...nodes);
    marked = translatedEl;
  }

  async function ensureAlignment(line, translatedEl) {
    if (translatedEl.dataset.alignment || translatedEl.dataset.alignChecked || !alignUrl) return;
    translatedEl.dataset.alignChecked = "true";
    const res = await fetch(alignUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ index: Number(line.dataset.index) }),
    });
    if (!res.ok) return;
    const data = await res.json();
    if (data.translation) translatedEl.textContent = data.translation;
    translatedEl.dataset.alignment = data.alignment || "";
  }

  // 번역을 열고, 같은 뜻 부분을 표시하고, 그 글자들을 돌려준다 (못 찾으면 "").
  async function highlight(pick) {
    if (!window.lineReader) return "";
    await window.lineReader.open(pick.line);
    const translatedEl = pick.line.querySelector(".translated");
    await ensureAlignment(pick.line, translatedEl);
    const text = translatedEl.textContent;
    const ranges = targetRanges(translatedEl.dataset.alignment, pick.start, pick.end, text);
    if (!ranges.length) return "";
    markRanges(translatedEl, ranges);
    return ranges.map(([a, b]) => text.slice(a, b)).join(" … ");
  }

  // --- 팝업 ---

  // 번역문을 가리지 않게 문장(번역 포함) 아래에 띄운다.
  function place(rect, line) {
    popup.style.top = `${window.scrollY + line.getBoundingClientRect().bottom + 6}px`;
    const width = Math.min(280, document.documentElement.clientWidth - 16);
    const maxLeft = window.scrollX + document.documentElement.clientWidth - width - 8;
    popup.style.left = `${Math.max(window.scrollX + 8, Math.min(window.scrollX + rect.left, maxLeft))}px`;
  }

  function show(...nodes) {
    popup.replaceChildren(...nodes);
    place(current.rect, current.line);
    popup.hidden = false;
  }

  function close() {
    popup.hidden = true;
    popup.replaceChildren();
    clearMarks();
    current = null;
  }

  function wordHeader(pick) {
    const head = el("p", "", { class: "vocab-popup-word" });
    head.append(el("strong", pick.word));
    if (pick.meaning) head.append(el("span", ` → ${pick.meaning}`, { class: "vocab-popup-meaning" }));
    return head;
  }

  function saveButton() {
    const button = el("button", "단어장에 저장", { type: "button", class: "vocab-save" });
    // 버튼을 눌러도 선택이 풀리지 않게 한다.
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", save);
    return button;
  }

  function signupNotice(message) {
    const links = el("p");
    links.append(
      el("a", "회원가입", { href: signupUrl }),
      document.createTextNode(" · "),
      el("a", "로그인", { href: loginUrl }),
    );
    return [el("p", message || "가입하면 단어장을 쓸 수 있어요."), links];
  }

  async function open(pick) {
    if (current?.key === pick.key) return;
    clearMarks();
    current = pick;
    show(wordHeader(pick), el("p", "번역에서 찾는 중…", { class: "muted" }));
    let meaning = "";
    try {
      meaning = await highlight(pick);
    } catch {
      meaning = "";
    }
    if (current !== pick) return; // 그사이 다른 단어를 골랐다
    pick.meaning = meaning;
    const hint =
      meaning || !window.lineReader ? null : el("p", "번역에서 같은 뜻을 찾지 못했어요.", { class: "muted" });
    show(...[wordHeader(pick), hint, saveButton()].filter(Boolean));
  }

  async function save() {
    const pick = current;
    if (!pick) return;
    if (!loggedIn) {
      show(wordHeader(pick), ...signupNotice());
      return;
    }
    show(wordHeader(pick), el("p", "저장하는 중…", { class: "muted" }));
    try {
      const res = await fetch(vocabUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: pick.word,
          link_id: linkId,
          sentence_index: Number(pick.line.dataset.index),
          context_meaning: pick.meaning || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (current !== pick) return;
      if (res.status === 401) {
        show(wordHeader(pick), ...signupNotice(data.detail));
        return;
      }
      if (!res.ok) throw new Error(data.detail || "단어장에 넣지 못했어요.");
      show(
        el("p", data.created ? "단어장에 저장했어요" : "이미 단어장에 있어요", { class: "muted" }),
        wordHeader({ word: data.word }),
        el("p", data.meaning || "뜻을 찾지 못했어요. 단어장에서 직접 적을 수 있어요."),
        el("a", "단어장 보기", { href: vocabPage }),
      );
    } catch (err) {
      if (current === pick) show(wordHeader(pick), el("p", err.message, { class: "error" }));
    }
  }

  // 드래그(또는 모바일 길게 누르기)로 고르면 선택이 바뀐다. 손을 뗄 때까지 잠깐 기다린다.
  let timer = null;
  document.addEventListener("selectionchange", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const pick = readSelection();
      if (pick) open(pick);
    }, 300);
  });

  document.addEventListener("mousedown", (event) => {
    if (!popup.hidden && !popup.contains(event.target)) close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !popup.hidden) close();
  });
})();
