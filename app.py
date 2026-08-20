import sqlite3
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

# =========================
# CONFIG
# =========================
APP_TITLE = "Sofa Sewing Productivity"
DB_PATH = "sofa_productivity.db"
TZ = ZoneInfo("Asia/Ho_Chi_Minh")

SHIFT_CONFIG = {
    "Ca 1": ("06:00", "14:00"),
    "Ca 2": ("14:00", "22:00"),
    "Ca 3": ("22:00", "06:00"),
}

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="🛋️",
    layout="wide"
)

# =========================
# DATABASE
# =========================
def get_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS product_master (
            product_code TEXT PRIMARY KEY,
            product_name TEXT,
            target_uph REAL DEFAULT 0,
            sam_minutes REAL DEFAULT 0,
            note TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            barcode TEXT NOT NULL,
            product_code TEXT NOT NULL,
            line TEXT NOT NULL,
            cell TEXT NOT NULL,
            operator TEXT,
            qty INTEGER NOT NULL DEFAULT 1,
            scanned_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_scans_time
        ON scans(scanned_at)
    """)

    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_scans_group
        ON scans(line, cell, product_code)
    """)

    conn.commit()

    # Seed sample master data only when empty.
    count = cur.execute("SELECT COUNT(*) FROM product_master").fetchone()[0]
    if count == 0:
        sample = [
            ("SOFA-A101", "Seat Cover A101", 18, 3.30, "Sample"),
            ("SOFA-B205", "Back Cover B205", 15, 4.00, "Sample"),
            ("SOFA-C310", "Arm Cover C310", 20, 3.00, "Sample"),
            ("SOFA-D410", "Ottoman Cover D410", 24, 2.50, "Sample"),
        ]
        cur.executemany("""
            INSERT INTO product_master
            (product_code, product_name, target_uph, sam_minutes, note)
            VALUES (?, ?, ?, ?, ?)
        """, sample)
        conn.commit()

    conn.close()


# =========================
# TIME / SHIFT HELPERS
# =========================
def local_now():
    return datetime.now(TZ)


def parse_hhmm(value: str):
    h, m = map(int, value.split(":"))
    return time(h, m)


def get_shift_window(work_date: date, shift_name: str):
    start_s, end_s = SHIFT_CONFIG[shift_name]
    start_t = parse_hhmm(start_s)
    end_t = parse_hhmm(end_s)

    start_dt = datetime.combine(work_date, start_t).replace(tzinfo=TZ)
    end_dt = datetime.combine(work_date, end_t).replace(tzinfo=TZ)

    # Overnight shift.
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)

    return start_dt, end_dt


def current_shift():
    now = local_now()
    today = now.date()

    for name in ["Ca 1", "Ca 2"]:
        s, e = get_shift_window(today, name)
        if s <= now < e:
            return name, today

    # Ca 3 can belong to today evening or yesterday after midnight.
    s_today, e_today = get_shift_window(today, "Ca 3")
    if now >= s_today:
        return "Ca 3", today

    s_yday, e_yday = get_shift_window(today - timedelta(days=1), "Ca 3")
    if s_yday <= now < e_yday:
        return "Ca 3", today - timedelta(days=1)

    return "Ca 1", today


def elapsed_shift_hours(work_date: date, shift_name: str):
    start_dt, end_dt = get_shift_window(work_date, shift_name)
    now = local_now()

    if now <= start_dt:
        return 0.0
    if now >= end_dt:
        return (end_dt - start_dt).total_seconds() / 3600
    return (now - start_dt).total_seconds() / 3600


# =========================
# DATA HELPERS
# =========================
def load_master():
    conn = get_conn()
    df = pd.read_sql_query(
        "SELECT * FROM product_master ORDER BY product_code",
        conn
    )
    conn.close()
    return df


