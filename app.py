import base64
import io
import os
from datetime import datetime
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="업무용차량 운행기록 시스템 v2", page_icon="🚗", layout="wide")

VEHICLES_CSV = "vehicles.csv"
LOGS_CSV = "logs.csv"
V_COLS = ["plate", "model", "dept", "team", "status", "driver", "depart_time", "parking_name", "lat", "lon", "odometer"]
L_COLS = ["plate", "start", "end", "driver", "state", "origin", "visit", "dest", "odo_start", "odo_end"]


def gh_enabled() -> bool:
    return all(k in st.secrets and st.secrets[k] for k in ["GITHUB_TOKEN", "GITHUB_REPO"])


def gh_headers() -> dict:
    return {
        "Authorization": f"Bearer {st.secrets['GITHUB_TOKEN']}",
        "Accept": "application/vnd.github+json",
    }


def gh_get_file(path: str):
    repo = st.secrets["GITHUB_REPO"]
    branch = st.secrets.get("GITHUB_BRANCH", "main")
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    r = requests.get(url, headers=gh_headers(), params={"ref": branch}, timeout=15)
    if r.status_code == 200:
        data = r.json()
        raw = base64.b64decode(data["content"])
        return raw, data["sha"]
    return None, None


def gh_put_file(path: str, content_bytes: bytes, message: str, sha: str | None = None):
    repo = st.secrets["GITHUB_REPO"]
    branch = st.secrets.get("GITHUB_BRANCH", "main")
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    payload = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    r = requests.put(url, headers=gh_headers(), json=payload, timeout=15)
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
    for c in ["driver", "depart_time", "parking_name", "team", "dept", "status"]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce").fillna(35.199227)
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce").fillna(128.667639)
    df["odometer"] = pd.to_numeric(df["odometer"], errors="coerce").fillna(0).astype(int)
    return df[V_COLS].to_dict(orient="records")


def parse_logs_csv(src):
    df = read_csv_auto(src)
    for c in ["plate", "start", "end", "driver", "state", "origin", "visit", "dest"]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["odo_start"] = pd.to_numeric(df["odo_start"], errors="coerce").fillna(0).astype(int)
    df["odo_end"] = pd.to_numeric(df["odo_end"], errors="coerce").fillna(0).astype(int)
    return df[L_COLS].to_dict(orient="records")


def load_dataset(path: str, parser, sha_key: str):
    if gh_enabled():
        raw, sha = gh_get_file(path)
        st.session_state[sha_key] = sha
        if raw is not None:
            return parser(raw)
    if os.path.exists(path):
        return parser(path)
    return []


def sync_csv(path: str, df: pd.DataFrame, sha_key: str, msg: str):
    csv_bytes = df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
    with open(path, "wb") as f:
        f.write(csv_bytes)
    if gh_enabled():
        new_sha = gh_put_file(path, csv_bytes, msg, st.session_state.get(sha_key))
        st.session_state[sha_key] = new_sha


def save_vehicles_csv(msg="Update vehicles.csv"):
    sync_csv(VEHICLES_CSV, pd.DataFrame(st.session_state.vehicles)[V_COLS], "v_sha", msg)


def save_logs_csv(msg="Update logs.csv"):
    sync_csv(LOGS_CSV, pd.DataFrame(st.session_state.logs)[L_COLS], "l_sha", msg)


if "v_sha" not in st.session_state:
    st.session_state.v_sha = None
if "l_sha" not in st.session_state:
    st.session_state.l_sha = None
if "vehicles" not in st.session_state:
    st.session_state.vehicles = load_dataset(VEHICLES_CSV, parse_vehicles_csv, "v_sha")
if "logs" not in st.session_state:
    st.session_state.logs = load_dataset(LOGS_CSV, parse_logs_csv, "l_sha")
if "page_mode" not in st.session_state:
    st.session_state.page_mode = "list"
if "selected_plate" not in st.session_state:
    st.session_state.selected_plate = None
if "selected_dept" not in st.session_state:
    st.session_state.selected_dept = "전체"

st.markdown("<div style='text-align:center;'><h2 style='color:#1d5fd6;margin-bottom:0;'>DN SOLUTIONS</h2><div>업무용차량 운행기록 시스템 v2</div></div>", unsafe_allow_html=True)

vehicles = st.session_state.vehicles
logs = st.session_state.logs

