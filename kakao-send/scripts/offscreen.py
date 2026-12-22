# -*- coding: utf-8 -*-
"""카톡 창을 '화면 밖'에서 다루는 공용 모듈.

보내는 동안 내 화면에 카톡 창이 뜨지 않고, 마우스·키보드·초점을 뺏지 않게 한다.
  - park/unpark : 방 창·본창을 화면 밖(가상 화면 왼쪽 -4000)으로 옮기고, 끝나면 원래 자리·상태로 정확히 되돌린다
  - Guard       : WinEvent 훅 스레드 — ① 받는 방 소유의 '파일 전송' 확인 창이 만들어지는 순간 화면 밖으로
                  ② 새로 열리는 방 창을 보이는 순간 화면 밖으로 ③ 카톡이 초점을 가져가면 즉시 내가 쓰던 창으로 되돌림(시간 측정)
  - 상태 파일   : %TEMP%\\kakao_send\\offscreen_state.json — 옮긴 창과 원래 자리. 다음 실행 시작 때 남은 것을 먼저 되돌린다
  - drop_files  : WM_DROPFILES 로 파일 넣기('열기' 창 없음, 다른 폴더 파일도 한 번에)
  - lock        : 중복 실행 잠금(Mutex). 자식 프로세스는 환경변수로 넘겨받는다
실제 마우스·키보드(SetCursorPos·mouse_event·keybd_event·SendInput)는 이 모듈에서 쓰지 않는다.
"""
import ctypes, json, os, sys, threading, time
from ctypes import wintypes as W
import win32api, win32con, win32gui, win32process, win32event

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakao as K

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
WinEventProc = ctypes.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
u32.SetWinEventHook.argtypes = [W.UINT, W.UINT, W.HMODULE, WinEventProc, W.DWORD, W.DWORD, W.UINT]
u32.SetWinEventHook.restype = W.HANDLE
u32.UnhookWinEvent.argtypes = [W.HANDLE]
u32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
u32.SetForegroundWindow.argtypes = [W.HWND]
u32.SwitchToThisWindow.argtypes = [W.HWND, W.BOOL]; u32.SwitchToThisWindow.restype = None
u32.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
u32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]; u32.PostMessageW.restype = W.BOOL
u32.MsgWaitForMultipleObjects.argtypes = [W.DWORD, ctypes.c_void_p, W.BOOL, W.DWORD, W.DWORD]
k32.GlobalAlloc.restype = W.HGLOBAL; k32.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]
k32.GlobalLock.restype = ctypes.c_void_p; k32.GlobalLock.argtypes = [W.HGLOBAL]
k32.GlobalUnlock.argtypes = [W.HGLOBAL]; k32.GlobalFree.argtypes = [W.HGLOBAL]
k32.GetCurrentThread.restype = W.HANDLE; k32.SetThreadPriority.argtypes = [W.HANDLE, ctypes.c_int]

STATE = os.path.join(K.SHOT_DIR, "offscreen_state.json")
OFF_X = u32.GetSystemMetrics(76) - 4000          # 가상 화면(모든 모니터) 왼쪽 끝에서 4000 더 왼쪽 — 지금 PC 는 -4000
OFF_Y = 100
MOVE = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
LOCK_NAME = "Local\\KakaoSendLock"
LOCK_ENV = "KAKAO_SEND_LOCK_HELD"
_state_lock = threading.Lock()


# ── 작은 도구 ─────────────────────────────────────────
def pid_of(h):
    try: return win32process.GetWindowThreadProcessId(h)[1]
    except Exception: return None


def on_screen(rect):
    """사각형이 어느 모니터와라도 겹치면 True (왼쪽에 모니터가 있는 PC 도 오판하지 않게)"""
    class R(ctypes.Structure): _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    rr = R(*rect)
    return bool(u32.MonitorFromRect(ctypes.byref(rr), 0))   # MONITOR_DEFAULTTONULL


