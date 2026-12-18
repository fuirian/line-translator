// 번역 화면에서 단어를 더블클릭하거나 드래그해서 고르면 "단어장에 추가" 버튼을 띄운다.
// 저장과 권한 확인은 서버(POST /vocab)가 한다. 비회원에게는 가입 안내만 보여준다.
(() => {
  const container = document.querySelector(".lines[data-vocab-url]");
  if (!container) return;

  const { vocabUrl, vocabPage, linkId, signupUrl, loginUrl } = container.dataset;
  const loggedIn = container.dataset.loggedIn === "true";
  const MAX_WORD = 100;

  const addButton = document.createElement("button");
  addButton.type = "button";
  addButton.className = "vocab-add";
  addButton.textContent = "+ 단어장에 추가";
  addButton.hidden = true;
  document.body.appendChild(addButton);

  const popup = document.createElement("div");
  popup.className = "vocab-popup card";
  popup.setAttribute("role", "status");
  popup.hidden = true;
  document.body.appendChild(popup);

  let picked = null; // { word, index, rect }

  function currentPick() {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
    const word = selection.toString().replace(/\s+/g, " ").trim();
    if (!word || word.length > MAX_WORD) return null;
    const range = selection.getRangeAt(0);
    const start = range.startContainer.parentElement?.closest(".original");
    const end = range.endContainer.parentElement?.closest(".original");
    // 한 문장 안에서 고른 것만 받는다.
    if (!start || start !== end || !container.contains(start)) return null;
    const index = Number(start.closest(".line").dataset.index);
    return { word, index, rect: range.getBoundingClientRect() };
  }

  function place(element, rect) {
    element.style.top = `${window.scrollY + rect.bottom + 8}px`;
    const left = window.scrollX + rect.left;
    const maxLeft = window.scrollX + document.documentElement.clientWidth - 16;
    element.style.left = `${Math.max(window.scrollX + 8, Math.min(left, maxLeft - 240))}px`;
  }

  function hidePopup() {
    popup.hidden = true;
    popup.replaceChildren();
  }

  function showPopup(rect, ...nodes) {
    popup.replaceChildren(...nodes);
    place(popup, rect);
    popup.hidden = false;
  }

  function el(tag, text, attrs = {}) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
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

  // 선택이 바뀔 때마다 버튼 위치를 다시 잡는다 (모바일 길게 누르기 선택도 이 이벤트로 온다).
  let selectionTimer = null;
  document.addEventListener("selectionchange", () => {
    clearTimeout(selectionTimer);
    selectionTimer = setTimeout(() => {
      picked = currentPick();
      if (!picked) {
        addButton.hidden = true;
        return;
      }
      place(addButton, picked.rect);
      addButton.hidden = false;
    }, 150);
  });

  // 버튼을 눌러도 선택이 풀리지 않게 한다.
  addButton.addEventListener("mousedown", (event) => event.preventDefault());

  addButton.addEventListener("click", async () => {
    if (!picked) return;
    const { word, index, rect } = picked;
    addButton.hidden = true;
    if (!loggedIn) {
      showPopup(rect, ...signupNotice());
      return;
    }
    showPopup(rect, el("p", `"${word}" 뜻을 찾는 중…`, { class: "muted" }));
    try {
      const res = await fetch(vocabUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ word, link_id: linkId, sentence_index: index }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        showPopup(rect, ...signupNotice(data.detail));
        return;
      }
      if (!res.ok) throw new Error(data.detail || "단어장에 넣지 못했어요.");
      const title = el("p", data.created ? "단어장에 넣었어요" : "이미 단어장에 있어요", {
        class: "muted",
      });
      const word_ = el("p");
      word_.append(el("strong", data.word));
      const meaning = el("p", data.meaning || "뜻을 찾지 못했어요. 단어장에서 직접 적을 수 있어요.");
      const link = el("a", "단어장 보기", { href: vocabPage });
      showPopup(rect, title, word_, meaning, link);
    } catch (err) {
      showPopup(rect, el("p", err.message, { class: "error" }));
    }
  });

  document.addEventListener("mousedown", (event) => {
    if (!popup.hidden && !popup.contains(event.target)) hidePopup();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      hidePopup();
      addButton.hidden = true;
    }
  });
})();
