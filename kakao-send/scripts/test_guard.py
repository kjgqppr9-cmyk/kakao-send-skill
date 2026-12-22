# -*- coding: utf-8 -*-
"""guard.py 와 그것을 쓰는 보내기 길목의 단위 시험. 카톡을 켜지 않아도 되고, 진짜 최근전송.json 은 건드리지 않는다.
  python -X utf8 -m unittest test_guard -v"""
import json, os, sys, tempfile, types, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard as G
import kakao_bg as B

ROOM = "시험방"


class Tmp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.d = d.name
        p = mock.patch.object(G, "PATH", os.path.join(self.d, "data", "최근전송.json")); p.start(); self.addCleanup(p.stop)
        self.t = 1_000_000.0

    def file(self, name, body=b"x"):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f: f.write(body)
        return p

    def led(self, paths=(), text="", room=ROOM, **kw): return G.Ledger(room, paths, text, now=lambda: self.t, **kw)
    def dup(self, *a, **kw): return self.led(*a, **kw).duplicates()
    def raw(self):
        with open(G.PATH, encoding="utf-8") as f: return f.read()


class LedgerTest(Tmp):
    def test_same_text(self):
        l = self.led(text="안녕하세요\n반갑습니다"); self.assertEqual(l.duplicates(), []); l.attempt("text"); l.sent("text")
        self.t += 130
        d = self.dup(text="  안녕하세요\r\n반갑습니다 \n")
        self.assertEqual(d, [{"what": "글", "ago": "2분 10초 전", "ago_sec": 130, "state": "보냄"}])
        self.assertEqual(self.dup(text="다른 글"), [])
        self.assertEqual(self.dup(text="안녕하세요\n반갑습니다", room="다른 방"), [])

    def test_window(self):
        l = self.led(text="가"); l.attempt("text"); l.sent("text")
        self.t += 599.9; self.assertTrue(self.dup(text="가"))
        self.t += 0.1; self.assertEqual(self.dup(text="가"), [])

    def test_file_by_content_and_partial_overlap(self):
        a, b, c = self.file("a.png", b"1"), self.file("b.png", b"2"), self.file("이름만 다름.png", b"1")
        l = self.led([a], "글"); l.attempt("file"); l.sent("file")
        self.assertEqual([x["what"] for x in self.dup([b, c], "다른 글")], ["이름만 다름.png"])
        self.assertEqual(self.dup([b]), [])
        self.assertEqual(self.dup(text="글"), [])               # 파일만 나갔으면 글만 다시 보내는 것은 통과

    def test_attempt_left_blocks(self):
        self.led(text="가").attempt("text")                     # 여기서 프로그램이 죽었다
        self.assertEqual(self.dup(text="가")[0]["state"], "확인 못 함")

    def test_unsent_allows_retry_but_keeps_older_send(self):
        l = self.led(text="가"); l.attempt("text"); l.unsent("text"); self.assertEqual(self.dup(text="가"), [])
        l = self.led(text="가"); l.attempt("text"); l.sent("text"); self.t += 60
        l = self.led(text="가"); l.attempt("text"); l.unsent("text")      # --again 이 확실히 실패
        self.assertEqual(self.dup(text="가")[0]["ago_sec"], 60)

    def test_no_private_text(self):
        l = self.led([self.file("비밀 계약서.pdf")], "비밀 글"); l.attempt("file"); l.attempt("text")
        s = self.raw()
        for w in ("비밀", "계약서", "pdf", ROOM): self.assertNotIn(w, s); self.assertNotIn(json.dumps(w)[1:-1], s)
        self.assertEqual({k for v in json.loads(s)["items"].values() for k in v}, {"t", "state"})

    def test_purge_old(self):
        self.led(text="가").attempt("text"); self.t += 601; self.led(text="나").attempt("text")
        self.assertEqual(len(json.loads(self.raw())["items"]), 1)

    def test_broken_file_does_not_block(self):
        for bad in ("{깨짐", "[]", '{"items": [1]}', '{"items": {"a": {"t": "x", "state": "sent"}}}'):
            os.makedirs(os.path.dirname(G.PATH), exist_ok=True)
            with open(G.PATH, "w", encoding="utf-8") as f: f.write(bad)
            l = self.led(text="가"); self.assertEqual(l.duplicates(), []); self.assertTrue(l.warns)
            l.attempt("text"); self.assertTrue(self.dup(text="가"))        # 새로 적어 다음부터는 다시 막는다

    def test_unwritable_does_not_block(self):
        with mock.patch.object(G.os, "replace", side_effect=PermissionError):
            l = self.led(text="가"); l.attempt("text"); l.sent("text")
        self.assertEqual(len(l.warns), 1); self.assertEqual(os.listdir(os.path.dirname(G.PATH)), [])

    def test_clock_back_never_blocks_forever(self):
        self.led(text="가").attempt("text"); self.t -= 86400
        self.assertTrue(self.dup(text="가")); self.t += 601; self.assertEqual(self.dup(text="가"), [])
        self.led(text="가").attempt("text"); self.t -= 86400
        with mock.patch.object(G.os, "replace", side_effect=PermissionError): self.assertEqual(self.dup(text="가"), [])

    def test_unreadable_attachment(self):
        l = self.led([os.path.join(self.d, "없음.png")]); self.assertEqual(l.duplicates(), []); self.assertTrue(l.warns)


