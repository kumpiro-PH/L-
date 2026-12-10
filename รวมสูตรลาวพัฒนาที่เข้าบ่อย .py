import csv
import html
import io
import os
import re
from collections import Counter
from bs4 import BeautifulSoup
import requests
import streamlit as st

VERSION = "5.5 Web Sync Edition"
HISTORY_FILE = "history_lao.csv"
THAIORC_LAO_URL = "https://lotto.thaiorc.com/lao/lottery.php"

st.set_page_config(page_title="LAO AI Professional", layout="centered")


# ============================================================
# 1. HELPERS, NORMALIZATION & WEB SYNC
# ============================================================

def safe_html(value):
    return html.escape(str(value))


def get_lao_4d(result):
    result = str(result).strip()
    if not result.isdigit():
        return None
    return result[-4:].zfill(4)


def valid_base(value):
    value = str(value).strip()
    return len(value) == 6 and value.isdigit()


def load_history():
    data = []
    if not os.path.exists(HISTORY_FILE):
        return data
    try:
        with open(HISTORY_FILE, "r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) < 2:
                    continue
                base, result = row[0].strip(), row[1].strip()
                if base.lower() == "base" or not valid_base(base):
                    continue
                clean_res = result.upper() if result.upper() == "WAIT" else result
                if clean_res != "WAIT" and (not clean_res.isdigit() or len(clean_res) < 4):
                    continue
                data.append((base, clean_res))
    except Exception as e:
        st.error(f"Load error: {e}")
    return data


def save_history(data):
    tmp_path = f"{HISTORY_FILE}.tmp"
    with open(tmp_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["base", "result"])
        writer.writerows(data)
    os.replace(tmp_path, HISTORY_FILE)


def to_csv_bytes(data):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["base", "result"])
    writer.writerows(data)
    return buf.getvalue().encode("utf-8")


def valid_draws(source):
    return [
        x for x in source
        if len(x) == 2 and x[1] != "WAIT" and get_lao_4d(x[1]) is not None
    ]


def _box_hits(prediction, actual):
    prediction = str(prediction)
    actual = str(actual)[-4:]
    return sum((Counter(prediction) & Counter(actual)).values())


def _extract_row_pair(cells):
    """พยายามดึงคู่ (เลข 6 หลัก, ผลรางวัล 4-6 หลัก หรือ WAIT) จากเซลล์ในแถวเดียวกัน"""
    cleaned = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)).strip() for c in cells]
    joined = " ".join(cleaned)

    # ต้องมีรูปแบบวันที่งวด เช่น 10/12/2569 ในแถว เพื่อลดโอกาสจับเลขมั่วจากกล่องอื่น
    if not re.search(r"\b\d{1,2}/\d{1,2}/\d{4}\b", joined):
        return None

    six_digits = []
    results = []
    for text in cleaned:
        for tok in re.findall(r"\b(\d{4,6}|WAIT)\b", text, flags=re.IGNORECASE):
            up = tok.upper()
            if len(tok) == 6 and tok.isdigit():
                six_digits.append(tok)
            if up == "WAIT" or (tok.isdigit() and 4 <= len(tok) <= 6):
                results.append(up)

    if six_digits and results:
        base = six_digits[0]
        # เลือกผลรางวัลที่ยาว/ครบถ้วนที่สุด (เช่น เลข 6 หลักก่อน แล้วค่อย 4 หลัก หรือ WAIT)
        res = next((r for r in results if len(r) == 6 and r.isdigit()), None)
        if res is None:
            res = next((r for r in results if len(r) >= 4 and r.isdigit()), None)
        if res is None:
            res = "WAIT" if "WAIT" in results else None
        if res and valid_base(base):
            return (base, res)
    return None


def fetch_thaiorc_lao(url=THAIORC_LAO_URL, timeout=15):
    """ดึงคู่ (base_6_digit, result) จากหน้าเว็บ ThaiORC ตามลำดับงวดเก่าไปใหม่"""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"

    soup = BeautifulSoup(resp.text, "html.parser")
    pairs = []
    seen = set()

    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        pair = _extract_row_pair(cells)
        if pair and pair[0] not in seen:
            seen.add(pair[0])
            pairs.append(pair)

    # หน้าเว็บมักเรียงงวดล่าสุดไว้บนสุด จึงกลับลำดับให้เป็นเก่าสุด -> ล่าสุด
    pairs.reverse()
    return pairs


