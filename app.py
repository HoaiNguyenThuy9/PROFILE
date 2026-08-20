import datetime
import pandas as pd
import streamlit as st

# Cấu hình trang
st.set_page_config(
    page_title="Quản lý Năng suất May Sofa", page_icon="🛋️", layout="wide"
)

# 1. DỮ LIỆU MẪU (Mô phỏng Database)
@st.cache_data
def load_data():
  data = {
      "Mã Hàng": [
          "SOFA-MODERN-01",
          "SOFA-CLASSIC-02",
          "SOFA-COMPACT-03",
          "SOFA-LSHAPE-04",
      ],
      "Tên Sản Phẩm": [
          "Sofa Hiện Đại Góc L",
          "Sofa Tân Cổ Điển",
          "Sofa Băng Nhỏ Gọn",
          "Sofa Chữ L Cao Cấp",
      ],
      "Line/Cell": ["Line A1", "Line A2", "Cell B1", "Cell B2"],
      "Định Mức (Phút/Bộ)": [120, 180, 90, 150],
      "Kế Hoạch Ngày (Bộ)": [40, 25, 50, 30],
      "Công Nhân Trực Tiếp": [10, 8, 6, 12],
  }
  return pd.DataFrame(data)


df_database = load_data()

# 2. GIAO DIỆN CHÍNH
st.title("🛋️ Hệ Thống Quản Lý & Tính Toán Năng Suất May Sofa")
st.markdown("---")

# Thanh sidebar để chọn phương thức nhập
st.sidebar.header("🔍 Tra Cứu & Scan Mã Hàng")
scan_input = st.sidebar.text_input(
    "Quét hoặc nhập Mã Hàng (Barcode):",
    placeholder="Ví dụ: SOFA-MODERN-01",
)

# Thêm bộ lọc nếu không dùng scan trực tiếp
selected_line = st.sidebar.selectbox(
    "Hoặc chọn theo Line/Cell:", ["Tất cả"] + list(df_database["Line/Cell"].unique())
)

# Lọc dữ liệu dựa trên input
df_filtered = df_database.copy()
if scan_input:
  df_filtered = df_filtered[
      df_filtered["Mã Hàng"].str.contains(scan_input, case=False, na=False)
  ]
if selected_line != "Tất cả":
  df_filtered = df_filtered[df_filtered["Line/Cell"] == selected_line]

# Hiển thị bảng danh mục mã hàng hiện có
with st.expander("📋 Xem danh mục mã hàng trong hệ thống", expanded=False):
  st.dataframe(df_database, use_container_width=True)

st.markdown("### 📊 Kết Quả Tra Cứu & Tính Toán Năng Suất")

if df_filtered.empty:
  st.warning(
      "⚠️ Không tìm thấy mã hàng phù hợp. Vui lòng kiểm tra lại mã scan hoặc bộ"
      " lọc."
  )
else:
  for index, row in df_filtered.iterrows():
    with st.container():
      st.subheader(
          f"Mã: {row['Mã Hàng']} - {row['Tên Sản Phẩm']} (Khu vực:"
          f" {row['Line/Cell']})"
      )

      col1, col2, col3 = st.columns(3)
      with col1:
        st.metric(
            label="Định Mức Thời Gian",
            value=f"{row['Định Mức (Phút/Bộ)']} phút/bộ",
        )
      with col2:
        st.metric(label="Kế Hoạch Ngày", value=f"{row['Kế Hoạch Ngày (Bộ)']}")
      with col3:
        st.metric(label="Số Lượng Lao Động", value=f"{row['Công Nhân Trực Tiếp']} người")

      # Khu vực nhập liệu thực tế để tính toán năng suất
      st.markdown("#### ⏱️ Nhập liệu thực tế ca sản xuất")
      col_in1, col_in2, col_in3 = st.columns(3)

      with col_in1:
        hours_worked = st.number_input(
            f"Số giờ làm việc thực tế ({row['Mã Hàng']})",
            min_value=1.0,
            max_value=12.0,
            value=8.0,
            key=f"h_{index}",
        )
      with col_in2:
        actual_qty = st.number_input(
            f"Số lượng sản phẩm hoàn thành ({row['Mã Hàng']})",
            min_value=0,
            value=int(row["Kế Hoạch Ngày (Bộ)"] * 0.9),
            key=f"q_{index}",
        )
      with col_in3:
        defect_qty = st.number_input(
            f"Số lượng hàng lỗi/hỏng ({row['Mã Hàng']})",
            min_value=0,
            value=1,
            key=f"d_{index}",
        )

      # Tính toán các chỉ số
      good_qty = max(0, actual_qty - defect_qty)
      productivity_per_hour = (
          good_qty / hours_worked if hours_worked > 0 else 0
      )
      efficiency = (
          (actual_qty / row["Kế Hoạch Ngày (Bộ)"]) * 100
          if row["Kế Hoạch Ngày (Bộ)"] > 0
          else 0
      )
      labor_productivity = (
          good_qty / row["Công Nhân Trực Tiếp"]
          if row["Công Nhân Trực Tiếp"] > 0
          else 0
      )

      # Hiển thị kết quả tính toán
      st.info(
          f"**Chỉ số năng suất cho {row['Line/Cell']}:**\n\n"
          f"- Sản phẩm đạt chuẩn: **{good_qty} bộ** (Lỗi: {defect_qty} bộ)\n"
          f"- Năng suất thực tế: **{productivity_per_hour:.2f} bộ/giờ**\n"
          f"- Hiệu suất hoàn thành kế hoạch: **{efficiency:.1f}%**\n"
          f"- Năng suất bình quân đầu người: **{labor_productivity:.2f} bộ/người**"
      )
      st.markdown("---")
