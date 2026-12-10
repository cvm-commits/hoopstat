# -*- coding: utf-8 -*-
"""
HoopStat Pro 차별화 기능 모듈 (비프로 일레븐 대비 킬러 기능 3종)
1. 반코트 샷 차트 (Shot Chart · 구역별 성공률 시각화)
2. 감독·코치 전술 드로잉 보드 (HTML5 Canvas 반코트 화이트보드)
3. 자동 하이라이트 릴 스튜디오 (웹 자동 연속 재생 플레이어 + 로컬 MP4 생성)
"""

import hashlib
import html as html_lib
import json
import math
import os
import shutil
import subprocess
import tempfile
from urllib.parse import quote
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components


TEAM_TYPE_COLORS = {
    "학교운동부": "#C83226",
    "전문클럽": "#6D28D9",
    "유소년클럽": "#1D4ED8",
    "학교스포츠클럽": "#D97706",
    "동호회": "#047857",
}

TEAM_TYPE_LABELS = {
    "학교운동부": "엘리트 학교 (농구부)",
    "전문클럽": "엘리트 클럽 (전문등록)",
    "유소년클럽": "유소년 클럽 (농구교실)",
    "학교스포츠클럽": "학교스포츠클럽",
    "동호회": "동호회 (사회인)",
}


def render_teams_map(teams: list):
    """검색된 팀의 위치와 전적을 Leaflet 지도에 표시한다."""
    markers = []
    for team in sorted(teams, key=lambda row: row["games"] > 0):
        try:
            lat, lng = float(team["lat"]), float(team["lng"])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lng) and abs(lat) <= 90 and abs(lng) <= 180):
            continue

        has_record = team["games"] > 0
        average = f" · 평균 {team['avg_pts']:.1f}점" if has_record else ""
        t_raw = team["team_type"]
        markers.append({
            "coords": [lat, lng],
            "color": TEAM_TYPE_COLORS.get(t_raw, "#526071"),
            "hasRecord": has_record,
            "name": team["team_name"],
            "type": TEAM_TYPE_LABELS.get(t_raw, t_raw),
            "category": f"{team['category'] or '종별 미지정'} · {team['gender']}",
            "address": team["address"],
            "record": team["record_str"] + average,
            "inquiry": team["inquiry_info"],
        })

    carto_key = os.getenv("CARTO_BASEMAP_API_KEY", "").strip()
    if carto_key:
        tile_url = "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=" + quote(carto_key, safe="")
    else:
        tile_url = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"

    legend_display = {TEAM_TYPE_LABELS.get(k, k): v for k, v in TEAM_TYPE_COLORS.items()}
    # JSON이 스크립트 태그를 닫지 못하게 하고 팝업에는 텍스트 노드로 넣는다.
    data = json.dumps({
        "markers": markers,
        "legend": legend_display,
        "tileUrl": tile_url,
        "carto": bool(carto_key),
    }).replace("<", r"\u003c")
    document = """<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  body { margin: 0; color: #111827; }
  #map { height: 478px; border: 1px solid #E5E7EB; border-radius: 8px;
    background: #F5F6F8; font: 13px/1.5 system-ui, "Malgun Gothic", sans-serif; }
  #map-message { margin: 12px; color: #526071; }
  .leaflet-popup-content-wrapper, .map-legend { border-radius: 8px; }
  .leaflet-popup-content { min-width: 150px; overflow-wrap: anywhere; }
  .team-name { font-size: 16px; font-weight: 800; margin-bottom: 5px; }
  .team-type { display: inline-block; border-radius: 20px; padding: 1px 7px;
    border: 1px solid #E5E7EB; font-size: 11px; font-weight: 700; }
  .team-meta { color: #526071; margin-top: 5px; }
  .team-section { border-top: 1px solid #E5E7EB; margin-top: 8px; padding-top: 6px; }
  .team-inquiry { white-space: pre-wrap; }
  .map-legend { background: #fff; border: 1px solid #E5E7EB; padding: 6px 9px;
    font-size: 11px; box-shadow: 0 2px 8px #11182714; }
  .legend-dot { display: inline-block; box-sizing: border-box; width: 8px; height: 8px;
    border-radius: 50%; margin-right: 6px; }
  .legend-record { background: #fff; border: 2px solid #111827; }
</style>
<div id="map" aria-label="전국 농구팀 지도"><p id="map-message">지도를 불러오는 중입니다.</p></div>
<script id="team-map-data" type="application/json">__MAP_DATA__</script>
<script>
  const message = document.getElementById("map-message");
  if (!window.L) {
    message.textContent = "지도를 불러올 수 없습니다. 아래 팀 디렉토리를 이용해 주세요.";
  } else {
    message.remove();
    const data = JSON.parse(document.getElementById("team-map-data").textContent);
    const map = L.map("map", { scrollWheelZoom: false }).setView([36.3, 127.8], 6);
    const osmCredit = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
    L.tileLayer(data.tileUrl, {
      maxZoom: 19,
      attribution: osmCredit + (data.carto ? ' &copy; <a href="https://carto.com/attributions">CARTO</a>' : '')
    }).addTo(map);

    function addText(parent, tag, value, className = "") {
      const node = document.createElement(tag);
      node.className = className;
      node.textContent = value;
      parent.appendChild(node);
      return node;
    }

    function makePopup(team) {
      const popup = document.createElement("div");
      addText(popup, "div", team.name, "team-name");
      addText(popup, "span", team.type, "team-type").style.color = team.color;
      addText(popup, "div", team.category, "team-meta");
      addText(popup, "div", team.address, "team-meta");
      const record = addText(popup, "div", "", "team-section");
      addText(record, "strong", "HoopStat 전적");
      addText(record, "div", team.record);
      const inquiry = addText(popup, "div", "", "team-section");
      addText(inquiry, "strong", "진학 · 입단 안내");
      addText(inquiry, "div", team.inquiry, "team-inquiry");
      return popup;
    }

    const points = data.markers.map(team => {
      L.circleMarker(team.coords, {
        radius: team.hasRecord ? 8 : 5,
        fillColor: team.color,
        fillOpacity: team.hasRecord ? 0.92 : 0.78,
        color: team.hasRecord ? "#111827" : "#fff",
        weight: team.hasRecord ? 2.2 : 1
      }).bindPopup(makePopup(team), { maxWidth: 285, maxHeight: 290 }).addTo(map);
      return team.coords;
    });

    const legend = L.control({ position: "bottomright" });
    legend.onAdd = () => {
      const box = L.DomUtil.create("div", "map-legend");
      for (const [label, color] of Object.entries(data.legend)) {
        const row = addText(box, "div", "");
        addText(row, "span", "", "legend-dot").style.backgroundColor = color;
        addText(row, "span", label);
      }
      const record = addText(box, "div", "");
      addText(record, "span", "", "legend-dot legend-record");
      addText(record, "span", "HoopStat 전적 있음");
      L.DomEvent.disableClickPropagation(box);
      return box;
    };
    legend.addTo(map);

    // 탭이 화면에 나타나거나 화면 폭이 바뀌면 지도 크기를 다시 계산한다.
    new ResizeObserver(([entry]) => {
      if (!entry.contentRect.width) return;
      map.invalidateSize();
      if (points.length === 1) map.setView(points[0], 13);
      if (points.length > 1) map.fitBounds(points, { padding: [28, 28], maxZoom: 13 });
    }).observe(map.getContainer());
  }
</script>
</html>"""
    components.html(document.replace("__MAP_DATA__", data), height=480)


