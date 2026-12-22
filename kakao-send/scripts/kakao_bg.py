# -*- coding: utf-8 -*-
"""커서·키보드를 쓰지 않고(창 메시지만으로) 카톡을 조작한다.
「화면 밖 방식」 — 보내는 동안 카톡 창이 내 화면에 뜨지 않고, 마우스·키보드를 빼앗지 않는다.
  - 방 창·본창을 화면 밖(-4000)으로 옮겨서 일하고, 끝나면(오류가 나도) 원래 자리·상태로 되돌린다 → offscreen.py
  - 파일은 '열기' 창 대신 끌어다 놓기 신호(WM_DROPFILES) → 「파일 전송 — N개 전송」 확인 창을 훅으로 잡아 화면 밖에서 누른다
  - 새 방을 열면 보이는 순간 화면 밖으로 + 초점을 내가 쓰던 창으로 되돌린다
  - --onscreen : 화면 밖 이동만 끈다(옛 위치 그대로. 끌어다 놓기·신호 클릭은 같음)

  python kakao_bg.py send "방 제목" [파일…] [--text-file 글.txt] [--yes] [--open [검색어]] [--tab chat|open] [--keep] [--onscreen] [--sign] [--again]
  python kakao_bg.py open "검색어" ["기대 방 제목"] [--tab chat|open] [--onscreen]
"""
import sys, os, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakao as K
import offscreen as O
import guard as G
import win32gui, win32api, win32con, win32process

EMPTY = ("", "메시지 입력", "메뉴에서 링크 복사 후 대화상대를 초대해 보세요.")   # 입력창이 빈 상태(자리표시 글 포함 — 마지막은 오픈채팅 방장 방, 10/28)
TAB_C = {"chat": (36, 25), "open": (119, 25)}   # ChatRoomListView 기준 '채팅' · '오픈채팅' 글자 (11/19 신호 클릭 실측 — 켜진 탭을 또 눌러도 아무 일 없음)
CHAT_ICON_C = (31, 87)                          # OnlineMainView 기준 왼쪽 말풍선(채팅 목록) — 11/19 신호 클릭 실측
SEARCH_ICON_C = (231, 26)                       # ChatRoomListView 기준 돋보기(검색창이 아직 없을 때만, 실측 전)
ROW_Y0, ROW_H = 33, 72                          # 검색 결과 목록 기준 첫 줄 y, 줄 간격


def post_click(h, x, y):
    """클라이언트 좌표 (x, y) 에 클릭 신호. 커서는 움직이지 않는다."""
    lp = (y << 16) | (x & 0xFFFF)
    win32api.PostMessage(h, win32con.WM_MOUSEMOVE, 0, lp)
    win32api.PostMessage(h, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp); time.sleep(0.05)
    win32api.PostMessage(h, win32con.WM_LBUTTONUP, 0, lp)


def send_click(h, x, y, timeout_ms=3000):
    """클릭을 SendMessage(시간 제한)로 — 받는 창이 처리를 끝낼 때까지 기다린다. 커서는 움직이지 않는다.
    '파일 전송' 확인 창 버튼은 PostMessage 클릭이 안 먹는 때가 있었다(11/19 본창 숨김 시험) → 이 방식으로 바꿈."""
    lp = (y << 16) | (x & 0xFFFF); ok = True
    for msg, wp in ((win32con.WM_MOUSEMOVE, 0), (win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON), (win32con.WM_LBUTTONUP, 0)):
        try:
            win32gui.SendMessageTimeout(h, msg, wp, lp, win32con.SMTO_ABORTIFHUNG, timeout_ms)
        except Exception:
            ok = False; break
        if msg == win32con.WM_LBUTTONDOWN: time.sleep(0.05)
    return ok


def hover_click(h, x, y):
    """그림으로 그린 탭·아이콘은 '마우스가 들어왔다'를 먼저 받아야 눌린다(11/19 실측: 바로 누르면 안 먹은 적 있음)"""
    for dx in (-12, -4):
        win32api.PostMessage(h, win32con.WM_MOUSEMOVE, 0, (y << 16) | ((x + dx) & 0xFFFF)); time.sleep(0.03)
    post_click(h, x, y)


# ── 방 찾기·열기 ──────────────────────────────────────
def search(S, query, tab=None):
    """본창 검색창에 query 를 넣고 결과 목록 창을 돌려준다 → (목록, None) 또는 (None, 오류)"""
    m = K.main_window()
    if not m: return None, "카카오톡 PC가 꺼져 있습니다"
    if S: S.report["main_mode"] = S.prepare_main()
    getv = lambda: K.child(m, "EVA_Window", "ChatRoomListView")
    view = getv()
    if not view or not win32gui.IsWindowVisible(view):          # 친구·더보기 탭이면 왼쪽 말풍선을 신호로
        omv = K.child(m, "EVA_ChildWindow", "OnlineMainView")
        if omv: hover_click(omv, *CHAT_ICON_C)
        view = K.wait_for(lambda: (lambda v: v if v and win32gui.IsWindowVisible(v) else None)(getv()), 1.5)
        if not view: return None, "채팅 목록이 열리지 않았습니다(왼쪽 말풍선 신호 클릭이 안 먹음)"
    if tab:
        hover_click(view, *TAB_C[tab]); time.sleep(0.35)
        if S: S.report["tab_used"] = tab
    edit = K.child(view, "Edit")
    if not edit:
        hover_click(view, *SEARCH_ICON_C)
        edit = K.wait_for(lambda: K.child(view, "Edit"), 1.5)
        if not edit: return None, "검색창 없음(카톡을 켠 뒤 검색을 한 번도 안 열었음) — 카톡에서 돋보기를 한 번 눌러 두면 됩니다"
    win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")
    for ch in query:
        win32api.SendMessage(edit, win32con.WM_CHAR, ord(ch), 0); time.sleep(0.02)
    if K.edit_text(edit) != query: return None, "검색어가 그대로 들어가지 않았습니다"
    getl = lambda: K.child(view, "EVA_VH_ListControl_Dblclk", "SearchListCtrl")
    lst = K.wait_for(lambda: (lambda x: x if x and win32gui.IsWindowVisible(x) else None)(getl()), 1.0, 0.05)
    if not lst: return None, "검색 결과 목록이 보이지 않습니다"
    if win32gui.IsIconic(m): time.sleep(1.0)                    # 최소화된 본창은 화면을 읽을 수 없어 예전처럼 1초
    else: settle(lst, 0.3, 1.0)                                 # 12/22 실측: 0.1초 안에 다 그려지고 그 뒤로 안 바뀜
    return lst, None