def parked_rect(rect):
    """화면 밖(우리가 옮긴 자리 근처)인가 — 최소화 좌표(-32000)는 아니다"""
    return rect[0] <= OFF_X + 1500 and rect[0] > -30000 and not on_screen(rect)


def safe_spot(w, h):
    """주 모니터 작업 영역 안의 적당한 자리"""
    wa = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0), 1))["Work"]
    x = wa[0] + 100; y = wa[1] + 80
    return x, y, min(w, wa[2] - wa[0] - 120), min(h, wa[3] - wa[1] - 100)


def top_windows():
    s = set(); win32gui.EnumWindows(lambda w, _: s.add(w), None); return s


def owned_windows(m):
    """본창이 소유한 카톡 창 중 크기가 있는 것(아래 광고 띠 등)"""
    pid = pid_of(m); res = []
    def cb(h, _):
        if pid_of(h) == pid and win32gui.GetWindow(h, win32con.GW_OWNER) == m and win32gui.GetClassName(h) == K.MAIN_CLASS:
            r = win32gui.GetWindowRect(h)
            if r[2] - r[0] > 0 and r[3] - r[1] > 0: res.append(h)
        return True
    win32gui.EnumWindows(cb, None); return res


# ── 상태 파일 ─────────────────────────────────────────
def load_state():
    try:
        with open(STATE, encoding="utf-8") as f: return json.load(f)
    except Exception: return {"items": {}}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def state_put(rec):
    with _state_lock:
        st = load_state(); st.setdefault("items", {})[str(rec["hwnd"])] = rec; save_state(st)


def state_drop(h):
    with _state_lock:
        st = load_state()
        if st.get("items", {}).pop(str(h), None) is not None: save_state(st)


# ── 옮기기·되돌리기 ───────────────────────────────────
def snapshot(h, kind, rect0=None):
    return {"hwnd": h, "kind": kind, "title": win32gui.GetWindowText(h), "class": win32gui.GetClassName(h), "pid": pid_of(h),
            "vis0": bool(win32gui.IsWindowVisible(h)), "iconic0": bool(win32gui.IsIconic(h)),
            "rect0": list(rect0 or win32gui.GetWindowRect(h)), "wp0": [list(x) if isinstance(x, tuple) else x for x in win32gui.GetWindowPlacement(h)],
            "ts": time.strftime("%Y-%m-%d %H:%M:%S")}


def same_window(rec):
    h = rec["hwnd"]
    return bool(win32gui.IsWindow(h)) and win32gui.GetClassName(h) == rec["class"] and pid_of(h) == rec["pid"]


def move_off(h, dy=0):
    return bool(u32.SetWindowPos(h, None, OFF_X, OFF_Y + dy, 0, 0, MOVE | win32con.SWP_NOSIZE))


def restore(rec):
    """기록해 둔 원래 자리·상태로. 돌려준 값: 'ok' / 'gone' / 'mismatch:…'"""
    if not same_window(rec): return "gone"
    h = rec["hwnd"]; l, t, r, b = rec["rect0"]
    if rec["kind"] == "main_owned":                         # 본창에 붙은 창(아래 광고 띠 등): 보이기 상태와 자리를 그대로
        if not rec["vis0"] and win32gui.IsWindowVisible(h): win32gui.ShowWindow(h, win32con.SW_HIDE)
        u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
        if rec["vis0"] and not win32gui.IsWindowVisible(h): win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
        ok = list(win32gui.GetWindowRect(h)) == rec["rect0"] and bool(win32gui.IsWindowVisible(h)) == rec["vis0"]
    elif rec["kind"] == "main" and not rec["vis0"]:          # 숨어 있던 본창: 숨기고 → 자리만 되돌림(보이지 않음)
        win32gui.ShowWindow(h, win32con.SW_HIDE)
        u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
        ok = (not win32gui.IsWindowVisible(h)) and list(win32gui.GetWindowRect(h)) == rec["rect0"]
    elif rec["iconic0"]:                                    # 최소화였던 창: 원래 placement 로, 활성화 없이 다시 최소화
        fl, _, pmin, pmax, rc = rec["wp0"]
        win32gui.SetWindowPlacement(h, (fl, win32con.SW_SHOWMINNOACTIVE, tuple(pmin), tuple(pmax), tuple(rc)))
        ok = bool(win32gui.IsIconic(h)) and list(win32gui.GetWindowPlacement(h)[4]) == list(rc)
    else:
        u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
        ok = list(win32gui.GetWindowRect(h)) == rec["rect0"]
    if ok: state_drop(h)
    return "ok" if ok else "mismatch:%s" % (list(win32gui.GetWindowRect(h)),)