def parse_barcode(raw_barcode: str):
    """
    Default: barcode itself is the product code.

    Customize this function if your scanner returns a longer barcode.
    Example:
        'SOFA-A101|SN000123' -> 'SOFA-A101'
    """
    raw_barcode = raw_barcode.strip()
    if "|" in raw_barcode:
        return raw_barcode.split("|")[0].strip()
    return raw_barcode


def insert_scan(barcode, product_code, line, cell, operator, qty=1):
    conn = get_conn()
    cur = conn.cursor()

    now = local_now()

    # Prevent accidental double scan of same barcode in 3 seconds
    last = cur.execute("""
        SELECT scanned_at
        FROM scans
        WHERE barcode = ? AND line = ? AND cell = ?
        ORDER BY id DESC
        LIMIT 1
    """, (barcode, line, cell)).fetchone()

    if last:
        last_dt = datetime.fromisoformat(last[0])
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=TZ)
        if (now - last_dt).total_seconds() < 3:
            conn.close()
            return False, "Mã vừa được quét trong vòng 3 giây. Hệ thống đã chặn quét trùng."

    cur.execute("""
        INSERT INTO scans
        (barcode, product_code, line, cell, operator, qty, scanned_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        barcode,
        product_code,
        line,
        cell,
        operator,
        int(qty),
        now.isoformat()
    ))

    conn.commit()
    conn.close()
    return True, "Đã ghi nhận sản lượng."


def delete_scan(scan_id):
    conn = get_conn()
    conn.execute("DELETE FROM scans WHERE id = ?", (scan_id,))
    conn.commit()
    conn.close()


def load_scans(start_dt, end_dt):
    conn = get_conn()
    df = pd.read_sql_query("""
        SELECT
            s.id,
            s.barcode,
            s.product_code,
            COALESCE(p.product_name, '') AS product_name,
            COALESCE(p.target_uph, 0) AS target_uph,
            COALESCE(p.sam_minutes, 0) AS sam_minutes,
            s.line,
            s.cell,
            s.operator,
            s.qty,
            s.scanned_at
        FROM scans s
        LEFT JOIN product_master p
            ON s.product_code = p.product_code
        WHERE s.scanned_at >= ?
          AND s.scanned_at < ?
        ORDER BY s.scanned_at DESC
    """, conn, params=(start_dt.isoformat(), end_dt.isoformat()))

    conn.close()

    if not df.empty:
        df["scanned_at"] = pd.to_datetime(df["scanned_at"], errors="coerce")
    return df


def save_master(df):
    required = {"product_code", "product_name", "target_uph", "sam_minutes", "note"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Thiếu cột: {', '.join(sorted(missing))}")

    clean = df.copy()
    clean["product_code"] = clean["product_code"].astype(str).str.strip()
    clean["product_name"] = clean["product_name"].fillna("").astype(str)
    clean["target_uph"] = pd.to_numeric(clean["target_uph"], errors="coerce").fillna(0)
    clean["sam_minutes"] = pd.to_numeric(clean["sam_minutes"], errors="coerce").fillna(0)
    clean["note"] = clean["note"].fillna("").astype(str)
    clean = clean[clean["product_code"] != ""]
    clean = clean.drop_duplicates(subset=["product_code"], keep="last")

    conn = get_conn()
    clean.to_sql("product_master", conn, if_exists="replace", index=False)

    # Recreate primary-key-style unique index because pandas replace removes schema.
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_product_code_unique
        ON product_master(product_code)
    """)
    conn.commit()
    conn.close()