def back_to_chat_tab(S):
    """오픈채팅 탭으로 바꿨으면 채팅 탭으로 되돌린다(평소 화면). 켜진 탭을 또 눌러도 아무 일 없음"""
    if S.report.get("tab_used") != "open": return
    v = K.child(S.main, "EVA_Window", "ChatRoomListView")
    if v: hover_click(v, *TAB_C["chat"]); time.sleep(0.3); S.report["tab_restored"] = "chat"


TYPING = {"ok": False, "typing": True, "error": "타자 중이라 보내지 않았습니다(아무것도 나가지 않음)",
          "hint": "타자가 끝난 뒤 그대로 다시 실행해도 됩니다"}


def typing_gate(S):
    """초점을 빼앗는 동작 바로 앞에서 부른다. 타자가 멈추면 True, 정해진 시간이 넘으면 False(아직 아무것도 나가지 않은 때에만 부른다)"""
    g = S.guard; used = S.report.get("waited_typing_ms", 0); catch = g.catch_rooms
    g.catch_rooms = False; g.hold = True                        # 기다리는 동안 사용자가 직접 연 카톡 방을 붙잡거나 초점을 되돌리지 않게
    try:
        ok, ms = G.wait_typing(max(0, G.TYPE_LIMIT - used / 1000))
        if ms: S.report["waited_typing_ms"] = used + ms; g.renew()
    finally: g.catch_rooms = catch; g.hold = False
    return ok


def dblclick_row(lst, i):
    lp = ((ROW_Y0 + ROW_H * i) << 16) | 150                     # Enter 신호는 안 먹음(10/1 실측)
    win32api.PostMessage(lst, win32con.WM_LBUTTONDOWN, 1, lp); win32api.PostMessage(lst, win32con.WM_LBUTTONUP, 0, lp)
    win32api.PostMessage(lst, win32con.WM_LBUTTONDBLCLK, 1, lp); win32api.PostMessage(lst, win32con.WM_LBUTTONUP, 0, lp)


def open_exact(S, title, query=None, tab=None, rows=4):
    """같은 제목 방이 열려 있으면 그대로. 아니면 검색 결과 1~rows 번째를 차례로 열어 제목이 '띄어쓰기까지 정확히' 같은 방만 채택.
    틀리게 새로 연 방은 원위치 후 닫는다(쓰던 글이 있으면 닫지 않음)."""
    same = [w["hwnd"] for w in K.chat_windows() if w["title"] == title]
    if len(same) > 1: return {"ok": False, "error": f"'{title}' 제목의 방 창이 {len(same)}개 — 하나일 때만 보냅니다"}
    if same: return {"ok": True, "hwnd": same[0], "newly_opened": False}
    lst, err = search(S, query or title, tab)
    if err: return {"ok": False, "error": err}
    tried = []
    if S: S.guard.catch_rooms = True
    try:
        for i in range(rows):
            if S and not typing_gate(S): return dict(TYPING, tried=tried)
            before = {w["hwnd"] for w in K.chat_windows()}
            dblclick_row(lst, i)
            new = K.wait_for(lambda: [w for w in K.chat_windows() if w["hwnd"] not in before], 3 if i == 0 else 1.5, 0.05) or []
            if not new:
                tried.append(f"{i + 1}번째 줄: 열린 방 없음"); continue
            h = new[0]["hwnd"]
            if S: S.adopt_new_room(h)
            t = win32gui.GetWindowText(h)
            if t == title: return {"ok": True, "hwnd": h, "newly_opened": True, "row": i + 1, "tried": tried}
            tried.append(f"{i + 1}번째 줄: {t}")
            e = K.child(h, K.EDIT_CLASS)
            if e and K.edit_text(e) in EMPTY:
                tried[-1] += " (닫음: %s)" % (S.close_new_room(h) if S else O.close_plain(h))
            elif S:
                S.keep_new.add(h)
        return {"ok": False, "error": f"'{title}' 과 제목이 정확히 같은 방을 찾지 못했습니다(보내지 않음)", "tried": tried}
    finally:
        if S: S.guard.catch_rooms = False