def close_restored(rec, timeout=1.5):
    """이번에 연 방: 숨긴 채 원래 자리로 되돌린 뒤 닫는다(카톡은 닫을 때의 자리를 기억 — 화면 밖에서 닫으면 다음에 (0,100)에 뜸).
    숨긴 채 옮기면 내 화면에 번쩍이지 않는다. 안 닫히면 다시 보이게 해 둔다."""
    if not same_window(rec): state_drop(rec["hwnd"]); return "gone"
    h = rec["hwnd"]; l, t, r, b = rec["rect0"]
    win32gui.ShowWindow(h, win32con.SW_HIDE)
    u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
    at = list(win32gui.GetWindowRect(h))
    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    if K.wait_for(lambda: not win32gui.IsWindow(h), timeout, 0.05):
        state_drop(h)
        return "ok" if at == rec["rect0"] else "closed_but_rect:%s" % at
    win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)       # 안 닫혔으면 원래 자리에 보이게(숨은 채 남기지 않음)
    state_drop(h)
    return "not_closed"


def close_plain(h, timeout=1.5):
    """화면 안 방식(--onscreen)에서 닫기"""
    state_drop(h)
    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    return "ok" if K.wait_for(lambda: not win32gui.IsWindow(h), timeout, 0.05) else "not_closed"


def cleanup_stale():
    """시작할 때: 지난 실행이 되돌리지 못한 창을 먼저 제자리로. 기록이 없으면 주 모니터 안 적당한 자리로."""
    fixed = []
    with _state_lock:
        st = load_state(); items = list(st.get("items", {}).values())
    items.sort(key=lambda x: {"main_owned": 1}.get(x.get("kind"), 0))     # 본창 다음에 붙은 창
    for rec in items:
        try:
            if rec.get("kind") in ("new_room", "room", "main", "confirm", "main_owned"):
                r = restore(rec) if rec.get("kind") != "new_room" else restore(dict(rec, iconic0=False))
                fixed.append({"title": rec.get("title"), "kind": rec.get("kind"), "result": r})
        except Exception as e:
            fixed.append({"title": rec.get("title"), "error": repr(e)})
        state_drop(rec["hwnd"])
    m = K.main_window(); pid = pid_of(m) if m else None
    if pid:
        def cb(h, _):
            if pid_of(h) != pid or win32gui.GetClassName(h) != K.MAIN_CLASS: return True
            try:
                if win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h):
                    r = win32gui.GetWindowRect(h)
                    if parked_rect(r):
                        w, hh = r[2] - r[0], r[3] - r[1]
                        if h != m and win32gui.GetWindow(h, win32con.GW_OWNER) == m:     # 본창 아래 띠: 본창 아래쪽에 다시 붙인다
                            mr = win32gui.GetWindowPlacement(m)[4] if win32gui.IsIconic(m) else win32gui.GetWindowRect(m)
                            x, y = mr[0] + 1, mr[3] - hh - 1; how = "glued_to_main"
                        else:
                            x, y, w, hh = safe_spot(w, hh); how = "moved_to_primary"
                        u32.SetWindowPos(h, None, x, y, w, hh, MOVE)
                        fixed.append({"title": win32gui.GetWindowText(h), "kind": "stray", "result": how})
                elif h == m:                                    # 숨김·최소화 본창의 '복원될 자리'가 화면 밖이면
                    fl, sc, pmin, pmax, rc = win32gui.GetWindowPlacement(h)
                    if parked_rect(rc):
                        x, y, w, hh = safe_spot(rc[2] - rc[0], rc[3] - rc[1])
                        if win32gui.IsIconic(h):
                            win32gui.SetWindowPlacement(h, (fl, win32con.SW_SHOWMINNOACTIVE, pmin, pmax, (x, y, x + w, y + hh)))
                        else:
                            u32.SetWindowPos(h, None, x, y, w, hh, MOVE)
                        fixed.append({"title": "카카오톡(본창)", "kind": "stray_main", "result": "moved_to_primary"})
            except Exception as e:
                fixed.append({"error": repr(e)})
            return True
        win32gui.EnumWindows(cb, None)
    return fixed


