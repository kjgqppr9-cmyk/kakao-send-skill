# -*- coding: utf-8 -*-
"""카톡 보내기 단일 입구 — 이름만 주면 방을 찾아 열고, 보내고, 확인하고, 닫는다

  python -X utf8 talk.py send "부르는 이름" [--text "…" | --text-file 글.txt] [--doc "자기소개서" "견적서:거래처" …] [--files 파일 …] [--dry] [--again]
  python -X utf8 talk.py who "이름"      # 어느 방인지만(카톡은 건드리지 않음)
  python -X utf8 talk.py list            # 등록된 방, 자주 쓰는 순
  python -X utf8 talk.py add "부르는 이름" "방 제목" [--tab open] [--query 검색어]
  python -X utf8 talk.py docs            # 보낼 수 있는 서류와 지금 최신 파일

결과는 JSON 한 줄. 후보가 둘 이상이거나 등록이 없으면 보내지 않는다(등록이 없으면 카톡 검색 결과 캡처를 준다).
★ send 는 --dry 가 없으면 바로 보낸다 — 받는 사람과 내용을 사용자에게 확인받은 뒤에만 쓴다.
보내기 자체와 안전장치(제목 완전 일치 · 초안 있으면 멈춤 · 재전송 금지 · 잠금 · 모달 확인)는 kakao_bg.run_send 그대로다.
"""
import argparse, io, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakao_book as BOOK

T0 = time.time()
FIRST = '기억 목록이 아직 비어 있습니다. talk.py add "부르는 이름" "카톡 방 제목 그대로" 로 등록하면 다음부터 이름만으로 보냅니다(오픈채팅방은 --tab open)'


def done(**kw):
    kw = {k: v for k, v in kw.items() if v not in (None, [], {})}
    kw["sec"] = round(time.time() - T0, 1)
    print(json.dumps(kw, ensure_ascii=False)); sys.exit(0 if kw.get("ok") else 1)


def crop_bottom(path):
    """마지막 말풍선들과 입력창만 남긴 작은 그림"""
    try:
        from PIL import Image
        im = Image.open(path); w, h = im.size
        p = path[:-4] + "_아래.png"; im.crop((0, max(0, h - 480), w, h)).save(p); return p
    except Exception: return None


def search_shot(name):
    """등록 안 된 이름: 신호 방식으로 채팅·오픈채팅 탭을 검색해 결과 두 장을 한 그림으로. 방은 열지 않는다(읽음 표시가 안 생김)."""
    import kakao as K, kakao_bg as B, offscreen as O, win32gui
    from PIL import Image
    ims, r = [], {}
    with O.Session() as S:
        for tab in ("chat", "open"):
            lst, err = B.search(S, name, tab)
            if err: r["search_error"] = err; break
            if win32gui.IsIconic(K.main_window()): r["search_error"] = "카톡 본창이 최소화돼 있어 검색 결과를 찍을 수 없습니다"; break
            im = B.grab(lst); ims.append(im.crop((0, 0, im.size[0], min(im.size[1], 520))))
            r["채팅" if tab == "chat" else "오픈채팅"] = "결과 없음" if len(im.getcolors(4096) or range(9)) <= 2 else "결과 있음"
        B.back_to_chat_tab(S)
    r["restored"] = S.report["restored"]
    if ims:
        o = Image.new("RGB", (sum(i.size[0] for i in ims) + 10 * (len(ims) - 1), max(i.size[1] for i in ims)), "red"); x = 0
        for i in ims: o.paste(i, (x, 0)); x += i.size[0] + 10
        r["screenshot"] = os.path.join(K.SHOT_DIR, "talk_search_%s.png" % time.strftime("%H%M%S")); o.save(r["screenshot"])
    return r


