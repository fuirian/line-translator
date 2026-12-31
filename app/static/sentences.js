// 번역 화면에서 문장 옆 ☆를 누르면 그 문장을 저장하고 (POST /sentences),
// ★를 다시 누르면 저장을 취소한다 (DELETE /sentences). 메모가 있으면 지우기 전에 한 번 묻는다.
// 저장과 권한 확인은 서버가 한다. 비회원에게는 가입 안내만 보여준다.
(() => {
  const container = document.querySelector(".lines[data-sentence-url]");
  if (!container) return;

  const { sentenceUrl, sentencesPage, linkId, signupUrl, loginUrl } = container.dataset;
  const loggedIn = container.dataset.loggedIn === "true";

  const toast = document.createElement("div");
  toast.className = "vocab-popup card";
  toast.setAttribute("role", "status");
  toast.hidden = true;
  document.body.appendChild(toast);

  function el(tag, text, attrs = {}) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }

  function show(button, ...nodes) {
    toast.replaceChildren(...nodes);
    const rect = button.getBoundingClientRect();
    const width = Math.min(280, document.documentElement.clientWidth - 16);
    toast.style.top = `${window.scrollY + rect.bottom + 6}px`;
    toast.style.left = `${Math.max(window.scrollX + 8, window.scrollX + rect.right - width)}px`;
    toast.hidden = false;
  }

  function signupNotice(message) {
    const links = el("p");
    links.append(
      el("a", "회원가입", { href: signupUrl }),
      document.createTextNode(" · "),
      el("a", "로그인", { href: loginUrl }),
    );
    return [el("p", message || "가입하면 문장을 저장할 수 있어요."), links];
  }

  function mark(button, saved) {
    button.classList.toggle("saved", saved);
    button.setAttribute("aria-pressed", String(saved));
    button.title = saved ? "저장 취소" : "문장 저장";
    button.textContent = saved ? "★" : "☆";
  }

  function askUnsave(button, message) {
    const remove = el("button", "메모까지 지우기", { type: "button", class: "vocab-save" });
    const keep = el("button", "그대로 두기", { type: "button", class: "unsave-keep" });
    remove.addEventListener("click", () => unsave(button, true));
    keep.addEventListener("click", () => {
      toast.hidden = true;
      button.focus({ preventScroll: true });
    });
    show(button, el("p", message), remove, keep);
    keep.focus({ preventScroll: true });
  }

  async function unsave(button, withNote = false) {
    const params = new URLSearchParams({
      link_id: linkId,
      sentence_index: button.closest(".line").dataset.index,
      with_note: withNote,
    });
    button.disabled = true;
    try {
      const res = await fetch(`${sentenceUrl}?${params}`, { method: "DELETE" });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        show(button, ...signupNotice(data.detail));
        return;
      }
      if (res.status === 409) {
        askUnsave(button, data.detail);
        return;
      }
      if (!res.ok) throw new Error(data.detail || "저장을 취소하지 못했어요.");
      mark(button, false);
      show(button, el("p", "저장을 취소했어요", { class: "muted" }));
    } catch (err) {
      show(button, el("p", err.message, { class: "error" }));
    } finally {
      button.disabled = false;
    }
  }

  async function save(button) {
    const line = button.closest(".line");
    if (!loggedIn) {
      show(button, ...signupNotice());
      return;
    }
    button.disabled = true;
    try {
      const res = await fetch(sentenceUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ link_id: linkId, sentence_index: Number(line.dataset.index) }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        show(button, ...signupNotice(data.detail));
        return;
      }
      if (!res.ok) throw new Error(data.detail || "문장을 저장하지 못했어요.");
      mark(button, true);
      // 저장하면서 번역한 문장이면 화면에도 채워 둔다.
      const translated = line.querySelector(".translated");
      if (translated && !translated.textContent.trim() && data.translation) {
        translated.textContent = data.translation;
      }
      show(
        button,
        el("p", data.created ? "문장을 저장했어요" : "이미 저장한 문장이에요", { class: "muted" }),
        el("a", "저장 문장 보기", { href: sentencesPage }),
      );
    } catch (err) {
      show(button, el("p", err.message, { class: "error" }));
    } finally {
      button.disabled = false;
    }
  }

  container.addEventListener("click", (event) => {
    const button = event.target.closest(".line-save");
    if (!button || !container.contains(button)) return;
    if (button.classList.contains("saved")) unsave(button);
    else save(button);
  });
  document.addEventListener("mousedown", (event) => {
    if (!toast.hidden && !toast.contains(event.target) && !event.target.closest(".line-save")) {
      toast.hidden = true;
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") toast.hidden = true;
  });
})();