if st.session_state.page_mode == "rental":
    v = next((x for x in vehicles if x["plate"] == st.session_state.selected_plate), None)
    if st.button("← 목록으로", use_container_width=True):
        st.session_state.page_mode = "list"
        st.rerun()
    if v:
        st.subheader(f"🚗 차량 대여 — {v['model']} ({v['plate']})")
        with st.form("rental_form"):
            team = st.text_input("소속팀명 *", value=v["team"])
            driver = st.text_input("운전자 *", placeholder="운전자 이름")
            origin = st.text_input("출발지", value="DNS미음공장")
            visit = st.text_input("방문지")
            dest = st.text_input("도착지", value="DNS미음공장")
            odo_s = st.number_input("출발 계기판(km)", value=int(v["odometer"]), step=1)
            if st.form_submit_button("대여 시작", type="primary", use_container_width=True) and team.strip() and driver.strip():
                now = datetime.now()
                v.update({"team": team.strip(), "driver": driver.strip(), "depart_time": now.strftime("%H:%M"), "status": "운행중", "odometer": int(odo_s)})
                logs.insert(0, {"plate": v["plate"], "start": now.strftime("%Y-%m-%d %H:%M"), "end": "운행중", "driver": driver.strip(), "state": "운행중", "origin": origin.strip(), "visit": visit.strip(), "dest": dest.strip(), "odo_start": int(odo_s), "odo_end": int(odo_s)})
                save_vehicles_csv(f"Rental start: {v['plate']}")
                save_logs_csv(f"Log start: {v['plate']}")
                st.session_state.page_mode = "list"
                st.rerun()

elif st.session_state.page_mode == "detail":
    v = next((x for x in vehicles if x["plate"] == st.session_state.selected_plate), None)
    if st.button("← 목록으로", use_container_width=True):
        st.session_state.page_mode = "list"
        st.rerun()
    if v:
        st.subheader(f"{v['model']} ({v['plate']}) · {v['status']}")
        st.map(pd.DataFrame({"lat": [v["lat"]], "lon": [v["lon"]]}), zoom=14, height=240)
        with st.form("ret_form"):
            driver = st.text_input("운전자", value=v["driver"])
            state = st.selectbox("상태", ["완료", "운행중"])
            origin = st.text_input("출발지", value="DNS미음공장")
            visit = st.text_input("방문지")
            dest = st.text_input("도착지", value="DNS미음공장")
            odo_s = st.number_input("출발 계기판(km)", value=int(v["odometer"]), step=1)
            odo_e = st.number_input("도착 계기판(km)", value=int(v["odometer"]) + 10, step=1)
            if st.form_submit_button("저장", use_container_width=True) and driver.strip():
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
                target = next((x for x in logs if x["plate"] == v["plate"] and x["state"] == "운행중"), None)
                if target and state == "완료":
                    target.update({"end": now_str, "state": "완료", "odo_end": int(odo_e)})
                else:
                    logs.insert(0, {"plate": v["plate"], "start": now_str, "end": now_str if state == "완료" else "운행중", "driver": driver.strip(), "state": state, "origin": origin.strip(), "visit": visit.strip(), "dest": dest.strip(), "odo_start": int(odo_s), "odo_end": int(odo_e)})
                v.update({"status": "운행중" if state == "운행중" else "대기", "driver": driver.strip() if state == "운행중" else "", "depart_time": datetime.now().strftime("%H:%M") if state == "운행중" else "", "odometer": int(odo_e)})
                save_vehicles_csv(f"Return update: {v['plate']}")
                save_logs_csv(f"Log update: {v['plate']}")
                st.rerun()
        st.subheader("차량 운행 이력")
        for item in [x for x in logs if x["plate"] == v["plate"]]:
            st.markdown(f"**{item['start']} | {item['driver']} ({item['state']})** — 종료: {item['end']}  \n출발: {item['origin']}, 방문: {item['visit']}, 도착: {item['dest']} | {max(0, int(item['odo_end']) - int(item['odo_start']))} km")

else:
    dept = st.session_state.selected_dept
    dept_v = vehicles if dept == "전체" else [v for v in vehicles if v["dept"] == dept]
    c1, c2, c3 = st.columns(3)
    c1.metric("전체", len(dept_v))
    c2.metric("운행중", sum(1 for v in dept_v if v["status"] == "운행중"))
    c3.metric("운행대기", sum(1 for v in dept_v if v["status"] != "운행중"))

    d_cols = st.columns(6)
    for i, d in enumerate(["전체", "통합공용", "품질본부", "CS본부", "의전", "기타"]):
        if d_cols[i].button(d, type="primary" if dept == d else "secondary", key=f"d_{d}"):
            st.session_state.selected_dept = d
            st.rerun()

    q = st.text_input("차량번호·차종·운전자 검색").strip().lower()
    filtered = [v for v in dept_v if not q or q in f"{v['plate']} {v['model']} {v['driver']} {v['team']}".lower()]
    cols = st.columns(3)
    for idx, v in enumerate(filtered):
        is_run = v["status"] == "운행중"
        with cols[idx % 3]:
            st.markdown(f"**{v['plate']}** {v['model']} (`{v['status']}`)  \n{v['team']}  \n{v['driver'] + ' · ' + v['depart_time'] + ' 출발' if is_run else '주차: ' + v['parking_name']}")
            if st.button(f"{v['plate']} {'상세보기' if is_run else '대여하기'}", key=f"b_{v['plate']}", use_container_width=True):
                st.session_state.selected_plate = v["plate"]
                st.session_state.page_mode = "detail" if is_run else "rental"
                st.rerun()