class FakeInput:
    """events: [(초, 'key'|'mouse')] — key 는 0.08초 눌림. hide 면 키 상태가 가려짐"""
    def __init__(self, events, hide=False, base=5_000_000):
        self.e, self.hide, self.base, self.t = sorted(events), hide, base, 0.0
    def clock(self): return self.t
    def sleep(self, s): self.t += s
    def tick(self): return (self.base + int(self.t * 1000)) & 0xFFFFFFFF
    def last_input(self):
        ts = [x + (0.08 if k == "key" and x + 0.08 <= self.t else 0) for x, k in self.e if x <= self.t]
        return (self.base + int(max(ts) * 1000)) & 0xFFFFFFFF if ts else (self.base - 60000) & 0xFFFFFFFF
    def key_down(self): return not self.hide and any(k == "key" and x <= self.t < x + 0.08 for x, k in self.e)
    def mouse(self): return sum(k == "mouse" and x <= self.t for x, k in self.e)
    def close(self): pass
    def run(self, limit=30.0): return G.wait_typing(limit, self, self.clock, self.sleep)


class TypingTest(unittest.TestCase):
    every = staticmethod(lambda kind, a, b, step: [(a + i * step, kind) for i in range(int((b - a) / step))])

    def test_idle_goes_at_once(self): self.assertEqual(FakeInput([]).run(), (True, 0))
    def test_typing_then_stop(self):
        for hide in (False, True):
            ok, ms = FakeInput(self.every("key", -1, 3, 0.2), hide).run()
            self.assertTrue(ok); self.assertTrue(3400 <= ms <= 3800, ms)
    def test_mouse_only_is_not_typing(self):
        ok, ms = FakeInput(self.every("mouse", -1, 60, 0.05)).run(); self.assertTrue(ok); self.assertLess(ms, 800)
    def test_mouse_and_typing(self):
        ok, ms = FakeInput(self.every("mouse", -1, 60, 0.05) + self.every("key", -1, 3, 0.2)).run()
        self.assertTrue(ok); self.assertGreater(ms, 3300)
    def test_limit(self):
        ok, ms = FakeInput(self.every("key", -1, 60, 0.2)).run(); self.assertFalse(ok); self.assertTrue(30000 <= ms <= 30100, ms)
    def test_tick_wrap(self):
        self.assertAlmostEqual(G.idle_sec(100, 0xFFFFFF9C), 0.2); self.assertEqual(G.idle_sec(100, 110), 0.0)
        ok, ms = FakeInput(self.every("key", -1, 3, 0.2), base=0xFFFFFFFF - 1000).run(); self.assertTrue(ok); self.assertGreater(ms, 3300)
    def test_api_failure_does_not_block(self):
        for name in ("last_input", "mouse"):
            f = FakeInput(self.every("key", -1, 60, 0.2)); setattr(f, name, mock.Mock(side_effect=OSError)); self.assertTrue(f.run()[0])
    def test_real_probe_reads(self):
        p = G.Probe(); self.assertIsInstance(p.last_input(), int); self.assertIsInstance(p.key_down(), bool); p.mouse(); p.close(); self.assertIsNone(p.win)