# 반코트 SVG 좌표계 (viewBox 0 0 500 420, 림 중심 = (250, 56))
ZONE_CENTERS = {
    "페인트존/골밑": (250, 92, 42, 28),
    "좌측 미들": (145, 138, 28, 28),
    "우측 미들": (355, 138, 28, 28),
    "좌측 코너 3점": (42, 74, 14, 24),
    "우측 코너 3점": (458, 74, 14, 24),
    "좌측 윙 3점": (82, 216, 26, 22),
    "우측 윙 3점": (418, 216, 26, 22),
    "탑 3점": (250, 294, 48, 18),
}


def _classify_shot_zone(event_type: str, memo: str) -> str:
    """슈팅 이벤트의 종류와 메모 텍스트로부터 코트 구역을 분류한다."""
    m = (memo or "").lower()
    is_3 = event_type in ("3점", "3점실패")
    is_left = any(k in m for k in ("좌측", "왼쪽", "좌"))
    is_right = any(k in m for k in ("우측", "오른쪽", "우"))
    is_corner = "코너" in m
    is_top = any(k in m for k in ("탑", "정면", "딥쓰리"))

    if is_3:
        if is_corner and is_left:
            return "좌측 코너 3점"
        if is_corner and is_right:
            return "우측 코너 3점"
        if is_corner:
            return "좌측 코너 3점"
        if is_top:
            return "탑 3점"
        if is_left:
            return "좌측 윙 3점"
        if is_right:
            return "우측 윙 3점"
        return "탑 3점"

    # 2점 슛
    if any(k in m for k in ("미들", "미드", "엘보", "점퍼", "점프")):
        if is_left:
            return "좌측 미들"
        if is_right:
            return "우측 미들"
        return "우측 미들"
    return "페인트존/골밑"


def _deterministic_xy(zone: str, seed_int: int):
    """같은 구역의 여러 슛이 겹치지 않도록 이벤트 ID 기반 결정적 좌표를 계산한다."""
    cx, cy, rx, ry = ZONE_CENTERS.get(zone, (250, 110, 35, 25))
    h = hashlib.md5(f"{zone}_{seed_int}".encode()).digest()
    dx = ((h[0] / 255.0) * 2.0 - 1.0) * rx
    dy = ((h[1] / 255.0) * 2.0 - 1.0) * ry
    x = max(24, min(476, cx + dx))
    y = max(24, min(392, cy + dy))
    return round(x, 1), round(y, 1)


