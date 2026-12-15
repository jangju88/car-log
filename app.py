import base64
import io
import os
from datetime import datetime
import pandas as pd
import streamlit as st

try:
    import requests
except ImportError:
    requests = None

st.set_page_config(
    page_title="업무용차량 운행기록 시스템 v2",
    page_icon="🚗",
    layout="wide",
)

VEHICLES_CSV = "vehicles.csv"
LOGS_CSV = "logs.csv"

DEFAULT_PARKING_NAME = "DNS미음공장 주차장"
DEFAULT_LAT = 35.19922722781245
DEFAULT_LON = 128.66763934373185

V_COLS = ["plate", "model", "dept"]
L_COLS = [
    "plate",
    "start",
    "end",
    "driver",
    "state",
    "origin",
    "visit",
    "dest",
    "odo_start",
    "odo_end",
    "team",
    "status",
    "depart_time",
    "parking_name",
    "lat",
    "lon",
    "odometer",
]


def gh_enabled() -> bool:
    if requests is None:
        return False
    try:
        return all(
            k in st.secrets and bool(st.secrets[k])
            for k in ["GITHUB_TOKEN", "GITHUB_REPO"]
        )
    except Exception:
        return False


def gh_headers() -> dict:
    return {
        "Authorization": f"Bearer {st.secrets['GITHUB_TOKEN']}",
        "Accept": "application/vnd.github+json",
    }


def gh_get_file(path: str):
    repo = st.secrets["GITHUB_REPO"]
    branch = st.secrets.get("GITHUB_BRANCH", "main")
    r = requests.get(
        f"https://api.github.com/repos/{repo}/contents/{path}",
        headers=gh_headers(),
        params={"ref": branch},
        timeout=15,
    )
    if r.status_code == 200:
        data = r.json()
        return base64.b64decode(data["content"]), data["sha"]
    return None, None


def gh_put_file(path: str, content_bytes: bytes, message: str, sha: str | None = None):
    repo = st.secrets["GITHUB_REPO"]
    branch = st.secrets.get("GITHUB_BRANCH", "main")
    payload = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    r = requests.put(
        f"https://api.github.com/repos/{repo}/contents/{path}",
        headers=gh_headers(),
        json=payload,
        timeout=15,
    )
    r.raise_for_status()
    return r.json()["content"]["sha"]


def read_csv_auto(src):
    if isinstance(src, (bytes, bytearray)):
        for enc in ("utf-8-sig", "cp949"):
            try:
                return pd.read_csv(io.BytesIO(src), encoding=enc)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(io.BytesIO(src))
    try:
        return pd.read_csv(src, encoding="utf-8-sig")
    except UnicodeDecodeError:
        if hasattr(src, "seek"):
            src.seek(0)
        return pd.read_csv(src, encoding="cp949")


def parse_vehicles_csv(src):
    df = read_csv_auto(src)
    for c in V_COLS:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].fillna("").astype(str).str.strip()
    df = df[df["plate"] != ""].drop_duplicates(subset=["plate"], keep="last")
    return df[V_COLS].to_dict(orient="records")


def parse_logs_csv(src):
    df = read_csv_auto(src)
    str_cols = [
        "plate",
        "start",
        "end",
        "driver",
        "state",
        "origin",
        "visit",
        "dest",
        "team",
        "status",
        "depart_time",
        "parking_name",
    ]
    for c in str_cols:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].fillna("").astype(str).str.strip()

    for c in ["odo_start", "odo_end", "odometer"]:
        if c not in df.columns:
            df[c] = 0
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)

    df["lat"] = (
        pd.to_numeric(df["lat"], errors="coerce").fillna(DEFAULT_LAT)
        if "lat" in df.columns
        else DEFAULT_LAT
    )
    df["lon"] = (
        pd.to_numeric(df["lon"], errors="coerce").fillna(DEFAULT_LON)
        if "lon" in df.columns
        else DEFAULT_LON
    )

    empty_status = df["status"] == ""
    df.loc[empty_status & (df["state"] == "운행중"), "status"] = "운행중"
    df.loc[empty_status & (df["state"] != "운행중"), "status"] = "대기"

    zero_odo = df["odometer"] == 0
    df.loc[zero_odo & (df["odo_end"] > 0), "odometer"] = df.loc[zero_odo, "odo_end"]
    df.loc[
        (df["odometer"] == 0) & (df["odo_start"] > 0), "odometer"
    ] = df.loc[(df["odometer"] == 0) & (df["odo_start"] > 0), "odo_start"]

    return df[L_COLS].to_dict(orient="records")


