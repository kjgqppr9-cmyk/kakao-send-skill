# -*- coding: utf-8 -*-
"""카톡 기억 목록 — 부르는 이름 → 방 제목, 자주 보내는 서류

자료는 스킬 폴더 밖 %USERPROFILE%\\.claude\\kakao-data\\ 에 둔다(스킬을 새 판으로 바꿔도 남고, 코드를 공유해도 이름·방 제목이 따라가지 않게).
처음에는 파일이 없다 — talk.py add 로 하나씩 등록하면 생긴다. 모양은 스킬 폴더의 예시\\연락처.예시.json · 서류.예시.json 참고.
  연락처.json  {"contacts": [{"title", "aliases", "tab", "query", "group", "memo", "pin", "test", "count", "last", "docs"}]}
  서류.json    {"docs": {"서류키": {"folder", "patterns": [파일마다 하나], "aliases"} 또는 {"folder", "pattern", "by_client": true}}}
              여러 서류가 같은 별명(「사업자등록증」)을 가지면 그 말로는 보내지 않고 후보를 돌려준다
메시지 내용은 저장하지 않는다. 쓰기는 임시 파일 → 교체, 직전 판은 .bak. 읽기가 실패하면 .bak, 둘 다 깨졌으면 'none', 아직 만든 적이 없으면 'new'.
"""
import glob, json, os, re, shutil, time, unicodedata
import win32api, win32event