def render_shot_chart(events: list, player_row: dict, key_prefix: str = "sc", default_game_id: int = None):
    """② 반코트 샷 차트(SVG) + 기간·시즌·종별·경기별 다중 조합 필터 + 구역별 성공률(%) 분석표."""
    from datetime import date as _date

    shot_types = {"2점", "2점실패", "3점", "3점실패"}
    all_shots = [ev for ev in events if ev["event_type"] in shot_types]

    if not all_shots:
        st.info("표시할 야투(2점/3점) 슈팅 기록이 아직 없습니다.")
        return

    pid = player_row["player_id"]
    st.caption("💡 **전체 누적 · 시즌(연도)별 · 기간 직접 설정(부상 전/후 비교) · 특정 경기 조합**으로 슈팅 분포와 성공률 변화를 입체적으로 비교할 수 있습니다.")

    # 필터 바 (조회 방식 / 종별 / 슛 종류)
    mode_opts = ["전체 누적", "🗓️ 시즌(연도)별", "📅 기간 직접 설정", "🏀 경기별 선택 (조합)"]
    default_mode_idx = 3 if (default_game_id is not None and any(s.get("game_id") == default_game_id for s in all_shots)) else 0

    sf1, sf2, sf3 = st.columns([2.2, 1.0, 1.0])
    with sf1:
        sc_mode = st.radio(
            "조회 범위",
            mode_opts,
            index=default_mode_idx,
            horizontal=True,
            key=f"{key_prefix}_sc_mode_{pid}",
        )
    with sf2:
        cats_avail = ["전체"] + sorted(list({s.get("category") or player_row.get("category", "") for s in all_shots if s.get("category") or player_row.get("category")}))
        sc_cat = st.selectbox("종별 필터", cats_avail, key=f"{key_prefix}_sc_cat_{pid}")
    with sf3:
        sc_type = st.selectbox("슛 종류", ["전체 야투", "2점만", "3점만"], key=f"{key_prefix}_sc_type_{pid}")

    # 2차 세부 조건 (선택한 조회 범위에 따라 동적 표시)
    shots = list(all_shots)
    scope_desc = "전체 누적"

    if sc_mode == "🗓️ 시즌(연도)별":
        years = sorted(list({str(s.get("game_date", ""))[:4] for s in all_shots if len(str(s.get("game_date", ""))) >= 4}), reverse=True)
        if years:
            sel_years = st.multiselect("시즌(연도) 선택 (복수 비교 가능)", years, default=[years[0]], key=f"{key_prefix}_sc_yrs_{pid}")
            if sel_years:
                shots = [s for s in shots if str(s.get("game_date", ""))[:4] in sel_years]
                scope_desc = ", ".join(f"{y}년" for y in sel_years)
    elif sc_mode == "📅 기간 직접 설정":
        dates = sorted([str(s.get("game_date", "")) for s in all_shots if len(str(s.get("game_date", ""))) == 10])
        min_d = _date.fromisoformat(dates[0]) if dates else _date.today()
        max_d = _date.fromisoformat(dates[-1]) if dates else _date.today()
        dc1, dc2 = st.columns(2)
        with dc1:
            d_start = st.date_input("시작일", value=min_d, key=f"{key_prefix}_sc_d1_{pid}")
        with dc2:
            d_end = st.date_input("종료일", value=max_d, key=f"{key_prefix}_sc_d2_{pid}")
        s_str, e_str = str(d_start), str(d_end)
        shots = [s for s in shots if s_str <= str(s.get("game_date", "")) <= e_str]
        scope_desc = f"{s_str} ~ {e_str}"
    elif sc_mode == "🏀 경기별 선택 (조합)":
        game_opts = {}
        for s in all_shots:
            gid = s.get("game_id")
            if gid not in game_opts:
                game_opts[gid] = f"[#{gid}] {s.get('game_date', '')} | {s.get('tournament', '')} ({s.get('team_a', '')} vs {s.get('team_b', '')})"
        g_labels = list(game_opts.values())
        g_ids = list(game_opts.keys())
        default_lbls = [game_opts[default_game_id]] if default_game_id in game_opts else [g_labels[0]]
        picked_lbls = st.multiselect(
            "분석할 경기 선택 (1경기 단독 또는 여러 경기 조합)",
            g_labels,
            default=default_lbls,
            key=f"{key_prefix}_sc_games_{pid}",
        )
        picked_gids = {g_ids[g_labels.index(lbl)] for lbl in picked_lbls}
        shots = [s for s in shots if s.get("game_id") in picked_gids]
        scope_desc = f"선택 {len(picked_gids)}경기"

    # 종별 & 슛 종류 필터 적용
    if sc_cat != "전체":
        shots = [s for s in shots if (s.get("category") or player_row.get("category", "")) == sc_cat]
    if sc_type == "2점만":
        shots = [s for s in shots if s["event_type"] in ("2점", "2점실패")]
    elif sc_type == "3점만":
        shots = [s for s in shots if s["event_type"] in ("3점", "3점실패")]

    if not shots:
        st.warning("선택한 기간·경기·종별 조건에 해당하는 야투 기록이 없습니다. 필터를 넓혀 보세요.")
        return

    zone_stats = {}
    markers_svg = []
    tot_made = 0
    for ev in shots:
        z = _classify_shot_zone(ev["event_type"], ev.get("memo", ""))
        made = ev["event_type"] in ("2점", "3점")
        if made:
            tot_made += 1
        st_z = zone_stats.setdefault(z, {"made": 0, "att": 0})
        st_z["att"] += 1
        if made:
            st_z["made"] += 1

        x, y = _deterministic_xy(z, ev["id"])
        tip = html_lib.escape(f"[{ev.get('game_date', '')} · {ev['event_type']}] {ev.get('memo', '')}")
        if made:
            markers_svg.append(
                f"<g><title>{tip}</title>"
                f"<circle cx='{x}' cy='{y}' r='7.5' fill='#22C55E' fill-opacity='0.9' stroke='#052E16' stroke-width='1.8'/>"
                f"</g>"
            )
        else:
            markers_svg.append(
                f"<g><title>{tip}</title>"
                f"<line x1='{x-5.5}' y1='{y-5.5}' x2='{x+5.5}' y2='{y+5.5}' stroke='#EF4444' stroke-width='2.6' stroke-linecap='round'/>"
                f"<line x1='{x+5.5}' y1='{y-5.5}' x2='{x-5.5}' y2='{y+5.5}' stroke='#EF4444' stroke-width='2.6' stroke-linecap='round'/>"
                f"</g>"
            )

    overall_pct = round((tot_made / max(1, len(shots))) * 100, 1)
    svg_html = f"""
    <div style="background:#0F172A; border-radius:14px; padding:clamp(10px, 3vw, 18px); text-align:center; border:1px solid #334155;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px; text-align:left;">
            <div style="min-width:0; overflow-wrap:anywhere;">
                <strong style="color:#F8FAFC; font-size:15px;">{html_lib.escape(player_row['name_display'])} · 야투 위치</strong>
                <div style="color:#CBD5E1; font-size:12px;">{html_lib.escape(scope_desc)}</div>
            </div>
            <strong style="color:#FBBF24; font-size:18px;">{overall_pct}% <span style="font-size:12px;">({tot_made}/{len(shots)})</span></strong>
        </div>
        <div style="margin-bottom:8px; text-align:right;">
            <span style="font-size:12px; font-weight:700;">
                <span style="color:#4ADE80;">● 성공</span> &nbsp; <span style="color:#FCA5A5;">✕ 실패</span>
            </span>
        </div>
        <svg viewBox="0 0 500 380" role="img" aria-label="코트 구역별 야투 성공과 실패 위치" style="display:block; margin:auto; width:100%; max-width:440px; height:auto; border-radius:10px; background:#FDE68A;">
            <rect x="8" y="8" width="484" height="364" fill="#F6D59A" stroke="#0F172A" stroke-width="3"/>
            <rect x="175" y="8" width="150" height="160" fill="#EA580C" fill-opacity="0.16" stroke="#0F172A" stroke-width="2.2"/>
            <circle cx="250" cy="168" r="52" fill="none" stroke="#0F172A" stroke-width="2" stroke-dasharray="6,5"/>
            <path d="M 198 168 A 52 52 0 0 0 302 168" fill="none" stroke="#0F172A" stroke-width="2.2"/>
            <line x1="36" y1="8" x2="36" y2="112" stroke="#0F172A" stroke-width="2.5"/>
            <line x1="464" y1="8" x2="464" y2="112" stroke="#0F172A" stroke-width="2.5"/>
            <path d="M 36 112 A 224 224 0 0 0 464 112" fill="none" stroke="#0F172A" stroke-width="2.5"/>
            <line x1="220" y1="36" x2="280" y2="36" stroke="#0F172A" stroke-width="3.5"/>
            <circle cx="250" cy="50" r="10" fill="none" stroke="#EA580C" stroke-width="3"/>
            {''.join(markers_svg)}
        </svg>
    </div>
    """

    sc_left, sc_right = st.columns([1.15, 1.15])
    with sc_left:
        st.markdown(svg_html, unsafe_allow_html=True)
    with sc_right:
        st.markdown("##### 📊 구역별 슈팅 성공률 (Hot / Cold Zone)")
        z_rows = []
        best_zone = None
        best_pct = -1.0
        for zname, vals in sorted(zone_stats.items(), key=lambda kv: (-kv[1]["att"], -kv[1]["made"])):
            pct = round((vals["made"] / max(1, vals["att"])) * 100, 1)
            if vals["att"] >= 2 and pct > best_pct:
                best_pct = pct
                best_zone = zname
            grade = "🔥 핫존" if pct >= 50 else ("👍 양호" if pct >= 35 else "⚠️ 보완")
            z_rows.append({
                "코트 구역": zname,
                "성공/시도": f"{vals['made']}/{vals['att']}",
                "성공률(%)": f"{pct}%",
                "평가": grade,
            })
        if best_zone:
            st.success(f"🔥 **최고 강점 구역 (Hot Zone)**: `{best_zone}` (성공률 **{best_pct}%**)")
        st.dataframe(pd.DataFrame(z_rows), use_container_width=True, hide_index=True)