def bg_open(name, pick=1, S=None, tab=None):
    """검색 결과 pick 번째를 신호로 더블클릭해 연다(제목 확인은 부르는 쪽에서)"""
    lst, err = search(S, name, tab)
    if err: return {"ok": False, "error": err}
    if S and not typing_gate(S): return dict(TYPING)
    before = {w["hwnd"] for w in K.chat_windows()}; new = []
    if S: S.guard.catch_rooms = True
    try:
        dblclick_row(lst, pick - 1)
        new = K.wait_for(lambda: [w for w in K.chat_windows() if w["hwnd"] not in before], 3, 0.05) or []
        if new and S: S.adopt_new_room(new[0]["hwnd"])
    finally:
        if S: S.guard.catch_rooms = False
    return {"ok": bool(new), "opened": new[0]["title"] if new else None, "hwnd": new[0]["hwnd"] if new else None}


# ── 글·캡처·업로드 확인 ───────────────────────────────
def bg_text(h, text, led):
    """입력창에 EM_REPLACESEL 로 넣어야 '전송' 버튼이 켜진다(WM_SETTEXT 는 버튼이 꺼진 채). 버튼을 창 메시지로 누른다."""
    e = K.child(h, K.EDIT_CLASS)
    if not e: return {"ok": False, "error": "입력창 없음"}
    if not win32gui.IsWindowEnabled(h):                      # 모달(확인 창)이 떠 있는 방 — 신호 클릭은 꺼진 창에도 들어가므로 여기서 막는다
        return {"ok": False, "error": "방 창이 꺼져 있습니다(확인 창 등 모달이 떠 있음) — 글을 넣지 않았습니다"}
    draft = K.edit_text(e)
    if draft not in EMPTY:
        return {"ok": False, "error": "입력창에 쓰던 글(초안)이 있어 지우지 않고 멈췄습니다", "draft": draft[:40]}
    win32api.SendMessage(e, win32con.EM_SETSEL, 0, -1)
    win32api.SendMessage(e, win32con.EM_REPLACESEL, 1, text)
    K.wait_for(lambda: send_button_at(h), 0.8, 0.05)            # 단추가 노래지면(켜지면) 바로 다음으로
    norm = lambda x: x.replace("\r\n", "\n").replace("\r", "\n").strip()
    if norm(K.edit_text(e)) != norm(text):
        win32api.SendMessage(e, win32con.WM_SETTEXT, 0, "")
        return {"ok": False, "error": "입력창에 글이 그대로 들어가지 않아 지우고 멈췄습니다"}
    _, _, cw, ch = win32gui.GetClientRect(h)
    # 화면에서 찾은 자리 먼저, 그다음 실측 좌표(오른쪽·아래): 36·23(12/22) · 60·23(∨ 붙은 판 11/5) · 41·26(링크 카드 12/3)
    err = "전송 버튼을 눌렀지만 입력창이 비지 않았습니다"; used = []
    for spot in (None, None, (36, 23), (60, 23), (41, 26)):
        # 매번 누르기 전에: 방이 켜져 있고 입력창 글이 보낼 글 그대로일 때만(두 번 나가지 않게)
        if not modal_free(h): err = "전송 버튼을 누르는 중 방 위에 다른 창이 떠서 멈췄습니다"; break
        now = K.edit_text(e)
        if now in EMPTY: led.attempt("text"); return {"ok": True, "clicks": used}     # 누르지 않았는데 비었어도 나갔을 수 있다
        if norm(now) != norm(text): err = "입력창 글이 보낼 글과 달라져 더 누르지 않고 멈췄습니다"; break
        at = send_button_at(h) if spot is None else (cw - spot[0], ch - spot[1])
        if not at or at in used: continue
        used.append(at)
        led.attempt("text")                                  # 누르기 직전에 적는다(여기서 죽어도 다음 시도를 막게)
        delivered = send_click(h, *at)
        if K.wait_for(lambda: K.edit_text(e) in EMPTY, 1.5 if delivered else 8, 0.03): return {"ok": True, "clicks": used}
        if not delivered: err = "카톡이 응답하지 않아 더 누르지 않고 멈췄습니다"; break
    else:                                                    # 누름은 모두 전달됐는데 글이 그대로 남아 있다 = 나가지 않음
        if used and norm(K.edit_text(e)) == norm(text): led.unsent("text")
    return {"ok": False, "error": err, "clicks": used}


def grab(h):
    """창을 앞으로 띄우지 않고 캡처(PrintWindow, PW_RENDERFULLCONTENT) → PIL 그림. 화면 밖에 있어도 찍힌다(11/19 실측)"""
    import ctypes, win32ui
    from PIL import Image
    l, t, r, b = win32gui.GetWindowRect(h); w, hh = r - l, b - t
    hdc = win32gui.GetWindowDC(h); src = mem = bmp = old = None
    try:
        src = win32ui.CreateDCFromHandle(hdc); mem = src.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap(); bmp.CreateCompatibleBitmap(src, w, hh); old = mem.SelectObject(bmp)
        if not ctypes.windll.user32.PrintWindow(h, mem.GetSafeHdc(), 2):
            raise RuntimeError("PrintWindow 실패(창이 최소화됐거나 그려지지 않음)")
        info = bmp.GetInfo(); data = bmp.GetBitmapBits(True)
        im = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), data, "raw", "BGRX", 0, 1)
    finally:
        if mem is not None and old is not None: mem.SelectObject(old)
        if bmp is not None: win32gui.DeleteObject(bmp.GetHandle())
        if mem is not None: mem.DeleteDC()
        if src is not None: src.DeleteDC()
        win32gui.ReleaseDC(h, hdc)
    return im


