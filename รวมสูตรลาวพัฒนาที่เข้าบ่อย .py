import csv
import os
from collections import Counter
import streamlit as st

VERSION = "5.3 Streamlit Edition"
HISTORY_FILE = "history_lao.csv"

st.set_page_config(page_title="LAO AI Professional", layout="wide")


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
                if result != "WAIT" and (not result.isdigit() or len(result) < 4):
                    continue
                data.append((base, result))
    except Exception as e:
        st.error(f"Load error: {e}")
    return data


def save_history(data):
    with open(HISTORY_FILE, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(data)


def valid_draws(source):
    return [
        x for x in source
        if len(x) == 2 and x[1] != "WAIT" and get_lao_4d(x[1]) is not None
    ]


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


if "history" not in st.session_state:
    st.session_state.history = load_history()

history = st.session_state.history
draws = valid_draws(history)

st.title("🤖 LAO AI Professional")
st.caption(VERSION)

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
        st.subheader(f"Base ล่าสุด: `{base}`")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Historical Delta", res["p_delta"])
        c2.metric("Shift +1", res["p_shift1"])
        c3.metric("3D Catalyst (F8)", res["p_f8"])
        c4.metric("Rotation", res["p_rot"])

        st.markdown(f"**Ensemble 4D:** `{res['unified_4d']}` | **3D ท้าย:** `{res['unified_3d']}` | **2D ท้าย:** `{res['unified_2d']}` (กลับ `{res['unified_rev2']}`)")
        st.success(f"🔥 [Strategy Top 6] วิน: `{top6_set}`  |  🔥 [Strategy Reverse 4] เน้น: `{top4_set}`")

with tab_backtest:
    if len(draws) < 2:
        st.info("ต้องมีประวัติผลออกแล้วอย่างน้อย 2 งวดจึงจะทำ Backtest ได้")
    else:
        rows = []
        for i in range(len(draws) - 1):
            b = draws[i][0]
            act = get_lao_4d(draws[i + 1][1])
            sub = draws[: i + 1]
            ens = formula_dual_core_ensemble(b, sub)
            t6, t4 = compute_strategy_sets(b, sub)
            rows.append({
                "งวดที่": i + 1,
                "Base": b,
                "ออกจริง": act,
                "Ensemble 4D": ens["unified_4d"],
                "Strategy Top 6": t6,
                "Strategy Reverse 4": t4,
            })
        st.dataframe(rows, use_container_width=True)

with tab_history:
    st.dataframe(
        [{"ลำดับ": idx + 1, "Base": b, "Result": r, "4D": ("WAIT" if r == "WAIT" else get_lao_4d(r))} for idx, (b, r) in enumerate(history)],
        use_container_width=True,
    )

with tab_update:
    base_in = st.text_input("เลขฐาน 6 หลัก", max_chars=6)
    res_in = st.text_input("ผลรางวัลจริง (4-6 หลัก หรือ WAIT)", value="WAIT")
    if st.button("บันทึกข้อมูล"):
        if valid_base(base_in) and (res_in.upper() == "WAIT" or (res_in.isdigit() and len(res_in) >= 4)):
            history.append((base_in.strip(), res_in.strip().upper() if res_in.upper() == "WAIT" else res_in.strip()))
            save_history(history)
            st.success("บันทึกเรียบร้อยแล้ว")
            st.rerun()
        else:
            st.error("รูปแบบเลขฐานหรือผลรางวัลไม่ถูกต้อง")