def render_tactical_drawing_board(player_row: dict):
    """③ 감독·코치 전술 드로잉 보드 (HTML5 Canvas 반코트 화이트보드 + PNG 저장)."""
    board_html = """
    <div style="font-family:sans-serif; background:#0F172A; padding:12px; border-radius:14px; color:#FFF;">
        <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center; justify-content:space-between; margin-bottom:10px;">
            <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
                <button onclick="setColor('#EF4444')" style="background:#EF4444;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">빨강(공격)</button>
                <button onclick="setColor('#3B82F6')" style="background:#3B82F6;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">파랑(수비)</button>
                <button onclick="setColor('#FACC15')" style="background:#FACC15;color:#0F172A;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">노랑(패스)</button>
                <button onclick="toggleMode()" id="modeBtn" style="background:#334155;color:#fff;border:1px solid #64748B;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">✏️ 자유선 모드</button>
            </div>
            <div style="display:flex; gap:6px;">
                <button onclick="undoStroke()" style="background:#475569;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">↩ 되돌리기</button>
                <button onclick="clearBoard()" style="background:#475569;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">🗑 초기화</button>
                <button onclick="savePng()" style="background:#EA580C;color:#fff;border:none;padding:5px 12px;border-radius:8px;cursor:pointer;font-weight:700;">📥 이미지 저장</button>
            </div>
        </div>
        <canvas id="courtCanvas" width="760" height="440" style="width:100%; max-width:760px; height:auto; border-radius:10px; cursor:crosshair; touch-action:none; display:block; margin:0 auto;"></canvas>
    </div>
    <script>
    const canvas = document.getElementById('courtCanvas');
    const ctx = canvas.getContext('2d');
    let color = '#EF4444';
    let mode = 'free'; // 'free' or 'arrow'
    let drawing = false;
    let startX = 0, startY = 0;
    let strokes = [];
    let curStroke = null;

    function drawCourt() {
        ctx.fillStyle = '#F6D59A';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.strokeStyle = '#0F172A';
        ctx.lineWidth = 3;
        ctx.strokeRect(14, 14, canvas.width - 28, canvas.height - 28);
        // 페인트존
        ctx.fillStyle = 'rgba(234, 88, 12, 0.16)';
        ctx.fillRect(280, 14, 200, 195);
        ctx.strokeRect(280, 14, 200, 195);
        // 자유투 원
        ctx.beginPath();
        ctx.arc(380, 209, 68, 0, Math.PI, false);
        ctx.stroke();
        // 3점 라인
        ctx.beginPath();
        ctx.moveTo(54, 14);
        ctx.lineTo(54, 130);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(706, 14);
        ctx.lineTo(706, 130);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(380, 72, 330, 0.18, Math.PI - 0.18, false);
        ctx.stroke();
        // 백보드 & 림
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(338, 46);
        ctx.lineTo(422, 46);
        ctx.stroke();
        ctx.strokeStyle = '#EA580C';
        ctx.beginPath();
        ctx.arc(380, 62, 13, 0, Math.PI * 2);
        ctx.stroke();
    }

    function drawArrow(x1, y1, x2, y2, col) {
        ctx.strokeStyle = col;
        ctx.fillStyle = col;
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
        const angle = Math.atan2(y2 - y1, x2 - x1);
        const headlen = 15;
        ctx.beginPath();
        ctx.moveTo(x2, y2);
        ctx.lineTo(x2 - headlen * Math.cos(angle - Math.PI / 6), y2 - headlen * Math.sin(angle - Math.PI / 6));
        ctx.lineTo(x2 - headlen * Math.cos(angle + Math.PI / 6), y2 - headlen * Math.sin(angle + Math.PI / 6));
        ctx.closePath();
        ctx.fill();
    }

    function redraw() {
        drawCourt();
        for (const s of strokes) {
            if (s.type === 'arrow') {
                drawArrow(s.x1, s.y1, s.x2, s.y2, s.color);
            } else if (s.pts.length > 1) {
                ctx.strokeStyle = s.color;
                ctx.lineWidth = 4;
                ctx.lineCap = 'round';
                ctx.beginPath();
                ctx.moveTo(s.pts[0][0], s.pts[0][1]);
                for (let i = 1; i < s.pts.length; i++) ctx.lineTo(s.pts[i][0], s.pts[i][1]);
                ctx.stroke();
            }
        }
    }

    function getPos(e) {
        const rect = canvas.getBoundingClientRect();
        const cx = e.touches ? e.touches[0].clientX : e.clientX;
        const cy = e.touches ? e.touches[0].clientY : e.clientY;
        return [(cx - rect.left) * (canvas.width / rect.width), (cy - rect.top) * (canvas.height / rect.height)];
    }

    canvas.addEventListener('pointerdown', (e) => {
        drawing = true;
        const [x, y] = getPos(e);
        startX = x; startY = y;
        if (mode === 'free') {
            curStroke = { type: 'free', color, pts: [[x, y]] };
            strokes.push(curStroke);
        }
    });
    canvas.addEventListener('pointermove', (e) => {
        if (!drawing) return;
        const [x, y] = getPos(e);
        if (mode === 'free' && curStroke) {
            curStroke.pts.push([x, y]);
            redraw();
        } else if (mode === 'arrow') {
            redraw();
            drawArrow(startX, startY, x, y, color);
        }
    });
    canvas.addEventListener('pointerup', (e) => {
        if (!drawing) return;
        drawing = false;
        if (mode === 'arrow') {
            const [x, y] = getPos(e);
            strokes.push({ type: 'arrow', color, x1: startX, y1: startY, x2: x, y2: y });
            redraw();
        }
        curStroke = null;
    });

    function setColor(c) { color = c; }
    function toggleMode() {
        mode = mode === 'free' ? 'arrow' : 'free';
        document.getElementById('modeBtn').innerText = mode === 'free' ? '✏️ 자유선 모드' : '➡️ 화살표 모드';
    }
    function undoStroke() { strokes.pop(); redraw(); }
    function clearBoard() { strokes = []; redraw(); }
    function savePng() {
        const link = document.createElement('a');
        link.download = 'HoopStat_전술보드.png';
        link.href = canvas.toDataURL('image/png');
        link.click();
    }
    drawCourt();
    </script>
    """
    components.html(board_html, height=510)


