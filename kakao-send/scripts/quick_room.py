# -*- coding: utf-8 -*-
"""(선택 기능) 단톡방(오픈채팅 포함)에 글·파일을 명령 한 번으로 올린다.
「화면 밖 방식」: 탭·말풍선 아이콘도 신호 클릭(실제 커서 안 씀), 방은 화면 밖에서 열고 보내고, 끝나면 원위치 후 닫는다.

  python quick_room.py "방 제목" --text-file 글.txt [--files a.jpg b.jpg] [--dry] [--keep] [--onscreen]
  (아래 ROOMS 에 방을 먼저 등록해야 한다. 그냥 "단톡방"은 거절 — 어느 방인지 모르므로)

순서: 같은 제목 방 창이 이미 하나 열려 있으면 그대로
      → 아니면 본창 '채팅' 목록 → ROOMS 의 탭(채팅/오픈채팅, 신호 클릭) → 검색 → 후보를 위에서부터 열어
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

# 방 제목(띄어쓰기 그대로) → 어느 탭에서(chat=채팅 / open=오픈채팅), 무슨 말로 찾나
# 처음에는 비어 있다. 자주 올리는 단톡방을 직접 등록한다. 예:
# ROOMS = {
#     "우리 동아리 공지방": {"tab": "open", "query": "동아리 공지"},
#     "가족 단톡방": {"tab": "chat", "query": "가족"},
# }
ROOMS = {}
# (선택) 내가 부르는 이름(띄어쓰기 없이) → 방 제목.  예: ALIASES = {"동아리방": "우리 동아리 공지방"}
# 그냥 "단톡방" · "오픈채팅방" 은 넣지 않는다 — 어느 방인지 모르므로 되묻게 한다.
ALIASES = {}
VAGUE = {"단톡방", "단톡", "오픈채팅", "오픈채팅방", "단체방", "톡방"}


def norm(name):
    return name.replace(" ", "")


def resolve(name):
    """부르는 이름 → 정확한 방 제목. 모르면 None, 애매하면 'VAGUE'."""
    if name in ROOMS: return name
    n = norm(name)
    if n in VAGUE: return "VAGUE"
    return ALIASES.get(n)


def done(**kw):
    print(json.dumps(kw, ensure_ascii=False)); sys.exit(0)


def main():
    args = [a for a in sys.argv[1:]]
    if not args: done(ok=False, error="방 제목이 필요합니다")
    title = resolve(args[0])
    if title == "VAGUE":
        done(ok=False, error="'단톡방'만으로는 어느 방인지 모릅니다 — 방 이름을 다시 물어봅니다(보내지 않음)", 등록된_방=list(ROOMS))
    if not title:
        done(ok=False, error=f"등록 안 된 방: {args[0]} — ROOMS 에 탭·검색어를 먼저 등록(또는 kakao.py search 로 확인)", 등록된_방=list(ROOMS))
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
        r = ROOMS[title]
        res = B.run_send(title, files, text, offscreen=not onscreen, open_query=r["query"], tab=r["tab"], keep=keep, dry=dry)
        res["room"] = title
        res["note"] = "실패나 불확실이면 다시 보내지 말고 캡처부터 확인(중복 게시 방지)"
        done(**res)
    finally:
        O.unlock(lk)


if __name__ == "__main__":
    main()
