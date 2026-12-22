# -*- coding: utf-8 -*-
"""카톡 보내기 안전장치 두 가지 — kakao_bg.run_send 가 쓴다.

1) Ledger      : 같은 방에 10분 안에 같은 글·같은 파일을 두 번 보내지 않게. 기록은 kakao-data\\최근전송.json
                 글·파일 이름·방 제목은 적지 않는다 — sha256 지문, 시각, 상태(try = 확인 못 함 / sent = 보냄)만.
2) wait_typing : 타자 치는 동안 기다린다. '아무 키나 눌려 있나'만 보고 어떤 키인지는 보지도 남기지도 않는다(키보드 훅 없음).
기록·입력 확인이 고장 나도 전송은 막지 않는다. 부르는 쪽은 전송 잠금(offscreen.lock) 안에서 쓴다.
"""
import ctypes, hashlib, json, os, time
from ctypes import wintypes as W
import win32gui
import kakao_book as BOOK

PATH = os.path.join(BOOK.DATA, "최근전송.json")
WINDOW = 600                      # 초. 이 안에 같은 것을 보냈으면 막는다
QUIET = 0.7                       # 키보드 입력이 이만큼 없으면 타자를 멈춘 것으로 본다
TYPE_LIMIT = 30.0                 # 한 번의 실행에서 기다리는 시간의 합
STATE_KO = {"sent": "보냄", "try": "확인 못 함"}


# ── 1. 같은 내용 두 번 보내기 막기 ─────────────────────
def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def text_sha(text):
    return hashlib.sha256(" ".join(text.split()).encode("utf-8", "surrogatepass")).hexdigest()    # 앞뒤 공백·줄바꿈 차이는 같은 글


def ago_ko(sec):
    m, s = divmod(int(sec), 60)
    return (f"{m}분 {s}초 전" if m else f"{s}초 전")


class Ledger:
    """한 번의 전송에서 쓰는 기록장. attempt → (sent | unsent), 아무것도 안 부르고 죽으면 '확인 못 함'으로 남는다."""

    def __init__(self, title, paths=(), text="", readonly=False, now=time.time):
        self.now, self.readonly, self.warns, self.prev = now, readonly, [], {}
        self.items = {"file": [], "text": []}                # 종류 -> [(지문, 보여 줄 이름, 경로)]
        key = lambda kind, sha: hashlib.sha256("\0".join((title, kind, sha)).encode("utf-8", "surrogatepass")).hexdigest()
        for p in paths:
            try: self.items["file"].append((key("file", file_sha(p)), os.path.basename(p), p))
            except OSError: self._warn("파일을 읽지 못해 중복 확인을 못 한 파일이 있습니다")
        if text.strip(): self.items["text"].append((key("text", text_sha(text)), "글", None))
        self.log = self._load()

    def _warn(self, s):
        if s not in self.warns: self.warns.append(s)

    def _load(self):
        try:
            with open(PATH, encoding="utf-8") as f: raw = json.load(f)["items"]
            log = {k: {"t": float(v["t"]), "state": "sent" if v["state"] == "sent" else "try"} for k, v in raw.items()}
        except FileNotFoundError: return {}
        except Exception:
            self._warn("최근 전송 기록을 읽지 못해 이번에는 중복 확인을 못 했습니다"); return {}
        now = self.now(); future = [k for k, v in log.items() if v["t"] > now]
        if future:                                           # 시계가 뒤로 갔다: 지금 보낸 것으로 쳐서 길어도 10분만 막는다
            for k in future: log[k]["t"] = now
            if not self._save(log):
                for k in future: del log[k]                  # 고쳐 적지 못하면 매번 '지금'이 되어 영영 막히므로 버린다
        return log

    def _save(self, log):
        if self.readonly: return True
        now = self.now(); tmp = PATH + ".%d.tmp" % os.getpid()
        for k in [k for k, v in log.items() if not now - v["t"] < WINDOW]: del log[k]
        try:
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f: json.dump({"items": log}, f)
            os.replace(tmp, PATH); return True
        except OSError:
            self._warn("최근 전송 기록을 적지 못했습니다 — 같은 내용을 다시 보내도 막지 못할 수 있습니다")
            try: os.remove(tmp)
            except OSError: pass
            return False

    def duplicates(self):
        now = self.now(); res = []
        for k, name, _ in self.items["file"] + self.items["text"]:
            e = self.log.get(k)
            if e and now - e["t"] < WINDOW:
                res.append({"what": name, "ago": ago_ko(now - e["t"]), "ago_sec": int(now - e["t"]), "state": STATE_KO[e["state"]]})
        return res

    def _keys(self, kind, path):
        return [k for k, _, p in self.items[kind] if path is None or p == path]

    def _put(self, kind, state, path):
        for k in self._keys(kind, path): self.log[k] = {"t": self.now(), "state": state}
        self._save(self.log)

    def attempt(self, kind, path=None):
        """카톡에 넘기기 직전에. 같은 것을 여러 번 불러도 된다. path 를 주면 그 파일만(하나씩 내보내는 kakao.py)"""
        if (kind, path) in self.prev: return
        self.prev[kind, path] = {k: self.log.get(k) for k in self._keys(kind, path)}
        self._put(kind, "try", path)

    def sent(self, kind, path=None):
        self._put(kind, "sent", path)

    def unsent(self, kind):
        """확실히 나가지 않았을 때만. 이번 시도만 지우고, 그 전에 보낸 기록이 있었으면(--again) 되살린다"""
        for k, e in self.prev.pop((kind, None), {}).items():
            if e: self.log[k] = e
            else: self.log.pop(k, None)
        self._save(self.log)