# ── 파일 끌어다 놓기 ──────────────────────────────────
def accepts_files(h):
    return bool(win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_ACCEPTFILES)


def drop_files(h, paths):
    """DROPFILES(pFiles=20, pt=0,0, fNC=0, fWide=1) + UTF-16 경로들 → WM_DROPFILES 를 방 최상위 창에 PostMessage.
    받는 쪽(카톡)이 DragFinish 로 정리한다. 보내기에 실패했을 때만 여기서 메모리를 푼다."""
    body = ("\0".join(paths) + "\0\0").encode("utf-16-le")
    data = (20).to_bytes(4, "little") + b"\0" * 8 + (0).to_bytes(4, "little") + (1).to_bytes(4, "little") + body
    hg = k32.GlobalAlloc(0x0042, len(data))                 # GMEM_MOVEABLE | GMEM_ZEROINIT
    if not hg: return False
    p = k32.GlobalLock(hg); ctypes.memmove(p, data, len(data)); k32.GlobalUnlock(hg)
    if u32.PostMessageW(h, 0x0233, hg, 0): return True     # WM_DROPFILES
    k32.GlobalFree(hg); return False


# ── 중복 실행 잠금 ────────────────────────────────────
def lock():
    """잠금을 잡으면 핸들, 다른 전송이 돌고 있으면 None. 부모가 이미 잡았으면(환경변수) 'inherited'."""
    if os.environ.get(LOCK_ENV) == "1": return "inherited"
    h = win32event.CreateMutex(None, False, LOCK_NAME)
    if win32event.WaitForSingleObject(h, 0) in (0, 128):     # WAIT_OBJECT_0 / WAIT_ABANDONED
        os.environ[LOCK_ENV] = "1"                          # 이 프로세스가 띄우는 자식은 잠금을 넘겨받음
        return h
    win32api.CloseHandle(h); return None


def unlock(h):
    if h and h != "inherited":
        try: win32event.ReleaseMutex(h); win32api.CloseHandle(h)
        except Exception: pass
        os.environ.pop(LOCK_ENV, None)


