// 첫 화면 미리 보기: 문장을 누르면 번역을 보이거나 숨긴다 (서버 요청 없음).
document.querySelectorAll("[data-preview-line] .original").forEach((original) => {
  const translated = document.getElementById(original.getAttribute("aria-controls"));
  const toggle = () => {
    const open = original.getAttribute("aria-expanded") !== "true";
    original.setAttribute("aria-expanded", String(open));
    translated.hidden = !open;
  };
  original.addEventListener("click", toggle);
  original.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggle();
    }
  });
});

// 링크 / 텍스트 전환: 페이지를 새로 받지 않고 입력칸만 바꾼다. 입력하던 내용은 그대로 남는다.
const modeTabs = [...document.querySelectorAll(".mode-switch [role=tab]")];

function switchMode(mode) {
  modeTabs.forEach((tab) => {
    const selected = tab.dataset.switchMode === mode;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !selected;
    // 새로고침하거나 주소를 복사해도 같은 화면이 나오게 한다.
    if (selected) history.replaceState(null, "", tab.pathname + tab.search);
  });
}

modeTabs.forEach((tab, index) => {
  tab.tabIndex = tab.getAttribute("aria-selected") === "true" ? 0 : -1;
  tab.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next = modeTabs[(index + 1) % modeTabs.length];
    switchMode(next.dataset.switchMode);
    next.focus();
  });
});

document.querySelectorAll("[data-switch-mode]").forEach((link) => {
  link.addEventListener("click", (event) => {
    // 새 탭으로 열기(Ctrl·Cmd·Shift 클릭)는 그대로 둔다.
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const mode = link.dataset.switchMode;
    switchMode(mode);
    // 휴대폰에서는 누르자마자 키보드가 올라오지 않게 마우스를 쓰는 화면에서만 입력칸으로 옮긴다.
    if (matchMedia("(hover: hover)").matches) {
      document.getElementById(mode === "text" ? "paste-text" : "url").focus();
    }
  });
});