def bg_shot(h, name):
    im = grab(h)
    p = os.path.join(K.SHOT_DIR, f"{name}_{time.strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}.png")
    im.save(p)
    return p


def safe_shot(h, name):
    try: return bg_shot(h, name)
    except Exception as e: return "캡처 실패: %s" % e


def sig_of(im):
    """대화 목록 부분(입력창 위)의 모양 지문 — 새 말풍선·업로드 진행이 끝났는지 보려고"""
    import hashlib
    w, hh = im.size
    return hashlib.md5(im.crop((0, 120, w, hh - 140)).tobytes()).hexdigest()


def list_sig(h):
    return sig_of(grab(h))


def settle(h, quiet, max_wait):
    """화면이 quiet 초 동안 그대로면 즉시, 아니면 max_wait 까지 기다린다(고정 대기 대신)"""
    t0 = time.time(); last = None; since = t0
    while time.time() - t0 < max_wait:
        try: cur = grab(h).tobytes()
        except Exception: cur = None
        if cur is None or cur != last: last = cur; since = time.time()
        elif time.time() - since >= quiet: return True
        time.sleep(0.05)
    return False


def is_yellow(p):
    return p[0] > 235 and p[1] > 205 and p[2] < 90


def yellow_box(im, box):
    """box 안의 카톡 노란색 단추 사각형(왼, 위, 오른, 아래). 단추로 볼 만한 크기가 아니면 None"""
    x0, y0, x1, y1 = [max(0, v) for v in box]; px = im.load(); xs = []; ys = []
    for y in range(y0, min(y1, im.size[1])):
        for x in range(x0, min(x1, im.size[0])):
            if is_yellow(px[x, y]): xs.append(x); ys.append(y)
    if len(xs) < 300: return None
    return min(xs), min(ys), max(xs), max(ys)


