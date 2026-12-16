// 문장을 누르면 번역을 보여주고, 다시 누르면 숨긴다.
// 번역은 처음 누를 때만 서버에 요청하고, 받은 번역은 화면에 남겨 둔다.
(() => {
  const container = document.querySelector("[data-translate-url]");
  if (!container) return;

  const url = container.dataset.translateUrl;
  const errorBox = document.querySelector("[data-translate-error]");
  const toggleAllButton = document.querySelector("[data-toggle-all]");
  const lines = Array.from(container.querySelectorAll(".line"));
  const BATCH = 200; // 서버의 한 번 요청 최대 문장 수와 같다

  const translationOf = (line) => line.querySelector(".translated");
  const isOpen = (line) => !translationOf(line).hidden;
  const hasTranslation = (line) => translationOf(line).textContent.trim() !== "";

  function setOpen(line, open) {
    translationOf(line).hidden = !open;
    line.querySelector(".original").setAttribute("aria-expanded", String(open));
  }

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    errorBox.hidden = true;
    errorBox.textContent = "";
  }

  async function fetchTranslations(targetLines) {
    for (let start = 0; start < targetLines.length; start += BATCH) {
      const batch = targetLines.slice(start, start + BATCH);
      batch.forEach((line) => line.classList.add("loading"));
      try {
        const res = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ indices: batch.map((line) => Number(line.dataset.index)) }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || "번역하지 못했어요.");
        batch.forEach((line) => {
          translationOf(line).textContent = data.translations[line.dataset.index] ?? "";
        });
      } finally {
        batch.forEach((line) => line.classList.remove("loading"));
      }
    }
  }

  function updateToggleAll() {
    const allOpen = lines.every(isOpen);
    toggleAllButton.textContent = allOpen ? "전체 번역 숨기기" : "전체 번역 보기";
    toggleAllButton.setAttribute("aria-pressed", String(allOpen));
  }

  async function toggleLine(line) {
    if (isOpen(line)) {
      setOpen(line, false);
      updateToggleAll();
      return;
    }
    clearError();
    try {
      if (!hasTranslation(line)) await fetchTranslations([line]);
      setOpen(line, true);
    } catch (err) {
      showError(err.message);
    }
    updateToggleAll();
  }

  async function toggleAll() {
    if (lines.every(isOpen)) {
      lines.forEach((line) => setOpen(line, false));
      updateToggleAll();
      return;
    }
    clearError();
    toggleAllButton.disabled = true;
    try {
      await fetchTranslations(lines.filter((line) => !hasTranslation(line)));
      lines.forEach((line) => setOpen(line, true));
    } catch (err) {
      showError(err.message);
      // 받아온 문장까지는 보여준다
      lines.filter(hasTranslation).forEach((line) => setOpen(line, true));
    } finally {
      toggleAllButton.disabled = false;
      updateToggleAll();
    }
  }

  container.addEventListener("click", (event) => {
    const button = event.target.closest(".original");
    if (!button || !container.contains(button)) return;
    toggleLine(button.closest(".line"));
  });
  toggleAllButton.addEventListener("click", toggleAll);
})();