# ── 훅 스레드 ─────────────────────────────────────────
class Guard(threading.Thread):
    """카톡 프로세스의 창 이벤트를 바깥 훅으로 받는다(훅을 건 이 스레드가 메시지를 돌려야 콜백이 온다)."""

    def __init__(self, pid, move=True, on_park=None):
        super().__init__(daemon=True)
        self.pid, self.move, self.on_park = pid, move, on_park
        self.fg0 = win32gui.GetForegroundWindow()
        self.before = top_windows()
        self.hold = False                  # 확인 창 버튼을 누르는 동안 True
        self.confirm_owner = None          # 이 방(hwnd) 소유의 새 확인 창을 잡는다
        self.confirms = []                 # [{hwnd, rect0, ms, visible_at_catch}]
        self.catch_rooms = False           # 새로 열리는 방 창을 잡는다
        self.rooms = {}                    # hwnd -> 처음 보일 때의 rect(원래 자리)
        self.ours = set()                  # 우리가 다루는 창(초점이 가면 되돌림)
        self.focus_ms = 0.0; self._since = None; self.fg_log = []; self.errors = []; self.ev_log = []; self.removes = 0
        self.t0 = time.perf_counter()
        self.ready = threading.Event(); self._halt = threading.Event()

    # 콜백은 짧게 — 옮기기 먼저, 기록은 그다음
    def _cb(self, hook, ev, hwnd, idObj, idChild, th, t):
        try:
            if not hwnd or idObj != 0 or idChild != 0: return
            if ev == 0x0003: self._on_fg(hwnd); return
            if hwnd in self.before: return
            if win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & win32con.WS_CHILD: return
            if win32gui.GetClassName(hwnd) != K.MAIN_CLASS: return          # 툴팁(tooltips_class32) 등은 여기서 걸러짐
            own = win32gui.GetWindow(hwnd, win32con.GW_OWNER)
            if self.confirm_owner and len(self.ev_log) < 40:
                self.ev_log.append([round((time.perf_counter() - self.t0) * 1000, 1), hex(ev), own == self.confirm_owner,
                                    bool(win32gui.IsWindowVisible(hwnd)), list(win32gui.GetWindowRect(hwnd))[:2]])
            if self.confirm_owner and own == self.confirm_owner:
                if hwnd in self.ours:                                       # 카톡이 다시 화면 안으로 옮기면 또 밖으로
                    if self.move and on_screen(win32gui.GetWindowRect(hwnd)):
                        move_off(hwnd, 500); self.removes += 1
                    return
                r = win32gui.GetWindowRect(hwnd); vis = bool(win32gui.IsWindowVisible(hwnd))
                if self.move: move_off(hwnd, 500)
                ms = round((time.perf_counter() - self.t0) * 1000, 1)
                self.ours.add(hwnd)
                self.confirms.append({"hwnd": hwnd, "rect0": list(r), "ms": ms, "ev": hex(ev), "visible_at_catch": vis})
                if self.on_park: self.on_park(hwnd, "confirm", r)
                return
            if hwnd in self.rooms:                                          # 카톡이 다시 화면 안으로 끌어오면 또 옮김
                if (self.move and win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
                        and on_screen(win32gui.GetWindowRect(hwnd))): move_off(hwnd)
                return
            if self.catch_rooms:
                if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd): return
                r = win32gui.GetWindowRect(hwnd)
                if r[2] - r[0] < 50 or not on_screen(r): return
                if not K.child(hwnd, K.EDIT_CLASS): return                  # 입력창이 있는 창 = 대화방만
                if self.move: move_off(hwnd)
                self.rooms[hwnd] = list(r); self.ours.add(hwnd)
                if self.on_park: self.on_park(hwnd, "new_room", r)
        except Exception as e:
            self.errors.append(repr(e)[:120])

    def _ours_kakao(self, h):
        """우리가 다루는 카톡 창(옮긴 방·새 방·확인 창·화면 밖 창)이 맨 앞인가 — 사용자가 직접 누른 화면 안 카톡 창은 건드리지 않는다"""
        if not h or h == self.fg0 or pid_of(h) != self.pid: return False
        return h in self.ours or h not in self.before or not on_screen(win32gui.GetWindowRect(h))

    def _close_since(self, now):
        if self._since is not None:
            self.focus_ms += (now - self._since) * 1000; self._since = None

    def _on_fg(self, hwnd):
        # 이벤트의 창이 아니라 '실제 맨 앞 창'으로 판단한다 — 카톡이 뒤에서 자기 창을 활성화하면 이벤트만 오고 맨 앞은 안 바뀌는 때가 있다(11/19 실측)
        now = time.perf_counter(); cur = win32gui.GetForegroundWindow()
        if len(self.fg_log) < 30:
            self.fg_log.append([round((now - self.t0) * 1000), "ev_kakao" if pid_of(hwnd) == self.pid else "ev_other",
                                "fg_ours" if self._ours_kakao(cur) else ("fg_start" if cur == self.fg0 else "fg_other"),
                                (win32gui.GetClassName(cur) or "")[:18] if cur else None])
        if self._ours_kakao(cur):
            if self._since is None: self._since = now
            self.give_back()
            if not self._ours_kakao(win32gui.GetForegroundWindow()): self._close_since(time.perf_counter())
        else:
            self._close_since(now)

    def give_back(self):
        """초점을 시작 때 창으로 되돌린다. 안 되면 지금 맨 앞 스레드에 잠시 붙어서 다시."""
        f = self.fg0
        if not f or not win32gui.IsWindow(f): return False
        # 12/16 실측: 시작할 때 맨 앞이 카톡이면, 초점을 카톡 방으로 되돌리는 순간 확인 창의 전송 버튼이 안 눌린다 → 확인 창이 떠 있는 동안은 되돌리지 않는다
        # 버튼을 누르는 동안(hold)은 시작 창이 무엇이든 초점을 건드리지 않는다(누름·뗌 사이에 초점이 바뀌면 누름이 취소될 수 있음 — 12/16 검토)
        if self.hold or (self.confirm_owner and pid_of(f) == self.pid):
            if len(self.fg_log) < 30: self.fg_log.append(["give_back", "held"])
            return False
        if u32.SetForegroundWindow(f) and win32gui.GetForegroundWindow() == f:
            if len(self.fg_log) < 30: self.fg_log.append(["give_back", "direct"])
            return True
        cur = win32gui.GetForegroundWindow()
        t1 = win32process.GetWindowThreadProcessId(cur)[0]; me = win32api.GetCurrentThreadId()
        att = False
        try:
            att = bool(u32.AttachThreadInput(me, t1, True)); u32.SetForegroundWindow(f)
        finally:
            if att: u32.AttachThreadInput(me, t1, False)
        ok = win32gui.GetForegroundWindow() == f
        how = "attach"
        if not ok:                                           # 마지막 수단: Alt+Tab 과 같은 전환(키 입력은 쓰지 않음)
            u32.SwitchToThisWindow(f, True); ok = win32gui.GetForegroundWindow() == f; how = "switch"
        if len(self.fg_log) < 30: self.fg_log.append(["give_back", how, ok, att])
        return ok

    def run(self):
        k32.SetThreadPriority(k32.GetCurrentThread(), 15)              # THREAD_PRIORITY_TIME_CRITICAL — 확인 창을 한 박자라도 빨리 옮기려고
        proc = WinEventProc(self._cb); self._proc = proc               # 콜백 객체를 붙잡아 둔다(GC 방지)
        h1 = u32.SetWinEventHook(0x8000, 0x800B, None, proc, self.pid, 0, 0x0002)   # CREATE~LOCATIONCHANGE, 카톡만, 바깥 훅
        h2 = u32.SetWinEventHook(0x0003, 0x0003, None, proc, 0, 0, 0x0002)          # EVENT_SYSTEM_FOREGROUND, 전체
        self.hooked = bool(h1) and bool(h2)
        self.ready.set()
        msg = W.MSG()
        try:
            last_try = 0.0
            while not self._halt.is_set():
                u32.MsgWaitForMultipleObjects(0, None, False, 15, 0x04FF)          # 메시지 오면 바로 깸
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    u32.TranslateMessage(ctypes.byref(msg)); u32.DispatchMessageW(ctypes.byref(msg))
                if self._since is not None and time.perf_counter() - last_try > 0.05:   # 카톡이 아직 맨 앞이면 50ms 마다 다시 되돌림
                    last_try = time.perf_counter(); cur = win32gui.GetForegroundWindow()
                    if self._ours_kakao(cur): self.give_back()
                    if not self._ours_kakao(win32gui.GetForegroundWindow()): self._close_since(time.perf_counter())
        finally:
            if h1: u32.UnhookWinEvent(h1)
            if h2: u32.UnhookWinEvent(h2)

    def renew(self):
        """타자를 기다리는 동안 사용자가 다른 창으로 옮겼거나 새 창을 열었을 수 있다 → 돌려줄 창과 '원래 있던 창'을 지금 것으로"""
        self.before |= top_windows() - self.ours
        fg = win32gui.GetForegroundWindow()
        if fg and not self._ours_kakao(fg): self.fg0 = fg; self._since = None

    def stop(self):
        self._halt.set(); self.join(2)
        if self._since is not None:
            self.focus_ms += (time.perf_counter() - self._since) * 1000; self._since = None