def _build_local_mp4_reel(clips: list, player_label: str) -> bytes:
    """로컬 환경(yt-dlp + imageio_ffmpeg)에서 선택한 클립들을 1개의 MP4 하이라이트 릴로 합성한다."""
    import imageio_ffmpeg
    import yt_dlp

    ff = imageio_ffmpeg.get_ffmpeg_exe()
    # 같은 유튜브 영상 기준으로 최대 8클립 합성
    primary_yt = clips[0]["youtube_id"]
    same_vid_clips = [c for c in clips if c["youtube_id"] == primary_yt][:8]

    tmp_dir = tempfile.mkdtemp(prefix="hoopstat_reel_")
    try:
        src_mp4 = os.path.join(tmp_dir, "src.mp4")
        ydl_opts = {
            "format": "best[height<=480][ext=mp4]/bestvideo[height<=480][ext=mp4]/best[height<=480]",
            "outtmpl": src_mp4,
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([f"https://www.youtube.com/watch?v={primary_yt}"])

        seg_paths = []
        for idx, cl in enumerate(same_vid_clips):
            ss = max(0, int(cl["timestamp_sec"]) - 3)
            seg = os.path.join(tmp_dir, f"seg_{idx}.mp4")
            subprocess.run(
                [
                    ff, "-y", "-ss", str(ss), "-i", src_mp4, "-t", "7",
                    "-vf", "scale=854:-2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
                    "-c:a", "aac", "-b:a", "96k", seg,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            seg_paths.append(seg)

        list_txt = os.path.join(tmp_dir, "concat.txt")
        with open(list_txt, "w", encoding="utf-8") as f:
            for sp in seg_paths:
                f.write(f"file '{sp}'\n")

        out_mp4 = os.path.join(tmp_dir, "reel.mp4")
        subprocess.run(
            [ff, "-y", "-f", "concat", "-safe", "0", "-i", list_txt, "-c", "copy", out_mp4],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        with open(out_mp4, "rb") as f:
            return f.read()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def render_highlight_reel_studio(events: list, player_row: dict, key_prefix: str):
    """④ 자동 하이라이트 릴 스튜디오 (웹 자동 연속 재생 플레이어 + 로컬 MP4 생성)."""
    playable = [ev for ev in events if ev["timestamp_sec"] > 0 and ev.get("youtube_id")]
    if not playable:
        st.info("하이라이트 릴을 생성할 유튜브 타임라인 장면이 아직 없습니다.")
        return

    preset = st.radio(
        "하이라이트 구성 선택",
        ["🔥 득점 모음 (2점·3점·자유투)", "🎯 3점슛 모음", "⚡ 득점 + 어시스트 + 스틸", "📌 전체 주요 장면"],
        horizontal=True,
        key=f"{key_prefix}_reel_preset_{player_row['player_id']}",
    )

    if "득점 모음" in preset:
        selected = [e for e in playable if e["event_type"] in ("2점", "3점", "자유투")]
    elif "3점슛" in preset:
        selected = [e for e in playable if e["event_type"] == "3점"]
    elif "어시스트" in preset:
        selected = [e for e in playable if e["event_type"] in ("2점", "3점", "자유투", "어시스트", "스틸", "블록")]
    else:
        selected = playable[:12]

    if not selected:
        st.info("선택한 구성에 해당하는 장면이 없습니다. 다른 구성을 선택해 보세요.")
        return

    clips_data = [
        {
            "yt": c["youtube_id"],
            "start": max(0, int(c["timestamp_sec"]) - 3),
            "end": int(c["timestamp_sec"]) + 4,
            "label": f"{c['event_type']}{(' (+' + str(c['points']) + '점)') if c['points'] > 0 else ''}",
            "memo": c.get("memo", ""),
            "tour": c.get("tournament", ""),
        }
        for c in selected[:12]
    ]
    clips_json = json.dumps(clips_data, ensure_ascii=False)
    player_title = html_lib.escape(f"{player_row['team_name']} #{player_row['jersey_no']} {player_row['name_display']}")

    reel_html = f"""
    <div style="background:#0F172A; border-radius:14px; padding:14px; color:#FFF; font-family:sans-serif; border:1px solid #334155;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
            <div>
                <span style="background:#EA580C; color:#FFF; font-size:11px; font-weight:800; padding:3px 8px; border-radius:999px;">AUTO HIGHLIGHT REEL</span>
                <span style="font-size:16px; font-weight:800; margin-left:8px;">🏀 {player_title}</span>
            </div>
            <div style="display:flex; gap:6px; align-items:center;">
                <button onclick="prevClip()" style="background:#334155;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">◀ 이전</button>
                <span id="clipCounter" style="font-size:13px; font-weight:800; color:#FBBF24;">1 / {len(clips_data)}</span>
                <button onclick="nextClip()" style="background:#EA580C;color:#fff;border:none;padding:5px 10px;border-radius:8px;cursor:pointer;font-weight:700;">다음 ▶</button>
            </div>
        </div>
        <div id="ytReelPlayer" style="width:100%; height:360px; border-radius:10px; overflow:hidden; background:#000;"></div>
        <div id="lowerThird" style="margin-top:10px; background:rgba(255,255,255,0.08); border-left:4px solid #EA580C; padding:10px 14px; border-radius:8px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
            <div id="clipTitle" style="font-size:14px; font-weight:800; color:#FBBF24;"></div>
            <div id="clipMemo" style="font-size:12.5px; color:#CBD5E1;"></div>
        </div>
        <div id="clipPills" style="display:flex; flex-wrap:wrap; gap:6px; margin-top:10px;"></div>
    </div>
    <script>
    const clips = {clips_json};
    let idx = 0;
    let player = null;
    let watcher = null;

    function renderMeta() {{
        const c = clips[idx];
        document.getElementById('clipCounter').innerText = (idx + 1) + ' / ' + clips.length;
        document.getElementById('clipTitle').innerText = '▶ ' + c.label + '  (' + c.tour + ')';
        document.getElementById('clipMemo').innerText = c.memo;
        const wrap = document.getElementById('clipPills');
        wrap.innerHTML = '';
        clips.forEach((item, i) => {{
            const b = document.createElement('button');
            b.innerText = (i + 1) + '. ' + item.label;
            b.style.cssText = 'border:none; padding:4px 9px; border-radius:8px; font-size:12px; font-weight:700; cursor:pointer;' +
                (i === idx ? 'background:#EA580C; color:#FFF;' : 'background:#1E293B; color:#CBD5E1;');
            b.onclick = () => loadClip(i, true);
            wrap.appendChild(b);
        }});
    }}

    function loadClip(i, autoplay) {{
        idx = (i + clips.length) % clips.length;
        renderMeta();
        if (!player || !player.loadVideoById) return;
        const c = clips[idx];
        const cfg = {{ videoId: c.yt, startSeconds: c.start, endSeconds: c.end }};
        if (autoplay) player.loadVideoById(cfg);
        else player.cueVideoById(cfg);
    }}
    function nextClip() {{ loadClip(idx + 1, true); }}
    function prevClip() {{ loadClip(idx - 1, true); }}

    var tag = document.createElement('script');
    tag.src = "https://www.youtube.com/iframe_api";
    document.head.appendChild(tag);

    window.onYouTubeIframeAPIReady = function() {{
        const c = clips[0];
        player = new YT.Player('ytReelPlayer', {{
            width: '100%',
            height: '360',
            videoId: c.yt,
            playerVars: {{ start: c.start, end: c.end, rel: 0, playsinline: 1 }},
            events: {{
                onReady: () => {{ renderMeta(); }},
                onStateChange: (ev) => {{
                    if (ev.data === YT.PlayerState.ENDED) {{
                        if (idx + 1 < clips.length) loadClip(idx + 1, true);
                    }}
                }}
            }}
        }});
    }};
    renderMeta();
    </script>
    """
    components.html(reel_html, height=535)
    st.caption(f"💡 총 **{len(clips_data)}개 장면(약 {len(clips_data)*7}초)**이 1개의 하이라이트 릴로 자동 연속 재생됩니다.")

    # 로컬 환경(yt-dlp + imageio_ffmpeg 존재 시)에서 실제 MP4 파일 생성·다운로드 지원
    has_local_tools = False
    try:
        import imageio_ffmpeg  # noqa: F401
        import yt_dlp  # noqa: F401
        has_local_tools = True
    except Exception:
        has_local_tools = False

    if has_local_tools:
        reel_state_key = f"mp4_reel_{key_prefix}_{player_row['player_id']}_{preset}"
        c_btn1, c_btn2 = st.columns([1.4, 2.0])
        with c_btn1:
            if st.button("🎬 1분 하이라이트 MP4 파일 생성", key=f"{key_prefix}_mk_mp4_{player_row['player_id']}", type="primary", use_container_width=True):
                with st.spinner("선택한 장면을 자동 컷 편집해 MP4로 합치는 중... (약 30~60초)"):
                    try:
                        st.session_state[reel_state_key] = _build_local_mp4_reel(selected, player_title)
                        st.success("하이라이트 MP4 생성 완료! 우측 버튼으로 저장하세요.")
                    except Exception as ex:
                        st.error(f"MP4 생성 중 오류: {ex}")
        with c_btn2:
            if st.session_state.get(reel_state_key):
                safe_mp4 = f"HoopStat_Highlight_{player_row['team_name']}_{player_row['jersey_no']}_{player_row['name_display']}.mp4".replace(" ", "_")
                st.download_button(
                    "📥 완성된 하이라이트 MP4 다운로드",
                    data=st.session_state[reel_state_key],
                    file_name=safe_mp4,
                    mime="video/mp4",
                    use_container_width=True,
                    key=f"{key_prefix}_dl_mp4_{player_row['player_id']}",
                )


def _build_radar_svg(axes: list, series: list, title: str) -> str:
    """최대 4개 팀/선수를 6각형 SVG 레이더 차트로 시각화한다 (의존성 0, 즉시 렌더링)."""
    import math

    W, H = 480, 420
    cx, cy, R = 240, 200, 138
    n = len(axes)
    colors = [
        ("#EA580C", "rgba(234, 88, 12, 0.24)"),
        ("#2563EB", "rgba(37, 99, 235, 0.22)"),
        ("#10B981", "rgba(16, 185, 129, 0.22)"),
        ("#8B5CF6", "rgba(139, 92, 246, 0.22)"),
    ]

    # 동심 다각형 그리드 (25%, 50%, 75%, 100%)
    grid_svg = []
    for lvl in (0.25, 0.5, 0.75, 1.0):
        pts = []
        for i in range(n):
            ang = -math.pi / 2 + (2 * math.pi * i / n)
            pts.append(f"{cx + R * lvl * math.cos(ang):.1f},{cy + R * lvl * math.sin(ang):.1f}")
        grid_svg.append(
            f"<polygon points='{' '.join(pts)}' fill='none' stroke='#334155' stroke-width='1.2' stroke-dasharray='{'' if lvl==1.0 else '4,3'}'/>"
        )

    # 축선 & 라벨
    axis_svg = []
    for i, ax_lbl in enumerate(axes):
        ang = -math.pi / 2 + (2 * math.pi * i / n)
        x_end = cx + R * math.cos(ang)
        y_end = cy + R * math.sin(ang)
        axis_svg.append(f"<line x1='{cx}' y1='{cy}' x2='{x_end:.1f}' y2='{y_end:.1f}' stroke='#475569' stroke-width='1'/>")
        lx = cx + (R + 28) * math.cos(ang)
        ly = cy + (R + 22) * math.sin(ang)
        anchor = "middle"
        if math.cos(ang) > 0.25:
            anchor = "start"
        elif math.cos(ang) < -0.25:
            anchor = "end"
        axis_svg.append(
            f"<text x='{lx:.1f}' y='{ly + 4:.1f}' fill='#E2E8F0' font-size='12.5' font-weight='700' text-anchor='{anchor}'>{html_lib.escape(ax_lbl)}</text>"
        )

    # 데이터 폴리곤
    poly_svg = []
    legend_items = []
    for s_idx, s in enumerate(series[:4]):
        stroke_c, fill_c = colors[s_idx % len(colors)]
        pts = []
        dots = []
        for i, ratio in enumerate(s["ratios"]):
            r_clamped = max(0.08, min(1.0, float(ratio)))
            ang = -math.pi / 2 + (2 * math.pi * i / n)
            px = cx + R * r_clamped * math.cos(ang)
            py = cy + R * r_clamped * math.sin(ang)
            pts.append(f"{px:.1f},{py:.1f}")
            dots.append(f"<circle cx='{px:.1f}' cy='{py:.1f}' r='4.2' fill='{stroke_c}' stroke='#0F172A' stroke-width='1.4'/>")
        poly_svg.append(f"<polygon points='{' '.join(pts)}' fill='{fill_c}' stroke='{stroke_c}' stroke-width='2.6'/>")
        poly_svg.extend(dots)
        legend_items.append(
            f"<span style='display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:700;color:#F8FAFC;'>"
            f"<span style='width:10px;height:10px;border-radius:50%;background:{stroke_c};display:inline-block;'></span>"
            f"{html_lib.escape(s['name'])}</span>"
        )

    return f"""
    <div style="background:#0F172A; border-radius:14px; padding:16px; border:1px solid #334155; text-align:center;">
        <div style="color:#FBBF24; font-size:14px; font-weight:800; margin-bottom:6px;">{html_lib.escape(title)}</div>
        <div style="display:flex; justify-content:center; gap:14px; flex-wrap:wrap; margin-bottom:6px;">{''.join(legend_items)}</div>
        <svg viewBox="0 0 {W} {H}" style="width:100%; max-width:460px; height:auto;">
            {''.join(grid_svg)}
            {''.join(axis_svg)}
            {''.join(poly_svg)}
        </svg>
    </div>
    """


def render_radar_comparison(db_module):
    """Swish 스타일 최대 4개 팀·선수 동시 레이더 차트 & 나란히 비교 스튜디오."""
    st.caption("💡 **최대 4개 팀 또는 선수**를 동시에 선택해 6각형 레이더 차트와 핵심 스탯 표로 한눈에 비교합니다.")
    cmp_mode = st.radio("비교 대상", ["🏀 팀 전력 비교 (최대 4팀)", "🎯 선수 능력치 비교 (최대 4명)"], horizontal=True, key="cmp_mode_radio")

    if "팀 전력" in cmp_mode:
        all_t = db_module.get_team_rankings()
        if len(all_t) < 2:
            st.info("비교할 팀이 2팀 이상 필요합니다.")
            return
        t_labels = [f"{t['team_name']} ({t['category']} · {t['wins']}승{t['losses']}패)" for t in all_t]
        picked = st.multiselect(
            "비교할 팀 선택 (2~4팀)",
            t_labels,
            default=t_labels[:min(3, len(t_labels))],
            max_selections=4,
            key="cmp_team_pick",
        )
        if len(picked) < 2:
            st.warning("2팀 이상 선택하면 레이더 비교 차트가 표시됩니다.")
            return
        sel_rows = [all_t[t_labels.index(lbl)] for lbl in picked]
        axes = ["평균득점", "승률(%)", "리바운드", "어시스트", "스틸", "3점슛"]
        max_pts = max(1.0, max(r["avg_pts"] for r in sel_rows))
        max_reb = max(1.0, max(r["reb"] / max(1, r["games"]) for r in sel_rows))
        max_ast = max(1.0, max(r["ast"] / max(1, r["games"]) for r in sel_rows))
        max_stl = max(1.0, max(r["stl"] / max(1, r["games"]) for r in sel_rows))
        max_fg3 = max(1.0, max(r["fg3"] / max(1, r["games"]) for r in sel_rows))

        series = []
        tbl_rows = []
        for r in sel_rows:
            g = max(1, r["games"])
            reb_pg = round(r["reb"] / g, 1)
            ast_pg = round(r["ast"] / g, 1)
            stl_pg = round(r["stl"] / g, 1)
            fg3_pg = round(r["fg3"] / g, 1)
            series.append({
                "name": f"{r['team_name']} ({r['category']})",
                "ratios": [
                    r["avg_pts"] / max_pts,
                    r["win_rate"] / 100.0,
                    reb_pg / max_reb,
                    ast_pg / max_ast,
                    stl_pg / max_stl,
                    fg3_pg / max_fg3,
                ],
            })
            tbl_rows.append({
                "팀명": r["team_name"],
                "종별": r["category"],
                "전적": f"{r['wins']}승 {r['losses']}패 ({r['win_rate']}%)",
                "평균득점": r["avg_pts"],
                "평균실점": r["avg_allowed"],
                "득실차": r["pt_diff"],
                "평균리바": reb_pg,
                "평균어시": ast_pg,
                "평균스틸": stl_pg,
                "평균3점": fg3_pg,
            })

        c1, c2 = st.columns([1.05, 1.25])
        with c1:
            st.markdown(_build_radar_svg(axes, series, "🏀 팀 전력 6각 레이더 비교"), unsafe_allow_html=True)
        with c2:
            st.markdown("##### 📊 선택 팀 상세 지표 비교")
            st.dataframe(pd.DataFrame(tbl_rows), use_container_width=True, hide_index=True)
    else:
        all_p = db_module.get_player_stats_summary(include_unknown=False, sort_by="득점순", rank_mode="평균")
        if len(all_p) < 2:
            st.info("비교할 선수가 2명 이상 필요합니다.")
            return
        p_labels = [f"{p['team_name']} #{p['jersey_no']} {p['name_display']} ({p['category']} · 평균 {p['ppg']}점)" for p in all_p]
        picked = st.multiselect(
            "비교할 선수 선택 (2~4명)",
            p_labels,
            default=p_labels[:min(3, len(p_labels))],
            max_selections=4,
            key="cmp_player_pick",
        )
        if len(picked) < 2:
            st.warning("2명 이상 선택하면 선수 능력치 레이더 비교 차트가 표시됩니다.")
            return
        sel_rows = [all_p[p_labels.index(lbl)] for lbl in picked]
        axes = ["평균득점", "야투율(%)", "리바운드", "어시스트", "스틸", "공헌도(EFF)"]
        max_ppg = max(1.0, max(r["ppg"] for r in sel_rows))
        max_rpg = max(1.0, max(r["rpg"] for r in sel_rows))
        max_apg = max(1.0, max(r["apg"] for r in sel_rows))
        max_spg = max(1.0, max(r["spg"] for r in sel_rows))
        max_eff = max(1.0, max(max(0.0, r["eff_pg"]) for r in sel_rows))

        series = []
        tbl_rows = []
        for r in sel_rows:
            series.append({
                "name": f"{r['team_name']} #{r['jersey_no']} {r['name_display']}",
                "ratios": [
                    r["ppg"] / max_ppg,
                    r["fg_pct_val"] / 100.0,
                    r["rpg"] / max_rpg,
                    r["apg"] / max_apg,
                    r["spg"] / max_spg,
                    max(0.0, r["eff_pg"]) / max_eff,
                ],
            })
            tbl_rows.append({
                "선수": f"#{r['jersey_no']} {r['name_display']}",
                "소속팀": r["team_name"],
                "종별": r["category"],
                "경기": r["games_played"],
                "평균득점": r["ppg"],
                "야투(FG%)": r["fg_str"],
                "3점(%)": r["fg3_str"],
                "FT(%)": r["ft_str"],
                "평균리바": r["rpg"],
                "평균어시": r["apg"],
                "평균스틸": r["spg"],
                "평균공헌도": r["eff_pg"],
            })

        c1, c2 = st.columns([1.05, 1.25])
        with c1:
            st.markdown(_build_radar_svg(axes, series, "🎯 선수 능력치 6각 레이더 비교"), unsafe_allow_html=True)
        with c2:
            st.markdown("##### 📊 선택 선수 상세 스탯 비교")
            st.dataframe(pd.DataFrame(tbl_rows), use_container_width=True, hide_index=True)
