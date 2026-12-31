// 읽은 위치: 화면 위쪽 1/3 선을 지난 마지막 문장을 "지금 읽는 문장"으로 보고 N / 전체로 보여준다.
// 화면에 보여주기만 한다. 라이브러리에 저장한 글의 위치 기록은 library.js가 한다.
(() => {
  const box = document.querySelector("[data-reading-progress]");
  const lines = Array.from(document.querySelectorAll(".reader .lines .line"));
  if (!box || lines.length === 0) return;

  const currentEl = box.querySelector("[data-progress-current]");
  const percentEl = box.querySelector("[data-progress-percent]");
  const bar = box.querySelector("[data-progress-bar]");
  const total = lines.length;
  box.querySelector("[data-progress-total]").textContent = String(total);
  let scheduled = false;

  function currentIndex() {
    const lineY = window.innerHeight / 3;
    // 문장은 위에서 아래로 놓여 있으니 이진 탐색으로 찾는다.
    let lo = 0;
    let hi = total - 1;
    let found = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (lines[mid].getBoundingClientRect().top <= lineY) {
        found = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    // 글 끝까지 내렸으면 마지막 문장
    const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
    return atEnd ? total - 1 : found;
  }

  function update() {
    scheduled = false;
    const n = currentIndex() + 1;
    const percent = Math.floor((n / total) * 100);
    currentEl.textContent = String(n);
    percentEl.textContent = `(${percent}%)`;
    bar.style.width = `${percent}%`;
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(update);
  }

  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  box.hidden = false;
  update();

  // 라이브러리(library.js)가 읽은 위치를 기록하고 되돌아가는 데 쓴다.
  window.readingProgress = {
    currentIndex,
    scrollTo(index) {
      // scroll-margin-top(30vh) 덕분에 이 문장이 "지금 읽는 문장"이 된다
      lines[Math.min(index, total - 1)].scrollIntoView({ block: "start" });
    },
  };
})();
