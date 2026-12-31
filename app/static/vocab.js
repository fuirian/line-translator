// 원문에서 단어를 드래그해서 고르면
// 1) 사전 뜻을 바로 보여준다 (POST /links/{id}/lookup, 저장하지 않아도, 비회원도).
// 2) 그 문장의 번역을 열고, 번역문에서 같은 뜻 부분을 블럭(<mark>)으로 표시한다 (Azure 단어 정렬).
// 3) "단어장에 저장" 버튼을 띄운다.
// 저장과 권한 확인은 서버(POST /vocab)가 한다. 비회원에게는 가입 안내만 보여준다.
(() => {
  const container = document.querySelector(".lines[data-vocab-url]");
  if (!container) return;

  const { vocabUrl, vocabPage, linkId, signupUrl, loginUrl, alignUrl, lookupUrl } = container.dataset;
  const { wordSpeechUrl } = container.dataset; // 음성 키가 있을 때만 있다
  const loggedIn = container.dataset.loggedIn === "true";
  const MAX_WORD = 100;

  const popup = document.createElement("div");
  popup.className = "vocab-popup card";
  popup.setAttribute("role", "dialog");
  popup.setAttribute("aria-label", "단어");
  popup.hidden = true;
  document.body.appendChild(popup);

  let current = null; // { key, word, line, start, end, rect, meaning, inTranslation }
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

  // Azure 정렬 번호는 글자가 아니라 UTF-8 바이트 위치다.
  // 영어는 글자 = 바이트라 맞지만, 한글은 한 글자가 3바이트라 그대로 쓰면 엉뚱한 곳을 가리킨다.
  const encoder = new TextEncoder();
  const byteLength = (text) => encoder.encode(text).length;

  // 바이트 위치 → 문자열 위치(JS 인덱스). 글자 중간 바이트도 그 글자를 가리킨다.
  function byteIndex(text) {
    const map = [];
    let i = 0;
    for (const ch of text) {
      const n = byteLength(ch);
      for (let k = 0; k < n; k++) map.push(i);
      i += ch.length;
    }
    map.push(text.length);
    return map;
  }

  // 고른 원문 범위 [start, end)와 겹치는 번역문 범위들. 사이가 공백뿐이면 하나로 합친다.
  function targetRanges(alignment, original, start, end, translated) {
    const startByte = byteLength(original.slice(0, start));
    const endByte = byteLength(original.slice(0, end));
    const map = byteIndex(translated);
    const last = map.length - 1;
    const ranges = parseAlignment(alignment)
      .filter((a) => a.s0 < endByte && a.s1 >= startByte && a.t1 < last)
      .map((a) => {
        const from = map[a.t0];
        const to = map[a.t1];
        return [from, to + (translated.codePointAt(to) > 0xffff ? 2 : 1)];
      })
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
    const original = pick.line.querySelector(".original").textContent;
    const ranges = targetRanges(translatedEl.dataset.alignment, original, pick.start, pick.end, text);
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
    window.lineSpeech?.stopIf(current?.listenButton);
    popup.hidden = true;
    popup.replaceChildren();
    clearMarks();
    current = null;
  }

  function wordHeader(pick) {
    const head = el("p", "", { class: "vocab-popup-word" });
    head.append(el("strong", pick.word));
    // 창 내용이 바뀌어도(뜻이 늦게 올 때) 듣던 상태가 이어지게 버튼은 한 번만 만든다.
    if (wordSpeechUrl && window.lineSpeech) {
      pick.listenButton ??= window.lineSpeech.createButton(
        `${wordSpeechUrl}?${new URLSearchParams({ word: pick.word })}`,
        `${pick.word} 듣기`,
      );
      head.append(" ", pick.listenButton);
    }
    return head;
  }

  // 사전 뜻: 품사별 한 줄씩 ("형제, 형 (명사)")
  function meaningBlock(pick) {
    if (pick.meaning === undefined) return el("p", "뜻 찾는 중…", { class: "muted" });
    if (!pick.senses?.length) return el("p", "사전에서 뜻을 찾지 못했어요.", { class: "muted" });
    const list = el("ul", "", { class: "vocab-popup-senses" });
    const groups = new Map();
    for (const sense of pick.senses) {
      if (!groups.has(sense.pos)) groups.set(sense.pos, []);
      groups.get(sense.pos).push(sense.text);
    }
    for (const [pos, texts] of groups) {
      const item = el("li", texts.join(", "), { class: "vocab-popup-meaning" });
      if (pos) item.append(el("span", ` ${pos}`, { class: "vocab-popup-pos" }));
      list.append(item);
    }
    return list;
  }

  function translationHint(pick) {
    if (!pick.inTranslation) return null;
    const hint = el("p", "번역문에서: ", { class: "vocab-popup-context muted" });
    hint.append(el("mark", pick.inTranslation, { class: "word-mark" }));
    return hint;
  }

  function showPick(pick, ...extra) {
    show(...[wordHeader(pick), meaningBlock(pick), translationHint(pick), ...extra].filter(Boolean));
  }

  async function lookup(pick) {
    if (!lookupUrl) return { senses: [] };
    const res = await fetch(lookupUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ word: pick.word }),
    });
    if (!res.ok) return { senses: [] };
    return res.json();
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
    window.lineSpeech?.stopIf(current?.listenButton);
    clearMarks();
    current = pick;
    showPick(pick, saveButton());
    // 사전 뜻과 번역문 표시를 함께 시작하고, 먼저 오는 것부터 보여준다.
    const meaningDone = lookup(pick)
      .catch(() => ({ senses: [] }))
      .then((data) => {
        pick.meaning = data.meaning || "";
        pick.senses = data.senses || [];
      });
    const markDone = highlight(pick)
      .catch(() => "")
      .then((text) => {
        pick.inTranslation = text;
      });
    for (const done of [meaningDone, markDone]) {
      done.then(() => {
        if (current === pick && !pick.saving) showPick(pick, saveButton());
      });
    }
  }

  async function save() {
    const pick = current;
    if (!pick) return;
    pick.saving = true; // 이제부터는 뜻이 늦게 와도 아래 안내를 덮지 않는다
    if (!loggedIn) {
      showPick(pick, ...signupNotice());
      return;
    }
    showPick(pick, el("p", "저장하는 중…", { class: "muted" }));
    try {
      const res = await fetch(vocabUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: pick.word,
          link_id: linkId,
          sentence_index: Number(pick.line.dataset.index),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (current !== pick) return;
      if (res.status === 401) {
        showPick(pick, ...signupNotice(data.detail));
        return;
      }
      if (!res.ok) throw new Error(data.detail || "단어장에 넣지 못했어요.");
      const done = el("p", data.created ? "단어장에 저장했어요 · " : "이미 단어장에 있어요 · ", {
        class: "muted",
      });
      done.append(el("a", "단어장 보기", { href: vocabPage }));
      showPick(pick, done);
    } catch (err) {
      pick.saving = false;
      if (current === pick) showPick(pick, el("p", err.message, { class: "error" }), saveButton());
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
