from app.store import Content, LinkStore


def test_link_content_and_translations_are_stored(fresh_db):
    store = LinkStore(lambda: fresh_db)
    link = store.add("https://example.com/a", owner="visitor-1")
    store.save_content(link.id, Content(title="T", lang="en", paragraphs=[["A.", "B."], ["C."]]))
    store.save_translations(link.id, "ko", {0: "가.", 2: "다."})
    # 같은 문장을 다시 저장해도 오류 없이 먼저 저장된 번역을 둔다.
    store.save_translations(link.id, "ko", {0: "다른 번역"})

    # 새 저장소(=서버 재시작)에서도 그대로 읽힌다.
    again = LinkStore(lambda: fresh_db)
    loaded = again.get(link.id, "visitor-1")
    assert loaded.content.sentences == ["A.", "B.", "C."]
    assert again.translations(link.id, "ko") == {0: "가.", 2: "다."}
    assert again.translations(link.id, "ja") == {}
    assert again.get(link.id, "someone-else") is None


def test_transfer_moves_only_that_visitors_links(fresh_db):
    store = LinkStore(lambda: fresh_db)
    mine = store.add("https://example.com/a", owner="visitor-1")
    theirs = store.add("https://example.com/b", owner="visitor-2")
    assert store.transfer("visitor-1", "user:1") == 1
    assert store.get(mine.id, "user:1") is not None
    assert store.get(theirs.id, "visitor-2") is not None
    assert store.transfer(None, "user:1") == 0