# =========================
# KPI CALCULATION
# =========================
def build_productivity(df, hours_elapsed):
    if df.empty:
        return pd.DataFrame()

    group_cols = [
        "line", "cell", "product_code",
        "product_name", "target_uph", "sam_minutes"
    ]

    result = (
        df.groupby(group_cols, dropna=False, as_index=False)
          .agg(
              output_qty=("qty", "sum"),
              first_scan=("scanned_at", "min"),
              last_scan=("scanned_at", "max"),
          )
    )

    # Shift-based UPH: suitable for tracking shift progress.
    if hours_elapsed > 0:
        result["actual_uph"] = result["output_qty"] / hours_elapsed
    else:
        result["actual_uph"] = 0.0

    result["efficiency_pct"] = result.apply(
        lambda r: (
            r["actual_uph"] / r["target_uph"] * 100
            if r["target_uph"] and r["target_uph"] > 0
            else 0
        ),
        axis=1
    )

    result["earned_minutes"] = result["output_qty"] * result["sam_minutes"]

    # Cycle time from first to last scan.
    duration_min = (
        (result["last_scan"] - result["first_scan"])
        .dt.total_seconds()
        .div(60)
    )

    result["avg_cycle_min"] = result.apply(
        lambda r: (
            duration_min.loc[r.name] / (r["output_qty"] - 1)
            if r["output_qty"] > 1 and duration_min.loc[r.name] > 0
            else 0
        ),
        axis=1
    )

    return result


# =========================
# UI
# =========================
init_db()

st.title("🛋️ Sofa Sewing Productivity")
st.caption(
    "Quét mã hoàn thành để theo dõi sản lượng và năng suất theo Line / Cell / Mã hàng."
)

default_shift, default_date = current_shift()

with st.sidebar:
    st.header("Thiết lập sản xuất")

    work_date = st.date_input(
        "Ngày sản xuất",
        value=default_date
    )

    shift_names = list(SHIFT_CONFIG.keys())
    shift_index = shift_names.index(default_shift)
    shift_name = st.selectbox(
        "Ca",
        shift_names,
        index=shift_index
    )

    line = st.selectbox(
        "Line",
        ["Line 1", "Line 2", "Line 3", "Line 4", "Line 5"]
    )

    cell = st.selectbox(
        "Cell",
        ["Cell A", "Cell B", "Cell C", "Cell D", "Cell E", "Cell F"]
    )

    operator = st.text_input(
        "Operator / Người scan",
        placeholder="VD: Nguyen Van A"
    )

    st.divider()

    start_dt, end_dt = get_shift_window(work_date, shift_name)
    shift_hours = (end_dt - start_dt).total_seconds() / 3600
    hours_elapsed = elapsed_shift_hours(work_date, shift_name)

    st.write(f"**Bắt đầu:** {start_dt.strftime('%d/%m/%Y %H:%M')}")
    st.write(f"**Kết thúc:** {end_dt.strftime('%d/%m/%Y %H:%M')}")
    st.write(f"**Thời lượng ca:** {shift_hours:.1f} giờ")

tabs = st.tabs([
    "📲 Scan sản lượng",
    "📊 Dashboard",
    "📦 Master mã hàng",
    "🧾 Lịch sử scan"
])