def sync_history_from_web(current_history, url=THAIORC_LAO_URL):
    """ผสานข้อมูลจากเว็บเข้ากับประวัติเดิมโดยไม่ทำให้ข้อมูลเก่าหาย"""
    fetched = fetch_thaiorc_lao(url=url)
    if not fetched:
        return current_history, 0

    updated = list(current_history)
    existing_bases = {b: i for i, (b, _) in enumerate(updated)}
    changed_count = 0

    for base, res in fetched:
        if base in existing_bases:
            idx = existing_bases[base]
            old_res = updated[idx][1]
            if old_res == "WAIT" and res != "WAIT":
                updated[idx] = (base, res)
                changed_count += 1
        else:
            updated.append((base, res))
            existing_bases[base] = len(updated) - 1
            changed_count += 1

    if changed_count > 0:
        save_history(updated)

    return updated, changed_count


# ============================================================
# 2. CORE FORMULAS & TOP-DOWN ENGINE
# ============================================================

def formula8(number):
    total = sum(int(x) for x in str(number))
    return f"{(total * 123) % 10000:04d}"


def formula_rotation(number):
    digits = str(number)[-4:].zfill(4)
    return digits[-1] + digits[:-1]


def make_shift(k):
    def shift(number):
        ds = str(number)[-4:].zfill(4)
        return "".join(str((int(x) + k) % 10) for x in ds)
    return shift


formula_shift1 = make_shift(1)


def formula_historical_delta(number, history_subset):
    if len(history_subset) < 11:
        return "0000"
    deltas = []
    for i in range(len(history_subset) - 10, len(history_subset) - 1):
        prev_4d = str(history_subset[i][1]).zfill(4)[-4:]
        next_4d = str(history_subset[i + 1][1]).zfill(4)[-4:]
        if not prev_4d.isdigit() or not next_4d.isdigit():
            continue
        diff = "".join(str((int(next_4d[j]) - int(prev_4d[j])) % 10) for j in range(4))
        deltas.append(diff)
    if not deltas:
        return "0000"
    most_common_delta = Counter(deltas).most_common(1)[0][0]
    current_base = str(number).zfill(6)[-4:]
    return "".join(str((int(current_base[k]) + int(most_common_delta[k])) % 10) for k in range(4))


def formula_dual_core_ensemble(base_number, history_subset):
    p_delta = str(formula_historical_delta(base_number, history_subset)).zfill(4)
    p_shift1 = str(formula_shift1(base_number)).zfill(4)
    p_f8 = str(formula8(base_number)).zfill(4)
    p_rot = str(formula_rotation(base_number)).zfill(4)

    core_3d = list(dict.fromkeys([
        p_f8[-3:], p_f8[-3:][::-1],
        p_delta[-3:], p_delta[-3:][::-1],
        p_shift1[-3:], p_shift1[-3:][::-1],
        p_rot[-3:], p_rot[-3:][::-1],
    ]))
    core_2d = list(dict.fromkeys([
        p_f8[-2:], p_f8[-2:][::-1],
        p_delta[-2:], p_delta[-2:][::-1],
        p_shift1[-2:], p_shift1[-2:][::-1],
        p_rot[-2:], p_rot[-2:][::-1],
    ]))

    digit_counter = Counter(p_delta * 2 + p_shift1 * 2 + p_f8 * 2 + p_rot)
    sorted_digits = sorted(digit_counter.items(), key=lambda x: (-x[1], int(x[0])))
    unified_4d = "".join(d for d, _ in sorted_digits[:4])

    return {
        "p_delta": p_delta,
        "p_shift1": p_shift1,
        "p_f8": p_f8,
        "p_rot": p_rot,
        "core_3d": core_3d,
        "core_2d": core_2d,
        "unified_4d": unified_4d,
        "unified_3d": unified_4d[-3:],
        "unified_2d": unified_4d[-2:],
        "unified_rev2": unified_4d[-2:][::-1],
    }