# ── 2. 타자 치는 동안 기다리기 ─────────────────────────
class _LII(ctypes.Structure):
    _fields_ = [("cbSize", W.UINT), ("dwTime", W.DWORD)]


class _RID(ctypes.Structure):
    _fields_ = [("page", W.USHORT), ("usage", W.USHORT), ("flags", W.DWORD), ("hwnd", W.HWND)]


class Probe:
    """실제 입력 상태(시험에서는 가짜로 바꿔 끼운다). 못 읽으면 예외 → wait_typing 이 막지 않고 진행한다"""
    MOUSE = (1, 2, 4, 5, 6)

    def __init__(self):
        self.u = ctypes.WinDLL("user32", use_last_error=True); self.k = ctypes.WinDLL("kernel32")
        self.k.GetTickCount.restype = W.DWORD
        self.u.GetAsyncKeyState.restype = ctypes.c_short
        self.win = None; self.n = 0

    def last_input(self):
        s = _LII(ctypes.sizeof(_LII), 0)
        if not self.u.GetLastInputInfo(ctypes.byref(s)): raise OSError("GetLastInputInfo")
        return s.dwTime

    def tick(self): return self.k.GetTickCount()

    def key_down(self):
        return any(self.u.GetAsyncKeyState(v) & 0x8000 for v in range(8, 255))

    def _watch_mouse(self):
        """마우스 입력이 '있었다'는 신호만 받는 숨은 창(raw input, 마우스만 — 키보드는 등록하지 않는다).
        좌표 비교만으로는 휠·아주 작은 움직임(좌표가 안 바뀜)을 타자로 오인한다(실측). 등록이 안 되면 좌표만 본다"""
        self.win = win32gui.CreateWindowEx(0, "STATIC", "", 0, 0, 0, 0, 0, -3, 0, 0, None)     # -3 = HWND_MESSAGE
        self.u.RegisterRawInputDevices(ctypes.byref(_RID(1, 2, 0x100, self.win)), 1, ctypes.sizeof(_RID))     # 0x100 = RIDEV_INPUTSINK

    def close(self):
        if not self.win: return
        self.u.RegisterRawInputDevices(ctypes.byref(_RID(1, 2, 1, None)), 1, ctypes.sizeof(_RID))             # 1 = RIDEV_REMOVE
        win32gui.DestroyWindow(self.win); self.win = None

    def mouse(self):
        """마우스가 무엇이든 하면 달라지는 값"""
        if not self.win: self._watch_mouse()
        while True:
            got, m = win32gui.PeekMessage(self.win, 0xFF, 0xFF, 1)                                             # WM_INPUT
            if not got: break
            self.n += 1; win32gui.DispatchMessage(m)
        p = W.POINT()
        if not self.u.GetCursorPos(ctypes.byref(p)): raise OSError("GetCursorPos")
        return self.n, p.x, p.y, any(self.u.GetAsyncKeyState(v) & 0x8000 for v in self.MOUSE)


def idle_sec(tick, last):
    """마지막 입력 뒤 지난 시간. 32비트 tick 이 49.7일마다 0 으로 넘어가는 것까지"""
    d = (tick - last) & 0xFFFFFFFF
    return 0.0 if d > 0x7FFFFFFF else d / 1000                # 아주 큰 값 = 입력이 방금(읽는 사이) 들어옴


def wait_typing(limit=None, probe=None, clock=time.monotonic, sleep=time.sleep):
    """키보드 입력이 QUIET 초 없을 때까지 기다린다 → (진행해도 되나, 기다린 ms). 마우스만 움직이는 것은 타자로 보지 않는다."""
    limit = TYPE_LIMIT if limit is None else limit; t0 = clock(); ms = lambda: round((clock() - t0) * 1000)
    try:
        probe = probe or Probe()
        last = probe.last_input(); idle = idle_sec(probe.tick(), last)
        if idle >= QUIET: return True, 0
        typed_at = t0 - idle                                  # 방금 입력이 키보드인지 마우스인지 모르니 키보드로 치고 시작
        pos = probe.mouse(); mouse_at = t0 - 1
        while True:
            sleep(0.03)
            cur, p, now = probe.last_input(), probe.mouse(), clock()
            if p != pos: pos = p; mouse_at = now
            # 보조 판정: 보안 프로그램이 키 상태를 가려도, 입력은 있었는데 마우스가 그대로면 타자로 본다.
            # 입력 시각과 마우스 신호를 읽는 사이가 어긋날 수 있어, 방금(0.2초) 마우스 입력이 있었으면 뺀다.
            if probe.key_down() or (cur != last and now - mouse_at > 0.2): typed_at = now
            last = cur
            if now - typed_at >= QUIET: return True, ms()
            if now - t0 >= limit: return False, ms()
    except Exception:
        return True, ms()
    finally:
        try: probe.close()
        except Exception: pass