def send_button_at(h):
    """'전송' 단추를 캡처에서 찾아 누를 자리(클라이언트 좌표)를 준다. 못 찾으면 None.
    글이 있으면 단추가 노랗다. 오른쪽에 ∨ 칸이 붙은 판도 있어(11/5) '전송' 글자 쪽(왼쪽에서 24)을 누른다."""
    try: im = grab(h)
    except Exception: return None
    w, hh = im.size
    b = yellow_box(im, (w // 2, hh - 50, w, hh))
    if not b or not (36 <= b[2] - b[0] <= 140 and 18 <= b[3] - b[1] <= 45): return None
    l, t, _, _ = win32gui.GetWindowRect(h); cx, cy = win32gui.ClientToScreen(h, (0, 0))
    return b[0] + 24 - (cx - l), (b[1] + b[3]) // 2 - (cy - t)


def my_last_done(h, im):
    """맨 아래 말풍선이 '내 것'이고 그 왼쪽에 시각(오후 7:26)이 찍혔으면 True — 서버까지 간 표시(12/22 실측: 업로드 중엔 시각이 없음).
    배경이 그림이거나 말풍선이 바닥에 없는 등 알아볼 수 없으면 False(부르는 쪽은 예전 방식으로 기다린다)."""
    lst = K.child(h, K.LIST_CLASS)
    if not lst: return False
    wl, wt, _, _ = win32gui.GetWindowRect(h); l, t, r, b = win32gui.GetWindowRect(lst)
    l -= wl; r -= wl; t -= wt; b = min(b - wt, im.size[1]); px = im.load()
    bg = px[l + 6, b - 4]
    diff = lambda p: max(abs(p[i] - bg[i]) for i in range(3)) > 24
    xr = r - 40                                                  # 내 말풍선은 오른쪽에 붙는다(스크롤 막대 왼쪽)
    yb = next((y for y in range(b - 2, max(t, b - 60), -1) if diff(px[xr, y])), None)
    if yb is None: return False
    y = yb - 6; xl = xr                                          # 말풍선 왼쪽 끝: 배경색이 3점 이어지는 곳(시각과의 틈이 5점쯤)
    while xl > l + 60 and any(diff(px[xl - k, y]) for k in range(1, 4)): xl -= 1
    if xl <= l + 60: return False
    band = [(x, yy) for yy in range(yb - 18, yb + 1) for x in range(max(l, xl - 75), xl - 2)]
    if sum(not diff(px[p]) for p in band) < len(band) * 0.6: return False    # 배경이 한 색이 아니면 판단하지 않음
    dark = [p[0] for p in band if max(px[p]) < 130 and max(px[p]) - min(px[p]) < 50]
    return len(dark) >= 25 and max(dark) - min(dark) >= 30


def owned_dialogs(h, visible_only=True):
    """받는 방(h)이 소유한 카톡 창(확인 창 등). 방 위에 무엇이 떠 있는지 보려고"""
    res = []
    def cb(w, _):
        if (win32gui.GetWindow(w, win32con.GW_OWNER) == h and win32gui.GetClassName(w) == K.MAIN_CLASS
                and (not visible_only or win32gui.IsWindowVisible(w))):
            res.append(w)
        return True
    win32gui.EnumWindows(cb, None); return res


def modal_free(h):
    """방이 입력을 받을 수 있는 상태(확인 창 같은 모달이 없음): 방 창이 켜져 있고(IsWindowEnabled) 방 소유의 보이는 카톡 창이 없다.
    11/19 검수: 확인 창이 떠 있으면 방이 회색으로 어두워지고 꺼짐(disabled) — 그 회색 화면 변화를 업로드 끝으로 오판했었다."""
    return bool(win32gui.IsWindowEnabled(h)) and not owned_dialogs(h)


def wait_landed(h, sig0, max_wait=90, one_bubble=False):
    """확인 창이 사라진 상태에서 목록이 sig0(보내기 전)과 달라지고(새 말풍선), 업로드가 끝났으면 True.
    끝 = 2초 동안 더 안 바뀜. 말풍선이 하나뿐이면(one_bubble) 그 말풍선에 시각이 찍히고 0.4초 그대로여도 끝으로 본다.
    확인 창(모달)이 떠 있는 동안 찍힌 화면은 절대 세지 않는다. 시간 안에 못 보면 False.
    한계: 화면 지문이라 그 사이 상대 답장·스크롤이 끼면 늦어지거나 틀릴 수 있다 → 마지막 캡처를 눈으로 확인한다."""
    t0 = time.time(); last = None; stable_since = None
    while time.time() - t0 < max_wait:
        time.sleep(0.1)
        if not modal_free(h):
            last = None; stable_since = None; continue
        im = grab(h); s = sig_of(im)
        if not modal_free(h):                                # 찍는 사이 모달이 떴으면 버림
            last = None; stable_since = None; continue
        if s == sig0:
            last = None; stable_since = None; continue      # 보내기 전 화면 그대로 = 아직 새 말풍선 없음
        if s != last: last = s; stable_since = time.time(); continue
        quiet = time.time() - stable_since
        if quiet >= 2.0 or (one_bubble and quiet >= 0.4 and my_last_done(h, im)): return True
    return False


def wait_text_done(h, sig0, max_wait=4):
    """글 말풍선이 새로 생기고 시각까지 찍혔으면 True(발송 확인). 못 알아보면 None(캡처로 확인)."""
    t0 = time.time()
    while time.time() - t0 < max_wait:
        im = grab(h)
        if sig_of(im) != sig0 and my_last_done(h, im): return True
        time.sleep(0.08)
    return None


# ── 파일: 끌어다 놓기 신호 ────────────────────────────
def bg_drop(S, h, paths, led):
    """WM_DROPFILES → 받는 방 소유의 「파일 전송 — N개 전송」 확인 창(훅이 만들어지는 순간 화면 밖으로) → 버튼 신호.
    확인 창이 3초 안에 안 뜨면 다시 보내지 않고 멈춘다. '열기' 창 방식으로 넘어가지 않는다(중복 전송 위험)."""
    if not O.accepts_files(h):
        return {"ok": False, "error": "방 창이 파일 끌어다 놓기를 받지 않습니다(WS_EX_ACCEPTFILES 없음 — 카톡 업데이트?) — 보내지 않았음"}
    g = S.guard; n0 = len(g.confirms)
    g.confirm_owner = h
    try:
        led.attempt("file")                                  # 떨어뜨리기 직전에 적는다. 이 뒤의 실패는 모두 '확인 못 함'으로 남긴다
        if not O.drop_files(h, paths):
            led.unsent("file")
            return {"ok": False, "error": "끌어다 놓기 신호를 보내지 못했습니다 — 보내지 않았음"}
        # 11/19 검수 버그: 드롭 뒤 방 소유의 '보이지 않는' 카톡 창이 먼저 생길 때가 있다. 그걸 확인 창으로 알고 눌렀더니
        # '안 보임 = 닫힘'으로 보여 성공 처리 → 진짜 확인 창은 남고 글만 나갔다. 그래서 확인 창은
        # ① 받는 방 소유 ② 제목 없음 ③ 실제로 '보이는' 창 ④ 확인 창 크기(너비 200~500, 높이 120~700) ⑤ 방이 꺼짐(모달) 일 때만 인정한다.
        def visible_candidates():
            out = []
            for w in owned_dialogs(h):                       # 훅이 잡은 것 + 놓친 것 모두(보이는 것만)
                if w in g.before or win32gui.GetWindowText(w) != "": continue
                l, t, r, b = win32gui.GetWindowRect(w)
                if 200 <= r - l <= 500 and 120 <= b - t <= 700: out.append(w)
            return out
        first = K.wait_for(lambda: visible_candidates() or None, 3, 0.02)
        hidden = [c["hwnd"] for c in g.confirms[n0:] if c["hwnd"] not in (first or [])]
        if not first:
            return {"ok": False, "error": "파일 전송 확인 창이 3초 안에 뜨지 않았습니다 — 다시 보내지 않고 멈췄습니다(캡처 확인)",
                    "hidden_owned_windows": len(hidden)}
        time.sleep(0.3)                                      # 같이 뜨는 창이 더 있는지 한 번 더 본다
        cands = visible_candidates()
        if len(cands) != 1:
            return {"ok": False, "error": f"받는 방 소유의 보이는 확인 창 후보가 {len(cands)}개 — 누르지 않고 멈췄습니다(보내지 않음)"}
        c = cands[0]
        if c not in g.ours:                                  # 훅이 놓친 창이면 지금 화면 밖으로
            r = win32gui.GetWindowRect(c); g.ours.add(c)
            if S.offscreen: O.move_off(c, 500)
            g.confirms.append({"hwnd": c, "rect0": list(r), "ms": None, "ev": "scan", "visible_at_catch": True})
            O.state_put(O.snapshot(c, "confirm", r))
        if not K.wait_for(lambda: not win32gui.IsWindowEnabled(h), 1.5, 0.02):
            return {"ok": False, "error": "확인 창 후보는 떴는데 방이 모달 상태(꺼짐)가 아니라 진짜 확인 창인지 몰라 누르지 않았습니다(보내지 않음)",
                    "confirm_shot": safe_shot(c, "bg_confirm_odd")}
        info = next((x for x in g.confirms if x["hwnd"] == c), {})
        def drawn():                                         # 버튼이 그려졌나(못 알아보면 예전처럼 0.4초를 채운다)
            try: im = grab(c)
            except Exception: return False
            return yellow_box(im, (0, im.size[1] - 70, im.size[0], im.size[1]))
        if K.wait_for(drawn, 0.4, 0.03): time.sleep(0.05)
        _, _, cw, ch = win32gui.GetClientRect(c)
        g.hold = True
        try: sent_ok = send_click(c, cw // 2, ch - 42)       # 'N개 전송' 버튼 — 한 번만 누른다
        finally: g.hold = False
        gone = lambda: not win32gui.IsWindow(c) or not win32gui.IsWindowVisible(c)
        closed = K.wait_for(lambda: gone() and win32gui.IsWindowEnabled(h) and not visible_candidates(), 6)
        if not closed:
            shot = safe_shot(c, "bg_confirm_fail") if win32gui.IsWindow(c) else None
            if win32gui.IsWindow(c) and win32gui.IsWindowVisible(c):
                win32gui.PostMessage(c, win32con.WM_CLOSE, 0, 0)   # 안 보낸 확인 창은 닫는다(화면에 남기지 않음, 보내지 않음)
            cancelled = K.wait_for(lambda: gone() and win32gui.IsWindowEnabled(h), 2)
            if cancelled: O.state_drop(c)
            return {"ok": False, "error": "'N개 전송' 버튼을 눌렀지만 확인 창이 닫히지 않았습니다 — 다시 누르지 않고 확인 창을 닫았습니다(파일·글 보내지 않음)"
                    if cancelled else "'N개 전송' 버튼을 눌렀지만 확인 창이 닫히지 않았습니다 — 다시 누르지 않음(확인 창이 남아 있음, 글 보내지 않음)",
                    "confirm_shot": shot, "click_delivered": sent_ok, "confirm_cancelled": bool(cancelled)}
        O.state_drop(c)
        return {"ok": True, "files": [os.path.basename(p) for p in paths], "confirm_caught_ms": info.get("ms"),
                "confirm_visible_at_catch": info.get("visible_at_catch"), "hidden_owned_windows": len(hidden)}
    finally:
        g.confirm_owner = None


def send_core(S, h, title, paths, text, led):
    """열려 있는 방 h 에 파일(끌어다 놓기) → 업로드 끝 확인 → 글. 실패하면 다시 보내지 않고 dict 로 돌려준다."""
    pid = win32process.GetWindowThreadProcessId(h)[1]; t0 = time.time(); tm = {}

    def still_room():   # 창이 그대로인가(닫히고 핸들이 재사용되지 않았나)
        return (win32gui.IsWindow(h) and win32gui.GetWindowText(h) == title and win32gui.GetClassName(h) == K.MAIN_CLASS
                and win32process.GetWindowThreadProcessId(h)[1] == pid and bool(K.child(h, K.EDIT_CLASS)))

    def fail(**kw):
        kw["ok"] = False; kw["seconds"] = tm; kw.setdefault("screenshot", safe_shot(h, "bg_fail") if win32gui.IsWindow(h) else None)
        return kw

    # 카톡이 맨 앞이면 '파일 전송' 확인 창이 초점을 가져간다(다른 프로그램이 맨 앞이면 안 가져감) → 그때만 기다린다
    if paths and O.pid_of(win32gui.GetForegroundWindow()) == S.pid:
        if not typing_gate(S): return fail(step="파일", **{k: v for k, v in TYPING.items() if k != "ok"}, screenshot=None)
        if not still_room(): return fail(error="받는 방 창이 바뀌어 아무것도 보내지 않았습니다")
    if K.edit_text(K.child(h, K.EDIT_CLASS)) not in EMPTY:
        return fail(error="입력창에 쓰던 글(초안)이 있어 아무것도 보내지 않았습니다", screenshot=None)
    if win32gui.IsIconic(h):
        return fail(error="받는 방 창이 최소화돼 있어 멈췄습니다(복원하면 화면 안에 뜸 · 캡처 불가) — 방 창을 최소화에서 풀어 두거나 닫아 두면 됩니다", screenshot=None)
    S.park(h)
    res = {"ok": True}
    if not K.wait_for(lambda: modal_free(h), 2, 0.05):
        return fail(error="방 위에 이미 다른 창(확인 창 등)이 떠 있어 아무것도 보내지 않았습니다", owned_visible=len(owned_dialogs(h)))
    if paths:
        if not still_room(): return fail(error="받는 방 창이 바뀌어 아무것도 보내지 않았습니다")
        if h in S.new: settle(h, 0.3, 2.0)                    # 막 연 방은 대화가 다 그려진 뒤의 모양을 기준으로
        sig0 = list_sig(h)
        res = bg_drop(S, h, paths, led); tm["파일"] = round(time.time() - t0, 1)
        if not res.get("ok"): return fail(step="파일", **{k: v for k, v in res.items() if k != "ok"})
        img = [os.path.splitext(p)[1].lower() in (".jpg", ".jpeg", ".png") for p in paths]    # 사진 묶음은 말풍선 하나(12/22 실측)
        landed = wait_landed(h, sig0, one_bubble=len(paths) == 1 or (len(paths) <= 10 and all(img))); tm["업로드"] = round(time.time() - t0, 1)
        res["landed"] = landed
        if not landed:
            return fail(step="업로드", error="파일 업로드가 끝난 것을 확인하지 못해 글은 보내지 않았습니다", files=res.get("files"),
                        note="캡처로 파일이 올라갔는지 확인한 뒤, 글만 따로 보낼 것(파일은 다시 보내지 말 것)")
        led.sent("file")
    if text.strip():
        if not still_room(): return fail(error="받는 방 창이 바뀌어 글은 보내지 않았습니다", files=res.get("files"))
        if not modal_free(h):                                # 확인 창 등 모달이 남아 있으면 글을 보내지 않는다
            return fail(step="글", error="방 위에 확인 창(모달)이 남아 있어 글은 보내지 않았습니다", files=res.get("files"),
                        owned_visible=len(owned_dialogs(h)))
        if h in S.new and not paths: settle(h, 0.3, 2.0)
        sig1 = list_sig(h)
        tr = bg_text(h, text, led)
        if tr.get("ok"): tr["confirmed"] = wait_text_done(h, sig1)
        if tr.get("confirmed"): led.sent("text")
    else:
        tr = {"ok": True, "skipped": "보낼 글 없음(파일만)"}
    tm["글"] = round(time.time() - t0, 1)
    return {"ok": bool(tr.get("ok")) and res.get("ok", True), "room": title, "files": res.get("files", []),
            "upload_landed": res.get("landed"), "confirm_caught_ms": res.get("confirm_caught_ms"),
            "hidden_owned_windows": res.get("hidden_owned_windows"),
            "text_sent": tr.get("ok"), "text_error": tr.get("error"),
            "text_confirmed": tr.get("confirmed"), "clicks": tr.get("clicks"), "seconds": tm,
            "screenshot": safe_shot(h, "bg_sent"),
            "note": "ok 는 '조작이 끝났다'는 뜻 — 파일 개수·순서는 screenshot 을 Read 로 열어 눈으로 확인해야 확정"}


def dup_stop(dup):
    return {"ok": False, "step": "중복 확인", "error": "10분 안에 같은 방에 보낸 것과 같은 내용이 있어 아무것도 보내지 않았습니다", "duplicate": dup,
            "hint": ("앞의 것이 '확인 못 함'입니다 — 앞 전송의 캡처나 카톡 방에서 올라갔는지 먼저 확인하세요. " if any(d["state"] != "보냄" for d in dup) else "이미 보냈습니다. ")
                    + "사용자가 다시 보내라고 하면 같은 명령에 --again 을 붙입니다"}


def dup_warn(dup):
    return "10분 안에 보낸 것과 겹칩니다(실제로 보내려면 --again 필요): " + ", ".join(f"{d['what']} {d['ago']} {d['state']}" for d in dup)


def run_send(title, paths=(), text="", offscreen=True, open_query=None, tab=None, keep=False, dry=False, must_be_open=False, again=False):
    """방 열기(필요하면) → 보내기(또는 dry 면 캡처만) → 원위치·닫기까지 한 번에. 결과 dict(offscreen·focus_stolen_ms·restored 포함)."""
    t0 = time.time(); r = {}; S = None
    led = G.Ledger(title, paths, text, readonly=dry); dup = [] if again else led.duplicates()     # 카톡을 건드리기 전에
    if dup and not dry: return dict(dup_stop(dup), sec_total=round(time.time() - t0, 1), warn=" · ".join(led.warns) or None)
    if dup: led.warns.append(dup_warn(dup))
    cur0 = win32gui.GetCursorPos()
    try:
        with O.Session(offscreen=offscreen, close_new=not keep) as S:
            if must_be_open and not [w for w in K.chat_windows() if w["title"] == title]:
                r = {"ok": False, "error": f"'{title}' 제목의 대화방 창이 없습니다(--open 을 주면 찾아서 엽니다)",
                     "open_rooms": [w["title"] for w in K.chat_windows()]}
            else:
                o = open_exact(S, title, open_query, tab)
                r["sec_open"] = round(time.time() - t0, 1)
                if not o.get("ok"):
                    r.update(o); r["step"] = "방 열기"
                else:
                    h = o["hwnd"]; r["newly_opened"] = o["newly_opened"]
                    if o.get("tried"): r["tried"] = o["tried"]
                    if dry:
                        S.park(h)
                        if o["newly_opened"]: settle(h, 0.3, 2.0)        # 막 연 방은 대화가 그려질 때까지(캡처가 비지 않게)
                        e = K.child(h, K.EDIT_CLASS)
                        r.update(ok=True, dry_run=True, room=title, files=list(paths), text=text,
                                 draft_empty=bool(e) and K.edit_text(e) in EMPTY, screenshot=safe_shot(h, "bg_dry"))
                    else:
                        r.update(send_core(S, h, title, list(paths), text, led))
                        if not r.get("ok") and h in S.new and win32gui.IsWindow(h):
                            e = K.child(h, K.EDIT_CLASS)
                            if r.get("step") == "업로드" or (e and K.edit_text(e) not in EMPTY):
                                S.keep_new.add(h)    # 업로드가 끝났는지 모르거나 입력창에 글이 남았으면 연 방을 닫지 않는다(업로드 취소·글 잃음 방지)
            back_to_chat_tab(S)
    except RuntimeError as e:
        r = {"ok": False, "error": str(e)}
    if S: r.update(S.report)
    if led.warns: r["warn"] = " · ".join(led.warns)
    r["sec_total"] = round(time.time() - t0, 1)
    r["cursor_moved"] = win32gui.GetCursorPos() != cur0
    return r


# ── 명령 ───────────────────────────────────────────
def cmd_bgsend(argv):
    import argparse, io
    ap = argparse.ArgumentParser(prog="kakao_bg.py send")
    ap.add_argument("title"); ap.add_argument("paths", nargs="*")
    ap.add_argument("--text"); ap.add_argument("--text-file"); ap.add_argument("--yes", action="store_true")
    ap.add_argument("--open", nargs="?", const="", default=None, help="방이 안 열려 있으면 이 검색어로 찾아 연다(빈 값이면 방 제목으로)")
    ap.add_argument("--tab", choices=["chat", "open"], default="chat", help="--open 으로 찾을 탭(오픈채팅방은 open)")
    ap.add_argument("--keep", action="store_true", help="이번에 연 방을 닫지 않고 원래 자리에 남긴다")
    ap.add_argument("--onscreen", action="store_true", help="화면 밖 이동을 끈다(창이 원래 자리에서 일함)")
    ap.add_argument("--sign", action="store_true", help="AI 비서 안내 문구를 붙인다(기본은 안 붙임)")
    ap.add_argument("--again", action="store_true", help="10분 안에 보낸 것과 같은 내용이어도 이번 한 번은 보낸다")
    ap.add_argument("--no-sign", action="store_true", help="(옛 옵션 — 이제 기본이 안 붙임)")
    a = ap.parse_args(argv)
    paths = [os.path.abspath(p) for p in a.paths]
    miss = [p for p in paths if not os.path.isfile(p)]
    if miss: K.out(ok=False, error="파일이 없습니다", missing=miss)
    names = [os.path.basename(p) for p in paths]
    if len(set(n.lower() for n in names)) != len(names): K.out(ok=False, error="파일 이름이 겹칩니다")
    body = io.open(a.text_file, encoding="utf-8-sig").read().rstrip("\n") if a.text_file else (a.text or "")
    force = a.sign and not a.no_sign
    text = K.with_sign(body, a.title, force) if body.strip() else K.sign_for(a.title, force)
    if not paths and not text.strip(): K.out(ok=False, error="보낼 글도 파일도 없습니다")
    lk = O.lock()
    if lk is None: K.out(ok=False, error="다른 카톡 전송이 실행 중입니다(잠금) — 끝난 뒤 다시")
    try:
        K.stop_if_popups("보내기")
        same = [w["hwnd"] for w in K.chat_windows() if w["title"] == a.title]
        if len(same) > 1:
            K.out(ok=False, error=f"'{a.title}' 제목의 대화방 창이 {len(same)}개 — 정확히 하나일 때만 보냅니다(같은 제목 방은 닫기)",
                  open_rooms=[w["title"] for w in K.chat_windows()])
        if not a.yes:
            dup = [] if a.again else G.Ledger(a.title, paths, text, readonly=True).duplicates()
            K.out(warn=dup_warn(dup) if dup else None, ok=True, dry_run=True, room=a.title, room_open=bool(same), files=paths, text=text, offscreen=not a.onscreen,
                  note="--yes 를 붙여야 보냅니다(파일 끌어다 놓기 → 업로드 끝 확인 → 글)" + ("" if same or a.open is not None else " · 방이 안 열려 있음 — --open 을 주면 찾아 엽니다"))
        r = run_send(a.title, paths, text, offscreen=not a.onscreen, open_query=(a.open or None), tab=a.tab,
                     keep=a.keep, must_be_open=(a.open is None), again=a.again)
        if r.get("ok"):
            import kakao_book
            kakao_book.record(a.title, tab=a.tab if a.open is not None else None, query=(a.open or None))
        K.out(**r)
    finally:
        O.unlock(lk)


def cmd_bgopen(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="kakao_bg.py open")
    ap.add_argument("name"); ap.add_argument("expect", nargs="?")
    ap.add_argument("--tab", choices=["chat", "open"], default="chat"); ap.add_argument("--onscreen", action="store_true")
    a = ap.parse_args(argv)
    lk = O.lock()
    if lk is None: K.out(ok=False, error="다른 카톡 전송이 실행 중입니다(잠금)")
    try:
        r = {}; S = None
        try:
            with O.Session(offscreen=not a.onscreen, close_new=False) as S:     # 연 방은 끝나면 제자리로 돌아와 남는다(초점은 안 가져감)
                r = bg_open(a.name, S=S, tab=a.tab)
                if r["ok"] and a.expect and r["opened"] != a.expect:
                    S.close_new_room(r["hwnd"])
                    r = {"ok": False, "error": f"열린 방 '{r['opened']}' 이 기대한 '{a.expect}' 과 달라 닫고 멈췄습니다(보내지 않음)"}
        except RuntimeError as e:
            r = {"ok": False, "error": str(e)}
        if S: r.update(S.report)
        r.pop("hwnd", None)
        if not r.get("ok") and not r.get("error"): r["error"] = "창 메시지로 방을 열지 못함"
        K.out(**r)
    finally:
        O.unlock(lk)


if __name__ == "__main__":
    cmd, rest = sys.argv[1], sys.argv[2:]
    {"send": cmd_bgsend, "open": cmd_bgopen}[cmd](rest)