# ── 한 번의 실행 ──────────────────────────────────────
class Session:
    """with Session(offscreen=True) as S: … — 끝나면(오류가 나도) 옮긴 창을 모두 원래대로, 이번에 연 방은 원위치 후 닫기.
    offscreen=False(--onscreen)면 화면 밖 이동만 끈다(확인 창 잡기·초점 되돌리기·시간 측정은 그대로)."""

    def __init__(self, offscreen=True, close_new=True):
        m = K.main_window()
        if not m: raise RuntimeError("카카오톡 PC가 꺼져 있습니다")
        self.main = m; self.pid = pid_of(m); self.offscreen = offscreen; self.close_new = close_new
        self.parked = {}                   # hwnd -> rec (원래부터 있던 창)
        self.new = {}                      # hwnd -> rec (이번에 연 방)
        self.keep_new = set()              # 실패 등으로 닫지 않고 남길 새 방
        self.report = {"offscreen": offscreen, "restored": None, "focus_stolen_ms": 0, "stale_fixed": []}
        self.guard = Guard(self.pid, move=offscreen, on_park=self._hooked_park)

    def _hooked_park(self, h, kind, rect0):
        rec = snapshot(h, kind, rect0); rec["vis0"] = True; rec["iconic0"] = False
        if kind == "new_room": self.new[h] = rec
        state_put(rec)

    def __enter__(self):
        sys.setswitchinterval(0.0005)                                   # 훅 스레드가 파이썬 차례를 오래 기다리지 않게(기본 5ms)
        self.report["stale_fixed"] = cleanup_stale()
        self.guard.start(); self.guard.ready.wait(2)
        self.report["hooked"] = getattr(self.guard, "hooked", False)
        return self

    def park(self, h, kind="room"):
        """원래부터 열려 있던 창을 화면 밖으로(원래 자리 기록). 이미 옮겼거나 이번에 연 방이면 그대로."""
        if not self.offscreen or h in self.parked or h in self.new: return
        rec = snapshot(h, kind); state_put(rec); self.parked[h] = rec; self.guard.ours.add(h)
        if rec["iconic0"]:                      # 최소화된 방: 복원하면 원래 자리에 뜬다 → 최소화 그대로 둔다(신호는 그대로 받음)
            return
        if not rec["vis0"]:
            move_off(h); win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
        else:
            move_off(h)

    def prepare_main(self):
        """방 찾기에 본창이 필요할 때. 숨어 있으면 화면 밖에 초점 없이 띄운다.
        최소화면 그대로 둔다 — 최소화에서 복원하면(ShowWindow·SetWindowPlacement 모두) 화면 안에 뜬다(11/19 실측)."""
        m = self.main
        if not self.offscreen or m in self.parked: return "as_is"
        if win32gui.IsIconic(m): return "minimized_as_is"
        if win32gui.IsWindowVisible(m): return "visible_as_is"
        # 본창에 붙은 창(아래 광고 띠)은 본창을 따라 화면 밖으로 갔다가, 본창을 숨긴 채 되돌리면 따라오지 않는다(11/19 실측)
        # → 본창보다 먼저 자리·보이기 상태를 적어 두고, 끝나면 본창 다음에 되돌린다
        for o in owned_windows(m):
            orec = snapshot(o, "main_owned"); state_put(orec); self.parked[o] = orec
        rec = snapshot(m, "main"); state_put(rec); self.parked[m] = rec; self.guard.ours.add(m)
        move_off(m); win32gui.ShowWindow(m, win32con.SW_SHOWNOACTIVATE)
        return "hidden_shown_offscreen"

    def adopt_new_room(self, h):
        """훅이 놓친 새 방(드묾): 지금 자리를 원래 자리로 보고 화면 밖으로"""
        if h in self.new: return
        r = win32gui.GetWindowRect(h)
        rec = snapshot(h, "new_room", r); self.new[h] = rec; self.guard.rooms[h] = list(r); self.guard.ours.add(h)
        state_put(rec)
        if self.offscreen and on_screen(r): move_off(h)

    def close_new_room(self, h):
        """이번에 연 방(틀린 방 등)을 지금 원위치 후 닫는다"""
        rec = self.new.pop(h, None)
        if not rec: return "unknown"
        self.guard.rooms.pop(h, None)
        return close_restored(rec) if self.offscreen else close_plain(h)

    def __exit__(self, et, ev, tb):
        results = []
        try:
            self.guard.move = False                              # 되돌리는 동안 훅이 다시 옮기지 않게
            self.guard.catch_rooms = False; self.guard.confirm_owner = None; self.guard.rooms.clear()
            for c in self.guard.confirms:
                h = c["hwnd"]
                if not win32gui.IsWindow(h): state_drop(h); continue
                l, t, r, b = c["rect0"]
                if win32gui.IsWindowVisible(h):                 # 아직 떠 있는 확인 창(실패) → 보내지 않고 닫는다. 안 닫히면 화면 안 원래 자리에 보이게
                    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
                    if not K.wait_for(lambda: not win32gui.IsWindow(h) or not win32gui.IsWindowVisible(h), 1.5):
                        u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
                        results.append(("confirm_left_on_screen", h))
                    else:
                        results.append(("confirm_closed_unsent", h, "ok"))
                else:                                           # 방 소유의 숨은 창(확인 창 아님)도 훅이 옮겼으면 제자리로
                    u32.SetWindowPos(h, None, l, t, r - l, b - t, MOVE)
                state_drop(h)
            for h, rec in list(self.new.items()):
                if self.close_new and h not in self.keep_new:
                    r = close_restored(rec) if self.offscreen else close_plain(h)
                    results.append(("new_closed", rec["title"], r))
                else:
                    if self.offscreen: r = restore(dict(rec, iconic0=False, kind="room"))
                    else: r = "ok"; state_drop(h)
                    results.append(("new_kept", rec["title"], r))
            for h, rec in list(self.parked.items()):
                if rec["kind"] == "room": results.append(("room", rec["title"], restore(rec)))
            for h, rec in list(self.parked.items()):
                if rec["kind"] == "main": results.append(("main", rec["title"], restore(rec)))
            time.sleep(0.1)                                      # 본창이 제자리에 간 뒤 붙은 창(띠)을 맞춘다
            for h, rec in list(self.parked.items()):
                if rec["kind"] == "main_owned": results.append(("main_owned", rec["title"] or rec["class"], restore(rec)))
        finally:
            time.sleep(0.15)                                     # 닫기·되돌리기 뒤 초점 이벤트까지 받기
            self.guard.stop()
            fg = win32gui.GetForegroundWindow()
            if pid_of(fg) == self.pid and self.guard.fg0 and pid_of(self.guard.fg0) != self.pid:
                self.guard.give_back()
            self.report["focus_stolen_ms"] = round(self.guard.focus_ms)
            self.report["restored"] = all(r[-1] in ("ok", "gone") for r in results if r[0] != "confirm_left_on_screen") \
                and not any(r[0] == "confirm_left_on_screen" for r in results)
            self.report["restore_detail"] = [list(map(str, r)) for r in results]
            self.report["fg_same"] = win32gui.GetForegroundWindow() == self.guard.fg0
            self.report["confirms"] = [{k: c[k] for k in ("ms", "ev", "visible_at_catch")} for c in self.guard.confirms]
            self.report["fg_log"] = self.guard.fg_log[:12]
            if self.guard.removes: self.report["confirm_removes"] = self.guard.removes
            if os.environ.get("KAKAO_OFFSCREEN_DEBUG"): self.report["ev_log"] = self.guard.ev_log
            if self.guard.errors: self.report["hook_errors"] = self.guard.errors[:5]
        return False