def compute_strategy_sets(base_number, history_subset):
    p_delta = str(formula_historical_delta(base_number, history_subset)).zfill(4)
    p_shift1 = str(formula_shift1(base_number)).zfill(4)
    p_f8 = str(formula8(base_number)).zfill(4)
    p_rot = str(formula_rotation(base_number)).zfill(4)

    digit_counter = Counter(p_delta * 2 + p_shift1 * 2 + p_f8 * 3 + p_rot)
    ranked = sorted(digit_counter.items(), key=lambda x: (-x[1], int(x[0])))[:6]
    ranked_reverse = sorted(ranked, key=lambda x: (x[1], int(x[0])))

    top6_set = "".join(d for d, _ in ranked_reverse)
    top4_set = top6_set[:4]
    return top6_set, top4_set


def check_flexible_status(pred, actual):
    actual_2d = actual[-2:]
    actual_3d = actual[-3:]
    pred_2d = pred[-2:]
    pred_2d_rev = pred_2d[::-1]
    pred_3d = pred[-3:]

    if pred == actual:
        return "🔥 เข้า 4 ตัวตรง"
    elif pred_2d == actual_2d or pred_2d_rev == actual_2d:
        return f"✅ เข้า 2 ตัวท้าย ({pred_2d})"
    elif pred_3d == actual_3d or _box_hits(pred_3d, actual_3d) >= 3:
        return "✅ เข้า 3 ตัวท้าย"
    elif _box_hits(pred, actual) >= 2:
        return "✅ เข้าเลขเด่น (2 ตัว)"
    else:
        return "❌ หลุด"


def classify_group_hit(prediction_set, answer):
    ans = get_lao_4d(answer)
    if not ans:
        return "MISS"
    if all(d in prediction_set for d in ans):
        return "4D"
    if all(d in prediction_set for d in ans[-3:]):
        return "3D"
    if all(d in prediction_set for d in ans[-2:]) or all(d in prediction_set for d in ans[:2]):
        return "2D"
    return "MISS"


# ============================================================
# 3. STREAMLIT UI
# ============================================================

if "history" not in st.session_state:
    st.session_state.history = load_history()
    st.session_state.auto_synced = False

if not st.session_state.auto_synced:
    st.session_state.auto_synced = True
    try:
        synced_hist, count = sync_history_from_web(st.session_state.history)
        st.session_state.history = synced_hist
        st.session_state.last_sync_msg = (
            f"อัปเดตข้อมูลล่าสุดจากเว็บแล้ว ({count} รายการ)"
            if count > 0
            else "ตรวจสอบข้อมูลล่าสุดจากเว็บแล้ว (ไม่มีรายการใหม่)"
        )
    except Exception as e:
        st.session_state.last_sync_msg = f"ดึงข้อมูลอัตโนมัติไม่สำเร็จ: {e}"

history = st.session_state.history
draws = valid_draws(history)

col_title, col_sync = st.columns([4, 1])
with col_title:
    st.title("🤖 LAO AI Professional")
    st.caption(VERSION)
with col_sync:
    st.write("")
    if st.button("🔄 ซิงก์ข้อมูลล่าสุด", use_container_width=True):
        try:
            synced_hist, count = sync_history_from_web(st.session_state.history)
            st.session_state.history = synced_hist
            st.session_state.last_sync_msg = (
                f"อัปเดตข้อมูลล่าสุดจากเว็บแล้ว ({count} รายการ)"
                if count > 0
                else "ตรวจสอบข้อมูลล่าสุดจากเว็บแล้ว (ไม่มีรายการใหม่)"
            )
            st.rerun()
        except Exception as e:
            st.session_state.last_sync_msg = f"ดึงข้อมูลไม่สำเร็จ: {e}"

if st.session_state.get("last_sync_msg"):
    st.caption(f"📡 {st.session_state.last_sync_msg}")

tab_pred, tab_backtest, tab_history, tab_update = st.tabs([
    "🎯 พยากรณ์ Top-Down",
    "🧪 Backtest",
    "📚 ประวัติ",
    "🔄 อัปเดต / เพิ่มงวด",
])

