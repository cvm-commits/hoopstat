# -*- coding: utf-8 -*-
"""
HoopStat Wave 2 스토리 계산 (DB 접근 0회 순수 함수 모음)

- 이미 조립된 선수 game_log(db.get_player_game_log) · 경기 박스스코어(db.get_game_player_stats) 만 받는다.
- 기록하지 않은 항목(대상 경기 전체에서 한 번도 0보다 크지 않은 값)은 0으로 보여 주지 않고 뺀다.
- 실명 표시는 호출부(web_server._apply_real_name)가 이미 끝낸 name_display 를 그대로 쓴다.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

# (키, game_log 필드, 표시 이름, 단위)
STAT_FIELDS = (
    ("pts", "total_pts", "득점", "점"),
    ("reb", "reb", "리바운드", "개"),
    ("ast", "ast", "어시스트", "개"),
    ("stl", "stl", "스틸", "개"),
    ("blk", "blk", "블록", "개"),
    ("fg3", "fg3", "3점슛", "개"),
)
_SKIP_JERSEYS = ("미상", "벤치", "팀", "?", "")


def _i(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return 0


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _avg(total: float, n: int) -> float:
    return round(total / n, 1) if n > 0 else 0.0


def _date_str(g: dict) -> str:
    return str(g.get("game_date") or "")[:10]


def _short_date(s: str) -> str:
    """'2026-12-21' → '12/21'"""
    s = str(s or "")
    return f"{s[5:7].lstrip('0')}/{s[8:10].lstrip('0')}" if len(s) >= 10 else s


def _has_batchim(word: str) -> Optional[bool]:
    w = str(word or "").strip()
    if not w:
        return None
    ch = w[-1]
    if "가" <= ch <= "힣":
        return (ord(ch) - 0xAC00) % 28 != 0
    if ch.isdigit():
        return ch in "013678"   # 영·일·삼·육·칠·팔
    return None


def josa(word: str, with_batchim: str, without_batchim: str) -> str:
    """'썬더스' + 이/가 → '썬더스가', '장평초' → '장평초가', '드림팀' → '드림팀이'. 판별 불가면 '이(가)' 형태."""
    b = _has_batchim(word)
    if b is None:
        return f"{word}{with_batchim}({without_batchim})"
    return f"{word}{with_batchim if b else without_batchim}"


def _game_ref(g: dict) -> dict:
    return {
        "game_id": g.get("game_id"),
        "game_date": _date_str(g),
        "opponent": g.get("opponent") or "",
        "tournament": g.get("tournament") or "",
        "result_str": g.get("result_str") or "",
    }


def _game_stats(g: dict) -> dict:
    out = {key: _i(g.get(field)) for key, field, _l, _u in STAT_FIELDS}
    out["eff"] = round(_f(g.get("eff")), 1)
    return out


def recorded_keys(game_log: list) -> list:
    """대상 경기 전체에서 한 번이라도 0보다 큰 항목만(기록지에 없는 항목을 0으로 보여 주지 않기 위해)."""
    return [key for key, field, _l, _u in STAT_FIELDS if any(_i(g.get(field)) > 0 for g in game_log or [])]


def _chrono(game_log: list) -> list:
    """날짜 오름차순(같은 날은 game_id 오름차순)."""
    return sorted(game_log or [], key=lambda g: (_date_str(g), _i(g.get("game_id"))))


# ==================== W2-2: 커리어 하이 ====================
def career_highs(game_log: list) -> list:
    """항목별 한 경기 최고 기록. 같은 값이면 최근 경기. 기록이 한 번도 없는 항목은 뺀다."""
    out = []
    rows = _chrono(game_log)
    for key, field, label, unit in STAT_FIELDS:
        best = None
        for g in rows:
            v = _i(g.get(field))
            if v > 0 and (best is None or v >= best[0]):
                best = (v, g)
        if best:
            out.append({"key": key, "label": label, "unit": unit, "value": best[0], **_game_ref(best[1])})
    return out


# ==================== W2-2: 마일스톤 타임라인 ====================
_CAREER_PTS_STEPS = (50, 100, 200, 500, 1000)


def _is_double_double(g: dict) -> bool:
    return sum(1 for f in ("total_pts", "reb", "ast", "stl", "blk") if _i(g.get(f)) >= 10) >= 2


_GAME_BADGES = (
    # (키, 라벨, 아이콘, 판정)
    ("game_15", "한 경기 15득점+", "🔥", lambda g: _i(g.get("total_pts")) >= 15),
    ("game_20", "한 경기 20득점+", "💥", lambda g: _i(g.get("total_pts")) >= 20),
    ("double_double", "더블더블", "🎯", _is_double_double),
    ("sniper", "3점 3개+ 스나이퍼", "🏹", lambda g: _i(g.get("fg3")) >= 3),
    ("multi_steal", "멀티 스틸 (한 경기 3스틸+)", "🧤", lambda g: _i(g.get("stl")) >= 3),
    ("multi_block", "멀티 블록 (한 경기 3블록+)", "🧱", lambda g: _i(g.get("blk")) >= 3),
)


def milestones(game_log: list) -> list:
    """달성한 뱃지만, 처음 달성한 날짜순(타임라인). 경기 뱃지는 달성 횟수(count)도 싣는다."""
    rows = _chrono(game_log)
    out = []
    cum = 0
    steps = list(_CAREER_PTS_STEPS)
    for g in rows:
        cum += _i(g.get("total_pts"))
        while steps and cum >= steps[0]:
            n = steps.pop(0)
            out.append({"key": f"career_pts_{n}", "label": f"통산 {n}득점", "icon": "🏅", "kind": "career",
                        "count": 1, "value": n, **_game_ref(g)})
    for key, label, icon, test in _GAME_BADGES:
        hits = [g for g in rows if test(g)]
        if hits:
            out.append({"key": key, "label": label, "icon": icon, "kind": "game", "count": len(hits), **_game_ref(hits[0])})
    out.sort(key=lambda m: (m["game_date"], _i(m.get("game_id"))))
    return out


# ==================== W2-4: 최근 3경기 · 주말 리포트 ====================
_FORM_KEYS = (("pts", "total_pts", "득점"), ("reb", "reb", "리바운드"), ("ast", "ast", "어시스트"), ("eff", "eff", "공헌도"))


def _line_of(g: dict, recorded: list) -> str:
    bits = [f"{_i(g.get('total_pts'))}득점"]
    for key, field, label in (("reb", "reb", "리바"), ("ast", "ast", "어시"), ("stl", "stl", "스틸"), ("blk", "blk", "블록")):
        if key in recorded and _i(g.get(field)) > 0:
            bits.append(f"{_i(g.get(field))}{label}")
    res = g.get("result_str") or ""
    res_txt = f" — {res}" if res and res != "결과 미집계" else ""
    return f"{_short_date(_date_str(g))} vs {g.get('opponent') or '상대'}{res_txt} · {' '.join(bits)}"


def _weekend_of(rows_desc: list) -> Optional[dict]:
    """가장 최근 경기가 토·일이면 그 주말(토~일)에 뛴 경기 묶음."""
    if not rows_desc:
        return None
    try:
        last = date.fromisoformat(_date_str(rows_desc[0]))
    except ValueError:
        return None
    if last.weekday() not in (5, 6):
        return None
    sat = last.toordinal() - (last.weekday() - 5)
    days = {date.fromordinal(sat).isoformat(), date.fromordinal(sat + 1).isoformat()}
    games = [g for g in rows_desc if _date_str(g) in days]
    return {
        "label": f"{_short_date(date.fromordinal(sat).isoformat())}~{_short_date(date.fromordinal(sat + 1).isoformat())} 주말",
        "games": len(games),
        "pts": sum(_i(g.get("total_pts")) for g in games),
        "reb": sum(_i(g.get("reb")) for g in games),
        "ast": sum(_i(g.get("ast")) for g in games),
        "wins": sum(1 for g in games if str(g.get("result_str") or "").startswith("승")),
    }


def recent_form(game_log: list, window: int = 3) -> Optional[dict]:
    """최근 N경기 평균 vs 시즌 평균. 시즌 = 가장 최근 경기의 연도(그 해 경기가 N경기 이하면 통산과 비교).
    전체 경기가 N경기 이하면 비교 없이(trend=None) 최근 경기 한 줄 요약만 준다."""
    rows = sorted(game_log or [], key=lambda g: (_date_str(g), _i(g.get("game_id"))), reverse=True)
    if not rows:
        return None
    recorded = recorded_keys(rows)
    recent = rows[:window]
    year = _date_str(rows[0])[:4]
    season_rows = [g for g in rows if _date_str(g)[:4] == year]
    if len(season_rows) > window:
        base_rows, basis = season_rows, f"{year} 시즌 평균"
    else:
        base_rows, basis = rows, "통산 평균"
    compare = len(base_rows) > len(recent)
    stats = []
    for key, field, label in _FORM_KEYS:
        if key != "eff" and key not in recorded:
            continue
        r_avg = _avg(sum(_f(g.get(field)) for g in recent), len(recent))
        b_avg = _avg(sum(_f(g.get(field)) for g in base_rows), len(base_rows))
        delta = round(r_avg - b_avg, 1)
        thr = 1.0 if key in ("pts", "eff") else 0.5
        direction = "flat"
        if compare and delta >= thr:
            direction = "up"
        elif compare and delta <= -thr:
            direction = "down"
        stats.append({"key": key, "label": label, "recent": r_avg, "season": b_avg, "delta": delta, "dir": direction})
    main = next((s for s in stats if s["key"] == "eff"), None)
    if main is None or (main["recent"] == 0 and main["season"] == 0):
        main = next((s for s in stats if s["key"] == "pts"), None)
    trend = None
    if compare and main:
        trend = {"up": "상승세", "down": "주춤", "flat": "꾸준함"}[main["dir"]]
    return {
        "window": len(recent),
        "basis": basis,
        "compare": compare,
        "trend": trend,
        "trend_dir": main["dir"] if (compare and main) else None,
        "stats": stats,
        "last_game_line": _line_of(rows[0], recorded),
        "recent_lines": [_line_of(g, recorded) for g in recent],
        "last_game": {**_game_ref(rows[0]), **_game_stats(rows[0])},
        "weekend": _weekend_of(rows),
    }


# ==================== W2-1: 시즌 결산 (Season Wrapped) ====================
# (키, 라벨, 이모지, 기준치, 설명) — 기준치 대비 비율이 가장 큰 축 하나로 정한다(조건 순서에 따른 쏠림 방지).
ARCHETYPES = (
    ("scorer", "클러치 스코어러", "🔥", "ppg", 8.0, "경기당 득점이 팀 공격을 이끄는 해결사"),
    ("board", "보드 지배자", "🧲", "rpg", 5.0, "골밑 리바운드를 장악하는 빅맨"),
    ("general", "코트 사령관", "🧠", "apg", 3.0, "동료를 살리는 패스 마스터"),
    ("defense", "수비 에이스", "🛡️", "stocks", 2.5, "스틸·블록으로 상대 공격을 끊는 수비수"),
)
ALLROUNDER = ("allround", "올라운더", "⭐", "고르게 기여하는 만능 플레이어")


def archetype_of(avgs: dict, recorded: list) -> Optional[dict]:
    vals = {
        "ppg": _f(avgs.get("ppg")),
        "rpg": _f(avgs.get("rpg")) if "reb" in recorded else 0.0,
        "apg": _f(avgs.get("apg")) if "ast" in recorded else 0.0,
        "stocks": (_f(avgs.get("spg")) if "stl" in recorded else 0.0) + (_f(avgs.get("bpg")) if "blk" in recorded else 0.0),
    }
    ratios = [(vals[metric] / thr, i) for i, (_k, _l, _e, metric, thr, _d) in enumerate(ARCHETYPES)]
    strong = [r for r in ratios if r[0] >= 0.8]
    best_ratio, best_i = max(ratios, key=lambda r: (r[0], -r[1]))
    if best_ratio < 1.0 or len(strong) >= 3:
        key, label, emoji, desc = ALLROUNDER
        basis = "특정 부문 기준치(득점 8·리바 5·어시 3·스틸+블록 2.5)를 넘지 않거나 3개 이상 부문이 고르게 높음"
    else:
        key, label, emoji, metric, thr, desc = ARCHETYPES[best_i]
        basis = f"경기당 {({'ppg': '득점', 'rpg': '리바운드', 'apg': '어시스트', 'stocks': '스틸+블록'})[metric]} {round(vals[metric], 1)} (기준 {thr:g})"
    return {"key": key, "label": label, "emoji": emoji, "desc": desc, "basis": basis}


def season_games(game_log: list, year: int) -> list:
    y = str(year)
    return [g for g in game_log or [] if _date_str(g)[:4] == y]


def pick_season_year(game_log: list, today: date) -> int:
    """올해 기록이 없는 1월에는 직전 시즌(1월 말까지 지난 시즌 결산 유지)."""
    if today.month == 1 and not season_games(game_log, today.year):
        return today.year - 1
    return today.year


def season_wrapped(player: dict, game_log: list, year: int, peer: Optional[dict] = None) -> dict:
    rows = _chrono(season_games(game_log, year))
    n = len(rows)
    recorded = recorded_keys(rows)
    totals = {key: sum(_i(g.get(field)) for g in rows) for key, field, _l, _u in STAT_FIELDS}
    total_eff = round(sum(_f(g.get("eff")) for g in rows), 1)
    avgs = {
        "ppg": _avg(totals["pts"], n), "rpg": _avg(totals["reb"], n), "apg": _avg(totals["ast"], n),
        "spg": _avg(totals["stl"], n), "bpg": _avg(totals["blk"], n), "eff": _avg(total_eff, n),
    }
    best_game = best_eff_game = None
    if rows:
        bg = max(rows, key=lambda g: (_i(g.get("total_pts")), _f(g.get("eff")), _date_str(g), _i(g.get("game_id"))))
        be = max(rows, key=lambda g: (_f(g.get("eff")), _i(g.get("total_pts")), _date_str(g), _i(g.get("game_id"))))
        best_game = {**_game_ref(bg), **_game_stats(bg)}
        best_eff_game = {**_game_ref(be), **_game_stats(be)}
    wins = sum(1 for g in rows if str(g.get("result_str") or "").startswith("승"))
    losses = sum(1 for g in rows if str(g.get("result_str") or "").startswith("패"))
    tournaments = len({str(g.get("tournament") or "") for g in rows if g.get("tournament")})
    peer_top_pct = peer_label = None
    if peer and peer.get("reliable") and peer.get("best"):
        peer_top_pct = peer["best"].get("top_pct")
        peer_label = peer["best"].get("label")
    basis = (f"HoopStat에 기록된 {n}경기 기준 ({_date_str(rows[0])} ~ {_date_str(rows[-1])})" if n
             else f"HoopStat에 기록된 {year}년 경기가 아직 없습니다")
    return {
        "year": int(year),
        "player_id": player.get("player_id"),
        "player_name": player.get("name_display") or "미등록",
        "team_name": player.get("team_name") or "",
        "category": player.get("category") or "",
        "jersey_no": str(player.get("jersey_no") or ""),
        "games": n,
        "wins": wins,
        "losses": losses,
        "tournaments": tournaments,
        "total_pts": totals["pts"],
        "totals": {k: v for k, v in totals.items() if k == "pts" or k in recorded},
        **avgs,
        "recorded": recorded,
        "best_game": best_game,
        "best_eff_game": best_eff_game,
        "highs": career_highs(rows),
        "archetype": archetype_of(avgs, recorded) if n else None,
        "peer_top_pct": peer_top_pct,
        "peer_label": peer_label,
        "peer_category": (peer or {}).get("category") if peer_top_pct else None,
        "basis": basis,
        "compact": n < 3,
    }


# ==================== W2-3: 경기 수훈선수 · 스토리 · 쿼터 흐름 ====================
def _who(p: dict) -> str:
    name = str(p.get("name_display") or "").strip()
    jn = str(p.get("jersey_no") or "").strip()
    if name in ("", "미등록", "-"):
        return f"#{jn} 선수" if jn else "선수"
    return f"#{jn} {name}" if jn else name


def pick_potg(players: list) -> Optional[dict]:
    """최고 EFF(같으면 득점 → 리바운드). 등번호 미상·벤치 합계 행은 뺀다. 기록이 전혀 없으면 None."""
    cands = [p for p in players or [] if str(p.get("jersey_no") or "").strip() not in _SKIP_JERSEYS]
    if not cands:
        return None
    best = max(cands, key=lambda p: (_f(p.get("eff")), _i(p.get("total_pts")), _i(p.get("reb")), _i(p.get("ast"))))
    if _f(best.get("eff")) <= 0 and _i(best.get("total_pts")) <= 0:
        return None
    return {
        "player_id": best.get("player_id"),
        "name_display": best.get("name_display") or "미등록",
        "jersey_no": str(best.get("jersey_no") or ""),
        "team_name": best.get("team_name") or "",
        "pts": _i(best.get("total_pts")),
        "reb": _i(best.get("reb")),
        "ast": _i(best.get("ast")),
        "stl": _i(best.get("stl")),
        "blk": _i(best.get("blk")),
        "fg3": _i(best.get("fg3")),
        "eff": round(_f(best.get("eff")), 1),
    }


_Q_LABELS = {1: "1Q", 2: "2Q", 3: "3Q", 4: "4Q", 5: "연장"}


def quarter_flow(quarter_rows: list, team_a: str, team_b: str, event_pts_a: int, event_pts_b: int):
    """db.get_game_quarter_points() 결과 → ([{q, label, a, b}], 메타). 쿼터 표시가 붙은 득점이 없으면 (None, None)."""
    cells: dict = {}
    for r in quarter_rows or []:
        q = _i(r.get("quarter"))
        if q not in _Q_LABELS:
            continue
        side = "a" if r.get("team_name") == team_a else ("b" if r.get("team_name") == team_b else None)
        if side is None:
            continue
        cells.setdefault(q, {"a": 0, "b": 0})[side] += _i(r.get("pts"))
    tagged = sum(c["a"] + c["b"] for c in cells.values())
    if tagged <= 0:
        return None, None
    last_q = max(4, max(cells))
    flow = []
    for q in range(1, last_q + 1):
        if q == 5 and 5 not in cells:
            continue
        c = cells.get(q, {"a": 0, "b": 0})
        flow.append({"q": q, "label": _Q_LABELS[q], "a": c["a"], "b": c["b"]})
    total = int(event_pts_a or 0) + int(event_pts_b or 0)
    meta = {"tagged_pts": tagged, "event_pts": total, "complete": total > 0 and tagged >= total,
            "basis": "영상 분석 장면의 쿼터 표시 기준" + ("" if total > 0 and tagged >= total else " (일부 득점은 쿼터 정보 없음)")}
    return flow, meta


def game_story(game: dict, score_a: int, score_b: int, potg: Optional[dict], flow: Optional[list]) -> Optional[str]:
    ta, tb = str(game.get("team_a") or "A팀"), str(game.get("team_b") or "B팀")
    sa, sb = int(score_a or 0), int(score_b or 0)
    lines = []
    tour = str(game.get("tournament") or "").strip()
    where = f"{tour}에서 " if tour else ""
    if sa == 0 and sb == 0:
        if not potg:
            return None
        lines.append(f"{where}{josa(ta, '과', '와')} {tb}의 경기는 아직 최종 점수가 집계되지 않았습니다.")
    elif sa == sb:
        lines.append(f"{where}{josa(ta, '과', '와')} {josa(tb, '이', '가')} {sa}:{sb}로 팽팽하게 맞섰습니다.")
    else:
        (w, ws), (l, ls) = ((ta, sa), (tb, sb)) if sa > sb else ((tb, sb), (ta, sa))
        margin = ws - ls
        how = "접전 끝에 " if margin <= 3 else ("큰 점수 차로 " if margin >= 20 else "")
        lines.append(f"{where}{josa(w, '이', '가')} {josa(l, '을', '를')} {how}{ws}:{ls}로 꺾었습니다.")
    if potg:
        bits = [f"{potg['pts']}득점"]
        if potg.get("reb"):
            bits.append(f"{potg['reb']}리바운드")
        if potg.get("ast"):
            bits.append(f"{potg['ast']}어시스트")
        lost = sa != sb and (sa + sb) > 0 and potg.get("team_name") == (tb if sa > sb else ta)
        tail = "로 패배 속에서도 빛났습니다." if lost else "로 팀을 이끌었습니다."
        lines.append(f"수훈선수는 {potg['team_name']} {_who(potg)} — {' '.join(bits)}(EFF {potg['eff']:g}){tail}")
    if flow:
        big = max(flow, key=lambda c: (abs(c["a"] - c["b"]), c["a"] + c["b"]))
        if big["a"] != big["b"]:
            lead, lp, op = (ta, big["a"], big["b"]) if big["a"] > big["b"] else (tb, big["b"], big["a"])
            lines.append(f"승부처는 {big['label']} — {josa(lead, '이', '가')} 이 구간을 {lp}:{op}로 앞서며 흐름을 가져왔습니다.")
        else:
            top = max(flow, key=lambda c: c["a"] + c["b"])
            lines.append(f"가장 뜨거웠던 구간은 {top['label']}({top['a']}:{top['b']})였습니다.")
    return " ".join(lines[:3]) if lines else None
