# -*- coding: utf-8 -*-
"""(선택 기능) 단톡방(오픈채팅 포함)에 글·파일을 명령 한 번으로 올린다.
「화면 밖 방식」: 탭·말풍선 아이콘도 신호 클릭(실제 커서 안 씀), 방은 화면 밖에서 열고 보내고, 끝나면 원위치 후 닫는다.

  python quick_room.py "방 제목" --text-file 글.txt [--files a.jpg b.jpg] [--dry] [--keep] [--onscreen] [--again]
  (talk.py add 로 방을 먼저 등록해야 한다. 그냥 "단톡방"은 거절 — 어느 방인지 모르므로)

순서: 같은 제목 방 창이 이미 하나 열려 있으면 그대로
      → 아니면 본창 '채팅' 목록 → 등록된 탭(채팅/오픈채팅, 신호 클릭) → 검색 → 후보를 위에서부터 열어
        제목이 '띄어쓰기까지 정확히' 같은 방만 채택(틀린 방은 이번에 새로 연 것만 원위치 후 닫음)
      → --dry 면 캡처만(보내지 않음) / 아니면 kakao_bg.send_core 로 보냄
      → 이번에 연 방은 원래 자리로 되돌린 뒤 닫는다(--keep 이면 원래 자리에 남김). 오픈채팅 탭으로 바꿨으면 채팅 탭으로 되돌린다.
안전장치: 제목 완전 일치 · 새로 연 창만 닫기 · 초안 있으면 멈춤 · 중복 실행 잠금 · 재전송 금지
"""
import io, json, os, sys, time
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import kakao as K
import kakao_bg as B
import offscreen as O
import kakao_book as BOOK      # 방 목록은 스킬 폴더 밖 kakao-data\연락처.json 에


def done(**kw):
    print(json.dumps(kw, ensure_ascii=False)); sys.exit(0)


def main():
    args = [a for a in sys.argv[1:]]
    if not args: done(ok=False, error="방 제목이 필요합니다")
    w = BOOK.resolve(args[0]); rooms = [c["title"] for c in BOOK.people()[0] if c.get("group")]
    if w["status"] == "vague":
        done(ok=False, error="'단톡방'만으로는 어느 방인지 모릅니다 — 방 이름을 다시 물어봅니다(보내지 않음)", 등록된_방=rooms)
    if w["status"] == "ambiguous":
        done(ok=False, error="후보가 여럿이라 보내지 않았습니다", candidates=w["candidates"])
    if w["status"] != "found":
        done(ok=False, error=f"등록 안 된 방: {args[0]} — talk.py add 로 먼저 등록", 등록된_방=rooms)
    r = w["contact"]; title = r["title"]
    def opt(name):
        return args[args.index(name) + 1] if name in args else None
    text_file = opt("--text-file")
    files = args[args.index("--files") + 1:] if "--files" in args else []
    files = [os.path.abspath(f) for f in files if not f.startswith("--")]
    dry, keep, onscreen = "--dry" in args, "--keep" in args, "--onscreen" in args     # --close 는 옛 옵션(이제 기본이 닫기)
    if not dry and not text_file and not files: done(ok=False, error="보낼 글(--text-file)이나 파일(--files)이 없습니다")
    miss = [f for f in files if not os.path.isfile(f)]
    if miss: done(ok=False, error="파일이 없습니다", missing=miss)
    text = io.open(text_file, encoding="utf-8-sig").read().rstrip("\n") if text_file else ""

    lk = O.lock()
    if lk is None: done(ok=False, error="다른 카톡 전송이 실행 중입니다")
    try:
        K.stop_if_popups("단톡방 열기")
        res = B.run_send(title, files, text, offscreen=not onscreen, open_query=r.get("query") or title, tab=r.get("tab") or "chat", keep=keep, dry=dry, again="--again" in args)
        if res.get("ok") and not dry: BOOK.record(title)
        res["room"] = title
        if not res.get("hint"): res["note"] = "실패나 불확실이면 다시 보내지 말고 캡처부터 확인(중복 게시 방지)"
        done(**res)
    finally:
        O.unlock(lk)


if __name__ == "__main__":
    main()
