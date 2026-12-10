# -*- coding: utf-8 -*-
"""
HoopStat V3 — 대회·일정 중심 UX · 평균/합산 전국 랭킹 · 유튜브 장면 바로보기
1. 🏆 대회 · 경기 일정: 대회 목록 → 경기 일정/결과 → 경기 박스스코어 → 선수 클릭 시 타임라인·유튜브 바로보기
2. 🥇 순위 (선수·팀·지역): 경기당 평균/합산 전환, 최소 출전 경기 수, 전국→시·도→시·군·구 3단계 드릴다운, KBA i-리그 비교 링크
3. 🔍 전국 선수 검색: 전체 대회 통산 선수 검색 및 개인 타임라인
4. ➕ 경기·스탯 등록 / ✅ 수정 제안 & 선수 이름 관리
"""

import calendar
from datetime import date, datetime
import html as html_lib
import importlib
import io
import os
import tempfile
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import streamlit as st
import streamlit.components.v1 as components

import db
import pro_features
import video_pipeline

# 개발 중 모듈 수정 시 서버 재시작 없이 즉시 반영
importlib.reload(db)
importlib.reload(pro_features)
importlib.reload(video_pipeline)
importlib.reload(pro_features)

st.set_page_config(
    page_title="HoopStat | 국내 농구 경기 결과와 선수 기록",
    page_icon="🏀",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# DB 초기화
db.init_db()


def inject_pro_css():
    """밝은 화면에서 점수와 통계가 먼저 읽히도록 공통 스타일을 적용합니다."""
    st.markdown(
        """
        <style>
        .stApp {
            --hs-ink: #111827;
            --hs-muted: #526071;
            --hs-line: #E5E7EB;
            --hs-paper: #FFFFFF;
            --hs-canvas: #F5F6F8;
            --hs-accent: #B72E19;
            --hs-tint: #FAEFEB;
            font-family: system-ui, "Malgun Gothic", sans-serif;
            font-variant-numeric: tabular-nums;
        }
        .block-container { max-width: 1180px; padding-top: 3.5rem; }
        [data-testid="stHeader"] { background: var(--hs-canvas); }
        #MainMenu, footer { visibility: hidden; }

        /* 제호와 주요 기록은 한 줄의 요약으로 배치합니다. */
        .hs-hero, .hs-player-hero {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 16px 28px;
            padding: 18px 0;
            border-top: 3px solid var(--hs-ink);
            border-bottom: 1px solid var(--hs-line);
        }
        .stApp .hs-brand-title {
            margin: 0;
            padding: 0;
            font-size: clamp(30px, 4vw, 46px);
            font-weight: 850;
            letter-spacing: -.06em;
            line-height: 1;
        }
        .hs-hero-sub, .hs-player-meta, .hs-card-note, .hs-team-sub {
            color: var(--hs-muted);
            font-size: 13px;
        }
        .hs-hero-sub { margin-top: 8px; }
        .hs-kpi-wrap, .hs-p-stat-row {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
        }
        .hs-kpi-box, .hs-p-stat-chip { min-width: 80px; padding: 2px 12px; border-left: 1px solid var(--hs-line); }
        .hs-kpi-num, .hs-p-stat-v { font-size: 22px; font-weight: 800; line-height: 1.15; }
        .hs-kpi-lbl, .hs-p-stat-k { color: var(--hs-muted); font-size: 12px; margin-top: 4px; }

        .stTabs [data-baseweb="tab-list"] {
            gap: 4px;
            border-bottom: 1px solid var(--hs-line);
            overflow-x: auto;
        }
        .stTabs [data-baseweb="tab"] { flex: 0 0 auto; padding: 0 12px; font-weight: 700; }
        .stTabs [aria-selected="true"] { color: var(--hs-ink); }
        .stButton > button, .stLinkButton > a {
            border-radius: 4px;
            font-weight: 650;
            min-height: 36px;
        }
        .stButton > button[kind="secondary"], .stLinkButton > a {
            background: var(--hs-paper);
            border-color: var(--hs-line);
            color: var(--hs-ink);
        }
        .stButton > button[kind="secondary"]:hover, .stLinkButton > a:hover {
            border-color: var(--hs-muted);
            color: var(--hs-ink);
        }
        .stButton > button:focus-visible, .stLinkButton > a:focus-visible,
        .hs-p-link:focus-visible { outline: 2px solid var(--hs-accent); outline-offset: 2px; }
        [data-testid="stVerticalBlockBorderWrapper"],
        [data-testid="stVerticalBlock"][style*="border"] {
            background: var(--hs-paper);
            border-color: var(--hs-line);
            border-radius: 4px;
        }

        .hs-score-card, .hs-tournament-card, .hs-player-hero {
            background: var(--hs-paper);
            border: 1px solid var(--hs-line);
            border-radius: 4px;
            padding: 14px 16px;
        }
        .hs-tournament-title { font-size: 18px; font-weight: 800; margin-bottom: 6px; overflow-wrap: anywhere; }
        .hs-meta-line, .hs-player-meta { display: flex; flex-wrap: wrap; gap: 5px 8px; align-items: center; }
        .hs-meta-line { color: var(--hs-muted); font-size: 12px; }
        .hs-meta-line strong { color: var(--hs-ink); font-weight: 700; overflow-wrap: anywhere; }
        .hs-pill {
            display: inline-block;
            background: #EEF0F3;
            color: #414C5B;
            padding: 2px 6px;
            border-radius: 3px;
            font-size: 11px;
            font-weight: 650;
        }
        .hs-pill-wait { background: var(--hs-tint); color: #8D2D20; }
        .hs-matchup { margin: 8px 0; }
        .hs-team-side {
            display: grid;
            grid-template-columns: auto minmax(0, 1fr) max-content;
            align-items: center;
            gap: 10px;
            min-height: 43px;
            font-size: 16px;
            overflow-wrap: anywhere;
        }
        .hs-team-side + .hs-team-side { border-top: 1px solid var(--hs-line); }
        .hs-team-side.is-winner { font-weight: 800; }
        .hs-team-name { min-width: 0; }
        .hs-emblem, .hs-jersey-circle {
            display: grid;
            place-items: center;
            background: #EEF0F3;
            color: var(--hs-ink);
            border-radius: 50%;
            width: 30px;
            height: 30px;
            font-size: 11px;
            font-weight: 750;
        }
        .hs-score { min-width: 3ch; text-align: right; font-size: 24px; line-height: 1.2; font-weight: 750; }
        .is-loser .hs-score { color: var(--hs-muted); font-weight: 600; }
        .hs-box-score .hs-score { font-size: 30px; }
        .hs-card-note { border-top: 1px solid var(--hs-line); padding-top: 8px; }

        .hs-player-identity { display: flex; align-items: center; gap: 12px; min-width: 0; }
        .hs-jersey-circle { flex: none; width: 54px; height: 54px; font-size: 17px; }
        .hs-player-name { font-size: clamp(20px, 3vw, 28px); font-weight: 800; overflow-wrap: anywhere; }

        /* 이름은 왼쪽, 비교하는 기록은 오른쪽에 맞춥니다. */
        .hs-box-wrap {
            width: 100%;
            overflow-x: auto;
            border: 1px solid var(--hs-line);
            border-radius: 4px;
            background: var(--hs-paper);
            margin-bottom: 12px;
        }
        .hs-box-wrap .hs-box-tbl { width: 100%; margin: 0; border-collapse: collapse; font-size: 13px; }
        .hs-box-tbl thead { background: #EEF0F3; color: var(--hs-ink); }
        .hs-box-wrap .hs-box-tbl :is(th, td) {
            padding: 8px 10px;
            text-align: right;
            white-space: nowrap;
            border: 0;
            border-bottom: 1px solid var(--hs-line);
        }
        .hs-box-wrap .hs-box-tbl .col-left { text-align: left; }
        .hs-box-tbl th { font-weight: 750; font-size: 12px; }
        .hs-box-tbl tbody tr:hover { background: var(--hs-canvas); }
        .hs-box-tbl tbody tr:last-child td { border-bottom: 0; }
        .hs-p-link { display: inline-flex; gap: 7px; color: var(--hs-ink) !important; font-weight: 700; text-underline-offset: 3px; }
        .hs-p-no { color: var(--hs-muted); min-width: 3ch; }
        .hs-pts-cell { font-weight: 800; background: #F5F6F8; }
        .hs-eff-cell { font-weight: 700; }

        [data-testid="stHorizontalBlock"]:has(.hs-date-strip-marker) {
            display: flex;
            gap: 6px;
            flex-wrap: nowrap;
            overflow-x: auto;
            padding: 3px 3px 8px;
        }
        [data-testid="stHorizontalBlock"]:has(.hs-date-strip-marker) :is([data-testid="stColumn"], [data-testid="column"]) { flex: 1 0 96px; min-width: 96px; }
        [data-testid="stHorizontalBlock"]:has(.hs-date-strip-marker) button { white-space: nowrap; }
        [data-testid="stHorizontalBlock"]:has(.hs-date-strip-marker) button p { white-space: nowrap; }
        :is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.hs-date-strip-marker) { display: none; }
        [data-testid="stExpander"] [data-testid="stHorizontalBlock"]:has(.hs-calendar-marker) {
            display: grid;
            grid-template-columns: repeat(7, minmax(0, 1fr));
            gap: 4px;
        }
        :is([data-testid="stElementContainer"], [data-testid="element-container"]):has(.hs-calendar-marker) { display: none; }
        [data-testid="stHorizontalBlock"]:has(.hs-calendar-marker) [data-testid="stButton"] button {
            padding-inline: 2px;
        }
        [data-testid="stHorizontalBlock"]:has(.hs-calendar-marker) [data-testid="stButton"] button p {
            font-size: 12px;
        }
        .hs-feedback { background: var(--hs-tint); border-left: 2px solid var(--hs-accent); padding: 6px 9px; font-size: 12px; margin-top: 4px; }
        [data-testid="stWidgetLabel"] p {
            font-size: 13px !important;
            font-weight: 700 !important;
            letter-spacing: -0.25px !important;
            line-height: 1.35 !important;
            white-space: nowrap !important;
            color: #334155 !important;
        }

        @media (max-width: 640px) {
            .block-container { padding-inline: 1rem; }
            .hs-hero, .hs-player-hero { gap: 12px; }
            .hs-kpi-wrap, .hs-p-stat-row { width: 100%; }
            .hs-kpi-box, .hs-p-stat-chip { min-width: 0; padding-inline: 6px; }
            .hs-kpi-num, .hs-p-stat-v { font-size: 18px; }
            .hs-kpi-lbl, .hs-p-stat-k { font-size: 11px; }
            .hs-score-card, .hs-tournament-card, .hs-player-hero { padding: 10px 12px; }
            .hs-team-side { font-size: 14px; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def category_badge(category: str) -> str:
    return f'<span class="hs-pill">{html_lib.escape(category)}</span>'


def _scoreboard_rows(team_a, score_a, team_b, score_b, winner):
    """팀 이름과 점수를 같은 열에 맞춰 두 줄로 표시합니다."""
    rows = []
    for team, score in ((team_a, score_a), (team_b, score_b)):
        clean = "".join(str(team).split())
        result = ""
        if winner in (team_a, team_b):
            result = " is-winner" if team == winner else " is-loser"
        rows.append(
            f'<div class="hs-team-side{result}">'
            f'<span class="hs-emblem" aria-hidden="true">{html_lib.escape(clean[:2] or "·")}</span>'
            f'<span class="hs-team-name">{html_lib.escape(str(team))}</span>'
            f'<span class="hs-score">{html_lib.escape(str(score))}</span></div>'
        )
    return "".join(rows)


def render_game_card(game: dict):
    """대회 일정과 날짜별 목록에서 방송국 스코어보드 스타일 경기 카드를 표시한다."""
    esc = html_lib.escape
    waiting = game.get("analysis_status") == "분석중"
    status = "분석 중" if waiting else "하이라이트"
    status_class = "hs-pill-wait" if waiting else ""
    note = "협회 공식 기록 선반영" if waiting else f"AI 분석 장면 {game['event_count']}건 · 3초 전 바로보기"
    round_label = esc(game.get("round_label") or "")
    rows = _scoreboard_rows(game["team_a"], game["score_a"], game["team_b"], game["score_b"], game["winner"])
    round_pill = f'<span class="hs-pill">{round_label}</span>' if round_label else ""
    host_pill = f'<span class="hs-pill">{esc(game.get("host_region") or "개최 지역 미지정")}</span>'
    status_pill = f'<span class="hs-pill {status_class}">{status}</span>'
    card_html = (
        '<div class="hs-score-card">'
        f'<div class="hs-meta-line"><strong>{esc(game["game_date"])} · {esc(game["tournament"])}</strong>'
        f'{category_badge(game["category"])}{round_pill}{host_pill}{status_pill}</div>'
        f'<div class="hs-matchup">{rows}</div>'
        f'<div class="hs-card-note">{note}</div>'
        '</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)


inject_pro_css()


def render_youtube_player(youtube_id: str, start_sec: int = 0, autoplay: bool = True):
    """유튜브 공식 임베드 플레이어를 해당 장면 3초 전부터 재생한다."""
    seek = max(0, int(start_sec) - 3)
    auto_flag = 1 if autoplay else 0
    embed_url = f"https://www.youtube.com/embed/{youtube_id}?start={seek}&autoplay={auto_flag}&rel=0"
    components.iframe(embed_url, height=390)
    st.caption(
        f"▶ 유튜브 공식 플레이어 (시작: {db.format_mmss(seek)}) · "
        f"[유튜브 원본에서 보기](https://www.youtube.com/watch?v={youtube_id}&t={seek}s)"
    )


def _load_kr_font(size: int, bold: bool = False):
    """윈도우(맑은 고딕) 및 리눅스 클라우드(나눔고딕) 한글 폰트를 안전하게 불러온다."""
    candidates = (
        [
            r"C:\Windows\Fonts\malgunbd.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
            r"C:\Windows\Fonts\malgun.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\malgun.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            r"C:\Windows\Fonts\malgunbd.ttf",
            "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def generate_stat_card_png(player_row: dict, subtitle: str = "") -> bytes:
    """인스타·카톡 공유용 HoopStat 선수 스탯 카드 이미지(PNG)를 생성한다."""
    W, H = 900, 520
    img = Image.new("RGB", (W, H), (15, 23, 42))  # 딥 네이비 배경
    draw = ImageDraw.Draw(img)

    # 상단 강조 바 (코트 골드/오렌지)
    draw.rectangle([0, 0, W, 12], fill=(245, 158, 11))
    # 외곽 테두리
    draw.rounded_rectangle([18, 26, W - 18, H - 18], radius=20, outline=(51, 65, 85), width=2)

    f_brand = _load_kr_font(20, bold=True)
    f_sub = _load_kr_font(20, bold=False)
    f_name = _load_kr_font(44, bold=True)
    f_lbl = _load_kr_font(17, bold=False)
    f_val = _load_kr_font(30, bold=True)
    f_foot = _load_kr_font(16, bold=False)

    # 브랜드 & 카테고리 뱃지
    draw.text((46, 46), "HOOPSTAT  OFFICIAL PLAYER CARD", fill=(245, 158, 11), font=f_brand)
    badge_txt = f"{player_row.get('category', '')} · {player_row.get('region_full', '')}"
    draw.text((46, 80), badge_txt, fill=(148, 163, 184), font=f_sub)

    # 선수 이름 & 등번호
    name_line = f"{player_row['team_name']}   #{player_row['jersey_no']} {player_row['name_display']}"
    draw.text((46, 120), name_line, fill=(255, 255, 255), font=f_name)
    if subtitle:
        draw.text((46, 178), subtitle, fill=(96, 165, 250), font=f_sub)

    # 스탯 타일 8칸 (2행 x 4열)
    tiles = [
        ("득점 (PTS)", f"{player_row['total_pts']}점", (250, 204, 21)),
        ("야투 (FG%)", player_row["fg_str"], (255, 255, 255)),
        ("3점 (3P%)", player_row["fg3_str"], (255, 255, 255)),
        ("자유투 (FT%)", player_row["ft_str"], (255, 255, 255)),
        ("리바운드 (REB)", f"{player_row['reb']} ({player_row['oreb']}/{player_row['dreb']})", (147, 197, 253)),
        ("어시스트 (AST)", f"{player_row['ast']}개", (147, 197, 253)),
        ("스틸 / 블록", f"{player_row['stl']} / {player_row['blk']}", (147, 197, 253)),
        ("공헌도 (EFF)", f"{player_row['eff']}", (74, 222, 128)),
    ]

    start_y = 224
    box_w, box_h = 192, 108
    gap_x, gap_y = 14, 14
    for idx, (lbl, val, vcolor) in enumerate(tiles):
        r, c = divmod(idx, 4)
        x0 = 46 + c * (box_w + gap_x)
        y0 = start_y + r * (box_h + gap_y)
        draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=14, fill=(30, 41, 59), outline=(71, 85, 105), width=1)
        draw.text((x0 + 16, y0 + 16), lbl, fill=(148, 163, 184), font=f_lbl)
        draw.text((x0 + 16, y0 + 48), str(val), fill=vcolor, font=f_val)

    draw.text((46, H - 52), "HoopStat · 농구 전적 검색 & 유튜브 하이라이트 바로보기", fill=(100, 116, 139), font=f_foot)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_player_detail(player_row: dict, key_prefix: str = "detail", game_id_filter: int = None):
    """선택된 선수의 요약 카드 + 타임라인별 기록 + 유튜브 플레이어를 표시한다."""
    pid = player_row["player_id"]
    all_player_events = db.get_player_events(pid)
    events = (
        [ev for ev in all_player_events if ev["game_id"] == game_id_filter]
        if game_id_filter is not None
        else all_player_events
    )

    esc = html_lib.escape
    st.markdown(
        f"""
        <div class="hs-player-hero">
            <div class="hs-player-identity">
                <div class="hs-jersey-circle">#{esc(str(player_row['jersey_no']))}</div>
                <div>
                    <div class="hs-player-meta">
                        <span>{esc(player_row['team_name'])}</span>
                        {category_badge(player_row['category'])}
                        <span>{esc(player_row['region_full'])}</span>
                    </div>
                    <div class="hs-player-name">
                        {esc(player_row['name_display'])}
                    </div>
                </div>
            </div>
            <div class="hs-p-stat-row">
                <div class="hs-p-stat-chip"><div class="hs-p-stat-v">{esc(str(player_row['total_pts']))}점</div><div class="hs-p-stat-k">득점 (PTS)</div></div>
                <div class="hs-p-stat-chip"><div class="hs-p-stat-v">{esc(str(player_row['fg_str']))}</div><div class="hs-p-stat-k">야투 (FG%)</div></div>
                <div class="hs-p-stat-chip"><div class="hs-p-stat-v">{esc(str(player_row['reb']))}</div><div class="hs-p-stat-k">리바운드</div></div>
                <div class="hs-p-stat-chip"><div class="hs-p-stat-v">{esc(str(player_row['eff']))}</div><div class="hs-p-stat-k">공헌도 (EFF)</div></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 관리자 모드일 때만 선수 이름·출생연도 즉시 수정 버튼 표시 (시연/일반 방문자 보호)
    if st.session_state.get("is_admin", False) and player_row["jersey_no"] not in ("미상", "벤치"):
        ed_c1, ed_c2 = st.columns([3.4, 1.2])
        with ed_c2:
            with st.popover("✏️ 선수 이름 수정", use_container_width=True):
                st.markdown(f"**{player_row['team_name']} #{player_row['jersey_no']} 정보 수정**")
                cur_pub = bool(player_row.get("is_name_public", 1))
                cur_real = (player_row.get("real_name", "") or "") if cur_pub else ""
                if "#" in cur_real:
                    cur_real = ""
                new_real_name = st.text_input(
                    "선수 이름 (실명)",
                    value=cur_real,
                    placeholder="예: 홍길동",
                    key=f"{key_prefix}_edit_name_{pid}",
                )
                cur_by = player_row.get("birth_year") if cur_pub else None
                new_by_str = st.text_input(
                    "출생연도 (선택)",
                    value=str(cur_by) if cur_by else "",
                    placeholder="예: 2016",
                    key=f"{key_prefix}_edit_by_{pid}",
                )
                new_pub = st.checkbox(
                    "실명 공개 (본인·학부모·감독 확인)",
                    value=bool(player_row.get("is_name_public", 1)),
                    key=f"{key_prefix}_edit_pub_{pid}",
                )
                if st.button("바로 저장", type="primary", use_container_width=True, key=f"{key_prefix}_save_name_{pid}"):
                    by_val = int(new_by_str.strip()) if new_by_str.strip().isdigit() else None
                    name_value = new_real_name if cur_pub or new_real_name.strip() else None
                    db.update_player_consent(pid, name_value, new_pub, birth_year=by_val)
                    st.success("저장 완료!")
                    st.rerun()

    # 클릭형 기록지 필터 (상단 기록 항목 클릭 -> 하단 타임라인에 해당 장면만 즉시 필터링)
    tl_filter_key = f"tl_filter_{key_prefix}_{pid}"
    if tl_filter_key not in st.session_state:
        st.session_state[tl_filter_key] = "전체"
    active_tl_filter = st.session_state[tl_filter_key]

    STAT_FILTER_MAP = {
        "전체": None,
        "득점": {"2점", "3점", "자유투"},
        "야투": {"2점", "2점실패", "3점", "3점실패"},
        "2점": {"2점", "2점실패"},
        "3점": {"3점", "3점실패"},
        "자유투": {"자유투", "자유투실패"},
        "리바운드": {"리바운드"},
        "어시스트": {"어시스트"},
        "스틸": {"스틸"},
        "블록": {"블록"},
        "턴오버": {"턴오버"},
        "파울": {"파울유도", "파울"},
    }

    st.caption("💡 **아래 기록 항목을 클릭**하면 타임라인과 영상이 **해당 장면만** 바로 필터링됩니다. (다시 누르면 전체 보기)")

    row1_btns = [
        ("득점", f"득점 {player_row['total_pts']}점"),
        ("야투", f"야투 {player_row['fg_made']}/{player_row['fg_att']}"),
        ("2점", f"2점 {player_row['fg2']}/{player_row['fg2_att']}"),
        ("3점", f"3점 {player_row['fg3']}/{player_row['fg3_att']}"),
        ("자유투", f"FT {player_row['ft']}/{player_row['ft_att']}"),
        ("전체", f"전체 ({player_row['eff']})"),
    ]
    row2_btns = [
        ("리바운드", f"리바 {player_row['reb']}"),
        ("어시스트", f"어시 {player_row['ast']}"),
        ("스틸", f"스틸 {player_row['stl']}"),
        ("블록", f"블록 {player_row['blk']}"),
        ("턴오버", f"턴오버 {player_row['tov']}"),
        ("파울", f"파울 {player_row['fd']}/{player_row['pf']}"),
    ]

    for r_idx, btn_row in enumerate([row1_btns, row2_btns]):
        b_cols = st.columns(6)
        for c_idx, (f_code, f_lbl) in enumerate(btn_row):
            is_act = (active_tl_filter == f_code)
            btn_type = "primary" if is_act else "secondary"
            if b_cols[c_idx].button(
                f_lbl,
                key=f"{key_prefix}_sf_{pid}_{r_idx}_{f_code}",
                type=btn_type,
                use_container_width=True,
            ):
                new_f = "전체" if (is_act and f_code != "전체") else f_code
                st.session_state[tl_filter_key] = new_f
                allowed = STAT_FILTER_MAP[new_f]
                matched = [e for e in events if e["timestamp_sec"] > 0 and (allowed is None or e["event_type"] in allowed)]
                if matched:
                    st.session_state.active_yt_id = matched[0]["youtube_id"]
                    st.session_state.active_start_sec = matched[0]["timestamp_sec"]
                    st.session_state.active_autoplay = False
                st.rerun()

    # 📋 경기별 기록지 (Game Log) + 엑셀(CSV) 다운로드
    game_log = db.get_player_game_log(pid)
    if game_log:
        with st.expander(f"📋 경기별 기록지 ({len(game_log)}경기 · 엑셀 다운로드)", expanded=True):
            gl_df = pd.DataFrame([
                {
                    "날짜": g["game_date"],
                    "대회명": g["tournament"],
                    "종별": g["category"],
                    "상대팀": g["opponent"],
                    "결과": g["result_str"],
                    "득점": g["total_pts"],
                    "야투(FG%)": g["fg_str"],
                    "2점(%)": g["fg2_str"],
                    "3점(%)": g["fg3_str"],
                    "FT(%)": g["ft_str"],
                    "리바(공/수)": f"{g['reb']} ({g['oreb']}/{g['dreb']})",
                    "어시": g["ast"],
                    "스틸": g["stl"],
                    "블록": g["blk"],
                    "턴오버": g["tov"],
                    "파울": g["pf"],
                    "공헌도": g["eff"],
                }
                for g in game_log
            ])
            st.dataframe(gl_df, use_container_width=True, hide_index=True)
            csv_bytes = gl_df.to_csv(index=False).encode("utf-8-sig")
            safe_csv = f"HoopStat_기록지_{player_row['team_name']}_{player_row['jersey_no']}_{player_row['name_display']}.csv".replace(" ", "_")
            st.download_button(
                "경기별 기록지 다운로드 (엑셀 CSV)",
                data=csv_bytes,
                file_name=safe_csv,
                mime="text/csv",
                key=f"{key_prefix}_dl_glog_{pid}",
            )

    # 📤 내 스탯 공유하기 (PNG 카드 저장 + 카톡/문자 복사 + 링크 공유)
    with st.expander("📤 내 스탯 공유하기 (인스타·카톡 이미지 카드 · 텍스트 복사 · 링크)", expanded=False):
        sh_left, sh_right = st.columns([1.25, 1.15])
        scope_sub = "해당 경기 박스스코어" if game_id_filter is not None else f"통산 {player_row.get('games_played', 1)}경기 기록"
        png_bytes = generate_stat_card_png(player_row, subtitle=scope_sub)
        with sh_left:
            st.image(png_bytes, use_container_width=True)
            safe_fname = f"HoopStat_{player_row['team_name']}_{player_row['jersey_no']}_{player_row['name_display']}.png".replace(" ", "_")
            st.download_button(
                "스탯 카드 이미지 저장 (PNG)",
                data=png_bytes,
                file_name=safe_fname,
                mime="image/png",
                type="primary",
                use_container_width=True,
                key=f"{key_prefix}_dl_card_{pid}",
            )
        with sh_right:
            _host = st.context.headers.get("host", "localhost:8501") if hasattr(st, "context") else "localhost:8501"
            _scheme = "http" if ("localhost" in _host or "127.0.0.1" in _host) else "https"
            share_url = f"{_scheme}://{_host}/?player_id={pid}"
            share_text = (
                f"🏀 [HoopStat 선수 기록 공유]\n"
                f"{player_row['team_name']} #{player_row['jersey_no']} {player_row['name_display']} ({player_row['category']})\n"
                f"• 득점: {player_row['total_pts']}점 | 야투 {player_row['fg_str']} | 3점 {player_row['fg3_str']} | FT {player_row['ft_str']}\n"
                f"• 리바운드: {player_row['reb']}({player_row['oreb']}/{player_row['dreb']}) | 어시 {player_row['ast']} | 스틸 {player_row['stl']} | 블록 {player_row['blk']} | 공헌도 {player_row['eff']}\n"
                f"▶ 기록·하이라이트 보기: {share_url}"
            )
            st.markdown("**💬 카톡 · 문자 공유용 텍스트 (우측 상단 복사 버튼 클릭)**")
            st.code(share_text, language=None)
            st.markdown("**🔗 선수 전용 공유 링크**")
            st.code(share_url, language=None)

    # 📈 시즌 · 종별 성장 이력 (U10 → U11 → U12 등 학년·연도별 누적 성장 추적)
    season_hist = db.get_player_season_history(pid)
    if season_hist:
        with st.expander(f"📈 시즌 · 종별 성장 이력 ({len(season_hist)}개 시즌/종별)", expanded=(len(season_hist) >= 2)):
            st.caption("선수가 매년 나이를 먹어 U10 → U11 → U12 → 중등부로 올라가도 시즌·종별 기록이 끊기지 않고 성장 이력으로 누적됩니다.")
            sh_df = pd.DataFrame([
                {
                    "시즌": f"{s['season_year']}년",
                    "종별": s["category"],
                    "소속팀": s["team_name"],
                    "등번호": f"#{s['jersey_no']}",
                    "경기": s["games_played"],
                    "평균득점": s["ppg"],
                    "총득점": s["total_pts"],
                    "야투(FG%)": s["fg_str"],
                    "3점(%)": s["fg3_str"],
                    "FT(%)": s["ft_str"],
                    "평균리바": s["rpg"],
                    "평균어시": s["apg"],
                    "평균스틸": s["spg"],
                    "평균공헌도": s["eff_pg"],
                }
                for s in season_hist
            ])
            st.dataframe(sh_df, use_container_width=True, hide_index=True)

    # KBA i-리그 공식 기록이 있으면 선수 상세 화면 안에 바로 비교 카드 표시 (공개 실명 + 팀명 일치 시에만 연동)
    _norm_team = "".join(str(player_row.get("team_name", "")).split())
    off_rows = (
        [
            o for o in db.get_official_records(player_name=player_row["name_display"])
            if "".join(str(o.get("team_name", "")).split()) == _norm_team
        ]
        if player_row.get("is_name_public") and player_row["name_display"] not in ("미등록", "-")
        else []
    )
    if off_rows:
        tot_g = sum(o["games"] for o in off_rows)
        tot_pts = sum(o["pts"] for o in off_rows)
        tot_reb = sum(o["reb"] for o in off_rows)
        tot_ast = sum(o["ast"] for o in off_rows)
        tot_stl = sum(o["stl"] for o in off_rows)
        st.success(
            f"🏛️ **대한민국농구협회 KBA i-리그 공식 기록 연동됨** ({off_rows[0]['league_name']}) — "
            f"공식 **{tot_g}경기 {tot_pts}득점 (평균 {round(tot_pts/max(1,tot_g),1)}점)** · "
            f"{tot_reb}리바운드 · {tot_ast}어시스트 · {tot_stl}스틸"
        )
        with st.expander("📋 KBA i-리그 공식 세부 기록 비교 보기", expanded=False):
            off_df = pd.DataFrame([
                {
                    "출처": o["source"],
                    "리그명": o["league_name"],
                    "구분": o["stage"],
                    "종별": o["category"],
                    "경기": o["games"],
                    "득점(평균)": f"{o['pts']}점 ({o['ppg']})",
                    "리바운드": o["reb"],
                    "어시스트": o["ast"],
                    "스틸": o["stl"],
                    "비고": o["note"],
                }
                for o in off_rows
            ])
            st.dataframe(off_df, use_container_width=True, hide_index=True)

    # 프로 분석 스튜디오 4탭 (타임라인+코치 피드백 / 반코트 샷 차트 / 자동 하이라이트 릴 / 전술 드로잉 보드)
    pt_tl, pt_shot, pt_reel, pt_draw = st.tabs(
        [
            "타임라인 & 코치 피드백",
            "반코트 샷 차트",
            "자동 하이라이트 릴",
            "코치 전술 드로잉 보드",
        ]
    )

    # 분석중 경기인 경우 타임라인 영역에 안내 배너 표시
    is_analyzing_game = False
    if game_id_filter is not None:
        g_meta = next((g for g in db.get_all_games() if g["id"] == game_id_filter), None)
        if g_meta and (g_meta.get("analysis_status") == "분석중"):
            is_analyzing_game = True

    with pt_tl:
        # 모바일에서 영상이 타임라인 아래로 밀리지 않도록 영상 플레이어를 좌측(모바일 최상단)에 배치
        vid_col, tl_col = st.columns([1.15, 1.25])
        with vid_col:
            st.markdown("#### 유튜브 해당 장면 플레이어")
            # 해당 경기에 멀티앵글 영상이 2개 이상 있으면 각도 전환 바 표시
            _cur_gid = game_id_filter or st.session_state.get("active_game_id_for_vid") or (events[0]["game_id"] if events else None)
            _angle_vids = db.get_game_videos(_cur_gid, primary_only=True) if _cur_gid else []
            if len(_angle_vids) >= 2:
                st.caption(f"🎥 멀티앵글 지원 경기 ({len(_angle_vids)}개 각도) — 공격 방향·쿼터에 맞춰 자동 전환됩니다.")
                a_cols = st.columns(len(_angle_vids))
                for _i, _av in enumerate(_angle_vids):
                    _is_cur = (_av["youtube_id"] == st.session_state.active_yt_id)
                    if a_cols[_i].button(
                        f"{_av['camera_angle']} ({_av['quality_score']}p)",
                        key=f"{key_prefix}_ang_{pid}_{_av['id']}",
                        type="primary" if _is_cur else "secondary",
                        use_container_width=True,
                    ):
                        st.session_state.active_yt_id = _av["youtube_id"]
                        st.session_state.active_angle_label = _av["camera_angle"]
                        st.session_state.active_angle_reason = f"수동 전환: {_av['camera_angle']} ({_av['quality_score']}p)"
                        st.session_state.active_autoplay = True
                        st.rerun()
            if st.session_state.get("active_angle_reason"):
                st.info(f"🎥 {st.session_state.active_angle_reason}")
            render_youtube_player(
                st.session_state.active_yt_id,
                st.session_state.active_start_sec,
                st.session_state.active_autoplay,
            )
            st.caption("💡 오른쪽(모바일은 아래) 타임라인에서 `보기`를 누르면 공격 방향에 맞는 각도 영상의 3초 전 장면부터 바로 재생됩니다.")

        with tl_col:
            allowed_types = STAT_FILTER_MAP.get(active_tl_filter)
            playable_events = [ev for ev in events if ev["timestamp_sec"] > 0]
            shown_events = [
                ev for ev in playable_events
                if allowed_types is None or ev["event_type"] in allowed_types
            ]
            fb_map = db.get_feedbacks_for_events([ev["id"] for ev in shown_events])

            tl_h1, tl_h2 = st.columns([2.6, 1.0])
            with tl_h1:
                if active_tl_filter == "전체":
                    st.markdown(f"#### 타임라인별 기록 (전체 {len(shown_events)}건)")
                else:
                    st.markdown(f"#### 타임라인별 기록 — `{active_tl_filter}` ({len(shown_events)}건 / 전체 {len(playable_events)}건)")
            with tl_h2:
                if active_tl_filter != "전체":
                    if st.button("전체 보기", key=f"{key_prefix}_reset_tl_{pid}", use_container_width=True):
                        st.session_state[tl_filter_key] = "전체"
                        st.rerun()

            if is_analyzing_game:
                st.warning("⏳ **AI 영상 하이라이트 분석 진행중입니다...**\n\n협회 공식 박스스코어(득점·리바운드·어시스트 등)는 상단에서 바로 확인하실 수 있으며, 영상 타임라인 매칭이 완료되면 각 기록 클릭 시 유튜브 3초 전 장면으로 자동 이동합니다.")
            elif not shown_events:
                if active_tl_filter != "전체":
                    st.info(f"선택하신 **`{active_tl_filter}`** 항목에 해당하는 영상 타임라인 기록이 없습니다.")
                else:
                    st.info("이 선수는 해당 경기에 출전했으나 등록된 타임라인 이벤트가 없습니다.")
            for ev in shown_events:
                c1, c2, c3, c4 = st.columns([1.8, 0.9, 1.0, 0.95])
                with c1:
                    pts_txt = f" (+{ev['points']}점)" if ev["points"] > 0 else ""
                    st.markdown(
                        f"**[{db.format_mmss(ev['timestamp_sec'])}] {ev['event_type']}{pts_txt}**  \n"
                        f"<small>{ev['tournament']} · {ev['memo']} ({ev['source']})</small>",
                        unsafe_allow_html=True,
                    )
                    for fb in fb_map.get(ev["id"], []):
                        st.markdown(
                            f"<div class='hs-feedback'>"
                            f"<b>{html_lib.escape(fb['tag'])} · {html_lib.escape(fb['coach_name'])}</b>: {html_lib.escape(fb['comment'])}"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                with c2:
                    if st.button("보기", key=f"{key_prefix}_play_{ev['id']}", use_container_width=True):
                        picked_v = db.pick_best_video_for_event(
                            ev["game_id"],
                            ev["team_name"],
                            ev.get("memo", ""),
                            ev["youtube_id"],
                            ev["timestamp_sec"],
                        )
                        st.session_state.active_yt_id = picked_v["youtube_id"]
                        st.session_state.active_start_sec = picked_v["timestamp_sec"]
                        st.session_state.active_angle_label = picked_v["camera_angle"]
                        st.session_state.active_angle_reason = picked_v["reason"]
                        st.session_state.active_game_id_for_vid = ev["game_id"]
                        st.session_state.active_autoplay = True
                        st.rerun()
                with c3:
                    with st.popover("코치", use_container_width=True):
                        st.markdown(f"**[{db.format_mmss(ev['timestamp_sec'])}] 감독·코치 피드백**")
                        fb_tag = st.selectbox(
                            "태그",
                            ["👍 굿플레이", "🎯 슛교정", "⚠️ 수비보완", "🧠 전술·패스"],
                            key=f"{key_prefix}_fbtag_{ev['id']}",
                        )
                        fb_coach = st.text_input("작성자", value="감독", key=f"{key_prefix}_fbcoach_{ev['id']}")
                        fb_txt = st.text_input("피드백 메모", placeholder="예: 왼손 더 올리고 리바운드!", key=f"{key_prefix}_fbtxt_{ev['id']}")
                        if st.button("피드백 저장", type="primary", use_container_width=True, key=f"{key_prefix}_fbsave_{ev['id']}"):
                            if fb_txt.strip():
                                db.add_coach_feedback(ev["id"], fb_txt, fb_tag, fb_coach)
                                st.success("피드백 저장됨!")
                                st.rerun()
                with c4:
                    with st.popover("수정", use_container_width=True):
                        new_no = st.text_input("올바른 등번호", value=ev["jersey_no"], key=f"{key_prefix}_fno_{ev['id']}")
                        reason = st.text_input("사유", placeholder="예: 10번입니다", key=f"{key_prefix}_frs_{ev['id']}")
                        if st.button("제안 등록", key=f"{key_prefix}_fbtn_{ev['id']}"):
                            if new_no.strip() and new_no.strip() != str(ev["jersey_no"]).strip():
                                db.submit_correction(ev["id"], new_no, reason)
                                st.success("수정 제안 등록 완료!")
                            else:
                                st.warning("기존 등번호와 다른 번호를 입력해 주세요.")

    with pt_shot:
        pro_features.render_shot_chart(
            all_player_events,
            player_row,
            key_prefix=key_prefix,
            default_game_id=game_id_filter,
        )

    with pt_reel:
        pro_features.render_highlight_reel_studio(events, player_row, key_prefix)

    with pt_draw:
        st.caption("💡 감독·코치님이 마우스나 터치(태블릿/폰)로 공격·수비 동선과 화살표를 바로 그려 설명하고 PNG로 저장할 수 있습니다.")
        pro_features.render_tactical_drawing_board(player_row)


def render_clickable_player_table(
    rows: list,
    key_prefix: str,
    on_select_state_key: str,
    game_id_filter: int = None,
    show_team_col: bool = False,
    use_avg: bool = False,
    show_rank_col: bool = False,
):
    """KBL 공식 박스스코어 수준(출전시간 제외)의 줄바꿈·잘림 없는 프로 HTML 선수 스탯 표를 렌더링한다."""
    if show_team_col:
        headers = [
            ("선수 (이름 클릭)", True),
            ("소속팀 (지역)", True),
            ("경기", False),
            ("평균득점" if use_avg else "득점", False),
            ("야투(FG%)", False),
            ("3점(%)", False),
            ("FT(%)", False),
            ("평균리바" if use_avg else "리바(공/수)", False),
            ("평균어시" if use_avg else "어시", False),
            ("평균스틸" if use_avg else "스틸", False),
            ("평균블록" if use_avg else "블록", False),
            ("평균턴오버" if use_avg else "턴오버", False),
            ("평균공헌도" if use_avg else "공헌도", False),
        ]
    else:
        headers = [
            ("선수 (이름 클릭)", True),
            ("득점", False),
            ("야투(FG%)", False),
            ("3점(%)", False),
            ("FT(%)", False),
            ("리바(공/수)", False),
            ("어시", False),
            ("스틸", False),
            ("블록", False),
            ("턴오버", False),
            ("공헌도", False),
        ]
    if show_rank_col:
        headers = [("순위", False)] + headers

    th_html = "".join(
        f"<th class='{'col-left' if is_left else ''}'>{h}</th>" for h, is_left in headers
    )

    tr_list = []
    for idx, r in enumerate(rows, start=1):
        pid = r["player_id"]
        jno = html_lib.escape(str(r["jersey_no"]))
        pname = html_lib.escape(str(r["name_display"]))
        if game_id_filter is not None:
            href = f"?open_pid={pid}&open_gid={game_id_filter}"
        else:
            href = f"?player_id={pid}"
        rank_td = f"<td>{idx}위</td>" if show_rank_col else ""
        name_cell = (
            f"{rank_td}"
            f"<td class='col-left'>"
            f"<a class='hs-p-link' href='{href}' target='_self'>"
            f"<span class='hs-p-no'>#{jno}</span><span>{pname}</span>"
            f"</a></td>"
        )
        if show_team_col:
            tname = html_lib.escape(str(r["team_name"]))
            treg = html_lib.escape(str(r["region_full"]))
            pts_val = f"{r['ppg']:.1f}" if use_avg else f"{r['total_pts']}"
            reb_val = f"{r['rpg']:.1f}" if use_avg else f"{r['reb']} ({r['oreb']}/{r['dreb']})"
            ast_val = f"{r['apg']:.1f}" if use_avg else f"{r['ast']}"
            stl_val = f"{r['spg']:.1f}" if use_avg else f"{r['stl']}"
            blk_val = f"{r['bpg']:.1f}" if use_avg else f"{r['blk']}"
            tov_val = f"{r['tpg']:.1f}" if use_avg else f"{r['tov']}"
            eff_val = f"{r['eff_pg']:.1f}" if use_avg else f"{r['eff']}"
            tds = (
                f"{name_cell}"
                f"<td class='col-left'><b>{tname}</b> <span class='hs-team-sub'>({treg})</span></td>"
                f"<td>{r['games_played']}</td>"
                f"<td class='hs-pts-cell'>{pts_val}</td>"
                f"<td>{r['fg_str']}</td>"
                f"<td>{r['fg3_str']}</td>"
                f"<td>{r['ft_str']}</td>"
                f"<td>{reb_val}</td>"
                f"<td>{ast_val}</td>"
                f"<td>{stl_val}</td>"
                f"<td>{blk_val}</td>"
                f"<td>{tov_val}</td>"
                f"<td class='hs-eff-cell'>{eff_val}</td>"
            )
        else:
            tds = (
                f"{name_cell}"
                f"<td class='hs-pts-cell'>{r['total_pts']}</td>"
                f"<td>{r['fg_str']}</td>"
                f"<td>{r['fg3_str']}</td>"
                f"<td>{r['ft_str']}</td>"
                f"<td>{r['reb']} ({r['oreb']}/{r['dreb']})</td>"
                f"<td>{r['ast']}</td>"
                f"<td>{r['stl']}</td>"
                f"<td>{r['blk']}</td>"
                f"<td>{r['tov']}</td>"
                f"<td class='hs-eff-cell'>{r['eff']}</td>"
            )
        tr_list.append(f"<tr>{tds}</tr>")

    tbl_html = (
        f"<div class='hs-box-wrap'>"
        f"<table class='hs-box-tbl'>"
        f"<thead><tr>{th_html}</tr></thead>"
        f"<tbody>{''.join(tr_list)}</tbody>"
        f"</table></div>"
    )
    st.markdown(tbl_html, unsafe_allow_html=True)


# 세션 상태 초기화
for k, v in [
    ("active_yt_id", "eokd20cDUKE"),
    ("active_start_sec", 1205),
    ("active_autoplay", False),
    ("nav_tournament", None),
    ("nav_game_id", None),
    ("nav_player_id", None),
    ("search_selected_player_id", None),
    ("cal_year", None),
    ("cal_month", None),
    ("cal_selected_date", None),
    ("is_admin", False),
    ("last_shared_pid", None),
]:
    if k not in st.session_state:
        st.session_state[k] = v


def _get_admin_pin() -> str:
    """관리자 PIN을 st.secrets 또는 환경변수에서 읽고, 없으면 기본값(2026)을 반환한다."""
    try:
        if "ADMIN_PIN" in st.secrets:
            return str(st.secrets["ADMIN_PIN"]).strip()
    except Exception:
        pass
    return os.environ.get("HOOPSTAT_ADMIN_PIN", "2026").strip()

# 박스스코어 HTML 테이블에서 선수 이름 클릭 시(?open_pid=...&open_gid=...) 즉시 해당 경기 선수 상세로 이동
_open_pid = st.query_params.get("open_pid")
_open_gid = st.query_params.get("open_gid")
if _open_pid and str(_open_pid).isdigit() and _open_gid and str(_open_gid).isdigit():
    _pid_int = int(_open_pid)
    _gid_int = int(_open_gid)
    _g_match = next((g for g in db.get_all_games() if g["id"] == _gid_int), None)
    if _g_match:
        st.session_state.nav_tournament = _g_match["tournament"]
        st.session_state.nav_game_id = _gid_int
        st.session_state.nav_player_id = _pid_int
        _p_evs = [e for e in db.get_player_events(_pid_int) if e["game_id"] == _gid_int]
        if _p_evs:
            st.session_state.active_yt_id = _p_evs[0]["youtube_id"]
            st.session_state.active_start_sec = _p_evs[0]["timestamp_sec"]
            st.session_state.active_autoplay = False
    st.query_params.clear()
    st.rerun()

# 상단 프로 스포츠 히어로 헤더 (실시간 DB 통계 연동)
_hero_tours = db.get_tournaments_summary()
_hero_games = db.get_all_games()
_hero_players = db.get_player_stats_summary(include_unknown=False)
_hero_events_cnt = sum(t["event_count"] for t in _hero_tours)

st.markdown(
    f"""
    <div class="hs-hero">
        <div>
            <h1 class="hs-brand-title">HoopStat</h1>
            <div class="hs-hero-sub">국내 농구 경기 결과 · 선수 기록 · 영상 하이라이트</div>
        </div>
        <div class="hs-kpi-wrap">
            <div class="hs-kpi-box"><div class="hs-kpi-num">{len(_hero_tours)}</div><div class="hs-kpi-lbl">등록 대회</div></div>
            <div class="hs-kpi-box"><div class="hs-kpi-num">{len(_hero_games)}</div><div class="hs-kpi-lbl">전체 경기</div></div>
            <div class="hs-kpi-box"><div class="hs-kpi-num">{len(_hero_players)}</div><div class="hs-kpi-lbl">등록 선수</div></div>
            <div class="hs-kpi-box"><div class="hs-kpi-num">{_hero_events_cnt:,}</div><div class="hs-kpi-lbl">AI 분석 장면</div></div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# 공유 링크(?player_id=XX)로 직접 접속한 경우 해당 선수 카드 최상단 즉시 표시 + 해당 선수의 첫 영상 자동 연결
qp_pid = st.query_params.get("player_id")
if qp_pid and str(qp_pid).isdigit():
    qp_pid_int = int(qp_pid)
    all_p_qp = db.get_player_stats_summary(include_unknown=True)
    shared_p = next((p for p in all_p_qp if p["player_id"] == qp_pid_int), None)
    if shared_p:
        if st.session_state.last_shared_pid != qp_pid_int:
            st.session_state.last_shared_pid = qp_pid_int
            _sp_evs = [e for e in db.get_player_events(qp_pid_int) if e["timestamp_sec"] > 0]
            if _sp_evs:
                st.session_state.active_yt_id = _sp_evs[0]["youtube_id"]
                st.session_state.active_start_sec = _sp_evs[0]["timestamp_sec"]
                st.session_state.active_autoplay = False
        with st.container(border=True):
            qc1, qc2 = st.columns([3.6, 1.0])
            qc1.success(f"🔗 공유된 선수 프로필을 보고 있습니다 — **{shared_p['team_name']} #{shared_p['jersey_no']} {shared_p['name_display']}**")
            if qc2.button("공유 화면 닫기", key="close_shared_qp", use_container_width=True):
                st.session_state.last_shared_pid = None
                st.query_params.clear()
                st.rerun()
            render_player_detail(shared_p, key_prefix="shared_qp")

if st.session_state.is_admin:
    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "대회 · 경기 일정",
            "순위 · 선수 검색",
            "전국 팀 지도",
            "영상 · 기록지 등록",
            "수정 제안 & 이름 관리 (관리자)",
        ]
    )
else:
    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "대회 · 경기 일정",
            "순위 · 선수 검색",
            "전국 팀 지도",
            "영상 · 기록지 등록",
        ]
    )
    tab5 = None

# ==============================================================================
# 탭 1: 대회 목록 → 경기 일정 → 경기 박스스코어 → 선수 개인 타임라인 (3단계 UX)
# ==============================================================================
with tab1:
    tournaments = db.get_tournaments_summary()

    # STEP 4: 특정 경기 내 선택된 선수 상세
    if st.session_state.nav_tournament and st.session_state.nav_game_id and st.session_state.nav_player_id:
        game_info, game_players = db.get_game_player_stats(st.session_state.nav_game_id, include_unknown=True)
        st.caption(
            f"🏆 대회 목록  ›  **{st.session_state.nav_tournament}**  ›  "
            f"**{game_info['team_a']} vs {game_info['team_b']}**  ›  선수 상세"
        )
        bc1, bc2, bc3 = st.columns([1.2, 1.2, 2.2])
        with bc1:
            if st.button("경기 박스스코어로", type="primary", use_container_width=True, key="back_to_box"):
                st.session_state.nav_player_id = None
                st.rerun()
        with bc2:
            if st.button("경기 일정으로", use_container_width=True, key="back_to_sched_from_p"):
                st.session_state.nav_player_id = None
                st.session_state.nav_game_id = None
                st.rerun()
        with bc3:
            selectable = [p for p in game_players if p["jersey_no"] not in ("미상", "벤치")]
            labels = [f"{p['team_name']} #{p['jersey_no']} {p['name_display']} ({p['total_pts']}점)" for p in selectable]
            cur_idx = next((i for i, p in enumerate(selectable) if p["player_id"] == st.session_state.nav_player_id), 0)
            picked = st.selectbox("이 경기 다른 선수 보기", labels, index=cur_idx, label_visibility="collapsed", key="box_p_switch")
            picked_p = selectable[labels.index(picked)]
            if picked_p["player_id"] != st.session_state.nav_player_id:
                st.session_state.nav_player_id = picked_p["player_id"]
                evs = [e for e in db.get_player_events(picked_p["player_id"]) if e["game_id"] == st.session_state.nav_game_id]
                if evs:
                    st.session_state.active_yt_id = evs[0]["youtube_id"]
                    st.session_state.active_start_sec = evs[0]["timestamp_sec"]
                    st.session_state.active_autoplay = False
                st.rerun()

        st.divider()
        target = next((p for p in game_players if p["player_id"] == st.session_state.nav_player_id), None)
        if target:
            render_player_detail(target, key_prefix="t1_nav", game_id_filter=st.session_state.nav_game_id)

    # STEP 3: 특정 경기 박스스코어 + 전체 타임라인
    elif st.session_state.nav_tournament and st.session_state.nav_game_id:
        game_info, all_game_players = db.get_game_player_stats(st.session_state.nav_game_id, include_unknown=True)
        score_a = sum(p["total_pts"] for p in all_game_players if p["team_name"] == game_info["team_a"])
        score_b = sum(p["total_pts"] for p in all_game_players if p["team_name"] == game_info["team_b"])
        if score_a == 0 and score_b == 0 and game_info.get("score_a_official") is not None:
            score_a = int(game_info["score_a_official"])
            score_b = int(game_info["score_b_official"])
        is_analyzing = (game_info.get("analysis_status") == "분석중")

        st.caption(
            f"🏆 대회 목록  ›  **{st.session_state.nav_tournament}**  ›  "
            f"**{game_info['team_a']} vs {game_info['team_b']}**"
        )
        n1, n2, n3 = st.columns([1.2, 1.2, 2.6])
        with n1:
            if st.button("경기 일정으로", type="primary", use_container_width=True, key="back_to_sched"):
                st.session_state.nav_game_id = None
                st.rerun()
        with n2:
            if st.button("대회 목록으로", use_container_width=True, key="back_to_tour_from_box"):
                st.session_state.nav_game_id = None
                st.session_state.nav_tournament = None
                st.rerun()

        # 경기 목록과 같은 점수판으로 상세 기록의 머리말을 구성합니다.
        winner = game_info["team_a"] if score_a > score_b else game_info["team_b"] if score_b > score_a else None
        win_txt = f"{winner} 승" if winner else "무승부"
        status = "영상 분석 중" if is_analyzing else "영상 분석 완료"
        status_class = "hs-pill-wait" if is_analyzing else ""
        meta = " · ".join(str(game_info[key]) for key in (
            "game_date", "tournament", "category", "round_label", "host_region"
        ) if game_info.get(key))
        rows = _scoreboard_rows(game_info["team_a"], score_a, game_info["team_b"], score_b, winner)
        st.markdown(
            f"""
            <div class="hs-score-card hs-box-score">
                <div class="hs-meta-line">
                    <strong>{html_lib.escape(meta)}</strong>
                    <span class="hs-pill {status_class}">{status}</span>
                </div>
                <div class="hs-matchup">{rows}</div>
                <div class="hs-card-note">{html_lib.escape(win_txt)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if is_analyzing:
            st.warning(
                "**AI 영상 하이라이트 분석 진행중입니다...**  \n"
                "협회 공식 기록지(kba-il.kr)에서 수집된 경기 결과·박스스코어 스탯은 아래에서 바로 조회하실 수 있으며, "
                "영상 분석이 완료되면 각 기록 클릭 시 유튜브 해당 장면 바로보기 기능이 활성화됩니다."
            )

        # 첨부된 공식 기록지(사진/PDF/엑셀) 또는 메모가 있는 경우 바로 확인
        _ss_path = (game_info.get("scoresheet_path") or "").strip()
        _ss_memo = (game_info.get("scoresheet_memo") or "").strip()
        if _ss_path or _ss_memo:
            with st.expander("📋 첨부된 공식 기록지 보기", expanded=False):
                if _ss_memo:
                    st.markdown(f"**기록지 메모:** {_ss_memo}")
                if _ss_path and os.path.exists(_ss_path):
                    ext = os.path.splitext(_ss_path)[1].lower()
                    with open(_ss_path, "rb") as _sf:
                        _ss_bytes = _sf.read()
                    if ext in (".png", ".jpg", ".jpeg", ".webp"):
                        st.image(_ss_bytes, caption=os.path.basename(_ss_path), use_container_width=True)
                    st.download_button(
                        "📥 첨부 기록지 파일 다운로드",
                        data=_ss_bytes,
                        file_name=os.path.basename(_ss_path),
                        key=f"dl_ss_{game_info['id']}",
                    )

        sc1, sc2 = st.columns([1.2, 1.5])
        with sc1:
            box_sort = st.selectbox("정렬 기준", ["득점순", "공헌도(EFF)순", "야투율순", "등번호순", "리바운드순", "어시스트순", "스틸순", "블록순", "3점슛순"], key="box_sort")
        with sc2:
            st.write("")
            box_inc_unk = st.checkbox("미식별(#미상) 기록 포함", value=False, key="box_inc_unk")

        _, filtered_gp = db.get_game_player_stats(st.session_state.nav_game_id, include_unknown=box_inc_unk, sort_by=box_sort)
        st.info("💡 아래에서 **선수 이름 버튼**을 누르면 해당 선수의 **개인 타임라인과 유튜브 장면**이 바로 열립니다.")

        for tname, tscore in [(game_info["team_b"], score_b), (game_info["team_a"], score_a)] if score_b > score_a else [(game_info["team_a"], score_a), (game_info["team_b"], score_b)]:
            t_rows = [p for p in filtered_gp if p["team_name"] == tname]
            if not t_rows:
                continue
            st.markdown(f"#### {tname} `{t_rows[0]['region_full']}` — **총 {tscore}점** *(출전 {len(t_rows)}명)*")
            render_clickable_player_table(
                t_rows,
                key_prefix=f"box_{game_info['id']}_{tname}",
                on_select_state_key="nav_player_id",
                game_id_filter=game_info["id"],
            )
            st.write("")

        with st.expander("🎬 이 경기 전체 타임라인 & 유튜브 영상 바로 보기", expanded=False):
            g_events = db.get_game_events(game_info["id"])
            gl, gr = st.columns([1.15, 1.25])
            with gl:
                st.markdown(f"**전체 기록 ({len(g_events)}건)**")
                for ev in g_events:
                    ec1, ec2 = st.columns([3.0, 1.0])
                    with ec1:
                        lbl = db.format_player_label(ev["team_name"], ev["jersey_no"], ev["real_name"], ev["is_name_public"])
                        pts_txt = f" (+{ev['points']}점)" if ev["points"] > 0 else ""
                        st.markdown(
                            f"**[{db.format_mmss(ev['timestamp_sec'])}]** `{ev['team_name']}` {lbl} — **{ev['event_type']}{pts_txt}**  \n"
                            f"<small>{ev['memo']}</small>",
                            unsafe_allow_html=True,
                        )
                    with ec2:
                        if st.button("보기", key=f"gfull_play_{ev['id']}", use_container_width=True):
                            st.session_state.active_yt_id = game_info["youtube_id"]
                            st.session_state.active_start_sec = ev["timestamp_sec"]
                            st.session_state.active_autoplay = True
            with gr:
                render_youtube_player(
                    game_info["youtube_id"],
                    st.session_state.active_start_sec if st.session_state.active_yt_id == game_info["youtube_id"] else 1205,
                    st.session_state.active_autoplay,
                )

    # STEP 2: 선택된 대회의 경기 일정/결과 리스트
    elif st.session_state.nav_tournament:
        st.caption(f"🏆 대회 목록  ›  **{st.session_state.nav_tournament}**")
        if st.button("전체 대회 목록으로", type="primary", key="back_to_tournaments"):
            st.session_state.nav_tournament = None
            st.rerun()

        st.markdown(f"### {st.session_state.nav_tournament} — 경기 일정 · 결과")
        g_list = db.get_games_by_tournament(st.session_state.nav_tournament)
        if not g_list:
            st.info("이 대회에 등록된 경기가 없습니다.")
        else:
            cats_in_t = ["전체"] + db.sort_categories({g["category"] for g in g_list})
            sel_cat = st.radio("종별 필터", cats_in_t, horizontal=True, key="sched_cat_filter")
            for g in g_list:
                if sel_cat != "전체" and g["category"] != sel_cat:
                    continue
                with st.container(border=True):
                    c1, c2, c3 = st.columns([2.8, 1.4, 1.3])
                    with c1:
                        render_game_card(g)
                    with c2:
                        st.write("")
                        st.link_button("유튜브 원본", g["youtube_url"], use_container_width=True)
                    with c3:
                        st.write("")
                        if st.button("선수 전적 보기 →", key=f"open_game_{g['id']}", type="primary", use_container_width=True):
                            st.session_state.nav_game_id = g["id"]
                            st.session_state.nav_player_id = None
                            st.session_state.active_yt_id = g["youtube_id"]
                            st.session_state.active_autoplay = False
                            st.rerun()

    # STEP 1: 경기 달력 + 통합 필터 + 최근 10경기 + 대회 목록 (기본 첫 화면)
    else:
        st.markdown("### 경기 달력 · 대회 목록")
        st.caption("달력에서 날짜를 누르면 해당 날짜의 경기를 바로 조회할 수 있으며, 지역·종별·팀명·선수명으로 필터링할 수 있습니다.")

        # 종목 구분 (5대5 / 3x3 분리)
        f_format = st.radio(
            "종목 구분",
            ["전체", "5대5 농구", "3x3 농구"],
            horizontal=True,
            key="cal_filter_format",
            label_visibility="collapsed",
        )

        # 상단 통합 필터 (지역 / 종별 / 팀명·선수명·대회명)
        all_teams_t1 = db.get_all_teams()
        all_games_raw = db.get_all_games()
        host_sidos = {
            (g.get("host_region") or "").split()[0]
            for g in all_games_raw
            if (g.get("host_region") or "").strip()
        }
        sido_opts_t1 = ["전체"] + sorted(list({t["region_sido"] for t in all_teams_t1} | host_sidos))
        if f_format == "3x3 농구":
            cat_opts_t1 = ["3x3"]
        elif f_format == "5대5 농구":
            cat_opts_t1 = ["전체"] + [c for c in db.sort_categories({g["category"] for g in all_games_raw}) if c != "3x3"]
        else:
            cat_opts_t1 = ["전체"] + db.sort_categories({g["category"] for g in all_games_raw})

        fc1, fc2, fc3 = st.columns([1.0, 1.0, 2.2])
        with fc1:
            f_sido = st.selectbox("📍 지역 (시·도)", sido_opts_t1, key="cal_filter_sido")
        with fc2:
            f_cat = st.selectbox("🏀 종별", cat_opts_t1, key="cal_filter_cat")
        with fc3:
            f_query = st.text_input(
                "팀명 · 선수명 · 대회명 검색",
                placeholder="예: 양주 삼성, 에디 다니엘, 양종윤, 고려대, 제천",
                key="cal_filter_query",
            )

        filtered_games = db.get_filtered_games(sido=f_sido, category=f_cat, query=f_query)
        if f_format == "5대5 농구":
            filtered_games = [g for g in filtered_games if g["category"] != "3x3"]
        elif f_format == "3x3 농구":
            filtered_games = [g for g in filtered_games if g["category"] == "3x3"]

        # 날짜별 경기 매핑 (필터 결과 기준)
        games_by_date = {}
        months_with_games = {}
        for g in filtered_games:
            dstr = g["game_date"]
            games_by_date.setdefault(dstr, []).append(g)
            ym = dstr[:7]
            months_with_games[ym] = months_with_games.get(ym, 0) + 1

        # 기본 연/월 초기화 (가장 최근 경기가 있는 월 기준)
        if st.session_state.cal_year is None or st.session_state.cal_month is None:
            if filtered_games:
                latest_d = filtered_games[0]["game_date"]
                st.session_state.cal_year = int(latest_d[:4])
                st.session_state.cal_month = int(latest_d[5:7])
            else:
                today = date.today()
                st.session_state.cal_year = today.year
                st.session_state.cal_month = today.month

        cur_y = st.session_state.cal_year
        cur_m = st.session_state.cal_month
        cur_ym = f"{cur_y:04d}-{cur_m:02d}"

        # 최근 경기 날짜를 한 줄에 배치하고 좁은 화면에서는 가로로 스크롤합니다.
        avail_dates = sorted(games_by_date.keys(), reverse=True)[:7]
        strip_cols = st.columns(len(avail_dates) + 1)
        with strip_cols[0]:
            st.markdown('<span class="hs-date-strip-marker" hidden></span>', unsafe_allow_html=True)
            is_all_act = st.session_state.cal_selected_date is None
            if st.button(
                f"최근 {min(10, len(filtered_games))}경기",
                key="strip_all_recent",
                type="primary" if is_all_act else "secondary",
                use_container_width=True,
            ):
                st.session_state.cal_selected_date = None
                st.rerun()
        for idx_d, d_str in enumerate(avail_dates, start=1):
            cnt = len(games_by_date[d_str])
            is_sel_d = (st.session_state.cal_selected_date == d_str)
            short_lbl = f"{d_str[5:7]}/{d_str[8:10]} ({cnt})"
            with strip_cols[idx_d]:
                if st.button(
                    short_lbl,
                    key=f"strip_d_{d_str}",
                    type="primary" if is_sel_d else "secondary",
                    use_container_width=True,
                ):
                    st.session_state.cal_selected_date = None if is_sel_d else d_str
                    st.rerun()

        # 전체 월간 달력은 필요할 때만 깔끔하게 펼쳐보기
        with st.expander(f"월간 달력 ({cur_y}년 {cur_m}월 · 필터 총 {len(filtered_games)}경기)", expanded=False):
            nav1, nav2, nav3, nav4 = st.columns([0.9, 1.9, 0.9, 1.5])
            with nav1:
                if st.button("이전 달", key="cal_prev_m", use_container_width=True):
                    if cur_m == 1:
                        st.session_state.cal_year = cur_y - 1
                        st.session_state.cal_month = 12
                    else:
                        st.session_state.cal_month = cur_m - 1
                    st.rerun()
            with nav2:
                sorted_yms = sorted(set(list(months_with_games.keys()) + [cur_ym]), reverse=True)
                ym_labels = [
                    f"{ym[:4]}년 {int(ym[5:7])}월 ({months_with_games[ym]}경기)"
                    if ym in months_with_games
                    else f"{ym[:4]}년 {int(ym[5:7])}월 (경기 없음)"
                    for ym in sorted_yms
                ]
                sel_ym_idx = sorted_yms.index(cur_ym)
                picked_ym_lbl = st.selectbox(
                    "월 선택",
                    ym_labels,
                    index=sel_ym_idx,
                    label_visibility="collapsed",
                    key="cal_ym_picker",
                )
                picked_ym = sorted_yms[ym_labels.index(picked_ym_lbl)]
                if picked_ym != cur_ym:
                    st.session_state.cal_year = int(picked_ym[:4])
                    st.session_state.cal_month = int(picked_ym[5:7])
                    st.rerun()
            with nav3:
                if st.button("다음 달", key="cal_next_m", use_container_width=True):
                    if cur_m == 12:
                        st.session_state.cal_year = cur_y + 1
                        st.session_state.cal_month = 1
                    else:
                        st.session_state.cal_month = cur_m + 1
                    st.rerun()
            with nav4:
                if st.session_state.cal_selected_date:
                    if st.button("선택 해제", key="cal_clear_date", use_container_width=True):
                        st.session_state.cal_selected_date = None
                        st.rerun()
                else:
                    st.markdown(
                        f"<div style='text-align:right; padding-top:6px; font-size:12.5px; color:var(--hs-muted);'>"
                        f"괄호 안 숫자는 경기 수</div>",
                        unsafe_allow_html=True,
                    )

            dow_cols = st.columns(7)
            dow_cols[0].markdown('<span class="hs-calendar-marker" hidden></span>', unsafe_allow_html=True)
            for idx_d, dow in enumerate(["일", "월", "화", "수", "목", "금", "토"]):
                dow_cols[idx_d].markdown(
                    f"<div style='text-align:center; font-weight:700; color:var(--hs-muted); font-size:13px; margin-bottom:4px;'>{dow}</div>",
                    unsafe_allow_html=True,
                )

            cal_matrix = calendar.Calendar(firstweekday=6).monthdayscalendar(cur_y, cur_m)
            for w_idx, week in enumerate(cal_matrix):
                w_cols = st.columns(7)
                w_cols[0].markdown('<span class="hs-calendar-marker" hidden></span>', unsafe_allow_html=True)
                for d_idx, day_num in enumerate(week):
                    if day_num == 0:
                        w_cols[d_idx].write("")
                        continue
                    d_str = f"{cur_y:04d}-{cur_m:02d}-{day_num:02d}"
                    cnt = len(games_by_date.get(d_str, []))
                    is_sel = (st.session_state.cal_selected_date == d_str)
                    btn_txt = f"{day_num} ({cnt})" if cnt else str(day_num)
                    btn_type = "primary" if is_sel else "secondary"
                    if w_cols[d_idx].button(btn_txt, key=f"cal_d_{d_str}", type=btn_type, use_container_width=True):
                        if is_sel:
                            st.session_state.cal_selected_date = None
                        else:
                            st.session_state.cal_selected_date = d_str
                        st.rerun()

        st.write("")

        # 하단 경기 리스트 (달력 날짜 선택 시 해당 날짜 경기 / 선택 전에는 최근 10경기)
        if st.session_state.cal_selected_date:
            sel_d = st.session_state.cal_selected_date
            display_games = games_by_date.get(sel_d, [])
            lh1, lh2 = st.columns([3.2, 1.3])
            with lh1:
                st.markdown(f"### {sel_d} 경기 목록 ({len(display_games)}경기)")
            with lh2:
                if st.button("최근 10경기로 돌아가기", key="cal_back_recent", use_container_width=True):
                    st.session_state.cal_selected_date = None
                    st.rerun()
            if not display_games:
                st.info(f"**{sel_d}**에는 현재 필터 조건에 맞는 경기가 없습니다.")
        else:
            display_games = filtered_games[:10]
            st.markdown(f"### 최근 경기 (최근 {len(display_games)}경기 / 필터 총 {len(filtered_games)}경기)")
            if not display_games:
                st.warning("현재 필터 조건(지역·종별·검색어)에 해당하는 경기가 없습니다.")

        for g in display_games:
            c1, c2, c3 = st.columns([3.4, 0.95, 1.05], vertical_alignment="center")
            with c1:
                render_game_card(g)
            with c2:
                st.link_button("경기 영상", g["youtube_url"], use_container_width=True)
            with c3:
                if st.button("박스스코어 ›", key=f"cal_open_game_{g['id']}", type="primary", use_container_width=True):
                    st.session_state.nav_tournament = g["tournament"]
                    st.session_state.nav_game_id = g["id"]
                    st.session_state.nav_player_id = None
                    st.session_state.active_yt_id = g["youtube_id"]
                    st.session_state.active_autoplay = False
                    st.rerun()

        st.divider()
        # 대회별 모아보기 (전체 대진표/일정 진입용)
        st.markdown("### 대회별 모아보기")
        if not tournaments:
            st.warning("등록된 대회가 없습니다.")
        else:
            matched_t_names = {g["tournament"] for g in filtered_games}
            shown_t = 0
            for t in tournaments:
                if (f_sido != "전체" or f_cat != "전체" or f_query.strip()) and t["tournament"] not in matched_t_names:
                    continue
                shown_t += 1
                tc1, tc2 = st.columns([3.7, 1.15], vertical_alignment="center")
                with tc1:
                    date_lbl = t["start_date"] if t["start_date"] == t["end_date"] else f"{t['start_date']} ~ {t['end_date']}"
                    badges = " ".join(category_badge(cat) for cat in db.sort_categories(t["categories"]))
                    st.markdown(
                        f"""
                        <div class="hs-tournament-card">
                            <div class="hs-tournament-title">{html_lib.escape(t['tournament'])}</div>
                            <div class="hs-meta-line">{badges}</div>
                            <div class="hs-card-note">{html_lib.escape(date_lbl)} · {html_lib.escape(t['host_region'])}
                                · <strong>{t['game_count']}경기</strong> · {t['team_count']}팀</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with tc2:
                    if st.button("대회 일정 ›", key=f"open_tour_{t['tournament']}", type="primary", use_container_width=True):
                        st.session_state.nav_tournament = t["tournament"]
                        st.session_state.nav_game_id = None
                        st.session_state.nav_player_id = None
                        st.rerun()
            if shown_t == 0:
                st.info("현재 필터 조건에 해당하는 대회가 없습니다.")


# ==============================================================================
# 탭 2: 순위 (평균/합산 전환 + 최소 출전 경기 + 전국→시·도→시·군·구 3단계 + KBA i-리그 공식 기록 비교)
# ==============================================================================
with tab2:
    all_teams_meta = db.get_all_teams()
    all_games_meta_t2 = db.get_all_games()
    cat_options = ["전체"] + db.sort_categories({t["category"] for t in all_teams_meta} | {g["category"] for g in all_games_meta_t2})
    sido_options = ["전체"] + sorted(list({t["region_sido"] for t in all_teams_meta}))

    sub_p, sub_t, sub_cmp, sub_r, sub_off = st.tabs(
        [
            "선수별 순위 · 검색",
            "팀별 순위",
            "팀 · 선수 비교 (레이더)",
            "지역별 순위 (전국·시도·시군구)",
            "KBA i-리그 공식 기록 비교",
        ]
    )

    # 2-a. 선수별 순위 (평균 vs 합산 + 최소 경기 + 3단계 지역 드릴다운)
    with sub_p:
        m_col1, m_col2, m_col3 = st.columns([1.3, 1.2, 1.5])
        with m_col1:
            rank_mode = st.radio("순위 집계 기준", ["평균", "합산"], horizontal=True, key="p_rank_mode",
                                 help="평균(경기당)이 공정한 실력 순위 기본값입니다. 합산은 누적 다득점왕 확인용입니다.")
        with m_col2:
            min_games_lbl = st.selectbox("최소 출전 경기 수", ["전체 (1경기 이상)", "2경기 이상", "3경기 이상", "5경기 이상"], key="p_min_games")
            min_games_map = {"전체 (1경기 이상)": 1, "2경기 이상": 2, "3경기 이상": 3, "5경기 이상": 5}
            min_games_val = min_games_map[min_games_lbl]
        with m_col3:
            quick_find_p = st.text_input("🔎 내 선수 / 내 팀 바로 찾기", placeholder="이름·등번호·팀명 입력", key="p_quick_find")

        season_options = db.get_available_seasons()
        rf0, rf1, rf2, rf3, rf4 = st.columns([0.85, 1.15, 1.0, 1.0, 1.0])
        with rf0:
            rank_season = st.selectbox("🗓️ 시즌 (연도)", season_options, key="rank_season_sel",
                                       help="매년 U10→U11로 학년이 바뀌므로 시즌별로 끊어서 공정하게 순위를 비교합니다.")
        with rf1:
            rank_stat = st.selectbox(
                "스탯 랭킹 기준",
                ["득점순", "공헌도(EFF)순", "야투율순", "3점슛순", "리바운드순", "어시스트순", "스틸순", "블록순", "파울유도순"],
                key="rank_stat_sel",
            )
        with rf2:
            rank_cat = st.selectbox("종별 (연령대)", cat_options, key="rank_cat_sel")
        with rf3:
            rank_sido = st.selectbox("1단계 지역 (시·도)", sido_options, key="rank_sido_sel")
        with rf4:
            if rank_sido == "전체":
                sigungu_opts = ["전체"]
            else:
                sigungu_opts = ["전체"] + sorted(list({t["region_sigungu"] for t in all_teams_meta if t["region_sido"] == rank_sido}))
            rank_sigungu = st.selectbox("2단계 지역 (시·군·구)", sigungu_opts, key="rank_sigungu_sel")

        ranked_players = db.get_player_stats_summary(
            category_filter=rank_cat,
            sido_filter=rank_sido,
            sigungu_filter=rank_sigungu,
            search_text=quick_find_p,
            include_unknown=False,
            sort_by=rank_stat,
            rank_mode=rank_mode,
            min_games=min_games_val,
            season_filter=rank_season,
        )

        if not ranked_players:
            st.info("선택한 조건(최소 경기 수·지역·종별)에 맞는 선수가 없습니다.")
        else:
            st.caption(
                f"💡 **선수 이름을 클릭**하면 개인 상세 스탯·성장 이력·스탯 공유·유튜브 하이라이트가 바로 열립니다. "
                f"(현재 **{rank_mode} 기준** 상위 {min(50, len(ranked_players))}명 / 총 {len(ranked_players)}명)"
            )
            render_clickable_player_table(
                ranked_players[:50],
                key_prefix="rank_p_tbl",
                on_select_state_key="search_selected_player_id",
                show_team_col=True,
                use_avg=(rank_mode == "평균"),
                show_rank_col=True,
            )

    # 2-b. 팀별 순위 (3단계 지역 드릴다운)
    with sub_t:
        tf1, tf2, tf3, tf4 = st.columns(4)
        with tf1:
            t_cat = st.selectbox("종별 (연령대)", cat_options, key="team_rank_cat")
        with tf2:
            t_sido = st.selectbox("시·도", sido_options, key="team_rank_sido")
        with tf3:
            t_sig_opts = ["전체"] if t_sido == "전체" else ["전체"] + sorted(list({t["region_sigungu"] for t in all_teams_meta if t["region_sido"] == t_sido}))
            t_sigungu = st.selectbox("시·군·구", t_sig_opts, key="team_rank_sigungu")
        with tf4:
            t_search = st.text_input("팀명 검색", placeholder="예: 양주, 부산", key="team_rank_search")

        team_rows = db.get_team_rankings(category_filter=t_cat, sido_filter=t_sido, sigungu_filter=t_sigungu)
        if t_search.strip():
            team_rows = [t for t in team_rows if t_search.strip().lower() in t["team_name"].lower()]

        if not team_rows:
            st.info("조건에 맞는 팀이 없습니다.")
        else:
            medals = {1: "🥇 1위", 2: "🥈 2위", 3: "🥉 3위"}

            def _build_team_df(rows_subset):
                return pd.DataFrame([
                    {
                        "순위": medals.get(idx, f"{idx}위"),
                        "팀명": t["team_name"],
                        "종별": t["category"],
                        "지역": t["region_full"],
                        "경기": t["games"],
                        "승": t["wins"],
                        "패": t["losses"],
                        "승률(%)": t["win_rate"],
                        "평균득점": t["avg_pts"],
                        "평균실점": t["avg_allowed"],
                        "평균득실차": t["pt_diff"],
                        "3점": t["fg3"],
                        "리바운드": t["reb"],
                        "어시스트": t["ast"],
                    }
                    for idx, t in enumerate(rows_subset, start=1)
                ])

            if t_cat == "전체" and not t_search.strip():
                st.caption("💡 종별 공정 비교를 위해 **종별 상위 5개 팀**을 먼저 보여주며, 6위 이하 팀은 **더보기**로 펼쳐볼 수 있습니다.")
                ordered_cats = db.sort_categories({t["category"] for t in team_rows})
                for cat_name in ordered_cats:
                    c_rows = [t for t in team_rows if t["category"] == cat_name]
                    if not c_rows:
                        continue
                    cat_badge = category_badge(cat_name)
                    st.markdown(
                        f"<div style='display:flex; align-items:center; gap:8px; margin:14px 0 6px 0;'>"
                        f"{cat_badge}"
                        f"<span style='font-size:13px; color:#64748B; font-weight:600;'>상위 {min(5, len(c_rows))}개 팀 (총 {len(c_rows)}팀)</span>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                    st.dataframe(_build_team_df(c_rows[:5]), use_container_width=True, hide_index=True)
                    if len(c_rows) > 5:
                        with st.expander(f"➕ {cat_name} 전체 팀 더보기 ({len(c_rows)}팀)", expanded=False):
                            st.dataframe(_build_team_df(c_rows), use_container_width=True, hide_index=True)
            else:
                st.dataframe(_build_team_df(team_rows), use_container_width=True, hide_index=True)

    # 2-b2. 팀 · 선수 최대 4개 동시 비교 (6각 레이더 차트)
    with sub_cmp:
        pro_features.render_radar_comparison(db)

    # 2-c. 지역별 순위 (시·도별 / 시·군·구별 전환 + 전국 확장 대응)
    with sub_r:
        st.caption("💡 전국 시·도(17개) 및 시·군·구(226개)로 확장되어도 2단계 드릴다운과 빠른 검색으로 내 지역 순위를 바로 찾을 수 있습니다.")
        rr1, rr2, rr3, rr4 = st.columns([1.2, 1.1, 1.1, 1.4])
        with rr1:
            reg_level = st.radio("집계 단위", ["시·군·구별", "시·도별"], horizontal=True, key="reg_level_sel")
        with rr2:
            r_cat = st.selectbox("종별", cat_options, key="reg_rank_cat")
        with rr3:
            r_sido = st.selectbox("시·도 필터", sido_options, key="reg_rank_sido")
        with rr4:
            r_find = st.text_input("🔎 내 지역 바로 찾기", placeholder="예: 양주시, 해운대구", key="reg_quick_find")

        reg_rows = db.get_region_rankings(category_filter=r_cat, sido_filter=r_sido, level=reg_level)
        if r_find.strip():
            reg_rows = [r for r in reg_rows if r_find.strip().lower() in r["region_full"].lower()]

        if not reg_rows:
            st.info("조건에 맞는 지역 데이터가 없습니다.")
        else:
            medals = {1: "🥇 1위", 2: "🥈 2위", 3: "🥉 3위"}
            r_data = []
            for idx, r in enumerate(reg_rows[:20], start=1):
                r_data.append({
                    "순위": medals.get(idx, f"{idx}위"),
                    "지역": r["region_full"],
                    "등록 팀 수": r["team_count"],
                    "총 경기": r["total_games"],
                    "지역 승률(%)": r["win_rate"],
                    "평균 득점": r["avg_pts"],
                    "지역 1위 팀": r["top_team"],
                    "지역 평균득점 MVP": r["region_mvp"],
                })
            st.dataframe(pd.DataFrame(r_data), use_container_width=True, hide_index=True)
            st.caption(f"※ 상위 TOP {min(20, len(reg_rows))} 지역 표시 (전체 {len(reg_rows)}개 지역)")

    # 2-d. KBA i-리그 공식 기록 직접 조회 & 비교 탭
    with sub_off:
        st.markdown("#### 대한민국농구협회 KBA i-리그 공식 기록 (직접 수집·연동)")
        st.caption("출처: 대한민국농구협회 디비전 통합정보 시스템 (kba-il.kr) · 협회 공식 사이트에서는 선수명 직접 검색이 안 되지만 HoopStat에서는 팀·선수별 공식 기록과 AI 영상 분석 기록을 나란히 비교할 수 있습니다.")

        official_records = db.get_official_records()
        official_teams = sorted({record["team_name"] for record in official_records})
        of1, of2 = st.columns([1.2, 1.8])
        with of1:
            off_team = st.selectbox("팀 필터", ["전체"] + official_teams, key="off_team_sel")
        with of2:
            off_q = st.text_input("선수명·리그명 검색", placeholder="선수명, 팀명 또는 리그명 입력", key="off_q_in")

        off_list = [record for record in official_records if off_team == "전체" or record["team_name"] == off_team]
        if off_q.strip():
            q = off_q.strip().lower()
            off_list = [o for o in off_list if q in f"{o['player_name']} {o['team_name']} {o['league_name']}".lower()]

        if not off_list:
            st.info("조건에 맞는 공식 기록이 없습니다.")
        else:
            # 공개 선수끼리 팀명(공백 제외)과 이름이 일치할 때 영상 기록을 연결한다.
            hoop_players = {}
            for p in _hero_players:
                if p["is_name_public"] and p["real_name"].strip():
                    match_key = ("".join(p["team_name"].split()), p["real_name"].strip())
                    hoop_players.setdefault(match_key, []).append(p)
            comp_rows = []
            for o in off_list:
                matches = hoop_players.get(("".join(o["team_name"].split()), o["player_name"].strip()), [])
                hp = matches[0] if len(matches) == 1 else next(
                    (p for p in matches if str(p["jersey_no"]) == str(o["jersey_no"])), None
                )
                video_scope = ", ".join(dict.fromkeys(
                    f"{event['tournament']} · {event['category']}"
                    for event in db.get_player_events(hp["player_id"])
                )) if hp else ""
                hoop_txt = (
                    f"{hp['total_pts']}점 · {hp['reb']}리바 · {hp['ast']}어시 · {hp['stl']}스틸"
                    if hp
                    else "미등록(영상 분석 전)"
                )
                comp_rows.append({
                    "팀": o["team_name"],
                    "등번호": f"#{o['jersey_no']}",
                    "선수명": o["player_name"],
                    "공식 리그명": o["league_name"],
                    "구분": o["stage"],
                    "공식 경기": o["games"],
                    "공식 득점(평균)": f"{o['pts']}점 ({o['ppg']})",
                    "공식 리바": o["reb"],
                    "공식 어시": o["ast"],
                    "공식 스틸": o["stl"],
                    "HoopStat 영상 분석 합계": hoop_txt,
                    "영상 기록 대회·종별": video_scope or "—",
                    "공식 비고": o["note"],
                })
            st.dataframe(pd.DataFrame(comp_rows), use_container_width=True, hide_index=True)


# ==============================================================================
# 탭 3: 전국 팀 지도
# ==============================================================================
with tab3:
    team_types = list(pro_features.TEAM_TYPE_COLORS)
    type_label_map = {
        "전체": "전체",
        "엘리트 학교": "학교운동부",
        "엘리트 클럽": "전문클럽",
        "유소년 클럽": "유소년클럽",
        "학교스포츠클럽": "학교스포츠클럽",
        "동호회": "동호회",
    }
    directory_teams = db.get_all_teams()
    regions = sorted({(team.get("region_sido") or "미지정").strip() for team in directory_teams})

    type_col, category_col, region_col, search_col = st.columns([1.2, 1.1, 1.0, 1.4], vertical_alignment="bottom")
    dir_type_lbl = type_col.selectbox("소속 유형", list(type_label_map.keys()), key="map_type")
    dir_type = type_label_map[dir_type_lbl]

    # 소속 유형에 맞춰 엘리트(초·중·고·대) / 클럽(U8~U15) 세부 선택지 자동 전환
    if dir_type == "학교운동부":
        cat_label = "종별"
        cat_choices = ["전체", "초등부", "중등부", "고등부", "대학부"]
    elif dir_type in ("전문클럽", "유소년클럽"):
        cat_label = "연령대"
        cat_choices = ["전체", "유소년 U8", "유소년 U9", "유소년 U10", "유소년 U11", "유소년 U12", "유소년 U15"]
    elif dir_type == "학교스포츠클럽":
        cat_label = "종별"
        cat_choices = ["전체", "유소년 U12", "유소년 U15", "학교스포츠클럽"]
    elif dir_type == "동호회":
        cat_label = "종별"
        cat_choices = ["전체", "동호회"]
    else:
        cat_label = "종별 · 연령"
        cat_choices = [
            "전체",
            "초등부", "중등부", "고등부", "대학부",
            "유소년 U8", "유소년 U9", "유소년 U10", "유소년 U11", "유소년 U12", "유소년 U15",
            "학교스포츠클럽", "동호회",
        ]

    dir_category = category_col.selectbox(cat_label, cat_choices, key="map_category")
    dir_sido = region_col.selectbox("지역", ["전체", *regions], key="map_region")
    dir_query = search_col.text_input("검색", placeholder="팀명 또는 지역 입력", key="map_query")

    dir_teams = db.get_teams_directory(dir_type, dir_sido, dir_category, dir_query)
    type_counts = {team_type: 0 for team_type in team_types}
    for team in dir_teams:
        team_type = team["team_type"]
        type_counts[team_type] = type_counts.get(team_type, 0) + 1
    count_line = " · ".join(
        f"{pro_features.TEAM_TYPE_LABELS.get(team_type, team_type)} {count}팀"
        for team_type, count in type_counts.items()
        if count > 0
    )
    st.caption(f"**검색 결과 {len(dir_teams)}팀**" + (f" · {count_line}" if count_line else ""))
    pro_features.render_teams_map(dir_teams)

    st.subheader("팀 디렉토리 & 전적 · 입단/진학 안내")
    if not dir_teams:
        st.info("검색 조건에 맞는 팀이 없습니다.")
    else:
        st.dataframe(
            pd.DataFrame([
                {
                    "팀명": team["team_name"],
                    "소속 유형": pro_features.TEAM_TYPE_LABELS.get(team["team_type"], team["team_type"]),
                    "종별": team["category"] or "—",
                    "성별": team["gender"],
                    "지역": team["region_full"],
                    "HoopStat 전적": team["record_str"],
                    "평균득점": team["avg_pts"] if team["games"] > 0 else None,
                    "진학 · 입단 안내": team["inquiry_info"],
                }
                for team in dir_teams
            ]),
            column_config={
                "평균득점": st.column_config.NumberColumn(format="%.1f점"),
                "진학 · 입단 안내": st.column_config.TextColumn(width="large"),
            },
            use_container_width=True,
            hide_index=True,
        )

    recorded_teams = [team["team_name"] for team in dir_teams if team["games"] > 0]
    if recorded_teams:
        selected_team = st.selectbox(
            "선택 팀 전적 바로보기", recorded_teams, index=None, placeholder="전적이 있는 팀 선택", key="map_record_team"
        )
        if selected_team:
            recent_games = [
                game for game in db.get_filtered_games(query=selected_team)
                if selected_team in (game["team_a"], game["team_b"])
                and (
                    game["event_count"] > 0
                    or (game["score_a_official"] is not None and game["score_b_official"] is not None)
                )
            ][:5]
            if not recent_games:
                st.info("표시할 최근 경기 결과가 없습니다.")
            for game in recent_games:
                render_game_card(game)


# ==============================================================================
# 탭 4: 유저 영상 · 공식 기록지 등록 (학부모·감독·선수 누구나 이용 가능)
# ==============================================================================
def _save_uploaded_scoresheet(uploaded_file, tag: str) -> str:
    """업로드된 기록지 파일(사진/PDF/엑셀/CSV)을 uploads/scoresheets 폴더에 안전하게 저장한다."""
    if uploaded_file is None:
        return ""
    up_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads", "scoresheets")
    os.makedirs(up_dir, exist_ok=True)
    ext = os.path.splitext(uploaded_file.name)[1].lower() or ".bin"
    safe_ext = ext if ext in (".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx", ".xls") else ".bin"
    fname = f"scoresheet_{tag}_{int(datetime.now().timestamp())}{safe_ext}"
    out_path = os.path.join(up_dir, fname)
    with open(out_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return out_path


with tab4:
    c_left, c_right = st.columns([1.25, 1.0])
    with c_left:
        st.subheader("새 경기 영상 · 기록지 함께 등록")
        st.caption("유튜브 경기 영상 링크를 등록하면 일정에 바로 올라가고, 공식 기록지(사진·PDF·엑셀)를 함께 첨부하면 AI 분석 정확도가 크게 높아집니다.")
        with st.form("add_game_form"):
            f_tour = st.text_input("대회명 *", placeholder="예: 2026 아산시협회장기 농구대회")
            d_c1, d_c2, d_c3 = st.columns([1.0, 1.0, 1.2])
            with d_c1:
                f_date = st.date_input("경기 날짜")
            with d_c2:
                f_cat = st.selectbox(
                    "종별 *",
                    ["유소년 U8", "유소년 U9", "유소년 U10", "유소년 U11", "유소년 U12", "유소년 U15", "동호회", "3x3", "초등부", "중등부", "고등부", "대학부"],
                    index=2,
                )
            with d_c3:
                f_host_reg = st.text_input("개최 지역", placeholder="예: 충청남도 아산시")

            col_a1, col_a2, col_a3 = st.columns(3)
            with col_a1:
                f_ta = st.text_input("팀 A *", placeholder="예: 양주 삼성")
            with col_a2:
                f_ta_sido = st.text_input("팀 A 시·도", value="", placeholder="예: 경기도")
            with col_a3:
                f_ta_sig = st.text_input("팀 A 시·군·구", value="", placeholder="예: 양주시")

            col_b1, col_b2, col_b3 = st.columns(3)
            with col_b1:
                f_tb = st.text_input("팀 B *", placeholder="예: 부산 더그릿")
            with col_b2:
                f_tb_sido = st.text_input("팀 B 시·도", value="", placeholder="예: 부산광역시")
            with col_b3:
                f_tb_sig = st.text_input("팀 B 시·군·구", value="", placeholder="예: 해운대구")

            f_url = st.text_input("유튜브 영상 URL *", placeholder="https://www.youtube.com/watch?v=...")
            f_ss_file = st.file_uploader(
                "공식 기록지 첨부 (선택 · 사진/PDF/엑셀/CSV)",
                type=["png", "jpg", "jpeg", "webp", "pdf", "csv", "xlsx", "xls"],
                key="new_game_scoresheet_file",
            )
            f_ss_memo = st.text_area(
                "기록지 메모 · 최종 점수 · 선수 명단 (선택)",
                placeholder="예: 최종 양주삼성 28:24 부산더그릿 / #10 홍길동 12점, #7 김철수 8점",
                height=72,
            )
            f_submitter = st.selectbox("등록자 구분", ["학부모", "감독·코치", "선수 본인", "대회 운영진", "기타"])

            if st.form_submit_button("영상 · 기록지 등록하기", type="primary", use_container_width=True):
                if not f_tour.strip() or not f_ta.strip() or not f_tb.strip() or not f_url.strip():
                    st.warning("대회명, 팀 A, 팀 B, 유튜브 영상 URL은 필수 입력 항목입니다.")
                else:
                    try:
                        saved_ss = _save_uploaded_scoresheet(f_ss_file, "new")
                        gid = db.add_game(
                            f_tour,
                            str(f_date),
                            f_cat,
                            f_ta,
                            f_tb,
                            f_url,
                            region_a=(f_ta_sido, f_ta_sig),
                            region_b=(f_tb_sido, f_tb_sig),
                            host_region=f_host_reg,
                            scoresheet_path=saved_ss,
                            scoresheet_memo=f_ss_memo,
                            submitted_by=f_submitter,
                            analysis_status="분석중",
                        )
                        st.success(f"등록 완료! (경기 ID #{gid}) — 대회·일정 탭에 '분석 진행중'으로 바로 올라갔습니다.")
                        st.rerun()
                    except Exception as ex:
                        st.error(f"등록 실패: {ex}")

    with c_right:
        games_list = db.get_all_games()
        st.subheader("동일 경기 멀티앵글 · 고화질 영상 추가")
        st.caption("같은 각도의 더 좋은 화질 영상이 들어오면 기본 영상을 자동 교체(기존 유튜브 영상은 삭제 없이 백업 유지)하고, 다른 각도(왼쪽/오른쪽 코트)는 멀티앵글로 함께 제공합니다.")
        if games_list:
            g_map_mv = {
                f"[{g['game_date']}] {g['tournament']} ({g['team_a']} vs {g['team_b']})": g
                for g in games_list
            }
            picked_g_mv = g_map_mv[st.selectbox("영상을 추가할 경기 선택", list(g_map_mv.keys()), key="mv_pick_game")]

            # 현재 이 경기에 등록된 영상 목록 표시
            cur_vids = db.get_game_videos(picked_g_mv["id"], primary_only=False)
            if cur_vids:
                v_df = pd.DataFrame([
                    {
                        "상태": "대표 재생" if v["is_primary"] else "백업 보관",
                        "카메라 각도": v["camera_angle"],
                        "화질": f"{v['quality_score']}p",
                        "선호 전/후반": v.get("best_for_half") or "전체",
                        "선호 팀": v.get("best_for_team") or "전체",
                        "방식": v.get("source_type") or "유튜브링크",
                    }
                    for v in cur_vids
                ])
                st.dataframe(v_df, use_container_width=True, hide_index=True)

            mv_tab_url, mv_tab_file = st.tabs(["유튜브 링크 추가", "직접 촬영 파일 AI 검수 · 자동 업로드"])
            with mv_tab_url:
                with st.form("add_multi_angle_url_form"):
                    mv_url = st.text_input("추가 유튜브 영상 URL *", placeholder="https://www.youtube.com/watch?v=...")
                    mc1, mc2 = st.columns(2)
                    with mc1:
                        mv_angle = st.selectbox("카메라 각도", ["중앙 풀코트", "왼쪽 코트", "오른쪽 코트", "골대 뒤"])
                        mv_team = st.selectbox("잘 보이는 팀 (선택)", ["전체", picked_g_mv["team_a"], picked_g_mv["team_b"]])
                    with mc2:
                        mv_qual = st.selectbox("영상 화질", [("4K (2160p)", 2160), ("FHD (1080p)", 1080), ("HD (720p)", 720), ("SD (480p)", 480)], index=1, format_func=lambda x: x[0])[1]
                        mv_half = st.selectbox("잘 보이는 쿼터", ["전체", "전반(1~2Q)", "후반(3~4Q)"])
                    mv_offset = st.number_input("기준 영상 대비 시작 시간 차이 (초, 보통 0)", value=0, step=1)
                    mv_up = st.text_input("등록자 (선택)", placeholder="예: 학부모 / 코치")
                    if st.form_submit_button("멀티앵글 · 화질 비교 등록", type="primary", use_container_width=True):
                        if not mv_url.strip():
                            st.warning("유튜브 영상 URL을 입력해 주세요.")
                        else:
                            try:
                                res = db.register_game_video(
                                    picked_g_mv["id"],
                                    mv_url,
                                    camera_angle=mv_angle,
                                    quality_score=mv_qual,
                                    time_offset_sec=int(mv_offset),
                                    best_for_team=mv_team,
                                    best_for_half=mv_half,
                                    source_type="유튜브링크",
                                    uploader_name=mv_up,
                                )
                                st.success(res["message"])
                                st.rerun()
                            except Exception as ex:
                                st.error(f"등록 실패: {ex}")

            with mv_tab_file:
                st.caption("직접 촬영한 MP4/MOV 파일을 올리면 AI가 실제 농구 경기 영상인지 자동 검수한 뒤, 통과 시 HoopStat 공식 유튜브 채널에 자동 업로드합니다.")
                with st.form("upload_direct_video_form"):
                    up_vid = st.file_uploader("직접 촬영한 농구 영상 (MP4 / MOV)", type=["mp4", "mov"], key="direct_vid_file")
                    dc1, dc2 = st.columns(2)
                    with dc1:
                        dv_angle = st.selectbox("촬영 각도", ["자동 판별 (AI)", "중앙 풀코트", "왼쪽 코트", "오른쪽 코트", "골대 뒤"])
                    with dc2:
                        dv_half = st.selectbox("잘 보이는 쿼터", ["전체", "전반(1~2Q)", "후반(3~4Q)"], key="dv_half")
                    dv_consent = st.checkbox("본인이 직접 촬영한 경기 영상이며, HoopStat 공식 유튜브 채널 게시 및 AI 분석에 동의합니다. (필수)")
                    if st.form_submit_button("AI 농구 영상 검수 & 유튜브 자동 업로드", type="primary", use_container_width=True):
                        if up_vid is None:
                            st.warning("영상 파일(MP4/MOV)을 선택해 주세요.")
                        elif not dv_consent:
                            st.warning("직접 촬영 및 유튜브 게시 동의 체크박스를 선택해 주세요.")
                        else:
                            tmp_vpath = None
                            try:
                                with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(up_vid.name)[1] or ".mp4") as tf:
                                    tf.write(up_vid.getbuffer())
                                    tmp_vpath = tf.name
                                with st.spinner("AI가 실제 농구 경기 영상인지 자동 검수 중입니다..."):
                                    chk = video_pipeline.verify_basketball_video(tmp_vpath)
                                if not chk["passed"]:
                                    st.error(f"AI 검수 반려: {chk['reason']}")
                                else:
                                    final_angle = chk["detected_angle"] if dv_angle == "자동 판별 (AI)" else dv_angle
                                    st.success(f"AI 검수 통과 ({chk.get('verifier', 'AI')}) — 판별 각도: **{final_angle}** · 화질: **{chk['meta']['quality_score']}p** · {chk['reason']}")
                                    yt_title = f"[HoopStat] {picked_g_mv['game_date']} {picked_g_mv['tournament']} {picked_g_mv['team_a']} vs {picked_g_mv['team_b']} ({final_angle})"
                                    yt_desc = f"HoopStat 자동 검수·등록 경기 영상 ({picked_g_mv['category']})"
                                    up_res = video_pipeline.upload_to_youtube_channel(tmp_vpath, yt_title, yt_desc)
                                    if up_res["uploaded"] and up_res["youtube_url"]:
                                        reg = db.register_game_video(
                                            picked_g_mv["id"],
                                            up_res["youtube_url"],
                                            camera_angle=final_angle,
                                            quality_score=chk["meta"]["quality_score"],
                                            best_for_half=dv_half,
                                            source_type="직접업로드(자동)",
                                        )
                                        st.success(f"{up_res['message']} | {reg['message']}")
                                        st.rerun()
                                    else:
                                        st.info(up_res["message"])
                            finally:
                                if tmp_vpath and os.path.exists(tmp_vpath):
                                    os.remove(tmp_vpath)

        st.divider()
        st.subheader("기존 경기에 기록지 추가 첨부")
        st.caption("이미 등록된 경기의 공식 기록지(사진·PDF·엑셀)나 선수 명단을 가지고 계시면 바로 덧붙여 주실 수 있습니다.")
        if games_list:
            g_map = {
                f"[{g['game_date']}] {g['tournament']} ({g['team_a']} vs {g['team_b']}){' · 기록지있음' if g.get('scoresheet_path') else ''}": g
                for g in games_list
            }
            picked_g_ss = g_map[st.selectbox("기록지를 첨부할 경기 선택", list(g_map.keys()), key="attach_ss_game")]
            with st.form("attach_scoresheet_form"):
                att_file = st.file_uploader(
                    "기록지 파일 업로드 (사진/PDF/엑셀/CSV)",
                    type=["png", "jpg", "jpeg", "webp", "pdf", "csv", "xlsx", "xls"],
                    key="attach_ss_file",
                )
                att_memo = st.text_area(
                    "기록지 메모 · 선수 명단",
                    value=picked_g_ss.get("scoresheet_memo") or "",
                    placeholder="예: #12 김민준, #7 이서준 등 등번호별 선수명 또는 공식 점수 메모",
                    height=80,
                )
                if st.form_submit_button("기록지 첨부 저장", type="primary", use_container_width=True):
                    if att_file is None and not att_memo.strip():
                        st.warning("기록지 파일이나 메모 중 하나 이상 입력해 주세요.")
                    else:
                        saved_att = _save_uploaded_scoresheet(att_file, f"g{picked_g_ss['id']}")
                        db.update_game_scoresheet(picked_g_ss["id"], saved_att, att_memo)
                        st.success("해당 경기에 공식 기록지가 안전하게 첨부되었습니다!")
                        st.rerun()

        # 관리자 모드일 때만 우측 하단에 스탯 1건 수동 추가 도구 노출
        if st.session_state.is_admin and games_list:
            st.divider()
            st.subheader("스탯 이벤트 1건 수동 추가 (관리자)")
            g_map_ev = {f"[{g['game_date']}] {g['tournament']} ({g['team_a']} vs {g['team_b']})": g for g in games_list}
            picked_g = g_map_ev[st.selectbox("대상 경기", list(g_map_ev.keys()), key="add_ev_game")]
            with st.form("add_event_form"):
                e_team = st.selectbox("팀", [picked_g["team_a"], picked_g["team_b"]])
                e_no = st.text_input("등번호", placeholder="예: 10")
                e_type = st.selectbox(
                    "기록 종류",
                    ["2점", "2점실패", "3점", "3점실패", "자유투", "자유투실패", "리바운드", "어시스트", "스틸", "블록", "턴오버", "파울유도", "파울"],
                )
                ec1, ec2 = st.columns(2)
                with ec1:
                    e_min = st.number_input("분", min_value=0, max_value=180, value=20)
                with ec2:
                    e_sec = st.number_input("초", min_value=0, max_value=59, value=0)
                e_memo = st.text_input("메모", placeholder="예: 2Q 탑 3점슛 성공")
                if st.form_submit_button("기록 추가", type="primary"):
                    if not e_no.strip():
                        st.warning("등번호를 입력해 주세요.")
                    else:
                        db.add_event(picked_g["id"], e_team, e_no, e_type, int(e_min) * 60 + int(e_sec), e_memo)
                        st.success("스탯 기록 추가 완료!")
                        st.rerun()


# ==============================================================================
# 탭 4: 관리자 전용 (수정 제안 승인 & 선수 이름 관리)
# ==============================================================================
if st.session_state.is_admin and tab5 is not None:
    with tab5:
        st.subheader("학부모·코치 등번호 수정 제안")
        if message := st.session_state.pop("correction_result", None):
            st.toast(message)
        pending = db.get_pending_corrections()
        if not pending:
            st.info("승인 대기 중인 수정 제안이 없습니다.")
        else:
            for item in pending:
                c1, c2, c3 = st.columns([4, 1, 1])
                with c1:
                    st.markdown(
                        f"**[{db.format_mmss(item['timestamp_sec'])}] {item['team_name']}** "
                        f"`#{item['current_jersey_no']}` → **`#{item['suggested_jersey_no']}`** "
                        f"({item['event_type']}) · 사유: {item['reason'] or '-'}"
                    )
                with c2:
                    if st.button("승인", key=f"appr_{item['id']}", type="primary"):
                        approved = db.approve_correction(item["id"])
                        st.session_state.correction_result = "수정 제안을 반영했습니다." if approved else "이미 처리된 제안입니다."
                        st.rerun()
                with c3:
                    if st.button("거절", key=f"reject_{item['id']}"):
                        rejected = db.reject_correction(item["id"])
                        st.session_state.correction_result = "수정 제안을 거절했습니다." if rejected else "이미 처리된 제안입니다."
                        st.rerun()

        st.divider()
        st.subheader("선수 이름 관리 (등번호 + 이름 병기)")
        players_all = db.get_player_stats_summary(include_unknown=False, sort_by="등번호순")
        if players_all:
            p_map = {f"{p['team_name']} #{p['jersey_no']} ({p['name_display']})": p for p in players_all}
            chosen_p = p_map[st.selectbox("선수 선택", list(p_map.keys()), key="consent_player")]
            with st.form("consent_form"):
                new_name = st.text_input("선수 이름", value=chosen_p["real_name"])
                is_pub = st.checkbox("이름 공개 동의 (표에 등번호와 이름 함께 표기)", value=bool(chosen_p["is_name_public"]))
                if st.form_submit_button("저장", type="primary"):
                    db.update_player_consent(chosen_p["player_id"], new_name, is_pub)
                    st.success("선수 이름이 업데이트되었습니다!")
                    st.rerun()

# 화면 하단 관리자 모드 전환 바 (기본 시연 모드에서는 깔끔하게 숨김)
st.divider()
_adm_c1, _adm_c2 = st.columns([3.5, 1.3])
with _adm_c1:
    st.caption("🏀 HoopStat · 대한민국 농구 전적 검색 & 유튜브 하이라이트 바로보기")
with _adm_c2:
    if st.session_state.is_admin:
        if st.button("관리자 모드 종료 (시연 모드)", use_container_width=True, key="admin_logout_btn"):
            st.session_state.is_admin = False
            st.rerun()
    else:
        with st.popover("🔐 관리자 로그인", use_container_width=True):
            pin_in = st.text_input("관리자 PIN", type="password", placeholder="PIN 입력", key="admin_pin_input")
            if st.button("잠금 해제", type="primary", use_container_width=True, key="admin_login_btn"):
                if pin_in.strip() == _get_admin_pin():
                    st.session_state.is_admin = True
                    st.rerun()
                else:
                    st.error("PIN이 일치하지 않습니다.")