class GateTest(unittest.TestCase):
    def session(self): return types.SimpleNamespace(report={}, guard=mock.Mock(catch_rooms=True, hold=False))

    def test_budget_and_restore(self):
        S = self.session()
        def wait(limit): self.assertFalse(S.guard.catch_rooms); self.assertTrue(S.guard.hold); self.lim = limit; return True, 4000
        with mock.patch.object(G, "wait_typing", wait):
            self.assertTrue(B.typing_gate(S)); self.assertTrue(B.typing_gate(S))
        self.assertEqual((self.lim, S.report["waited_typing_ms"]), (26.0, 8000))
        self.assertTrue(S.guard.catch_rooms); self.assertFalse(S.guard.hold); self.assertEqual(S.guard.renew.call_count, 2)

    def test_open_room_needs_no_wait_and_timeout_does_not_open(self):
        with mock.patch.object(B, "typing_gate", return_value=False) as gate, mock.patch.object(B, "dblclick_row") as dbl, \
                mock.patch.object(B, "search", return_value=(1, None)), mock.patch.object(B.K, "chat_windows") as cw:
            cw.return_value = [{"hwnd": 5, "title": ROOM}]
            self.assertTrue(B.open_exact(self.session(), ROOM)["ok"]); gate.assert_not_called()
            cw.return_value = []
            r = B.open_exact(self.session(), ROOM); self.assertFalse(r["ok"]); self.assertTrue(r["typing"])
            self.assertTrue(B.bg_open(ROOM, S=self.session())["typing"]); dbl.assert_not_called()


class BgTextTest(Tmp):
    """전송 단추를 누르기 전/뒤의 실패가 '지움'과 '확인 못 함'으로 바르게 갈리는지"""
    def go(self, click, modal=lambda: True, box=""):
        self.box = box
        def sm(e, msg, a, b):
            if msg == B.win32con.EM_REPLACESEL: self.box = b
            elif msg == B.win32con.WM_SETTEXT: self.box = ""
        gui = mock.Mock(); gui.GetClientRect.return_value = (0, 0, 400, 600)
        led = self.led(text="가")
        with mock.patch.multiple(B, win32gui=gui, win32api=mock.Mock(SendMessage=sm), modal_free=lambda h: modal(), send_click=click,
                                 send_button_at=lambda h: (300, 500)), \
                mock.patch.multiple(B.K, child=lambda *a: 1, edit_text=lambda e: self.box, wait_for=lambda f, *a: f()):
            r = B.bg_text(1, "가", led)
        return r, self.dup(text="가")

    def test_sent(self):
        def click(*a):
            self.assertEqual(self.dup(text="가")[0]["state"], "확인 못 함")       # 누르기 직전에 이미 적혀 있다
            self.box = ""; return True
        r, d = self.go(click); self.assertTrue(r["ok"]); self.assertTrue(d)

    def test_not_pressed(self):
        never = mock.Mock()
        self.assertEqual(self.go(never, box="쓰던 글")[1], [])
        self.assertEqual(self.go(never, modal=lambda: False)[1], []); never.assert_not_called()

    def test_pressed_but_text_stays(self):
        r, d = self.go(lambda *a: True); self.assertFalse(r["ok"]); self.assertEqual(d, [])

    def test_ambiguous_stays(self):
        self.assertTrue(self.go(lambda *a: False)[1])                          # 카톡이 응답 없음: 늦게 처리될 수 있다
        def changed(*a): self.box = "다른 글"; return True
        self.assertTrue(self.go(changed)[1])
        m = iter([True, False]); self.assertTrue(self.go(lambda *a: True, modal=lambda: next(m))[1])


class BgDropTest(Tmp):
    def go(self, accepts=True, posted=True):
        p = self.file("a.png"); led = self.led([p]); S = types.SimpleNamespace(guard=mock.Mock(confirms=[], before=set()), offscreen=True)
        with mock.patch.multiple(B.O, accepts_files=lambda h: accepts, drop_files=lambda h, x: posted), \
                mock.patch.object(B, "owned_dialogs", lambda h: []), mock.patch.object(B.K, "wait_for", lambda f, *a: f()):
            self.assertFalse(B.bg_drop(S, 1, [p], led)["ok"])
        return self.dup([p])

    def test_classes(self):
        self.assertEqual(self.go(accepts=False), []); self.assertEqual(self.go(posted=False), [])
        self.assertEqual(self.go()[0]["state"], "확인 못 함")                    # 떨어뜨린 뒤 확인 창을 못 봄


