// 저장한 문장·단어장 목록: 카드 접기/펼치기(기본은 <details>), ⋯ 메뉴, 수정 칸 열기.
(() => {
  const list = document.querySelector("[data-saved-list]");
  if (!list) return;

  const closeMenus = (except) => {
    list.querySelectorAll("[data-item-menu][open]").forEach((menu) => {
      if (menu !== except) menu.open = false;
    });
  };

  list.addEventListener("click", (event) => {
    const item = event.target.closest("[data-item]");
    if (!item) return;
    const fold = item.querySelector("[data-item-fold]");

    if (event.target.closest("[data-item-edit]")) {
      const form = item.querySelector("[data-item-form]");
      closeMenus();
      fold.open = true;
      form.hidden = false;
      form.querySelector("input:not([type=hidden]), textarea").focus();
      return;
    }
    if (event.target.closest("[data-item-cancel]")) {
      const form = item.querySelector("[data-item-form]");
      form.reset();
      form.hidden = true;
      return;
    }
    if (event.target.closest("[data-speech-url]")) return; // 듣기 버튼은 카드를 여닫지 않는다
    // 글자를 고르는 중이면 접거나 펼치지 않는다.
    if (event.target.closest("[data-item-main]") && getSelection().isCollapsed) {
      fold.open = !fold.open;
    }
  });

  document.addEventListener("click", (event) => closeMenus(event.target.closest("[data-item-menu]")));
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const open = list.querySelector("[data-item-menu][open]");
    if (!open) return;
    open.open = false;
    open.querySelector("summary").focus();
  });
})();