def cmd_send(a):
    # 보낼 것부터 확인(카톡을 건드리기 전에)
    paths, keys = [], []
    for d in a.doc or []:
        f = BOOK.find_doc(d)
        if f.get("error"): done(ok=False, error=f["error"] + " — 보내지 않음", doc_candidates=f.get("candidates"))
        keys.append(f["key"]); paths += f["files"]
    paths += [os.path.abspath(f) for f in a.files or []]
    miss = [p for p in paths if not os.path.isfile(p)]
    if miss: done(ok=False, error="파일이 없습니다(보내지 않음)", missing=miss)
    names = [os.path.basename(p) for p in paths]
    if len({n.lower() for n in names}) != len(names): done(ok=False, error="파일 이름이 겹칩니다(보내지 않음)", files=names)
    try: text = io.open(a.text_file, encoding="utf-8-sig").read().rstrip("\n") if a.text_file else (a.text or "")
    except (OSError, UnicodeError) as e: done(ok=False, error=f"글 파일을 읽지 못했습니다(보내지 않음): {e}")
    if not paths and not text.strip() and not a.dry: done(ok=False, error="보낼 글도 파일도 없습니다")

    w = BOOK.resolve(a.name); warn = None
    if w["status"] == "vague": done(ok=False, error=f"'{a.name}'만으로는 어느 방인지 모릅니다 — 방 이름을 다시 물어보세요(보내지 않음)")
    if w["status"] == "ambiguous": done(ok=False, error="후보가 여럿이라 보내지 않았습니다 — 누구인지 다시 물어보세요", candidates=w["candidates"])

    import kakao as K, kakao_bg as B, offscreen as O
    if not K.main_window(): done(ok=False, error="카카오톡 PC가 꺼져 있습니다(보내지 않음)")
    lk = O.lock()
    if lk is None: done(ok=False, error="다른 카톡 전송이 실행 중입니다 — 끝난 뒤 다시")
    try:
        K.wait_for(lambda: not K.popups(), 6, 0.2)              # 새 메시지 알림은 몇 초면 스스로 사라진다
        K.stop_if_popups("보내기")                              # 그래도 떠 있으면(사진 보기 창 등) 멈춘다
        if w["status"] == "unknown":
            try: r = search_shot(a.name)
            except Exception as e: r = {"search_error": repr(e)}
            done(ok=False, error=f"등록 안 된 이름: {a.name}(보내지 않음)", candidates=w["candidates"], search=r,
                 guide=FIRST if w["book"] == "new" else None,
                 hint="screenshot 을 보고 맞는 방이 확실하면 talk.py add \"부르는 이름\" \"방 제목 그대로\" [--tab open] 뒤 다시 send")
        if w["status"] == "no_book":                            # 목록이 깨져도 전송은 되게: 말한 이름과 제목이 글자까지 같은 방에만
            c = {"title": a.name}; warn = "기억 목록을 읽지 못해 방 제목이 말한 이름과 정확히 같은 방만 찾습니다"
        else:
            c = w["contact"]
            if w["book"] == "bak": warn = "연락처.json 이 깨져 직전 판(.bak)을 썼습니다"
        title = c["title"]
        r = B.run_send(title, paths, text, open_query=c.get("query") or None, tab=c.get("tab") or "chat", dry=a.dry, again=a.again)
    finally:
        O.unlock(lk)
    ok = bool(r.get("ok")); shot = r.get("screenshot")
    if r.get("warn"): warn = " · ".join(filter(None, (warn, r["warn"])))
    if ok and not a.dry and w["status"] == "found" and not BOOK.record(title, sorted(set(keys))): warn = (warn or "") + " 보낸 횟수를 적지 못했습니다(전송은 됨)"
    sent = {} if a.dry else {"files": r.get("files"), "text": bool(text.strip()) and bool(r.get("text_sent"))}
    note = None if ok else r.get("note")
    if ok and not a.dry and text.strip() and not r.get("text_confirmed"):
        note = "입력창은 비었지만 말풍선의 시각을 확인하지 못했습니다 — 캡처를 보고 확정(다시 보내지 말 것)"
    extra = {} if ok else {k: r.get(k) for k in ("step", "tried", "draft", "confirm_shot", "click_delivered", "clicks", "upload_landed", "duplicate")}
    done(ok=ok, dry=a.dry or None, room=title, matched=w.get("how"), sent=sent, would_send=({"files": names, "text": bool(text.strip())} if a.dry else None),
         confirmed=(r.get("text_confirmed") if text.strip() else r.get("upload_landed")) if ok and not a.dry else None,
         draft_empty=r.get("draft_empty"), opened_now=r.get("newly_opened"), restored=r.get("restored"), focus_ms=r.get("focus_stolen_ms") or None,
         error=r.get("error") or r.get("text_error"), shot=(crop_bottom(shot) if shot and os.path.isfile(shot) else None), shot_full=shot, warn=warn,
         note=note, hint=None if ok else r.get("hint") or "다시 보내지 말고 캡처부터 확인", waited_typing_ms=r.get("waited_typing_ms"), **extra)