# =========================
# TAB 1 - SCAN
# =========================
with tabs[0]:
    st.subheader("Quét mã hàng")

    master = load_master()
    valid_codes = set(master["product_code"].astype(str))

    with st.form("scan_form", clear_on_submit=True):
        barcode = st.text_input(
            "Barcode / Mã hàng",
            placeholder="Đặt con trỏ tại đây rồi quét mã...",
            key="barcode_input"
        )
        qty = st.number_input(
            "Số lượng ghi nhận",
            min_value=1,
            max_value=100,
            value=1,
            step=1
        )
        submitted = st.form_submit_button(
            "Ghi nhận",
            use_container_width=True
        )

    if submitted:
        clean_barcode = barcode.strip()

        if not clean_barcode:
            st.error("Chưa có barcode.")
        else:
            product_code = parse_barcode(clean_barcode)

            if product_code not in valid_codes:
                st.error(
                    f"Mã **{product_code}** chưa có trong Master. "
                    "Hãy thêm mã tại tab 'Master mã hàng'."
                )
            else:
                ok, message = insert_scan(
                    clean_barcode,
                    product_code,
                    line,
                    cell,
                    operator,
                    qty
                )
                if ok:
                    product_row = master[
                        master["product_code"] == product_code
                    ].iloc[0]

                    st.success(
                        f"✅ {product_code} — "
                        f"{product_row['product_name']} | "
                        f"{line} / {cell} | +{qty}"
                    )
                else:
                    st.warning(message)

    scan_df = load_scans(start_dt, end_dt)
    current_df = scan_df[
        (scan_df["line"] == line) &
        (scan_df["cell"] == cell)
    ].copy()

    if not current_df.empty:
        output_now = int(current_df["qty"].sum())
        current_uph = output_now / hours_elapsed if hours_elapsed > 0 else 0

        c1, c2, c3 = st.columns(3)
        c1.metric("Output hiện tại", f"{output_now:,}")
        c2.metric("Giờ đã chạy", f"{hours_elapsed:.2f}")
        c3.metric("UPH hiện tại", f"{current_uph:.2f}")

        st.write("**10 lượt scan gần nhất**")
        st.dataframe(
            current_df[
                ["scanned_at", "product_code", "product_name", "qty", "operator"]
            ].head(10),
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("Chưa có dữ liệu scan cho Line / Cell đang chọn.")

# =========================
# TAB 2 - DASHBOARD
# =========================
with tabs[1]:
    st.subheader("Dashboard năng suất")

    scan_df = load_scans(start_dt, end_dt)

    if scan_df.empty:
        st.info("Ca này chưa có dữ liệu.")
    else:
        filter_col1, filter_col2 = st.columns(2)

        available_lines = sorted(scan_df["line"].dropna().unique().tolist())
        selected_lines = filter_col1.multiselect(
            "Lọc Line",
            available_lines,
            default=available_lines
        )

        filtered = scan_df[scan_df["line"].isin(selected_lines)].copy()

        available_cells = sorted(filtered["cell"].dropna().unique().tolist())
        selected_cells = filter_col2.multiselect(
            "Lọc Cell",
            available_cells,
            default=available_cells
        )

        filtered = filtered[filtered["cell"].isin(selected_cells)].copy()

        output_total = int(filtered["qty"].sum())
        active_line_cells = (
            filtered[["line", "cell"]].drop_duplicates().shape[0]
        )
        avg_uph_all = (
            output_total / hours_elapsed / active_line_cells
            if hours_elapsed > 0 and active_line_cells > 0
            else 0
        )

        earned_minutes = (
            filtered["qty"] * filtered["sam_minutes"]
        ).sum()

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Tổng output", f"{output_total:,}")
        c2.metric("Line/Cell đang chạy", active_line_cells)
        c3.metric("UPH TB / Line-Cell", f"{avg_uph_all:.2f}")
        c4.metric("Earned minutes", f"{earned_minutes:,.1f}")

        prod = build_productivity(filtered, hours_elapsed)

        if not prod.empty:
            display = prod.copy()
            display["actual_uph"] = display["actual_uph"].round(2)
            display["target_uph"] = display["target_uph"].round(2)
            display["efficiency_pct"] = display["efficiency_pct"].round(1)
            display["avg_cycle_min"] = display["avg_cycle_min"].round(2)
            display["earned_minutes"] = display["earned_minutes"].round(1)

            st.write("### Năng suất theo Line / Cell / Mã hàng")
            st.dataframe(
                display[
                    [
                        "line", "cell", "product_code", "product_name",
                        "output_qty", "actual_uph", "target_uph",
                        "efficiency_pct", "avg_cycle_min",
                        "earned_minutes"
                    ]
                ],
                use_container_width=True,
                hide_index=True
            )

            st.write("### Output theo Line / Cell")
            chart_df = (
                filtered.groupby(["line", "cell"], as_index=False)["qty"]
                .sum()
                .rename(columns={"qty": "output_qty"})
            )
            chart_df["Line / Cell"] = (
                chart_df["line"] + " - " + chart_df["cell"]
            )
            st.bar_chart(
                chart_df.set_index("Line / Cell")["output_qty"]
            )

            st.write("### Hiệu suất theo Line / Cell")
            line_cell_eff = (
                prod.groupby(["line", "cell"], as_index=False)
                .agg(
                    output_qty=("output_qty", "sum"),
                    actual_uph=("actual_uph", "sum"),
                    target_uph=("target_uph", "sum")
                )
            )
            line_cell_eff["efficiency_pct"] = line_cell_eff.apply(
                lambda r: (
                    r["actual_uph"] / r["target_uph"] * 100
                    if r["target_uph"] > 0 else 0
                ),
                axis=1
            )
            line_cell_eff["Line / Cell"] = (
                line_cell_eff["line"] + " - " + line_cell_eff["cell"]
            )
            st.bar_chart(
                line_cell_eff.set_index("Line / Cell")["efficiency_pct"]
            )

            csv = display.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "⬇️ Tải báo cáo CSV",
                csv,
                file_name=f"productivity_{work_date}_{shift_name}.csv",
                mime="text/csv"
            )