class SendCoreTest(Tmp):
    def go(self, landed=True, text_ok=True, confirmed=True, fg_kakao=False, gate=True):
        p = self.file("a.png"); led = self.led([p], "가"); S = types.SimpleNamespace(new=set(), pid=7, park=lambda h: None)
        gui = mock.Mock(); gui.GetWindowText.return_value = ROOM; gui.GetClassName.return_value = B.K.MAIN_CLASS; gui.IsIconic.return_value = False
        def drop(S, h, paths, led): led.attempt("file"); return {"ok": True, "files": ["a.png"]}
        def say(h, text, led):
            if text_ok: led.attempt("text")
            return {"ok": text_ok}
        self.gate = mock.Mock(return_value=gate)
        with mock.patch.multiple(B, win32gui=gui, win32process=mock.Mock(GetWindowThreadProcessId=lambda h: (1, 7)), modal_free=lambda h: True,
                                 list_sig=lambda h: "s", safe_shot=lambda *a: None, bg_drop=drop, bg_text=say, typing_gate=self.gate,
                                 wait_landed=lambda *a, **k: landed, wait_text_done=lambda *a: confirmed), \
                mock.patch.multiple(B.K, child=lambda *a: 1, edit_text=lambda e: "", wait_for=lambda f, *a: f()), \
                mock.patch.object(B.O, "pid_of", lambda h: 7 if fg_kakao else 8):
            r = B.send_core(S, 1, ROOM, [p], "가", led)
        return r, [(d["what"], d["state"]) for d in self.dup([p], "가")]

    def test_states(self):
        self.assertEqual(self.go()[1], [("a.png", "보냄"), ("글", "보냄")]); self.gate.assert_not_called()
    def test_text_unconfirmed(self): self.assertEqual(self.go(confirmed=None)[1], [("a.png", "보냄"), ("글", "확인 못 함")])
    def test_text_not_pressed(self): self.assertEqual(self.go(text_ok=False)[1], [("a.png", "보냄")])
    def test_upload_unconfirmed(self): self.assertEqual(self.go(landed=False)[1], [("a.png", "확인 못 함")])
    def test_kakao_in_front_waits_before_drop(self):
        r, d = self.go(fg_kakao=True, gate=False); self.assertTrue(r["typing"]); self.assertEqual(d, [])


class OldKakaoSendTest(Tmp):
    """kakao.py 의 send · send-text · send-file (실제 키보드·마우스를 쓰는 옛 길)"""
    def go(self, *argv, typing=(True, 0), check=None, attach=None, logs=None, popup=False):
        K = B.K; self.front = mock.Mock(); self.keys = []
        lines = iter(logs or [[], ["[나] [오전 1:00] 가"], ["[나] [오전 1:00] 가"]])
        gui = mock.Mock(); gui.GetWindowText.return_value = ROOM
        room = mock.Mock(return_value=1, side_effect=lambda t: K.out(ok=False, error="방 없음") if popup else 1)
        kw = dict(win32gui=gui, win32process=mock.Mock(GetWindowThreadProcessId=lambda h: (1, 7)), ensure_front=self.front, _check_room=room,
                  log_lines=lambda h: next(lines), _focus_edit=mock.Mock(), clip_text=mock.Mock(), ctrl=mock.Mock(), key=self.keys.append,
                  wait_for=lambda f, *a: f(), shot=lambda *a: None, out=mock.Mock(side_effect=self.stop))
        if attach: kw["attach_one"] = attach
        self.locks = []
        with mock.patch.multiple(K, **kw), mock.patch.object(G, "wait_typing", return_value=typing), mock.patch.object(sys, "argv", ["kakao.py", *argv]), \
                mock.patch.multiple(B.O, lock=lambda: self.locks.append("lock") or 9, unlock=lambda h: self.locks.append("unlock")), \
                self.assertRaises(SystemExit): K.main()
        self.assertEqual(self.locks, ["lock", "unlock"])                       # 어느 길로 끝나도 풀린다
        return self.res

    def stop(self, **kw): self.res = kw; raise SystemExit

    def test_text_sent_then_blocked_then_again(self):
        self.assertTrue(self.go("send-text", ROOM, "--text", "가", "--yes")["ok"])
        for cmd in ("send-text", "send"):
            r = self.go(cmd, ROOM, "--text", "가", "--yes"); self.assertFalse(r["ok"]); self.assertEqual(r["duplicate"][0]["state"], "보냄")
            self.front.assert_not_called(); self.assertEqual(self.keys, [])
        self.assertTrue(self.go("send-text", ROOM, "--text", "가", "--yes", "--again")["ok"])
        r = self.go("send", ROOM, "--text", "가"); self.assertTrue(r["dry_run"]); self.assertIn("--again", r["warn"])

    def test_typing_timeout_and_no_room_record_nothing(self):
        r = self.go("send", ROOM, "--text", "가", "--yes", typing=(False, 30000)); self.assertTrue(r["typing"]); self.front.assert_not_called()
        self.go("send", ROOM, "--text", "가", "--yes", popup=True); self.assertFalse(os.path.exists(G.PATH))

    def test_unconfirmed_text_stays(self):
        self.assertFalse(self.go("send", ROOM, "--text", "가", "--yes", logs=[[], [], []])["ok"])
        self.assertEqual(self.go("send", ROOM, "--text", "가", "--yes")["duplicate"][0]["state"], "확인 못 함")

    def test_second_file_fails_before_sending(self):
        a, b = self.file("a.pdf", b"1"), self.file("b.pdf", b"2")
        def attach(h, title, p, pid, led):
            if p == b: self.stop(ok=False)
            led.attempt("file", p)
        self.go("send", ROOM, a, b, "--text", "가", "--yes", attach=attach)
        r = self.go("send-file", ROOM, a, b, "--yes"); self.assertEqual([(d["what"], d["state"]) for d in r["duplicate"]], [("a.pdf", "확인 못 함")])

    def test_locked(self):
        with mock.patch.object(B.O, "lock", return_value=None), mock.patch.object(B.O, "unlock") as un, mock.patch.object(B.K, "_send") as s, \
                mock.patch.object(B.K, "out", side_effect=self.stop), self.assertRaises(SystemExit): B.K.cmd_send(None)
        s.assert_not_called(); un.assert_not_called(); self.assertIn("실행 중", self.res["error"])