def cmd_who(a):
    w = BOOK.resolve(a.name); c = w.pop("contact", None)
    done(ok=w["status"] == "found", guide=FIRST if w["book"] == "new" else None, **w, **({"room": brief_full(c)} if c else {}))


def brief_full(c):
    return dict(BOOK.brief(c), query=c.get("query"), docs=c.get("docs"), memo=c.get("memo"))


def cmd_list(a):
    cs, st = BOOK.people()
    cs.sort(key=lambda c: (bool(c.get("pin")), c.get("count") or 0, c.get("last") or ""), reverse=True)
    done(ok=st != "none", book=st, n=len(cs), guide=FIRST if not cs and st != "none" else None, 자주=[dict(BOOK.brief(c), pin=bool(c.get("pin"))) for c in cs if BOOK.frequent(c)],
         그밖=[c["title"] for c in cs if not BOOK.frequent(c)])


def cmd_add(a):
    if BOOK.norm(a.name) in BOOK.VAGUE: done(ok=False, error=f"'{a.name}' 은 방이 여러 개라 별명으로 쓸 수 없습니다")
    r = BOOK.add(a.name, a.title, a.tab, a.query)
    done(ok=True, room=r, warn="다른 방도 같은 이름을 씁니다 — 이 이름으로는 보내지지 않고 후보만 나옵니다" if r["clash"] else None)


def cmd_docs(a):
    r = {}
    if not BOOK.docs(): done(ok=False, error=BOOK.find_doc("서류")["error"])
    for k, d in BOOK.docs().items():
        if d.get("by_client"): r[k] = {"use": f"{k}:거래처", "exists": os.path.isdir(d["folder"]), "n_files": len(BOOK._glob(d["folder"], d["pattern"]))}
        else:
            f = BOOK.find_doc(k); r[k] = {"exists": not f.get("error"), "files": [os.path.basename(x) for x in f.get("files", [])], "error": f.get("error")}
    done(ok=True, docs=r)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="talk.py"); sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("send"); s.add_argument("name"); g = s.add_mutually_exclusive_group(); g.add_argument("--text"); g.add_argument("--text-file")
    s.add_argument("--doc", nargs="+", action="extend"); s.add_argument("--files", nargs="+", action="extend"); s.add_argument("--dry", action="store_true")
    s.add_argument("--again", action="store_true")      # 10분 안에 보낸 것과 같은 내용이어도 이번 한 번은 보낸다
    s = sp.add_parser("who"); s.add_argument("name")
    sp.add_parser("list"); sp.add_parser("docs")
    s = sp.add_parser("add"); s.add_argument("name"); s.add_argument("title"); s.add_argument("--tab", choices=["chat", "open"]); s.add_argument("--query")
    a = ap.parse_args()
    {"send": cmd_send, "who": cmd_who, "list": cmd_list, "add": cmd_add, "docs": cmd_docs}[a.cmd](a)


if __name__ == "__main__":
    main()
