// 화면에 보이는 문장과 그 조금 아래까지만 미리 번역해 두고, 스크롤하면 앞쪽을 계속 번역한다.
// (긴 글을 끝까지 안 읽으면 아래쪽은 번역하지 않아 무료 한도를 아낀다.)
// 문장을 누르면 숨겨 둔 번역을 바로 보여주고, 다시 누르면 숨긴다. (Enter·Space 키도 된다)
// 아직 번역이 안 끝난 문장을 누르면 그 문장을 먼저 번역한다.
(() => {
  const container = document.querySelector("[data-translate-url]");
  if (!container) return;

  const url = container.dataset.translateUrl;
  const errorBox = document.querySelector("[data-translate-error]");
  const toggleAllButton = document.querySelector("[data-toggle-all]");
  const lines = Array.from(container.querySelectorAll(".line"));
  const title = createTitle(document.querySelector("[data-title-url]"));
  const CHUNK = 30; // 미리 번역할 때 한 번에 보내는 문장 수
  const LOOKAHEAD = "0px 0px 150% 0px"; // 화면 1.5개 아래까지 미리 번역
  const MAX_BATCH = 200; // 서버의 한 번 요청 최대 문장 수와 같다
  const pending = new Map(); // 문장 번호 -> 번역 중인 요청

  const translationOf = (line) => line.querySelector(".translated");
  const isOpen = (line) => !translationOf(line).hidden;
  const hasTranslation = (line) => translationOf(line).textContent.trim() !== "";

  function setOpen(line, open) {
    translationOf(line).hidden = !open;
    if (open) clearLineError(line);
    line.querySelector(".original").setAttribute("aria-expanded", String(open));
  }

  function retryButton(retry) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "retry-button";
    button.textContent = "다시 시도";
    button.addEventListener("click", retry);
    return button;
  }

  // 제목·전체 번역 실패는 본문 위에, 문장 하나의 실패는 그 문장 카드 안에 보여준다.
  function showError(message, retry) {
    errorBox.replaceChildren(message, " ", retryButton(retry));
    errorBox.hidden = false;
  }

  function showLineError(line, message) {
    clearLineError(line);
    const box = document.createElement("p");
    box.className = "line-error";
    box.setAttribute("role", "alert");
    box.append(message, " ", retryButton(() => toggleLine(line)));
    line.querySelector(".line-body").append(box);
  }

  function clearLineError(line) {
    line.querySelector(".line-error")?.remove();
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
    const alignments = data.alignments || {};
    batch.forEach((line) => {
      const el = translationOf(line);
      el.textContent = data.translations[line.dataset.index] ?? "";
      el.dataset.alignment = alignments[line.dataset.index] ?? "";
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

  // 문장을 CHUNK개씩 묶고, 묶음의 첫 문장이 화면 근처(LOOKAHEAD)에 들어오면 그 묶음을 번역한다.
  // 실패하면 그 묶음은 누를 때 다시 시도한다.
  function startPrefetch() {
    const chunks = [];
    for (let start = 0; start < lines.length; start += CHUNK) {
      chunks.push(lines.slice(start, start + CHUNK));
    }
    const chunkOf = new Map(chunks.map((chunk) => [chunk[0], chunk]));
    const prefetchChunk = (chunk) => ensureTranslated(chunk).catch(() => {});

    if (!("IntersectionObserver" in window)) {
      chunks.forEach(prefetchChunk);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          observer.unobserve(entry.target);
          prefetchChunk(chunkOf.get(entry.target));
        }
      },
      { rootMargin: LOOKAHEAD },
    );
    chunkOf.forEach((_, firstLine) => observer.observe(firstLine));
  }

  // 글 제목: 문장과 같이 누르면 번역을 보여주고 다시 누르면 숨긴다. 문장 번역과 따로 요청한다.
  function createTitle(box) {
    if (!box) return null;
    const original = box.querySelector(".title-original");
    const translated = box.querySelector(".title-translated");
    let inFlight = null;
    const hasText = () => translated.textContent.trim() !== "";
    const t = {
      isOpen: () => !translated.hidden,
      hasTranslation: hasText,
      setOpen(open) {
        translated.hidden = !open;
        original.setAttribute("aria-expanded", String(open));
      },
      ensure() {
        if (hasText()) return Promise.resolve();
        if (!inFlight) {
          inFlight = (async () => {
            const res = await fetch(box.dataset.titleUrl, { method: "POST" });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || "제목을 번역하지 못했어요.");
            translated.textContent = data.translation ?? "";
          })().finally(() => {
            inFlight = null;
          });
        }
        return inFlight;
      },
      async toggle() {
        if (t.isOpen()) {
          t.setOpen(false);
          updateToggleAll();
          return;
        }
        clearError();
        if (!hasText()) {
          box.classList.add("loading");
          try {
            await t.ensure();
          } catch (err) {
            showError(err.message, t.toggle);
            return;
          } finally {
            box.classList.remove("loading");
          }
        }
        t.setOpen(true);
        updateToggleAll();
      },
    };
    // 문장과 같이 드래그·더블클릭(글자 고르기)은 번역을 여닫지 않는다.
    let timer = null;
    original.addEventListener("click", (event) => {
      clearTimeout(timer);
      if (event.detail > 1) return;
      timer = setTimeout(() => {
        const selection = window.getSelection();
        if (selection && !selection.isCollapsed && selection.toString().trim() !== "") return;
        t.toggle();
      }, 250);
    });
    original.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      t.toggle();
    });
    return t;
  }

  const allOpen = () => lines.every(isOpen) && (!title || title.isOpen());

  function updateToggleAll() {
    const allOpen_ = allOpen();
    toggleAllButton.textContent = allOpen_ ? "전체 번역 숨기기" : "전체 번역 보기";
    toggleAllButton.setAttribute("aria-pressed", String(allOpen_));
  }

  async function toggleLine(line) {
    if (isOpen(line)) {
      setOpen(line, false);
      updateToggleAll();
      return;
    }
    clearError();
    clearLineError(line);
    if (!hasTranslation(line)) {
      line.classList.add("loading");
      try {
        await ensureTranslated([line]);
      } catch (err) {
        showLineError(line, err.message);
        return;
      } finally {
        line.classList.remove("loading");
      }
    }
    setOpen(line, true);
    updateToggleAll();
  }

  async function toggleAll() {
    if (allOpen()) {
      lines.forEach((line) => setOpen(line, false));
      title?.setOpen(false);
      updateToggleAll();
      return;
    }
    clearError();
    toggleAllButton.disabled = true;
    try {
      await Promise.all([ensureTranslated(lines), title?.ensure()]);
    } catch (err) {
      showError(err.message, toggleAll);
    } finally {
      // 번역이 준비된 문장은 모두 보여준다
      lines.filter(hasTranslation).forEach((line) => setOpen(line, true));
      if (title?.hasTranslation()) title.setOpen(true);
      toggleAllButton.disabled = false;
      updateToggleAll();
    }
  }

  // 더블클릭·드래그는 단어를 고르는 동작이라(단어장) 번역을 여닫지 않는다.
  // 그래서 한 번 누른 것인지 잠깐 기다렸다가 확인한다.
  let clickTimer = null;
  const hasSelection = () => {
    const selection = window.getSelection();
    return selection && !selection.isCollapsed && selection.toString().trim() !== "";
  };
  container.addEventListener("click", (event) => {
    const original = event.target.closest(".original");
    if (!original || !container.contains(original)) return;
    clearTimeout(clickTimer);
    if (event.detail > 1) return;
    clickTimer = setTimeout(() => {
      if (hasSelection()) return;
      toggleLine(original.closest(".line"));
    }, 250);
  });
  container.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const original = event.target.closest(".original");
    if (!original || !container.contains(original)) return;
    event.preventDefault();
    toggleLine(original.closest(".line"));
  });
  toggleAllButton.addEventListener("click", toggleAll);

  startPrefetch();
  title?.ensure().catch(() => {}); // 제목은 맨 위에 보이니 바로 번역해 둔다

  // 단어 표시(vocab.js)가 번역을 준비하고 여는 데 쓴다.
  window.lineReader = {
    async open(line) {
      await ensureTranslated([line]);
      setOpen(line, true);
      updateToggleAll();
    },
  };
})();
