import streamlit as st
import pandas as pd
import time
import requests
import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import base64

# ---------------------------------------------------------
# ページ設定
# ---------------------------------------------------------
st.set_page_config(
    page_title="JPEX気象スクレイパー (自動収集版)",
    page_icon="🌤️",
    layout="wide"
)

# ---------------------------------------------------------
# 地点設定
# ---------------------------------------------------------
STATIONS = {
    "大阪 (関西/需要中心)": {"prec_no": 62, "block_no": 47772, "area_code": "270000"},
    "神戸 (関西/需要副次)": {"prec_no": 63, "block_no": 47770, "area_code": "280000"},
    "高松 (四国/PV供給)":   {"prec_no": 72, "block_no": 47891, "area_code": "370000"},
    "福岡 (九州/PV供給)":   {"prec_no": 82, "block_no": 47807, "area_code": "400000"},
    "名古屋 (中部/連系)":   {"prec_no": 51, "block_no": 47636, "area_code": "230000"},
    "東京 (東京/市場心理)": {"prec_no": 44, "block_no": 47662, "area_code": "130000"},
}

# ---------------------------------------------------------
# ユーティリティ関数
# ---------------------------------------------------------
def get_jst_now():
    """日本時間の現在時刻を取得"""
    return datetime.now(ZoneInfo("Asia/Tokyo"))

def clean_jma_value(val):
    """気象庁データの値をクリーニング"""
    if pd.isna(val): return None
    s_val = str(val).replace("]", "").replace(")", "").replace(" ", "")
    if any(x in s_val for x in ["///", "--", "×", "#", "*"]): return None
    try: return float(s_val)
    except ValueError: return s_val

# ---------------------------------------------------------
# データ取得関数 (ベースロジックはそのまま活用)
# ---------------------------------------------------------
def fetch_historical_data_robust(station_name, prec_no, block_no, date):
    url = f"https://www.data.jma.go.jp/obd/stats/etrn/view/hourly_s1.php?prec_no={prec_no}&block_no={block_no}&year={date.year}&month={date.month}&day={date.day}&view="
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(url, headers=headers, timeout=10)
        res.raise_for_status()
        dfs = pd.read_html(io.StringIO(res.text))
        target_df = next((df for df in dfs if 24 <= df.shape[0] <= 26), None)
        
        if target_df is None: return None

        if isinstance(target_df.columns, pd.MultiIndex):
            target_df.columns = ["_".join([str(i) for i in col if "Unnamed" not in str(i)]) for col in target_df.columns]
        
        df_new = pd.DataFrame()
        col_map = {'hour': '時', 'temperature': '気温', 'precipitation': '降水', 
                   'sunshine': '日照', 'solar_radiation': '日射', 'weather': '天気'}

        for key, keyword in col_map.items():
            for c in target_df.columns:
                if keyword in c:
                    if key != 'weather': df_new[key] = target_df[c].apply(clean_jma_value)
                    else: df_new[key] = target_df[c].astype(str).replace("nan", "")
                    break
        
        if 'hour' not in df_new.columns: return None
        
        df_new['datetime'] = pd.to_datetime(date.strftime('%Y-%m-%d') + ' ' + df_new['hour'].astype(str) + ':00:00', errors='coerce')
        df_new['station'] = station_name
        df_new['date'] = date.strftime('%Y-%m-%d')
        cols = [c for c in ['datetime', 'station', 'date', 'hour', 'temperature', 'precipitation', 'sunshine', 'solar_radiation', 'weather'] if c in df_new.columns]
        return df_new[cols]
    except:
        return None

def fetch_jma_forecast(station_name, area_code):
    url = f"https://www.jma.go.jp/bosai/forecast/data/forecast/{area_code}.json"
    try:
        r = requests.get(url, timeout=10)
        data = r.json()
        records = []
        if len(data) > 0:
            ts = data[0]['timeSeries']
            for s in ts:
                if 'temps' in s['areas'][0]:
                    t_def, temps = s['timeDefines'], s['areas'][0]['temps']
                    for i, t in enumerate(t_def):
                        dt = pd.to_datetime(t).tz_convert('Asia/Tokyo').tz_localize(None)
                        records.append({"datetime": dt, "station": station_name, "type": "Short", "temperature": temps[i]})
        if len(data) > 1:
            weekly = data[1]['timeSeries']
            w_def = weekly[0]['timeDefines']
            w_codes = weekly[0]['areas'][0]['weatherCodes']
            mins = weekly[1]['areas'][0]['tempsMin']
            maxs = weekly[1]['areas'][0]['tempsMax']
            for i, t in enumerate(w_def):
                dt = pd.to_datetime(t).tz_convert('Asia/Tokyo').tz_localize(None)
                records.append({"datetime": dt, "station": station_name, "type": "Weekly",
                                "temperature_min": mins[i], "temperature_max": maxs[i], "weather_code": w_codes[i]})
        return pd.DataFrame(records)
    except:
        return pd.DataFrame()

