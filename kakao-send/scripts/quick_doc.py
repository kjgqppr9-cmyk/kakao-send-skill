# -*- coding: utf-8 -*-
"""(선택 기능) 자주 보내는 서류를 명령 한 번으로 카톡 방에 보낸다.
「화면 밖 방식」: 방 찾기·열기도 창 신호로(키보드·실제 클릭 없음), 화면 밖에서 보내고, 이번에 연 방은 원위치 후 닫는다.

  python quick_doc.py "받는 사람(방 제목)" 서류키 [--dry] [--keep] [--onscreen]

처음에는 아래 DOCS 표가 비어 있다. 자주 보내는 서류를 직접 한 줄씩 등록해서 쓴다.

순서: 이미 열린 방이면 그대로 → 아니면 '채팅' 탭 검색 결과 1~4번째를 차례로 열어
      제목이 받는 사람 이름과 '정확히' 같은 방만 채택(틀린 방은 원위치 후 닫음, 다르면 멈추고 보고)
      → 파일을 끌어다 놓기 신호로 전송(안내 문구 없음) → 캡처 경로와 걸린 시간 출력
--dry 를 붙이면 미리보기만 하고 보내지 않는다.
"""
import glob, json, os, re, sys, time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import kakao as K
import kakao_bg as B
import offscreen as O

# 서류키 → (폴더, 파일 이름 패턴). 폴더 바로 아래에서 이름 앞 날짜(YYMMDD)가 가장 큰 파일을 고른다.
# 예시(앞의 # 를 지우고 내 폴더·파일 이름에 맞게 고친다):
# DOCS = {
#     "자기소개서": (os.path.join(os.environ["USERPROFILE"], "Documents", "서류"), "*자기소개서*.pdf"),
#     "포트폴리오": (os.path.join(os.environ["USERPROFILE"], "Documents", "서류"), "*포트폴리오*.pdf"),
# }
DOCS = {}


# (선택) 방 제목 → 검색어. 카톡 검색이 단톡방을 먼저 보여 줄 때, 그 방만 나오는 짧은 검색어를 적는다.
# 예: SEARCH = {"홍길동 (동아리)": "홍길동"}
SEARCH = {}
# (선택) 내가 부르는 이름 → 실제 방 제목.  예: ALIASES = {"길동": "홍길동 (동아리)"}
ALIASES = {}


def latest(folder, pattern):
    # 바로 아래 파일만(옛 판 폴더 제외), 이름 앞 YYMMDD 가 가장 큰 것
    files = [f for f in glob.glob(os.path.join(folder, pattern)) if os.path.isfile(f)]
    files.sort(key=lambda f: (re.match(r"(\d{6})", os.path.basename(f)) or [None, "0"])[1])
    return files[-1] if files else None


def say(**kw):
    print(json.dumps(kw, ensure_ascii=False))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry, keep, onscreen = "--dry" in sys.argv, "--keep" in sys.argv, "--onscreen" in sys.argv
    if not DOCS: say(ok=False, error="DOCS 표가 비어 있습니다 — quick_doc.py 위쪽 DOCS 에 자주 보내는 서류를 먼저 등록하세요"); return
    if len(args) < 2: say(ok=False, error="받는 사람과 서류키가 필요합니다", 가능=list(DOCS)); return
    name = ALIASES.get(args[0], args[0])
    key = args[1]
    if key not in DOCS: say(ok=False, error=f"모르는 서류: {key}", 가능=list(DOCS)); return
    doc = latest(*DOCS[key])
    if not doc: say(ok=False, error=f"{key} 파일을 찾지 못했습니다"); return
    if not K.main_window(): say(ok=False, error="카카오톡 PC가 꺼져 있습니다"); return

    lk = O.lock()
    if lk is None: say(ok=False, error="다른 카톡 전송이 실행 중입니다"); return
    try:
        K.stop_if_popups("서류 보내기")
        r = B.run_send(name, [doc], "", offscreen=not onscreen, open_query=SEARCH.get(name, name), tab="chat", keep=keep, dry=dry)
        say(ok=bool(r.get("ok")), dry=dry, room=name, file=os.path.basename(doc),
            opened_now=r.get("newly_opened"), sec_open=r.get("sec_open"), sec_total=r.get("sec_total"),
            screenshot=r.get("screenshot"), offscreen=r.get("offscreen"), focus_stolen_ms=r.get("focus_stolen_ms"),
            restored=r.get("restored"), detail=r,
            hint=None if r.get("ok") else "실패면 다시 보내지 말고 캡처부터 확인. 방을 못 찾았으면 카톡 방 제목 그대로 다시 알려 주세요")
    finally:
        O.unlock(lk)


if __name__ == "__main__":
    main()