def load_dataset(path: str, parser, sha_key: str):
    if gh_enabled():
        try:
            raw, sha = gh_get_file(path)
            st.session_state[sha_key] = sha
            if raw is not None:
                return parser(raw)
        except Exception:
            pass
    if os.path.exists(path):
        return parser(path)
    return []


def save_logs_csv(msg="Update logs.csv"):
    df = pd.DataFrame(st.session_state.logs, columns=L_COLS)[L_COLS]
    csv_bytes = df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
    with open(LOGS_CSV, "wb") as f:
        f.write(csv_bytes)
    if gh_enabled():
        try:
            st.session_state["l_sha"] = gh_put_file(
                LOGS_CSV, csv_bytes, msg, st.session_state.get("l_sha")
            )
        except Exception as e:
            st.warning(f"로컬 logs.csv 저장 완료 / GitHub 동기화 실패: {e}")


def build_vehicle_views(vehicles_master: list[dict], logs_data: list[dict]) -> list[dict]:
    latest_by_plate: dict[str, dict] = {}
    for row in logs_data:
        p = row.get("plate", "").strip()
        if p and p not in latest_by_plate:
            latest_by_plate[p] = row

    views = []
    for v in vehicles_master:
        p = v["plate"]
        latest = latest_by_plate.get(p, {})
        is_running = latest.get("status") == "운행중" or latest.get("state") == "운행중"
        views.append(
            {
                "plate": p,
                "model": v["model"],
                "dept": v["dept"] or "기타",
                "team": latest.get("team", ""),
                "status": "운행중" if is_running else "대기",
                "driver": latest.get("driver", "") if is_running else "",
                "depart_time": latest.get("depart_time", "") if is_running else "",
                "parking_name": latest.get("parking_name", "") or DEFAULT_PARKING_NAME,
                "lat": float(latest.get("lat", DEFAULT_LAT)),
                "lon": float(latest.get("lon", DEFAULT_LON)),
                "odometer": int(latest.get("odometer", 0) or 0),
            }
        )
    return views


for k, default in [
    ("v_sha", None),
    ("l_sha", None),
    ("page_mode", "list"),
    ("selected_plate", None),
    ("selected_dept", "전체"),
]:
    if k not in st.session_state:
        st.session_state[k] = default

if "vehicles_master" not in st.session_state:
    st.session_state.vehicles_master = load_dataset(
        VEHICLES_CSV, parse_vehicles_csv, "v_sha"
    )
if "logs" not in st.session_state:
    st.session_state.logs = load_dataset(LOGS_CSV, parse_logs_csv, "l_sha")