DATA = os.environ.get("KAKAO_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "kakao-data")
PEOPLE, DOCS = os.path.join(DATA, "연락처.json"), os.path.join(DATA, "서류.json")
# 이름 없는 말 — 어느 방인지 알 수 없으므로 되묻는다
VAGUE = {"단톡방", "단톡", "오픈채팅", "오픈채팅방", "단체방", "톡방", "단체톡", "카톡방"}
# 이름 뒤 호칭. 앞쪽 것은 누구에게나 붙는 말, 뒤쪽은 직함(제목에 다른 직함이 있으면 다른 분일 수 있음)
HONOR = ("님", "씨")
RANKS = ("대표", "매니저", "매니져", "과장", "대리", "팀장", "부장", "차장", "실장", "이사", "교수", "소장", "원장", "감독", "강사", "선생", "변리사", "작가", "연구원")


def norm(s):
    """띄어쓰기·대소문자 무시"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", s or "")).lower()


def strip_title(n):
    """호칭을 뗀 이름과 뗀 직함: '홍길동대표님' → ('홍길동', '대표'). 두 글자 미만으로는 줄이지 않는다"""
    rank = None
    for h in HONOR:
        if n.endswith(h) and len(n) - len(h) >= 2: n = n[:-len(h)]; break
    for r in RANKS:
        if n.endswith(r) and len(n) - len(r) >= 2: n = n[:-len(r)]; rank = r.replace("져", "저"); break
    return n, rank


def _read(path, key, kind):
    for p in (path, path + ".bak"):
        try:
            with open(p, encoding="utf-8-sig") as f: d = json.load(f)
            v = d[key]
            if not isinstance(v, kind): continue
            if kind is list: v = [c for c in v if isinstance(c, dict) and isinstance(c.get("title"), str)]
            return v, p == path
        except Exception: continue
    return None, False


def people():
    """(목록, 상태) — 상태: 'ok' · 'bak'(원본이 깨져 직전 판을 씀) · 'none'(둘 다 못 읽음) · 'new'(아직 만든 적 없음)"""
    if not os.path.exists(PEOPLE) and not os.path.exists(PEOPLE + ".bak"): return [], "new"
    v, main = _read(PEOPLE, "contacts", list)
    return (v or []), ("ok" if main else "bak" if v is not None else "none")


def docs():
    v, _ = _read(DOCS, "docs", dict)
    return {k: dict(d, folder=os.path.expandvars(d.get("folder", ""))) for k, d in (v or {}).items()}     # %USERPROFILE% 같은 말도 됨


def save_people(contacts):
    os.makedirs(DATA, exist_ok=True)
    if os.path.exists(PEOPLE):
        good = _read(PEOPLE, "contacts", list)[1]
        shutil.copy2(PEOPLE, PEOPLE + (".bak" if good else time.strftime(".broken_%y%m%d_%H%M%S")))
    tmp = PEOPLE + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f: json.dump({"contacts": contacts}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PEOPLE)


def _update(fn):
    """읽고 → 고치고 → 쓰기를 한 덩어리로(동시에 두 곳에서 고쳐도 하나가 사라지지 않게)"""
    m = win32event.CreateMutex(None, False, "Local\\KakaoBookLock")
    if win32event.WaitForSingleObject(m, 5000) not in (0, 128): win32api.CloseHandle(m); raise RuntimeError("기억 목록이 잠겨 있습니다")
    try:
        c, st = people(); r = fn(c, st)
        if r is not False: save_people(c)
        return r
    finally:
        win32event.ReleaseMutex(m); win32api.CloseHandle(m)


def _get(contacts, title):
    return next((c for c in contacts if c["title"] == title), None)


def new_contact(title, tab=None, query=None):
    return {"title": title, "aliases": [], "tab": tab or "chat", "query": query, "count": 0, "last": None, "docs": {}}


def frequent(c):
    """자주 쓰는 방: 직접 고정한 방(pin) 또는 실제로 2번 이상 보낸 방. 시험용 방(test)은 뺀다."""
    return not c.get("test") and bool(c.get("pin") or (c.get("count") or 0) >= 2)


def brief(c):
    return {"title": c["title"], "aliases": c.get("aliases") or [], "tab": c.get("tab") or "chat", "count": c.get("count") or 0, "last": c.get("last")}


def resolve(name):
    """부르는 이름 → {"status": …}
      found     : contact(정확히 하나)
      vague     : 이름 없는 「단톡방」
      ambiguous : 후보가 둘 이상(candidates) — 보내지 않는다
      unknown   : 등록 없음. 비슷한 것은 candidates 로 보여 주기만 하고 고르지 않는다
      no_book   : 목록을 못 읽음"""
    cs, st = people(); n = norm(name)
    if n in VAGUE: return {"status": "vague", "book": st}
    if st == "none": return {"status": "no_book", "book": st}
    def res(status, **kw): return dict(kw, status=status, book=st)
    exact = _get(cs, name)
    if exact: return res("found", contact=exact, how="제목 그대로")
    def hits(key): return [c for c in cs if key in [norm(c["title"])] + [norm(a) for a in c.get("aliases") or []]]
    near = lambda key: [c for c in cs if len(key) >= 2 and any(key in norm(x) for x in [c["title"]] + (c.get("aliases") or []))]
    h = hits(n); how = "등록된 이름"
    if not h:
        base, rank = strip_title(n); h = hits(base) if base != n else []; how = "호칭을 뗀 이름"
        others = near(base)
        if len(h) == 1 and rank:                                # '○○ 과장님'인데 제목은 '○○ 대리님' 이면 다른 분일 수 있다
            has = [r.replace("져", "저") for r in RANKS if r in norm(h[0]["title"])]
            if (has and rank not in has) or len(others) > 1:
                return res("ambiguous", candidates=[brief(c) for c in others or h])
        if not h: return res("unknown", candidates=[brief(c) for c in others])
    if len(h) > 1: return res("ambiguous", candidates=[brief(c) for c in h])
    return res("found", contact=h[0], how=how)


def add(alias, title, tab=None, query=None):
    """부르는 이름을 방에 붙인다. 다른 방이 이미 쓰는 이름이면 알려 준다(그러면 애매한 이름이 됨)"""
    def fn(cs, st):
        c = _get(cs, title)
        if not c: c = new_contact(title); cs.append(c)
        if norm(alias) != norm(title) and norm(alias) not in map(norm, c["aliases"]): c["aliases"].append(alias)
        if tab: c["tab"] = tab
        if query: c["query"] = query
        clash = [x["title"] for x in cs if x is not c and norm(alias) in [norm(x["title"])] + list(map(norm, x.get("aliases") or []))]
        return dict(brief(c), query=c.get("query"), clash=clash)
    return _update(fn)


def record(title, doc_keys=(), tab=None, query=None):
    """실제로 보낸 뒤 횟수·시각·서류만 적는다. 처음 보낸 방은 제목만 넣는다(별명은 추측하지 않음). 2번째부터 '자주 쓰는' 방이 된다.
    무슨 일이 있어도 전송 결과를 망치지 않는다."""
    try:
        def fn(cs, st):
            if st == "none": return False                       # 목록을 못 읽었으면 새로 만들어 덮지 않는다
            c = _get(cs, title)
            if not c: c = new_contact(title, tab, query); cs.append(c)
            c["count"] = (c.get("count") or 0) + 1; c["last"] = time.strftime("%Y-%m-%d %H:%M")
            d = c.setdefault("docs", {})
            for k in doc_keys: d[k] = d.get(k, 0) + 1
        return _update(fn) is None
    except Exception:
        return False


# ── 서류 ─────────────────────────────────────────────
def _glob(folder, pattern):
    """'*' 만 특별한 글자로 본다 — 파일 이름의 [회사] 같은 대괄호는 글자 그대로. 옛 판 폴더는 보지 않는다(적은 폴더 바로 그 자리만)"""
    pat = "*".join(glob.escape(x) for x in pattern.split("*"))
    return [f for f in glob.glob(os.path.join(glob.escape(folder), pat)) if os.path.isfile(f)]


def file_date(f):
    """파일 이름 앞(260428_…) 또는 끝(…_261007.pdf · …(261007).png)의 YYMMDD. 없으면 None"""
    b = os.path.basename(f)
    m = re.match(r"(\d{6})(?!\d)", b) or re.search(r"(?<!\d)(\d{6})\)?\.[^.]+$", b)
    return m[1] if m else None


def _pick_client(d, client):
    """견적서·거래명세서: 거래처마다 다른 문서라 이름이 맞는 것 중 가장 최신 하나일 때만. → (파일, 후보들)"""
    kind = "|".join(map(re.escape, d.get("strip") or ["견적서", "거래명세서"]))
    hit = [f for f in _glob(d["folder"], d["pattern"]) if norm(client) in norm(re.sub(kind, " ", os.path.splitext(os.path.basename(f))[0]))]
    if len(hit) <= 1: return (hit[0] if hit else None), hit
    if any(not file_date(f) for f in hit): return None, hit      # 날짜 없는 것이 섞이면 어느 것이 최신인지 모른다
    top = max(map(file_date, hit)); new = [f for f in hit if file_date(f) == top]
    return (new[0] if len(new) == 1 else None), hit


def find_doc(word):
    """서류 이름('명함' · '견적서:거래처') → {"key", "files"} 또는 {"error", "candidates"}. 하나로 정해지지 않으면 파일을 주지 않는다."""
    ds = docs()
    if not ds: return {"error": f"등록된 서류가 없습니다 — {DOCS} 를 먼저 만드세요(스킬 폴더의 예시\\서류.예시.json 을 복사해 내 폴더·파일 이름으로 고침). 이미 만들었는데 이 말이 나오면 JSON 모양이 틀린 것입니다(폴더의 \\ 는 두 개씩 \\\\)"}
    name, _, client = word.partition(":"); k = norm(name)
    hit = [x for x in ds if k == norm(x)] or [x for x, d in ds.items() if k in [norm(a) for a in d.get("aliases") or []]]
    if not hit: return {"error": f"모르는 서류: {word}", "candidates": list(ds)}
    if len(hit) > 1: return {"error": f"'{name}' 이 여러 가지라 어느 것인지 정할 수 없습니다", "candidates": hit}
    key = hit[0]; d = ds[key]
    if d.get("by_client"):
        if len(norm(client)) < 2: return {"error": f"{key}는 거래처마다 달라 거래처 이름이 필요합니다(예: \"{key}:거래처\")"}
        f, cand = _pick_client(d, client)
        if f: return {"key": key, "files": [f]}
        return {"error": f"'{client}' {key} 중 어느 것인지 정할 수 없습니다(날짜가 같거나 없음)" if cand else f"'{client}' {key}를 찾지 못했습니다",
                "candidates": [os.path.basename(f) for f in cand] or [os.path.basename(f) for f in _glob(d["folder"], d["pattern"])]}
    files = []
    for pat in d["patterns"]:                                    # 묶음 서류(명함 앞·뒤)는 patterns 가 여러 개 — 하나라도 없으면 보내지 않는다
        fs = sorted(_glob(d["folder"], pat), key=lambda f: file_date(f) or "0")
        if not fs: return {"error": f"{key} 파일을 찾지 못했습니다: {pat}"}
        files.append(fs[-1])
    return {"key": key, "files": files}