class RunSendTest(Tmp):
    def setUp(self):
        super().setUp()
        self.S = mock.MagicMock(); self.S.__enter__.return_value = self.S; self.S.report = {"restored": True}; self.S.new = set()
        self.session = mock.Mock(return_value=self.S)
        def core(S, h, title, paths, text, led):
            for k, on in (("file", paths), ("text", text)):
                if on: led.attempt(k); led.sent(k)
            return {"ok": True}
        self.core = mock.Mock(side_effect=core)
        for t, kw in ((B.O, {"Session": self.session}), (B.win32gui, {"GetCursorPos": lambda: (0, 0)}),
                      (B, {"send_core": self.core, "open_exact": lambda *a: {"ok": True, "hwnd": 1, "newly_opened": False},
                           "back_to_chat_tab": lambda S: None, "safe_shot": lambda *a: None}), (B.K, {"child": lambda *a: 0})):
            p = mock.patch.multiple(t, **kw); p.start(); self.addCleanup(p.stop)

    def test_block_before_touching_kakao_then_again(self):
        self.assertTrue(B.run_send(ROOM, [], "가")["ok"]); self.session.reset_mock()
        r = B.run_send(ROOM, [], "가"); self.assertFalse(r["ok"]); self.assertEqual(r["duplicate"][0]["state"], "보냄"); self.assertIn("--again", r["hint"])
        self.session.assert_not_called()
        self.assertTrue(B.run_send(ROOM, [], "나")["ok"]); self.assertTrue(B.run_send(ROOM, [], "가", again=True)["ok"])
        self.assertFalse(B.run_send(ROOM, [], "가")["ok"])                     # --again 은 그 한 번만

    def test_same_file_other_text_blocks_all(self):
        p = self.file("a.png"); self.assertTrue(B.run_send(ROOM, [p], "가")["ok"])
        r = B.run_send(ROOM, [p], "나"); self.assertEqual([d["what"] for d in r["duplicate"]], ["a.png"]); self.assertEqual(self.core.call_count, 1)

    def test_dry_writes_nothing_and_only_warns(self):
        r = B.run_send(ROOM, [], "가", dry=True); self.assertTrue(r["ok"]); self.assertNotIn("warn", r); self.assertFalse(os.path.exists(G.PATH))
        B.run_send(ROOM, [], "가"); before = self.raw()
        r = B.run_send(ROOM, [], "가", dry=True); self.assertTrue(r["ok"]); self.assertIn("--again", r["warn"]); self.assertEqual(self.raw(), before)

    def test_write_failure_still_sends(self):
        with mock.patch.object(G.os, "replace", side_effect=PermissionError): r = B.run_send(ROOM, [], "가")
        self.assertTrue(r["ok"]); self.assertIn("적지 못했습니다", r["warn"])


if __name__ == "__main__":
    unittest.main()
