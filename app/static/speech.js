// 듣기 버튼. 무료 회원·비회원이 누르면 유료 안내(_speech.html의 template)만 보여준다.
// 유료 회원은 누르면 원문을 읽어주고, 다시 누르면 멈춘다. 소리는 한 번에 하나만 낸다.
// 소리는 서버(GET .../speech)가 만들고 권한도 서버가 확인한다. 받은 소리는 브라우저가 기억해서
// 다시 들을 때 글자 수를 또 쓰지 않는다. "느리게 듣기"는 재생 속도만 바꾼다.
(() => {
  const RATE_KEY = "lt_speech_slow";
  const SLOW = 0.75;
  // 소리를 받는 동안 기다리면 아이폰이 재생을 막는다. 누른 순간 이 빈 소리로 재생을 허락받아 둔다.
  const SILENCE =
    "data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA==";

  const lockedNotice = document.querySelector("template[data-speech-locked]"); // 유료 회원이면 없다
  const audio = new Audio();
  let active = null; // { button, controller, objectUrl }
  let slow = false;
  try {
    slow = localStorage.getItem(RATE_KEY) === "1";
  } catch {
    // 저장소를 못 쓰는 브라우저면 보통 속도로 시작한다
  }

  const toast = document.createElement("div");
  toast.className = "vocab-popup speech-toast card";
  toast.setAttribute("role", "status");
  toast.hidden = true;
  document.body.appendChild(toast);

  function showToast(button, content) {
    toast.replaceChildren(content);
    const rect = button.getBoundingClientRect();
    const width = Math.min(280, document.documentElement.clientWidth - 16);
    toast.style.top = `${window.scrollY + rect.bottom + 6}px`;
    toast.style.left = `${Math.max(window.scrollX + 8, window.scrollX + rect.right - width)}px`;
    toast.hidden = false;
  }

  function setState(button, state) {
    button.dataset.state = state;
    button.title = state === "idle" ? "듣기" : "멈추기";
  }

  function applyRate() {
    audio.defaultPlaybackRate = slow ? SLOW : 1; // 소리를 새로 불러오면 이 값으로 돌아간다
    audio.playbackRate = audio.defaultPlaybackRate;
  }

  function stop() {
    if (!active) return;
    const { button, controller, objectUrl } = active;
    active = null;
    controller.abort();
    audio.pause();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    setState(button, "idle");
  }

  async function play(button) {
    stop();
    toast.hidden = true;
    const mine = { button, controller: new AbortController(), objectUrl: null };
    active = mine;
    setState(button, "loading");
    audio.src = SILENCE;
    audio.play().catch(() => {});
    try {
      const res = await fetch(button.dataset.speechUrl, { signal: mine.controller.signal });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || "소리를 만들지 못했어요.");
      }
      const blob = await res.blob();
      if (active !== mine) return;
      mine.objectUrl = URL.createObjectURL(blob);
      audio.src = mine.objectUrl;
      applyRate();
      await audio.play();
      if (active === mine) setState(button, "playing");
    } catch (err) {
      if (active !== mine) return; // 기다리는 동안 멈췄거나 다른 소리를 눌렀다
      stop();
      const fromServer = err.constructor === Error;
      showToast(button, fromServer ? err.message : "소리를 재생하지 못했어요. 다시 눌러 주세요.");
    }
  }

  // 빈 소리가 끝난 것은 무시한다
  audio.addEventListener("ended", () => {
    if (active?.objectUrl) stop();
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-speech-url]");
    if (!button) return;
    if (lockedNotice) showToast(button, lockedNotice.content.cloneNode(true));
    else if (active?.button === button) stop();
    else play(button);
  });
  document.addEventListener("mousedown", (event) => {
    if (!toast.contains(event.target)) toast.hidden = true;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") toast.hidden = true;
  });
  window.addEventListener("pagehide", stop);

  const rateButton = document.querySelector("[data-speech-slow]");
  if (rateButton) {
    rateButton.setAttribute("aria-pressed", String(slow));
    rateButton.addEventListener("click", () => {
      slow = !slow;
      rateButton.setAttribute("aria-pressed", String(slow));
      applyRate(); // 듣는 중이면 바로 바뀐다
      try {
        localStorage.setItem(RATE_KEY, slow ? "1" : "0");
      } catch {
        // 이번 화면에서만 적용된다
      }
    });
  }

  // 단어 뜻 창(vocab.js)이 듣기 버튼을 만들고, 창을 닫을 때 멈추는 데 쓴다.
  window.lineSpeech = {
    createButton(url, label) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = lockedNotice ? "listen locked" : "listen";
      button.dataset.speechUrl = url;
      button.setAttribute("aria-label", lockedNotice ? `${label} (유료 회원)` : label);
      setState(button, "idle");
      if (lockedNotice) button.title = "듣기 (유료 회원)";
      // 버튼을 눌러도 고른 단어의 선택이 풀리지 않게 한다.
      button.addEventListener("mousedown", (event) => event.preventDefault());
      return button;
    },
    stopIf(button) {
      if (button && active?.button === button) stop();
    },
  };
})();
