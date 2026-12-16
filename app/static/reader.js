// 페이지가 열리면 뒤에서 위쪽 문장부터 미리 번역해 두고,
// 문장을 누르면 숨겨 둔 번역을 바로 보여준다. 다시 누르면 숨긴다.
// 아직 번역이 안 끝난 문장을 누르면 그 문장을 먼저 번역한다.
(() => {
  const container = document.querySelector("[data-translate-url]");
  if (!container) return;

  const url = container.dataset.translateUrl;
  const errorBox = document.querySelector("[data-translate-error]");
  const toggleAllButton = document.querySelector("[data-toggle-all]");
  const lines = Array.from(container.querySelectorAll(".line"));
  const PREFETCH_BATCH = 50; // 미리 번역할 때 한 번에 보내는 문장 수
  const MAX_BATCH = 200; // 서버의 한 번 요청 최대 문장 수와 같다
  const pending = new Map(); // 문장 번호 -> 번역 중인 요청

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

  async function requestBatch(batch) {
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
  }

  // 아직 번역도 요청도 안 된 문장만 보내고, 이미 요청 중인 문장은 그 요청을 기다린다.
  function ensureTranslated(targetLines, batchSize = MAX_BATCH) {
    const waits = [];
    const fresh = [];
    for (const line of targetLines) {
      if (hasTranslation(line)) continue;
      const inFlight = pending.get(line.dataset.index);
      if (inFlight) waits.push(inFlight);
      else fresh.push(line);
    }
    for (let start = 0; start < fresh.length; start += batchSize) {
      const batch = fresh.slice(start, start + batchSize);
      const request = requestBatch(batch).finally(() => {
        batch.forEach((line) => pending.delete(line.dataset.index));
      });
      batch.forEach((line) => pending.set(line.dataset.index, request));
      waits.push(request);
    }
    return Promise.all(waits);
  }

  // 위에서부터 차례로 미리 번역한다. 실패하면 멈추고, 누를 때 다시 시도한다.
  async function prefetch() {
    for (let start = 0; start < lines.length; start += PREFETCH_BATCH) {
      try {
        await ensureTranslated(lines.slice(start, start + PREFETCH_BATCH), PREFETCH_BATCH);
      } catch {
        return;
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
    if (!hasTranslation(line)) {
      line.classList.add("loading");
      try {
        await ensureTranslated([line]);
      } catch (err) {
        showError(err.message);
        return;
      } finally {
        line.classList.remove("loading");
      }
    }
    setOpen(line, true);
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
      await ensureTranslated(lines);
    } catch (err) {
      showError(err.message);
    } finally {
      // 번역이 준비된 문장은 모두 보여준다
      lines.filter(hasTranslation).forEach((line) => setOpen(line, true));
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

  prefetch();
})();