# --- 글자 크기 동일(14px) 및 상태별 색상 스타일 ---
st.markdown(
    """
    <style>
    html, body, [class*="css"],
    .stMarkdown, .stMarkdown p, .stMarkdown div, .stMarkdown span, .stMarkdown strong,
    .stButton button, .stTextInput input, .stNumberInput input, .stSelectbox div,
    [data-testid="stMetricLabel"], [data-testid="stMetricValue"] {
        font-size: 14px !important;
        line-height: 1.45 !important;
    }
    .status-running {
        color: #dc2626 !important;
        font-weight: 700 !important;
    }
    .status-waiting {
        color: #059669 !important;
        font-weight: 700 !important;
    }
    .v-card {
        border: 1px solid #e5e7eb;
        border-radius: 10px;
        padding: 12px 14px;
        background: #ffffff;
        margin-bottom: 8px;
    }
    .v-card.running {
        border-left: 4px solid #dc2626;
    }
    .v-card.waiting {
        border-left: 4px solid #059669;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    "<div style='text-align:center;'>"
    "<div style='color:#1d5fd6;font-weight:800;'>DN SOLUTIONS</div>"
    "<div>업무용차량 운행기록 시스템 v2</div>"
    "</div>",
    unsafe_allow_html=True,
)

vehicles = build_vehicle_views(st.session_state.vehicles_master, st.session_state.logs)
logs = st.session_state.logs

# =========================================================
# 1. 차량 대여 화면
# =========================================================
if st.session_state.page_mode == "rental":
    v = next((x for x in vehicles if x["plate"] == st.session_state.selected_plate), None)
    if st.button("← 목록으로", use_container_width=True):
        st.session_state.page_mode = "list"
        st.rerun()

    if v:
        st.markdown(
            f"<div>🚗 차량 대여 — {v['model']} ({v['plate']}) | "
            f"<span class='status-waiting'>● 대기</span></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div>부서(dept): {v['dept']} | 주차위치: {v['parking_name']} | "
            f"현재 계기판: {v['odometer']:,} km</div>",
            unsafe_allow_html=True,
        )
        with st.form("rental_form"):
            team = st.text_input("소속팀명 *", value=v["team"])
            driver = st.text_input("운전자 *", placeholder="운전자 성명")
            origin = st.text_input("출발지", value="DNS미음공장")
            visit = st.text_input("방문지", placeholder="방문할 거래처/장소")
            dest = st.text_input("도착지", value="DNS미음공장")
            parking_name = st.text_input("주차위치", value=v["parking_name"])
            odo_s = st.number_input("출발 계기판(km)", value=int(v["odometer"]), min_value=0, step=1)

            if (
                st.form_submit_button("대여 시작", type="primary", use_container_width=True)
                and team.strip()
                and driver.strip()
            ):
                now = datetime.now()
                start_str = now.strftime("%Y-%m-%d %H:%M")
                depart_str = now.strftime("%H:%M")
                logs.insert(
                    0,
                    {
                        "plate": v["plate"],
                        "start": start_str,
                        "end": "운행중",
                        "driver": driver.strip(),
                        "state": "운행중",
                        "origin": origin.strip(),
                        "visit": visit.strip(),
                        "dest": dest.strip(),
                        "odo_start": int(odo_s),
                        "odo_end": int(odo_s),
                        "team": team.strip(),
                        "status": "운행중",
                        "depart_time": depart_str,
                        "parking_name": parking_name.strip() or DEFAULT_PARKING_NAME,
                        "lat": v["lat"],
                        "lon": v["lon"],
                        "odometer": int(odo_s),
                    },
                )
                save_logs_csv(f"Rental start: {v['plate']}")
                st.session_state.page_mode = "list"
                st.rerun()

# =========================================================
# 2. 차량 상세 / 반납 화면
# =========================================================
elif st.session_state.page_mode == "detail":
    v = next((x for x in vehicles if x["plate"] == st.session_state.selected_plate), None)
    if st.button("← 목록으로", use_container_width=True):
        st.session_state.page_mode = "list"
        st.rerun()

    if v:
        is_run = v["status"] == "운행중"
        st_cls = "status-running" if is_run else "status-waiting"
        st_txt = "운행중" if is_run else "운행대기"
        st.markdown(
            f"<div>{v['model']} ({v['plate']}) · "
            f"<span class='{st_cls}'>● {st_txt}</span></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div>소속팀: {v['team'] or '-'} | 운전자: {v['driver'] or '-'} | "
            f"주차위치: {v['parking_name']} ({v['lat']}, {v['lon']})</div>",
            unsafe_allow_html=True,
        )
        st.map(pd.DataFrame({"lat": [v["lat"]], "lon": [v["lon"]]}), zoom=14, height=240)

        with st.form("ret_form"):
            team = st.text_input("소속팀명", value=v["team"])
            driver = st.text_input("운전자", value=v["driver"])
            state = st.selectbox("운행 상태", ["완료", "운행중"], index=0)
            origin = st.text_input("출발지", value="DNS미음공장")
            visit = st.text_input("방문지", value="")
            dest = st.text_input("도착지", value="DNS미음공장")
            parking_name = st.text_input("반납/주차 위치", value=v["parking_name"])
            odo_s = st.number_input("출발 계기판(km)", value=int(v["odometer"]), min_value=0, step=1)
            odo_e = st.number_input("도착 계기판(km)", value=int(v["odometer"]) + 10, min_value=0, step=1)

            if st.form_submit_button("반납 / 기록 저장", type="primary", use_container_width=True) and driver.strip():
                now = datetime.now()
                now_str = now.strftime("%Y-%m-%d %H:%M")
                is_still_running = state == "운행중"
                next_status = "운행중" if is_still_running else "대기"
                next_depart = now.strftime("%H:%M") if is_still_running else ""

                target = next(
                    (x for x in logs if x["plate"] == v["plate"] and x["state"] == "운행중"),
                    None,
                )
                if target and not is_still_running:
                    target.update(
                        {
                            "end": now_str,
                            "state": "완료",
                            "driver": driver.strip(),
                            "origin": origin.strip() or target.get("origin", ""),
                            "visit": visit.strip() or target.get("visit", ""),
                            "dest": dest.strip(),
                            "odo_end": int(odo_e),
                            "team": team.strip() or target.get("team", ""),
                            "status": "대기",
                            "depart_time": "",
                            "parking_name": parking_name.strip() or DEFAULT_PARKING_NAME,
                            "odometer": int(odo_e),
                        }
                    )
                else:
                    logs.insert(
                        0,
                        {
                            "plate": v["plate"],
                            "start": now_str,
                            "end": "운행중" if is_still_running else now_str,
                            "driver": driver.strip(),
                            "state": state,
                            "origin": origin.strip(),
                            "visit": visit.strip(),
                            "dest": dest.strip(),
                            "odo_start": int(odo_s),
                            "odo_end": int(odo_e),
                            "team": team.strip(),
                            "status": next_status,
                            "depart_time": next_depart,
                            "parking_name": parking_name.strip() or DEFAULT_PARKING_NAME,
                            "lat": v["lat"],
                            "lon": v["lon"],
                            "odometer": int(odo_e),
                        },
                    )
                save_logs_csv(f"Log update: {v['plate']} ({next_status})")
                st.rerun()

        st.markdown("<div><strong>차량 운행 이력</strong></div>", unsafe_allow_html=True)
        for item in [x for x in logs if x["plate"] == v["plate"]]:
            dist = max(0, int(item.get("odo_end", 0)) - int(item.get("odo_start", 0)))
            is_log_run = item.get("state") == "운행중"
            log_cls = "status-running" if is_log_run else "status-waiting"
            st.markdown(
                f"<div class='v-card'>"
                f"<div><strong>{item['start']} | {item['driver']}</strong> "
                f"<span class='{log_cls}'>({item['state']})</span> — 종료: {item['end']}</div>"
                f"<div>소속팀: {item.get('team', '-')} | 출발: {item['origin']}, 방문: {item['visit']}, 도착: {item['dest']}</div>"
                f"<div>운행거리: {dist} km (출발 {item['odo_start']} / 도착 {item['odo_end']})</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

# =========================================================
# 3. 현황 목록 화면
# =========================================================
else:
    dept = st.session_state.selected_dept
    dept_v = vehicles if dept == "전체" else [v for v in vehicles if v["dept"] == dept]

    total_cnt = len(dept_v)
    running_cnt = sum(1 for v in dept_v if v["status"] == "운행중")
    waiting_cnt = sum(1 for v in dept_v if v["status"] != "운행중")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            f"<div class='v-card' style='text-align:center;'>"
            f"<div>전체</div><div><strong>{total_cnt}</strong></div></div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f"<div class='v-card running' style='text-align:center;'>"
            f"<div class='status-running'>운행중</div>"
            f"<div class='status-running'>{running_cnt}</div></div>",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f"<div class='v-card waiting' style='text-align:center;'>"
            f"<div class='status-waiting'>운행대기</div>"
            f"<div class='status-waiting'>{waiting_cnt}</div></div>",
            unsafe_allow_html=True,
        )

    d_cols = st.columns(6)
    for i, d in enumerate(["전체", "통합공용", "품질본부", "CS본부", "의전", "기타"]):
        if d_cols[i].button(d, type="primary" if dept == d else "secondary", key=f"d_{d}"):
            st.session_state.selected_dept = d
            st.rerun()

    q = st.text_input("차량번호·차종·운전자 검색").strip().lower()
    filtered = [
        v
        for v in dept_v
        if not q
        or q in f"{v['plate']} {v['model']} {v['driver']} {v['team']}".lower()
    ]

    cols = st.columns(3)
    for idx, v in enumerate(filtered):
        is_run = v["status"] == "운행중"
        card_cls = "running" if is_run else "waiting"
        st_cls = "status-running" if is_run else "status-waiting"
        st_label = "운행중" if is_run else "운행대기"
        sub_info = (
            f"{v['driver']} · {v['depart_time']} 출발"
            if is_run and v["driver"]
            else f"주차: {v['parking_name']}"
        )
        with cols[idx % 3]:
            st.markdown(
                f"<div class='v-card {card_cls}'>"
                f"<div><strong>{v['plate']}</strong> {v['model']} "
                f"<span class='{st_cls}'>({st_label})</span></div>"
                f"<div>{v['team'] or '-'}</div>"
                f"<div>{sub_info}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
            if st.button(
                f"{v['plate']} {'상세보기' if is_run else '대여하기'}",
                key=f"b_{idx}_{v['plate']}",
                use_container_width=True,
            ):
                st.session_state.selected_plate = v["plate"]
                st.session_state.page_mode = "detail" if is_run else "rental"
                st.rerun()

    with st.expander("logs.csv 업로드 / 다운로드"):
        up_l = st.file_uploader("logs.csv 업로드", type=["csv"], key="up_logs")
        if up_l and st.button("logs.csv 적용 및 저장"):
            st.session_state.logs = parse_logs_csv(up_l)
            save_logs_csv("Upload logs.csv")
            st.rerun()
        if logs:
            l_bytes = (
                pd.DataFrame(logs, columns=L_COLS)[L_COLS]
                .to_csv(index=False, encoding="utf-8-sig")
                .encode("utf-8-sig")
            )
            st.download_button("logs.csv 다운로드", l_bytes, "logs.csv", "text/csv")