with tab_pred:
    if not draws:
        st.warning("ไม่พบข้อมูลประวัติผลออกรางวัลในระบบ")
    else:
        base = draws[-1][0]
        res = formula_dual_core_ensemble(base, draws)
        top6_set, top4_set = compute_strategy_sets(base, draws)

        st.markdown("""
        <style>
        .lao-card-title {
            font-size: 1.05rem;
            font-weight: 700;
            margin: 0.45rem 0 0.25rem 0;
        }
        .lao-list-box {
            line-height: 1.45;
            font-size: 0.98rem;
        }
        .lao-row {
            display: flex;
            align-items: center;
            justify-content: flex-start;
            gap: 0.5rem;
            padding: 0.16rem 0;
        }
        .lao-label {
            display: flex;
            align-items: center;
            gap: 0.35rem;
            width: 14.5rem;
            flex-shrink: 0;
        }
        .lao-vals {
            display: flex;
            align-items: center;
            gap: 0.35rem;
        }
        .lao-num {
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-weight: 700;
            font-size: 1.02rem;
            color: #111827;
            background: #f3f4f6;
            padding: 0.05rem 0.45rem;
            border-radius: 5px;
            border: 1px solid #e5e7eb;
            letter-spacing: 0.04em;
            min-width: 4.2rem;
            text-align: center;
        }
        .lao-num-wide {
            min-width: 6.2rem;
        }
        </style>
        """, unsafe_allow_html=True)

        with st.container(border=True):
            st.markdown("### 🎯 DUAL-CORE PREDICTION")
            st.caption("3D CATALYST EDITION (Top-Down)")
            st.info(f"📌 **Base ล่าสุด :** `{base}`")

            st.markdown('<div class="lao-card-title">⭐ 1. ชุด 4D โดยตรงจากสูตรหลัก</div>', unsafe_allow_html=True)
            with st.container(border=True):
                st.markdown(f"""
                <div class="lao-list-box">
                    <div class="lao-row">
                        <span class="lao-label">• <span>Historical Delta</span> ➔</span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['p_delta'])}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">• <span>Shift +1</span> ➔</span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['p_shift1'])}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">• <span>🚀 3D Catalyst (F8)</span> ➔</span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['p_f8'])}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">• <span>Rotation</span> ➔</span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['p_rot'])}</span></span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

            st.markdown('<div class="lao-card-title">🎯 2. เจาะชุด 3D (เน้น 3D Catalyst)</div>', unsafe_allow_html=True)
            st.code(" / ".join(res["core_3d"]), language=None)

            st.markdown('<div class="lao-card-title">🎯 3. เจาะชุด 2D (ตรง / กลับ)</div>', unsafe_allow_html=True)
            st.code(" / ".join(res["core_2d"]), language=None)

            st.markdown('<div class="lao-card-title">🔥 4. รวม Ensemble ชุดเดียว</div>', unsafe_allow_html=True)
            with st.container(border=True):
                st.markdown(f"""
                <div class="lao-list-box">
                    <div class="lao-row">
                        <span class="lao-label">• <span>4D ตรง/โต๊ด :</span></span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['unified_4d'])}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">• <span>3D ตัวท้าย :</span></span>
                        <span class="lao-vals"><span class="lao-num">{safe_html(res['unified_3d'])}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">• <span>2D ตัวท้าย :</span></span>
                        <span class="lao-vals">
                            <span class="lao-num">{safe_html(res['unified_2d'])}</span>
                            <span>(กลับ:</span>
                            <span class="lao-num">{safe_html(res['unified_rev2'])}</span>
                            <span>)</span>
                        </span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

            with st.container(border=True):
                st.markdown(f"""
                <div class="lao-list-box">
                    <div class="lao-row">
                        <span class="lao-label">🔥 <span>[Strategy Top 6] วิน:</span></span>
                        <span class="lao-vals"><span class="lao-num lao-num-wide">{safe_html(top6_set)}</span></span>
                    </div>
                    <div class="lao-row">
                        <span class="lao-label">🔥 <span>[Strategy Reverse 4] เน้น:</span></span>
                        <span class="lao-vals"><span class="lao-num lao-num-wide">{safe_html(top4_set)}</span></span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

with tab_backtest:
    if len(draws) < 2:
        st.info("ต้องมีประวัติผลออกแล้วอย่างน้อย 2 งวดจึงจะทำ Backtest ได้")
    else:
        stats_top6 = Counter()
        stats_top4 = Counter()
        all_records = []

        for i in range(len(draws) - 1):
            b = draws[i][0]
            act = get_lao_4d(draws[i + 1][1])
            sub = draws[: i + 1]

            p_delta = str(formula_historical_delta(b, sub)).zfill(4)
            p_shift1 = str(formula_shift1(b)).zfill(4)
            p_f8 = str(formula8(b)).zfill(4)
            p_rot = str(formula_rotation(b)).zfill(4)
            ens = formula_dual_core_ensemble(b, sub)
            t6, t4 = compute_strategy_sets(b, sub)

            hit_6 = classify_group_hit(t6, act)
            hit_4 = classify_group_hit(t4, act)
            stats_top6[hit_6] += 1
            stats_top4[hit_4] += 1

            all_records.append({
                "draw_no": i + 1,
                "base": b,
                "actual": act,
                "shift1": p_shift1,
                "st_shift1": check_flexible_status(p_shift1, act),
                "delta": p_delta,
                "st_delta": check_flexible_status(p_delta, act),
                "f8": p_f8,
                "st_f8": check_flexible_status(p_f8, act),
                "rot": p_rot,
                "st_rot": check_flexible_status(p_rot, act),
                "ens_4d": ens["unified_4d"],
                "st_ens": check_flexible_status(ens["unified_4d"], act),
                "top6": t6,
                "hit_6": hit_6,
                "top4": t4,
                "hit_4": hit_4,
            })

        total_tests = len(all_records)
        st.markdown(f"#### 📊 สรุปผล Strategy Backtest (จากทั้งหมด {total_tests} งวด)")
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Top 6 เข้า 4D", f"{stats_top6['4D']} งวด")
        s2.metric("Top 6 เข้า 3D", f"{stats_top6['3D']} งวด")
        s3.metric("Top 6 เข้า 2D", f"{stats_top6['2D']} งวด")
        s4.metric("Reverse 4 เข้า (4D/3D/2D)", f"{stats_top4['4D']}/{stats_top4['3D']}/{stats_top4['2D']}")

        st.divider()

        col_order, col_limit = st.columns([2, 2])
        with col_order:
            sort_order = st.selectbox(
                "เรียงลำดับงวด",
                ["ล่าสุดขึ้นก่อน", "เก่าสุดขึ้นก่อน"],
                index=0,
            )
        with col_limit:
            show_count = st.selectbox(
                "จำนวนงวดที่แสดง",
                [10, 20, 50, total_tests],
                index=0 if total_tests >= 10 else 3,
            )

        view_records = list(reversed(all_records)) if sort_order == "ล่าสุดขึ้นก่อน" else all_records
        view_records = view_records[:show_count]

        st.markdown("""
        <style>
        .bt-box {
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-size: 0.88rem;
            line-height: 1.38;
            color: #1e3a8a;
        }
        .bt-head {
            font-weight: 700;
            color: #1d4ed8;
            border-bottom: 1px solid #bfdbfe;
            padding-bottom: 0.22rem;
            margin-bottom: 0.25rem;
        }
        .bt-row {
            display: flex;
            align-items: center;
            justify-content: flex-start;
            gap: 0.28rem;
            padding: 0.1rem 0;
        }
        .bt-label {
            width: 14.2rem;
            flex-shrink: 0;
            display: inline-flex;
            align-items: center;
            gap: 0.25rem;
        }
        .bt-arrow {
            width: 0.95rem;
            text-align: center;
            flex-shrink: 0;
        }
        .bt-pred {
            min-width: 7.9rem;
            flex-shrink: 0;
            display: inline-flex;
            align-items: center;
            gap: 0.22rem;
        }
        .bt-num {
            font-weight: 700;
            background: #eff6ff;
            border: 1px solid #dbeafe;
            border-radius: 4px;
            padding: 0.01rem 0.32rem;
            letter-spacing: 0.02em;
        }
        .bt-sep {
            color: #93c5fd;
            flex-shrink: 0;
        }
        .bt-status {
            white-space: nowrap;
        }
        </style>
        """, unsafe_allow_html=True)

        for r in view_records:
            card_html = f"""
            <div class="bt-box">
                <div class="bt-head">📌 งวดที่ {safe_html(r["draw_no"])} | เลขฐาน: {safe_html(r["base"])} ➔ ออกจริง: {safe_html(r["actual"])}</div>
                <div class="bt-row">
                    <span class="bt-label">• Shift +1</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">ทาย: <span class="bt-num">{safe_html(r["shift1"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">สถานะ: {safe_html(r["st_shift1"])}</span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">• Historical Delta</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">ทาย: <span class="bt-num">{safe_html(r["delta"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">สถานะ: {safe_html(r["st_delta"])}</span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">• Formula 8 (3D Catalyst)</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">ทาย: <span class="bt-num">{safe_html(r["f8"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">สถานะ: {safe_html(r["st_f8"])}</span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">• Rotation</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">ทาย: <span class="bt-num">{safe_html(r["rot"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">สถานะ: {safe_html(r["st_rot"])}</span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">⭐ [Ensemble ชุดเด่น]</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">ทาย: <span class="bt-num">{safe_html(r["ens_4d"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">สถานะ: {safe_html(r["st_ens"])}</span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">🔥 [Strategy Top 6]</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">วิน: <span class="bt-num">{safe_html(r["top6"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">ผลวิน: <b>{safe_html(r["hit_6"])}</b></span>
                </div>
                <div class="bt-row">
                    <span class="bt-label">🔥 [Strategy Reverse 4]</span>
                    <span class="bt-arrow">➔</span>
                    <span class="bt-pred">เน้น: <span class="bt-num">{safe_html(r["top4"])}</span></span>
                    <span class="bt-sep">|</span>
                    <span class="bt-status">ผลเน้น: <b>{safe_html(r["hit_4"])}</b></span>
                </div>
            </div>
            """
            with st.container(border=True):
                st.markdown(card_html, unsafe_allow_html=True)

with tab_history:
    st.download_button(
        label="⬇️ ดาวน์โหลด history_lao.csv",
        data=to_csv_bytes(history),
        file_name="history_lao.csv",
        mime="text/csv",
    )
    st.dataframe(
        [
            {
                "ลำดับ": idx + 1,
                "Base": b,
                "Result": r,
                "4D": ("WAIT" if r == "WAIT" else get_lao_4d(r)),
            }
            for idx, (b, r) in enumerate(history)
        ],
        use_container_width=True,
    )

with tab_update:
    wait_idx = next((i for i, x in enumerate(history) if x[1] == "WAIT"), None)

    if wait_idx is not None:
        st.info(f"พบงวดที่รอผล (`WAIT`) ลำดับที่ {wait_idx + 1} | Base: `{history[wait_idx][0]}`")
        upd_res = st.text_input("ป้อนผลรางวัลจริงสำหรับงวด WAIT (4 หรือ 6 หลัก)", key="upd_wait_res")
        if st.button("อัปเดตผลรางวัลงวด WAIT"):
            if upd_res.strip().isdigit() and len(upd_res.strip()) >= 4:
                history[wait_idx] = (history[wait_idx][0], upd_res.strip())
                save_history(history)
                st.success("อัปเดตผลรางวัลสำเร็จ")
                st.rerun()
            else:
                st.error("ผลรางวัลไม่ถูกต้อง (ต้องเป็นตัวเลขอย่างน้อย 4 หลัก)")
        st.divider()

    st.markdown("#### เพิ่มงวดใหม่")
    base_in = st.text_input("เลขฐาน 6 หลัก", max_chars=6)
    res_in = st.text_input("ผลรางวัลจริง (4-6 หลัก หรือ WAIT)", value="WAIT")
    if st.button("บันทึกงวดใหม่"):
        clean_res = res_in.strip().upper() if res_in.strip().upper() == "WAIT" else res_in.strip()
        if valid_base(base_in) and (clean_res == "WAIT" or (clean_res.isdigit() and len(clean_res) >= 4)):
            history.append((base_in.strip(), clean_res))
            save_history(history)
            st.success("บันทึกเรียบร้อยแล้ว")
            st.rerun()
        else:
            st.error("รูปแบบเลขฐานหรือผลรางวัลไม่ถูกต้อง")

    if history:
        st.divider()
        st.markdown("#### ลบรายการในประวัติ")
        options = [f"{i + 1:03d}. Base={b} | Result={r}" for i, (b, r) in enumerate(history)]
        selected = st.selectbox("เลือกรายการที่ต้องการลบ", options)
        if st.button("ลบรายการที่เลือก"):
            del_idx = int(selected.split(".")[0]) - 1
            history.pop(del_idx)
            save_history(history)
            st.success("ลบรายการเรียบร้อยแล้ว")
            st.rerun()