# =========================
# TAB 3 - MASTER
# =========================
with tabs[2]:
    st.subheader("Master mã hàng")

    st.markdown("""
    **Ý nghĩa cột**
    - `product_code`: mã hàng được lấy từ barcode.
    - `product_name`: tên chi tiết may.
    - `target_uph`: target Units Per Hour.
    - `sam_minutes`: Standard Allowed Minutes / 1 sản phẩm.
    - `note`: ghi chú.
    """)

    master = load_master()

    edited = st.data_editor(
        master,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        column_config={
            "target_uph": st.column_config.NumberColumn(
                "Target UPH",
                min_value=0.0,
                format="%.2f"
            ),
            "sam_minutes": st.column_config.NumberColumn(
                "SAM (minutes)",
                min_value=0.0,
                format="%.2f"
            ),
        }
    )

    c1, c2 = st.columns(2)

    if c1.button("💾 Lưu Master", use_container_width=True):
        try:
            save_master(edited)
            st.success("Đã lưu Master.")
            st.rerun()
        except Exception as e:
            st.error(f"Không thể lưu Master: {e}")

    template_csv = pd.DataFrame([
        {
            "product_code": "SOFA-X001",
            "product_name": "Seat Cover X001",
            "target_uph": 18,
            "sam_minutes": 3.33,
            "note": ""
        }
    ]).to_csv(index=False).encode("utf-8-sig")

    c2.download_button(
        "⬇️ Tải file mẫu Master CSV",
        template_csv,
        file_name="product_master_template.csv",
        mime="text/csv",
        use_container_width=True
    )

    uploaded = st.file_uploader(
        "Import Master CSV",
        type=["csv"]
    )

    if uploaded is not None:
        try:
            upload_df = pd.read_csv(uploaded)
            st.dataframe(upload_df, use_container_width=True, hide_index=True)

            if st.button("Import và thay thế Master"):
                save_master(upload_df)
                st.success("Import Master thành công.")
                st.rerun()
        except Exception as e:
            st.error(f"File CSV không hợp lệ: {e}")

# =========================
# TAB 4 - HISTORY
# =========================
with tabs[3]:
    st.subheader("Lịch sử scan")

    scan_df = load_scans(start_dt, end_dt)

    if scan_df.empty:
        st.info("Không có dữ liệu.")
    else:
        st.dataframe(
            scan_df[
                [
                    "id", "scanned_at", "barcode", "product_code",
                    "product_name", "line", "cell", "operator", "qty"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

        scan_id = st.number_input(
            "ID cần xoá nếu scan nhầm",
            min_value=0,
            value=0,
            step=1
        )

        if st.button("🗑️ Xoá bản ghi"):
            if scan_id > 0:
                delete_scan(int(scan_id))
                st.success(f"Đã xoá ID {scan_id}.")
                st.rerun()

st.divider()
st.caption(
    "Công thức chính: Actual UPH = Output / số giờ ca đã chạy. "
    "Efficiency = Actual UPH / Target UPH × 100%."
)
