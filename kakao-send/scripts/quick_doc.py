# -*- coding: utf-8 -*-
"""(선택 기능) 자주 보내는 서류를 명령 한 번으로 카톡 방에 보낸다.
「화면 밖 방식」: 방 찾기·열기도 창 신호로(키보드·실제 클릭 없음), 화면 밖에서 보내고, 이번에 연 방은 원위치 후 닫는다.

  python quick_doc.py "받는 사람(방 제목)" 서류키 [--dry] [--keep] [--onscreen] [--again]

받는 사람·서류는 기억 목록(%USERPROFILE%\\.claude\\kakao-data)에서 읽는다. 새로 쓸 때는 talk.py send … --doc 을 쓴다.

순서: 이미 열린 방이면 그대로 → 아니면 '채팅' 탭 검색 결과 1~4번째를 차례로 열어
      제목이 받는 사람 이름과 '정확히' 같은 방만 채택(틀린 방은 원위치 후 닫음, 다르면 멈추고 보고)
      → 파일을 끌어다 놓기 신호로 전송(안내 문구 없음) → 캡처 경로와 걸린 시간 출력
--dry 를 붙이면 미리보기만 하고 보내지 않는다.
"""
import json, os, sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import kakao as K
import kakao_bg as B
import offscreen as O
import kakao_book as BOOK      # 부르는 이름·서류 위치는 스킬 폴더 밖 kakao-data 에


def say(**kw):
    print(json.dumps(kw, ensure_ascii=False))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry, keep, onscreen = "--dry" in sys.argv, "--keep" in sys.argv, "--onscreen" in sys.argv
    if len(args) < 2: say(ok=False, error="받는 사람과 서류키가 필요합니다", 가능=list(BOOK.docs())); return
    w = BOOK.resolve(args[0])
    if w["status"] in ("vague", "ambiguous"): say(ok=False, error="어느 방인지 정할 수 없어 보내지 않았습니다", candidates=w.get("candidates")); return
    c = w.get("contact") or {"title": args[0]}               # 등록이 없으면 이름과 제목이 정확히 같은 방만
    name = c["title"]
    d = BOOK.find_doc(args[1])
    if d.get("error"): say(ok=False, error=d["error"] + " — 보내지 않음", candidates=d.get("candidates")); return
    key, files = d["key"], d["files"]
    if not K.main_window(): say(ok=False, error="카카오톡 PC가 꺼져 있습니다"); return

    lk = O.lock()
    if lk is None: say(ok=False, error="다른 카톡 전송이 실행 중입니다"); return
    try:
        K.stop_if_popups("서류 보내기")
        r = B.run_send(name, files, "", offscreen=not onscreen, open_query=c.get("query") or name, tab=c.get("tab") or "chat", keep=keep, dry=dry, again="--again" in sys.argv)
        if r.get("ok") and not dry: BOOK.record(name, [key])
        say(ok=bool(r.get("ok")), dry=dry, room=name, file=", ".join(map(os.path.basename, files)),
            opened_now=r.get("newly_opened"), sec_open=r.get("sec_open"), sec_total=r.get("sec_total"),
            screenshot=r.get("screenshot"), offscreen=r.get("offscreen"), focus_stolen_ms=r.get("focus_stolen_ms"),
            restored=r.get("restored"), error=r.get("error"), duplicate=r.get("duplicate"), warn=r.get("warn"), waited_typing_ms=r.get("waited_typing_ms"), detail=r,
            hint=None if r.get("ok") else r.get("hint") or "실패면 다시 보내지 말고 캡처부터 확인. 방을 못 찾았으면 카톡 방 제목 그대로 다시 알려 주세요")
    finally:
        O.unlock(lk)


if __name__ == "__main__":
    main()
