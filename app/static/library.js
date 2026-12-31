// 라이브러리: 제목 옆 버튼으로 글을 저장하거나 빼고, 저장한 글은 읽은 위치를 기록해 이어 읽는다.
// 저장과 권한 확인은 서버가 한다. 비회원에게는 가입 안내만 보여준다.
(() => {
  const button = document.querySelector("[data-library-url]");
  const progress = window.readingProgress; // progress.js
  if (!button || !progress) return;

  const { libraryUrl, positionUrl, libraryPage, signupUrl, loginUrl } = button.dataset;
  const loggedIn = button.dataset.loggedIn === "true";
  const SAVE_DELAY = 700; // 스크롤을 멈추고 이만큼 지나면 기록
  let saved = button.getAttribute("aria-pressed") === "true";
  let savedPosition = saved ? Number(button.dataset.position) : 0;
  // "원문에서 보기"로 특정 문장을 보러 왔으면, 읽던 곳보다 뒤로 갔을 때만 새로 기록한다.
  let forwardOnly = saved && /^#s\d+$/.test(location.hash);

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

  function show(...nodes) {
    toast.replaceChildren(...nodes);
    const rect = button.getBoundingClientRect();
    const width = Math.min(280, document.documentElement.clientWidth - 16);
    toast.style.top = `${window.scrollY + rect.bottom + 6}px`;
    toast.style.left = `${Math.max(window.scrollX + 8, window.scrollX + rect.right - width)}px`;
    toast.hidden = false;
  }

  function showSignup(message) {
    const links = el("p");
    links.append(
      el("a", "회원가입", { href: signupUrl }),
      document.createTextNode(" · "),
      el("a", "로그인", { href: loginUrl }),
    );
    show(el("p", message || "가입하면 글을 라이브러리에 모아둘 수 있어요."), links);
  }

  function render() {
    button.setAttribute("aria-pressed", String(saved));
    button.textContent = saved ? "✓ 라이브러리에 저장됨" : "라이브러리에 저장";
  }

  async function toggle() {
    if (!loggedIn) {
      showSignup();
      return;
    }
    button.disabled = true;
    try {
      const position = progress.currentIndex();
      const res = saved
        ? await fetch(libraryUrl, { method: "DELETE" })
        : await fetch(libraryUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ position }),
          });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) {
        showSignup(data.detail);
        return;
      }
      if (!res.ok) throw new Error(data.detail || "라이브러리에 저장하지 못했어요.");
      saved = data.saved;
      if (saved) savedPosition = data.position;
      forwardOnly = false;
      render();
      if (saved) {
        show(
          el("p", "라이브러리에 저장했어요. 다음에 읽던 문장부터 열려요.", { class: "muted" }),
          el("a", "라이브러리 보기", { href: libraryPage }),
        );
      } else {
        show(el("p", "라이브러리에서 뺐어요.", { class: "muted" }));
      }
    } catch (err) {
      show(el("p", err.message, { class: "error" }));
    } finally {
      button.disabled = false;
    }
  }

  // --- 읽은 위치 기록 ---

  let timer = null;
  let scrolled = false; // 스크롤한 뒤에만 기록한다

  function savePosition() {
    clearTimeout(timer);
    if (!saved || !scrolled) return;
    scrolled = false;
    const position = progress.currentIndex();
    if (position === savedPosition || (forwardOnly && position < savedPosition)) return;
    const previous = savedPosition;
    savedPosition = position;
    // keepalive: 화면을 닫는 중에도 요청이 끝까지 간다
    fetch(positionUrl, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position }),
      keepalive: true,
    })
      .then((res) => {
        if (!res.ok) savedPosition = previous;
      })
      .catch(() => {
        savedPosition = previous; // 다음 스크롤 때 다시 기록한다
      });
  }

  // --- 이어 읽기 ---

  function showResumeNotice(line) {
    const notice = el("div", "", { class: "resume-notice", role: "status" });
    const restart = el("button", "처음부터 보기", { type: "button", class: "link-button" });
    restart.addEventListener("click", () => {
      notice.remove();
      window.scrollTo({ top: 0 });
    });
    notice.append(el("span", `${line + 1}번 문장부터 이어 읽어요`), restart);
    document.body.appendChild(notice);
    setTimeout(() => notice.remove(), 7000);
  }

  function resume() {
    if (!saved || savedPosition <= 0 || location.hash) return;
    // 새로고침·뒤로 가기는 브라우저가 보던 위치로 되돌린다
    const type = performance.getEntriesByType("navigation")[0]?.type;
    if (type === "reload" || type === "back_forward") return;
    progress.scrollTo(savedPosition);
    showResumeNotice(savedPosition);
  }

  button.addEventListener("click", toggle);
  resume();
  window.addEventListener(
    "scroll",
    () => {
      scrolled = true;
      clearTimeout(timer);
      timer = setTimeout(savePosition, SAVE_DELAY);
    },
    { passive: true },
  );
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") savePosition();
  });
  window.addEventListener("pagehide", savePosition);

  document.addEventListener("mousedown", (event) => {
    if (!toast.hidden && !toast.contains(event.target) && event.target !== button) {
      toast.hidden = true;
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") toast.hidden = true;
  });
})();
