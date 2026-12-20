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
