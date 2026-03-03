# -*- coding: utf-8 -*-
"""
库存滞销预测系统
作者：AI Assistant
版本：1.2 (修复CSV编码问题)
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime, timedelta
import calendar
from dateutil.relativedelta import relativedelta
from io import BytesIO
import warnings

# 忽略警告
warnings.filterwarnings('ignore')

# 设置页面配置 - 必须在最前面
st.set_page_config(
    page_title="库存滞销预测系统",
    page_icon="📦",
    layout="wide",
    initial_sidebar_state="expanded"
)


# ==================== 初始化Session State ====================
def init_session_state():
    """初始化所有session state变量"""
    if 'data' not in st.session_state:
        st.session_state.data = None

    if 'monthly_factors' not in st.session_state:
        st.session_state.monthly_factors = {}

    if 'calculation_history' not in st.session_state:
        st.session_state.calculation_history = []

    if 'current_results' not in st.session_state:
        st.session_state.current_results = None


# 执行初始化
init_session_state()


# ==================== 辅助函数 ====================

def safe_float_conversion(value):
    """安全地将值转换为浮点数"""
    try:
        if pd.isna(value) or value is None:
            return 0.0
        return float(value)
    except (ValueError, TypeError):
        return 0.0


def format_number(num):
    """格式化数字显示"""
    if pd.isna(num) or num is None:
        return "0"
    try:
        num_float = float(num)
        return f"{num_float:,.0f}"
    except:
        return str(num)


def load_data(file):
    """加载数据文件，支持多种编码"""
    try:
        if file.name.endswith('.csv'):
            # 尝试不同的编码读取CSV
            encodings = ['utf-8', 'gbk', 'gb2312', 'utf-8-sig']
            for encoding in encodings:
                try:
                    file.seek(0)  # 重置文件指针
                    df = pd.read_csv(file, encoding=encoding)
                    return df, None
                except UnicodeDecodeError:
                    continue
            # 如果所有编码都失败，使用默认方式
            file.seek(0)
            df = pd.read_csv(file)
        else:
            df = pd.read_excel(file)
        return df, None
    except Exception as e:
        return None, str(e)


def validate_columns(df, required_columns):
    """验证必要的列是否存在"""
    missing = [col for col in required_columns if col not in df.columns]
    return len(missing) == 0, missing


def parse_month(month_str):
    """解析月份字符串"""
    if pd.isna(month_str) or month_str is None:
        return None
    month_str = str(month_str).strip()
    if '月' in month_str:
        try:
            return int(month_str.replace('月', ''))
        except:
            return None
    elif month_str.isdigit():
        num = int(month_str)
        if 1 <= num <= 12:
            return num
    return None


def prepare_dataframe(df):
    """预处理数据框，确保数值列类型正确"""
    df_processed = df.copy()

    # 确保数值列是浮点数类型
    numeric_columns = ['日均', 'FBA库存', '在途库存', '本地库存']
    for col in numeric_columns:
        if col in df_processed.columns:
            df_processed[col] = df_processed[col].apply(safe_float_conversion)

    return df_processed


# ==================== 侧边栏配置 ====================
with st.sidebar:
    st.title("📦 库存滞销预测系统")
    st.markdown("---")

    # 1. 数据上传区域
    st.header("📤 1. 上传数据")
    uploaded_file = st.file_uploader(
        "选择数据文件 (CSV/Excel)",
        type=['csv', 'xlsx', 'xls'],
        help="文件需要包含：店铺、MSKU、品名、日均、FBA库存、在途库存、本地库存"
    )

    # 2. 预测日期配置
    st.header("📅 2. 预测日期")

    date_option = st.radio(
        "日期设置方式",
        ["📅 具体日期", "⏱️ 销售天数", "📆 年月"],
        horizontal=True,
        key="date_option"
    )

    today = datetime.now().date()

    if date_option == "📅 具体日期":
        forecast_date = st.date_input(
            "选择截止日期",
            value=today + timedelta(days=90),
            min_value=today + timedelta(days=1),
            max_value=today + relativedelta(years=2)
        )
        days_to_forecast = (forecast_date - today).days

    elif date_option == "⏱️ 销售天数":
        days_input = st.number_input(
            "销售天数",
            min_value=1,
            max_value=730,
            value=90,
            step=1
        )
        forecast_date = today + timedelta(days=days_input)
        days_to_forecast = days_input

    else:  # 年月
        col1, col2 = st.columns(2)
        with col1:
            year = st.number_input("年", min_value=today.year, max_value=today.year + 2, value=today.year)
        with col2:
            month = st.number_input("月", min_value=1, max_value=12, value=12)

        last_day = calendar.monthrange(year, month)[1]
        forecast_date = datetime(year, month, last_day).date()
        if forecast_date <= today:
            forecast_date = today + timedelta(days=30)
        days_to_forecast = (forecast_date - today).days

    st.caption(f"📌 距离今天: **{days_to_forecast}天**")
    st.caption(f"📌 截止日期: **{forecast_date.strftime('%Y-%m-%d')}**")

    # 3. 销售截止条件
    st.header("⏰ 3. 销售截止条件")
    sell_until_option = st.selectbox(
        "计算模式",
        ["指定日期", "库存售完为止", "同时计算"],
        help="指定日期：计算到该日期的销售\n库存售完为止：计算库存能卖多久\n同时计算：两种都计算"
    )

    # 4. 季节性系数配置
    st.header("📈 4. 季节性系数")

    with st.expander("⚙️ 系数设置", expanded=True):
        # 初始化默认系数
        if not st.session_state.monthly_factors:
            default_config = [
                ("1月", 1.0), ("2月", 1), ("3月", 1.2),
                ("4月", 1.4), ("5月", 1.5), ("6月", 1.3)
            ]
            for i, (month, value) in enumerate(default_config):
                st.session_state.monthly_factors[f"factor_{i}"] = {
                    'month': month, 'value': value
                }

        # 显示现有系数
        factors_to_remove = []
        for key, factor in list(st.session_state.monthly_factors.items()):
            col1, col2, col3 = st.columns([2, 1, 0.5])
            with col1:
                month = st.text_input(
                    "月份", value=factor['month'], key=f"month_{key}",
                    placeholder="例: 9月"
                )
            with col2:
                value = st.number_input(
                    "系数", min_value=0.1, max_value=2.0, value=float(factor['value']),
                    step=0.1, format="%.1f", key=f"value_{key}"
                )
            with col3:
                if st.button("❌", key=f"del_{key}"):
                    factors_to_remove.append(key)

            st.session_state.monthly_factors[key] = {'month': month, 'value': value}

        # 删除系数
        for key in factors_to_remove:
            del st.session_state.monthly_factors[key]
            st.rerun()

        # 添加新系数
        if st.button("➕ 添加月份", use_container_width=True):
            new_key = f"factor_new_{len(st.session_state.monthly_factors)}"
            st.session_state.monthly_factors[new_key] = {'month': '新月份', 'value': 1.0}
            st.rerun()

    # 5. 高级选项
    st.header("🔧 5. 高级选项")
    with st.expander("高级设置", expanded=False):
        st.markdown("**本地库存计算方式**")
        local_inventory_method = st.radio(
            "选择本地库存处理方式",
            ["传统方式：全部计入滞销", "智能方式：考虑补货逻辑"],
            index=1,  # 默认选择智能方式
            help="""
                传统方式：本地库存全部算作滞销
                智能方式：先卖FBA和在途，不够再从本地补货，补完还卖不完的才算滞销
                """
        )
        show_monthly_detail = st.checkbox("显示月度明细", value=True)
        use_linear_decay = st.checkbox("使用线性衰减", value=False)

        if use_linear_decay:
            decay_rate = st.slider("月衰减率 (%)", 0, 50, 10) / 100

        # 导出格式选择
        st.markdown("**导出格式**")
        export_format = st.radio(
            "选择下载格式",
            ["CSV (UTF-8) 适合系统导入", "CSV (GBK) 适合Excel打开", "Excel文件"],
            horizontal=False,
            index=1,  # 默认选择GBK，更适合中文用户
            help="如果Excel打开乱码，请选择CSV (GBK)格式"
        )

    # 6. 计算按钮
    st.markdown("---")
    calculate_btn = st.button("🚀 开始计算预测", type="primary", use_container_width=True)

# ==================== 主界面 ====================

# 显示标题
st.title("📊 库存滞销预测看板")
st.markdown("---")

# 处理上传的文件
if uploaded_file is not None:
    # 加载数据
    df, error = load_data(uploaded_file)

    if error:
        st.error(f"❌ 文件读取失败: {error}")
        st.stop()

    # 预处理数据
    df = prepare_dataframe(df)
    # 用session_state来保存数据
    st.session_state.data = df

    # 显示数据预览
    with st.expander("📋 点击查看原始数据预览", expanded=True):
        # 数据概览指标
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.metric("总SKU数量", len(df))
        with col2:
            st.metric("总FBA库存", format_number(df['FBA库存'].sum() if 'FBA库存' in df.columns else 0))
        with col3:
            st.metric("总在途库存", format_number(df['在途库存'].sum() if '在途库存' in df.columns else 0))
        with col4:
            st.metric("总本地库存", format_number(df['本地库存'].sum() if '本地库存' in df.columns else 0))

        # 数据表格
        st.dataframe(df.head(10), use_container_width=True)

        # 数据验证
        required_cols = ['店铺', 'MSKU', '品名', '日均', 'FBA库存', '在途库存', '本地库存']
        is_valid, missing = validate_columns(df, required_cols)

        if not is_valid:
            st.error(f"❌ 缺少必要列: {', '.join(missing)}")
            st.stop()
        else:
            st.success("✅ 数据格式正确")
else:
    # 显示使用说明
    st.info("👈 请在左侧边栏上传数据文件开始使用")

    # 示例数据展示
    with st.expander("📖 查看使用说明和数据格式示例", expanded=True):
        st.markdown("""
        ### 📤 数据格式要求

        上传的Excel或CSV文件必须包含以下列：

        | 列名 | 说明 | 示例 |
        |------|------|------|
        | 店铺 | 店铺名称 | 北京店 |
        | MSKU | 商品SKU编码 | ABC123 |
        | 品名 | 商品名称 | 测试商品 |
        | 日均 | 日均销量 | 10.5 |
        | FBA库存 | FBA仓库库存 | 100 |
        | 在途库存 | 在途库存 | 50 |
        | 本地库存 | 本地库存 | 30 |

        ### 📥 导出格式说明

        - **CSV (UTF-8)**: 适合导入其他系统，Excel打开可能乱码
        - **CSV (GBK)**: 适合用Excel直接打开，不会乱码
        - **Excel文件**: 直接生成Excel格式

        ### 🎯 功能特点

        - **灵活日期**：支持多种日期设置方式
        - **自定义系数**：自由配置各月销售系数
        - **多模式计算**：支持指定日期和售完日期计算
        - **可视化分析**：多种图表展示分析结果
        - **数据导出**：支持多种格式导出
        """)

    st.stop()

# ==================== 计算预测 ====================
if calculate_btn and st.session_state.data is not None:
    with st.spinner("🔄 正在计算预测，请稍候..."):
        # 取出会话中保存的数据
        df = st.session_state.data.copy()

        # 1. 基础计算 - 确保所有数值都是float
        df['日均'] = df['日均'].apply(safe_float_conversion)
        df['FBA库存'] = df['FBA库存'].apply(safe_float_conversion)
        df['在途库存'] = df['在途库存'].apply(safe_float_conversion)
        df['本地库存'] = df['本地库存'].apply(safe_float_conversion)

        df['已发出库存'] = df['FBA库存'] + df['在途库存']
        total_inventory = df['FBA库存'].sum() + df['在途库存'].sum() + df['本地库存'].sum()

        # 2. 构建月份系数映射
        month_factor_map = {}
        for factor_data in st.session_state.monthly_factors.values():
            month_num = parse_month(factor_data['month'])
            if month_num:
                month_factor_map[month_num] = float(factor_data['value'])

        if not month_factor_map:
            st.warning("⚠️ 未配置有效月份系数，将使用默认系数1.0")

        # 3. 计算各月天数
        current_date = today
        monthly_data = []

        while current_date < forecast_date:
            month_num = current_date.month
            month_key = f"{month_num}月"
            month_end = datetime(
                current_date.year, current_date.month,
                calendar.monthrange(current_date.year, current_date.month)[1]
            ).date()

            if month_end > forecast_date:
                days = (forecast_date - current_date).days
            else:
                days = (month_end - current_date).days + 1

            # 获取系数
            base_factor = month_factor_map.get(month_num, 1.0)

            # 线性衰减
            if use_linear_decay:
                months_passed = (current_date.year - today.year) * 12 + (current_date.month - today.month)
                actual_factor = base_factor * (1 - decay_rate) ** months_passed
            else:
                actual_factor = base_factor

            monthly_data.append({
                'month_key': month_key,
                'month_num': month_num,
                'days': days,
                'base_factor': base_factor,
                'actual_factor': actual_factor
            })

            # 下个月
            if current_date.month == 12:
                current_date = datetime(current_date.year + 1, 1, 1).date()
            else:
                current_date = datetime(current_date.year, current_date.month + 1, 1).date()

        # 4. 计算每个SKU的预测
        results = df.copy()
        results['预计总销售'] = 0.0
        results['预计售完日期'] = None
        results['剩余库存售完天数'] = 0.0

        if show_monthly_detail:
            results['各月销售明细'] = ""

        # 存储月度汇总数据
        monthly_sales_total = {month_info['month_key']: 0.0 for month_info in monthly_data}

        for idx, row in results.iterrows():
            base_daily = float(row['日均'])
            total_sales = 0.0
            monthly_sales_detail = []

            # 售完日期计算
            remaining_inventory = float(row['已发出库存'])
            days_to_sell_out = 0.0
            sell_out_date = None

            for month_info in monthly_data:
                days = month_info['days']
                monthly_daily = base_daily * month_info['actual_factor']
                monthly_sales = monthly_daily * days

                # 售完日期计算
                if sell_until_option != "指定日期":
                    if remaining_inventory > 0:
                        if monthly_daily > 0:
                            days_can_sell = min(days, remaining_inventory / monthly_daily)
                            days_to_sell_out += days_can_sell
                            remaining_inventory -= monthly_daily * days_can_sell

                            if remaining_inventory <= 0 and sell_out_date is None:
                                start_date = today + timedelta(days=int(days_to_sell_out - days_can_sell))
                                sell_out_date = start_date + timedelta(days=int(days_can_sell))

                # 销售累计
                if sell_until_option == "指定日期" or sell_until_option == "同时计算":
                    total_sales += monthly_sales

                if show_monthly_detail:
                    monthly_sales_detail.append(
                        f"{month_info['month_key']}(x{month_info['actual_factor']:.1f}): {monthly_sales:.0f}"
                    )

                # 月度汇总
                monthly_sales_total[month_info['month_key']] += monthly_sales

            results.loc[idx, '预计总销售'] = total_sales

            if sell_out_date:
                results.loc[idx, '预计售完日期'] = sell_out_date.strftime('%Y-%m-%d')
                results.loc[idx, '剩余库存售完天数'] = round(days_to_sell_out, 1)

            if show_monthly_detail:
                results.loc[idx, '各月销售明细'] = " | ".join(monthly_sales_detail)

        # 5. 计算滞销
        if sell_until_option == "库存售完为止":
            results['已发出滞销'] = 0.0
            results['预计总销售'] = results['已发出库存']
        else:
            results['已发出滞销'] = results['已发出库存'] - results['预计总销售']
            results['已发出滞销'] = results['已发出滞销'].apply(lambda x: max(0.0, x))

        # 本地库存
        if local_inventory_method == "传统方式：全部计入滞销":
            # 传统方式：本地库存全部计入滞销
            results['本地滞销'] = results['本地库存']
            local_method_display = "传统方式（全部滞销）"
        else:
            # 智能方式：考虑补货逻辑
            def calculate_local_slow_moving(row):
                """
                智能计算本地库存滞销数量
                逻辑：
                1. 先用已发出库存（FBA+在途）销售
                2. 如果不够卖，从本地补货
                3. 补货后还卖不完的才算是本地滞销
                """
                # 已发出库存（FBA+在途）
                shipped_inventory = row['已发出库存']
                # 本地库存
                local_inventory = row['本地库存']
                # 预计总销售
                total_sales = row['预计总销售']

                # 情况1：预计销售 <= 已发出库存，不需要动用本地库存
                if total_sales <= shipped_inventory:
                    return 0.0

                # 情况2：预计销售 > 已发出库存，需要从本地补货
                else:
                    # 需要从本地补货的数量
                    needed_from_local = total_sales - shipped_inventory
                    # 实际能从本地拿货的数量（不超过本地库存）
                    taken_from_local = min(needed_from_local, local_inventory)
                    # 本地滞销 = 本地库存 - 实际拿货数量
                    local_slow = local_inventory - taken_from_local
                    return max(0.0, local_slow)


            results['本地滞销'] = results.apply(calculate_local_slow_moving, axis=1)
            local_method_display = "智能方式（考虑补货）"
        # 总滞销
        results['总滞销'] = results['已发出滞销'] + results['本地滞销']

        # 滞销率
        total_sku_inventory = results['FBA库存'] + results['在途库存'] + results['本地库存']
        results['滞销率'] = (results['总滞销'] / total_sku_inventory * 100).round(2)
        results['滞销率'] = results['滞销率'].fillna(0)

        # 预警等级
        conditions = [
            (results['滞销率'] >= 70),
            (results['滞销率'] >= 50),
            (results['滞销率'] >= 30),
            (results['滞销率'] < 30)
        ]
        choices = ['🔴 严重', '🟠 高风险', '🟡 中等', '🟢 健康']
        results['预警等级'] = np.select(conditions, choices, default='⚪ 未知')

        # 保存结果
        st.session_state.current_results = results

        # ==================== 显示结
        # 果 ====================

        st.markdown("---")
        st.header("📊 预测结果")

        # 预测参数卡片
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.info(f"📅 **截止日期**: {forecast_date.strftime('%Y-%m-%d')}")
        with col2:
            st.info(f"⏱️ **预测周期**: {days_to_forecast}天")
        with col3:
            st.info(f"📊 **计算模式**: {sell_until_option}")
        with col4:
            st.info(f"📈 **系数月份**: {len(month_factor_map)}个")

        # 汇总指标
        col1, col2, col3, col4, col5, col6 = st.columns(6)
        with col1:
            st.metric("预计总销售", format_number(results['预计总销售'].sum()))
        with col2:
            st.metric("已发出滞销", format_number(results['已发出滞销'].sum()))
        with col3:
            st.metric("本地滞销", format_number(results['本地滞销'].sum()))
        with col4:
            st.metric("总滞销", format_number(results['总滞销'].sum()))
        with col5:
            avg_ratio = (results['总滞销'].sum() / total_inventory * 100) if total_inventory > 0 else 0
            st.metric("平均滞销率", f"{avg_ratio:.1f}%")
        with col6:
            high_risk_count = len(results[results['预警等级'].isin(['🔴 严重', '🟠 高风险'])])
            st.metric("高风险SKU", high_risk_count)

        # 详细数据表格
        st.subheader("📋 详细预测数据")

        display_cols = ['店铺', 'MSKU', '品名', '日均', 'FBA库存', '在途库存',
                        '本地库存', '已发出库存', '预计总销售']

        if sell_until_option != "指定日期":
            display_cols.extend(['预计售完日期', '剩余库存售完天数'])

        display_cols.extend(['已发出滞销', '本地滞销', '总滞销', '滞销率', '预警等级'])

        if show_monthly_detail and '各月销售明细' in results.columns:
            display_cols.append('各月销售明细')

        display_cols = [col for col in display_cols if col in results.columns]

        # 格式化显示
        styled_df = results[display_cols].style.format({
            '日均': '{:.1f}',
            'FBA库存': '{:.0f}',
            '在途库存': '{:.0f}',
            '本地库存': '{:.0f}',
            '已发出库存': '{:.0f}',
            '预计总销售': '{:.0f}',
            '剩余库存售完天数': '{:.1f}',
            '已发出滞销': '{:.0f}',
            '本地滞销': '{:.0f}',
            '总滞销': '{:.0f}',
            '滞销率': '{:.1f}%'
        })


        # 条件格式
        def color_risk(val):
            if pd.isna(val):
                return ''
            if '🔴' in str(val):
                return 'background-color: #ffcccc'
            elif '🟠' in str(val):
                return 'background-color: #ffe6cc'
            elif '🟡' in str(val):
                return 'background-color: #ffffcc'
            elif '🟢' in str(val):
                return 'background-color: #ccffcc'
            return ''


        styled_df = styled_df.applymap(color_risk, subset=['预警等级'])

        st.dataframe(styled_df, use_container_width=True, height=400)

        # ==================== 可视化分析 ====================

        st.subheader("📈 可视化分析")

        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "🏆 滞销排行", "🥧 库存构成", "📊 月度预测", "🚦 预警分布", "📅 售完分析"
        ])

        with tab1:
            # 滞销排行TOP15
            top_slow = results.nlargest(15, '总滞销')[['MSKU', '品名', '总滞销', '滞销率', '预警等级']]
            if len(top_slow) > 0:
                fig = px.bar(
                    top_slow,
                    x='MSKU',
                    y='总滞销',
                    color='预警等级',
                    text='总滞销',
                    title="滞销数量TOP15",
                    labels={'总滞销': '滞销数量', 'MSKU': 'SKU'},
                    color_discrete_map={
                        '🔴 严重': '#ff4444',
                        '🟠 高风险': '#ff8844',
                        '🟡 中等': '#ffcc44',
                        '🟢 健康': '#44cc44'
                    }
                )
                fig.update_traces(texttemplate='%{text:,.0f}', textposition='outside')
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("暂无滞销数据")

        with tab2:
            # 库存构成
            inventory_pie = pd.DataFrame({
                '类型': ['FBA库存', '在途库存', '本地库存', '已发出滞销'],
                '数量': [
                    results['FBA库存'].sum(),
                    results['在途库存'].sum(),
                    results['本地库存'].sum(),
                    results['已发出滞销'].sum()
                ]
            })
            inventory_pie = inventory_pie[inventory_pie['数量'] > 0]

            if len(inventory_pie) > 0:
                fig = px.pie(
                    inventory_pie,
                    values='数量',
                    names='类型',
                    title="库存构成分析",
                    hole=0.3
                )
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("无库存数据")

        with tab3:
            # 月度预测
            if len(monthly_data) > 0:
                monthly_df = pd.DataFrame(monthly_data)

                # 使用之前计算的月度销售总额
                monthly_sales_list = []
                for month_info in monthly_data:
                    month_key = month_info['month_key']
                    monthly_sales_list.append(monthly_sales_total.get(month_key, 0))

                monthly_df['预计销售'] = monthly_sales_list

                # 双轴图表
                fig = go.Figure()

                fig.add_trace(go.Bar(
                    x=monthly_df['month_key'],
                    y=monthly_df['预计销售'],
                    name='预计销售',
                    yaxis='y',
                    marker_color='#3366cc',
                    text=monthly_df['预计销售'].apply(lambda x: f'{x:,.0f}'),
                    textposition='auto'
                ))

                fig.add_trace(go.Scatter(
                    x=monthly_df['month_key'],
                    y=monthly_df['actual_factor'],
                    name='销售系数',
                    yaxis='y2',
                    line=dict(color='#ff9900', width=3),
                    mode='lines+markers',
                    text=monthly_df['actual_factor'].apply(lambda x: f'{x:.2f}'),
                    textposition='top center'
                ))

                fig.update_layout(
                    title='月度销售预测与系数对比',
                    xaxis=dict(title='月份'),
                    yaxis=dict(title='预计销售', side='left'),
                    yaxis2=dict(
                        title='销售系数',
                        side='right',
                        overlaying='y',
                        range=[0, max(2, monthly_df['actual_factor'].max() * 1.1)]
                    ),
                    legend=dict(x=0.01, y=0.99),
                    barmode='group'
                )

                st.plotly_chart(fig, use_container_width=True)

                # 月度明细
                with st.expander("查看月度明细"):
                    st.dataframe(monthly_df, use_container_width=True)
            else:
                st.info("无月度数据")

        with tab4:
            # 预警分布
            risk_dist = results['预警等级'].value_counts().reset_index()
            risk_dist.columns = ['预警等级', '数量']

            if len(risk_dist) > 0:
                fig = px.pie(
                    risk_dist,
                    values='数量',
                    names='预警等级',
                    title="SKU预警等级分布",
                    color='预警等级',
                    color_discrete_map={
                        '🔴 严重': '#ff4444',
                        '🟠 高风险': '#ff8844',
                        '🟡 中等': '#ffcc44',
                        '🟢 健康': '#44cc44'
                    }
                )
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("无预警数据")

        with tab5:
            if '预计售完日期' in results.columns and sell_until_option != "指定日期":
                valid_dates = results[results['预计售完日期'].notna()].copy()

                if len(valid_dates) > 0:
                    # 售完日期分布
                    valid_dates['售完日期'] = pd.to_datetime(valid_dates['预计售完日期'])
                    valid_dates['周'] = valid_dates['售完日期'].dt.strftime('%Y-%W')
                    weekly = valid_dates.groupby('周').size().reset_index(name='数量')

                    fig = px.line(
                        weekly,
                        x='周',
                        y='数量',
                        markers=True,
                        title="每周售完SKU数量趋势",
                        labels={'数量': 'SKU数量', '周': '周次'}
                    )
                    st.plotly_chart(fig, use_container_width=True)

                    # 售完天数分布
                    fig = px.histogram(
                        valid_dates,
                        x='剩余库存售完天数',
                        nbins=20,
                        title="库存售完天数分布",
                        labels={'剩余库存售完天数': '天数', 'count': 'SKU数量'}
                    )
                    st.plotly_chart(fig, use_container_width=True)

                    # 售完统计
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        st.metric("最早售完", valid_dates['预计售完日期'].min())
                    with col2:
                        st.metric("最晚售完", valid_dates['预计售完日期'].max())
                    with col3:
                        avg_days = valid_dates['剩余库存售完天数'].mean()
                        st.metric("平均售完天数", f"{avg_days:.1f}天")
                else:
                    st.info("暂无售完日期数据")
            else:
                st.info("未选择售完日期计算模式")

        # ==================== 高风险预警 ====================

        st.subheader("⚠️ 高风险SKU预警")
        high_risk = results[results['预警等级'].isin(['🔴 严重', '🟠 高风险'])].sort_values('滞销率', ascending=False)

        if len(high_risk) > 0:
            st.error(f"发现 {len(high_risk)} 个高风险SKU（滞销率 > 50%）")

            high_risk_display = high_risk[['店铺', 'MSKU', '品名', 'FBA库存', '在途库存',
                                           '本地库存', '总滞销', '滞销率', '预警等级']]
            st.dataframe(
                high_risk_display.style.format({
                    'FBA库存': '{:.0f}',
                    '在途库存': '{:.0f}',
                    '本地库存': '{:.0f}',
                    '总滞销': '{:.0f}',
                    '滞销率': '{:.1f}%'
                }),
                use_container_width=True
            )

            # 处理建议
            st.info("💡 **处理建议**：")
            for _, row in high_risk.head(5).iterrows():
                if row['滞销率'] > 80:
                    suggestion = "立即清理库存"
                elif row['滞销率'] > 60:
                    suggestion = "考虑促销活动"
                else:
                    suggestion = "观察市场变化"

                st.markdown(f"- **{row['MSKU']}** {row['品名']}: 滞销{row['总滞销']:.0f}件，{suggestion}")
        else:
            st.success("✅ 暂无高风险SKU，库存状况良好！")

        # ==================== 数据导出 ====================

        st.subheader("📥 数据导出")

        col1, col2, col3 = st.columns(3)

        with col1:
            # 根据选择的格式导出完整数据
            if "UTF-8" in export_format:
                csv_data = results.to_csv(index=False, encoding='utf-8-sig')
                file_name = f"库存预测_{forecast_date.strftime('%Y%m%d')}_UTF8.csv"
                btn_label = "📊 下载完整数据 (UTF-8)"
                mime = "text/csv"
            elif "GBK" in export_format:
                csv_data = results.to_csv(index=False, encoding='gbk')
                file_name = f"库存预测_{forecast_date.strftime('%Y%m%d')}_GBK.csv"
                btn_label = "📊 下载完整数据 (GBK)"
                mime = "text/csv"
            else:  # Excel
                output = BytesIO()
                with pd.ExcelWriter(output, engine='openpyxl') as writer:
                    results.to_excel(writer, index=False, sheet_name='预测结果')
                csv_data = output.getvalue()
                file_name = f"库存预测_{forecast_date.strftime('%Y%m%d')}.xlsx"
                btn_label = "📊 下载完整数据 (Excel)"
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

            st.download_button(
                label=btn_label,
                data=csv_data,
                file_name=file_name,
                mime=mime,
                use_container_width=True
            )

        with col2:
            # 汇总数据 - 使用GBK编码方便Excel打开
            summary_data = {
                '指标': ['预测日期', '预测天数', '计算模式', '总SKU', '总库存',
                         '预计销售', '总滞销', '平均滞销率', '高风险SKU'],
                '数值': [
                    forecast_date.strftime('%Y-%m-%d'),
                    days_to_forecast,
                    sell_until_option,
                    len(results),
                    format_number(total_inventory),
                    format_number(results['预计总销售'].sum()),
                    format_number(results['总滞销'].sum()),
                    f"{avg_ratio:.1f}%",
                    high_risk_count
                ]
            }
            summary_df = pd.DataFrame(summary_data)

            if "GBK" in export_format or "Excel" in export_format:
                # 对于汇总报告，使用GBK编码方便Excel打开
                csv_summary = summary_df.to_csv(index=False, encoding='gbk')
            else:
                csv_summary = summary_df.to_csv(index=False, encoding='utf-8-sig')

            st.download_button(
                label="📋 下载汇总报告",
                data=csv_summary,
                file_name=f"汇总报告_{forecast_date.strftime('%Y%m%d')}.csv",
                mime="text/csv",
                use_container_width=True
            )

        with col3:
            if '预计售完日期' in results.columns and 'valid_dates' in locals() and len(valid_dates) > 0:
                sell_out_data = valid_dates[['MSKU', '品名', 'FBA库存', '在途库存',
                                             '预计售完日期', '剩余库存售完天数']]

                if "GBK" in export_format or "Excel" in export_format:
                    csv_sellout = sell_out_data.to_csv(index=False, encoding='gbk')
                else:
                    csv_sellout = sell_out_data.to_csv(index=False, encoding='utf-8-sig')

                st.download_button(
                    label="⏰ 下载售完日期",
                    data=csv_sellout,
                    file_name=f"售完日期_{forecast_date.strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True
                )

# ==================== 页脚 ====================
st.markdown("---")
st.markdown(
    """
    <div style='text-align: center; color: gray; padding: 10px;'>
        库存滞销预测系统 v1.2 | 数据仅供参考，请结合实际情况使用
    </div>
    """,
    unsafe_allow_html=True
)