# ---------------------------------------------------------
# 【新規】自動収集用のラッパー関数（キャッシュ付き）
# ---------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner="過去1週間分の気象実績を自動収集しています（初回のみ数十秒かかります）...")
def auto_collect_historical_data():
    now = get_jst_now()
    # 過去1週間（7日前〜昨日/今日）
    start_date = now - timedelta(days=7)
    dates = pd.date_range(start_date.date(), now.date())
    
    results = []
    errors = []
    
    for d in dates:
        for s, info in STATIONS.items():
            df = fetch_historical_data_robust(s, info['prec_no'], info['block_no'], d)
            if df is not None and not df.empty:
                results.append(df)
            else:
                errors.append({"station": s, "date": d.date(), "reason": "取得失敗"})
            time.sleep(0.5) # サーバー負荷軽減のウェイト
            
    final_df = pd.concat(results, ignore_index=True) if results else pd.DataFrame()
    return final_df, errors

@st.cache_data(ttl=3600, show_spinner="最新の気象予報を自動収集しています...")
def auto_collect_forecast_data():
    results = []
    for s, info in STATIONS.items():
        df = fetch_jma_forecast(s, info['area_code'])
        if not df.empty:
            results.append(df)
        time.sleep(0.5)
    return pd.concat(results, ignore_index=True) if results else pd.DataFrame()

# ---------------------------------------------------------
# Streamlit UI (メイン表示部)
# ---------------------------------------------------------
st.title("🌤️ JPEX気象データ 自動収集ツール")
st.markdown("**アプリ起動時に「過去1週間の実績」と「最新の予報」を全自動で取得します。**")

# バックグラウンドで自動収集を実行（キャッシュが効くので2回目以降は一瞬）
df_hist, hist_errors = auto_collect_historical_data()
df_fcst = auto_collect_forecast_data()

tab1, tab2, tab3 = st.tabs(["📊 過去1週間の実績", "🔮 最新の予報", "📈 エラーログ"])

# --- タブ1: 過去実績 ---
with tab1:
    st.header("📊 過去1週間の実績データ")
    if not df_hist.empty:
        st.success(f"✅ 取得完了: 全 {len(df_hist):,} 件")
        st.dataframe(df_hist, use_container_width=True)
        
        # ダウンロードボタン
        csv = df_hist.to_csv(index=False).encode('utf-8-sig')
        filename = f"weather_historical_1week_{get_jst_now().strftime('%Y%m%d_%H%M')}.csv"
        st.download_button(label="📥 実績データをCSVでダウンロード", data=csv, file_name=filename, mime="text/csv", type="primary")
    else:
        st.error("データを取得できませんでした。")

# --- タブ2: 予報 ---
with tab2:
    st.header("🔮 最新の予報データ")
    if not df_fcst.empty:
        st.success(f"✅ 取得完了: 全 {len(df_fcst):,} 件")
        st.dataframe(df_fcst, use_container_width=True)
        
        # ダウンロードボタン
        csv_fcst = df_fcst.to_csv(index=False).encode('utf-8-sig')
        filename_fcst = f"weather_forecast_{get_jst_now().strftime('%Y%m%d_%H%M')}.csv"
        st.download_button(label="📥 予報データをCSVでダウンロード", data=csv_fcst, file_name=filename_fcst, mime="text/csv", type="primary")
    else:
        st.error("予報データを取得できませんでした。")

# --- タブ3: ログ ---
with tab3:
    st.header("📈 取得エラーログ")
    if hist_errors:
        st.warning(f"一部のデータ取得に失敗しました ({len(hist_errors)}件)")
        st.dataframe(pd.DataFrame(hist_errors), use_container_width=True)
    else:
        st.success("すべてのデータを正常に取得しました。エラーはありません。")