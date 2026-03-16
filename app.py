import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
import io

# ==========================================
# ページ設定
# ==========================================
st.set_page_config(page_title="JEPX関西スポット価格＆気象モニター", layout="wide")
st.title("⚡ JEPX関西スポット価格 ＆ 🌤️ 気象モニター")
st.markdown("<p style='font-size: 14px; color: #666666;'>※表示価格は手数料や託送料、税を含まない金額です。気象データは大阪（関西需要中心）の情報を表示しています。</p>", unsafe_allow_html=True)

def get_jst_now():
    return datetime.now(ZoneInfo("Asia/Tokyo"))

# ==========================================
# データ取得機能（JEPX）
# ==========================================
@st.cache_data(ttl=3600)
def load_jepx_data():
    now = get_jst_now()
    year = now.year
    target_year = year - 1 if now.month <= 3 else year
    url = f"https://www.jepx.jp/market/excel/spot_{target_year}.csv"
    try:
        response = requests.get(url, timeout=10)
        response.encoding = 'shift_jis'
        df = pd.read_csv(io.StringIO(response.text))
        df.columns = [c.strip() for c in df.columns]
        df['date'] = pd.to_datetime(df['年月日'], format='%Y/%m/%d')
        return df
    except Exception as e:
        st.error(f"JEPXデータ取得エラー: {e}")
        return None

# ==========================================
# データ取得機能（気象庁：過去1週間 ＆ 予報）
# ==========================================
def clean_jma_value(val):
    if pd.isna(val): return None
    s_val = str(val).replace("]", "").replace(")", "").replace(" ", "")
    if any(x in s_val for x in ["///", "--", "×", "#", "*"]): return None
    try: return float(s_val)
    except: return None

@st.cache_data(ttl=3600)
def load_weather_data():
    now = get_jst_now()
    # 1. 過去1週間分の実績取得（大阪: prec_no=62, block_no=47772）
    start_date = now - timedelta(days=7)
    dates = pd.date_range(start_date.date(), now.date())
    
    hist_list = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for d in dates:
        url = f"https://www.data.jma.go.jp/obd/stats/etrn/view/hourly_s1.php?prec_no=62&block_no=47772&year={d.year}&month={d.month}&day={d.day}&view="
        try:
            res = requests.get(url, headers=headers, timeout=5)
            dfs = pd.read_html(io.StringIO(res.text))
            target_df = next((df for df in dfs if 24 <= df.shape[0] <= 26), None)
            if target_df is not None:
                if isinstance(target_df.columns, pd.MultiIndex):
                    target_df.columns = ["_".join([str(i) for i in col if "Unnamed" not in str(i)]) for col in target_df.columns]
                
                df_day = pd.DataFrame()
                df_day['date'] = pd.to_datetime(d.date())
                
                # 時刻と気温を抽出
                for c in target_df.columns:
                    if '時' in c and 'hour' not in df_day.columns:
                        df_day['hour'] = target_df[c].apply(clean_jma_value)
                    elif '気温' in c and 'temp' not in df_day.columns:
                        df_day['temp'] = target_df[c].apply(clean_jma_value)
                
                if 'hour' in df_day.columns and 'temp' in df_day.columns:
                    hist_list.append(df_day)
        except:
            continue
            
    df_hist = pd.concat(hist_list, ignore_index=True) if hist_list else pd.DataFrame()

    # 2. 予報データの取得（大阪: 270000）
    df_fcst = pd.DataFrame()
    try:
        r = requests.get("https://www.jma.go.jp/bosai/forecast/data/forecast/270000.json", timeout=5)
        data = r.json()
        records = []
        if len(data) > 0:
            ts = data[0]['timeSeries']
            for s in ts:
                if 'temps' in s['areas'][0]:
                    t_def, temps = s['timeDefines'], s['areas'][0]['temps']
                    for i, t in enumerate(t_def):
                        # JSTタイムゾーンを処理して日付と時間を抽出
                        dt = pd.to_datetime(t).tz_convert('Asia/Tokyo').tz_localize(None)
                        records.append({"date": pd.to_datetime(dt.date()), "hour": dt.hour, "temp": float(temps[i])})
            df_fcst = pd.DataFrame(records)
    except:
        pass
        
    return df_hist, df_fcst

# ==========================================
# メイン描画処理
# ==========================================
data_jepx = load_jepx_data()
df_hist_w, df_fcst_w = load_weather_data()

if data_jepx is not None:
    now = get_jst_now()
    today = now.date()
    
    kansai_col = 'エリアプライス関西(円/kWh)'
    
    # --- 現在の状況をハイライト ---
    st.markdown("---")
    current_slot = (now.hour * 2) + (1 if now.minute >= 30 else 0) + 1
    start_m = 30 if now.minute >= 30 else 0
    end_h, end_m = now.hour + (1 if start_m == 30 else 0), 0 if start_m == 30 else 30
    time_range_str = f"{now.hour:02d}:{start_m:02d} - {end_h % 24:02d}:{end_m:02d}"
    
    df_today = data_jepx[data_jepx['date'] == pd.to_datetime(today)].copy()
    current_price = "データなし"
    if not df_today.empty:
        try:
            current_price = f"{df_today[df_today['時刻コード'] == current_slot][kansai_col].values[0]:.2f}"
        except:
            current_price = "取得中..."

    st.markdown(f"""
    <div style="background-color: #f8f9fa; padding: 20px; border-radius: 10px; text-align: center; border: 2px solid #e0e0e0;">
        <p style="font-size: 20px; margin: 0; color: #333;">現在時刻: <strong>{now.strftime('%H:%M')}</strong> ｜ 当該時間帯: <strong>{time_range_str}</strong></p>
        <h1 style="font-size: 56px; color: #D35400; margin: 10px 0;">現在単価: {current_price} <span style="font-size: 24px;">円/kWh</span></h1>
    </div>
    """, unsafe_allow_html=True)
    st.markdown("---")

    # --- タブ表示 ---
    tab_today, tab_tomorrow, tab_yesterday = st.tabs(["📊 本日の推移", "📅 明日の推移", "⏪ 昨日の実績"])
    
    target_dates = {
        "本日": {"tab": tab_today, "date": today},
        "明日": {"tab": tab_tomorrow, "date": today + timedelta(days=1)},
        "昨日": {"tab": tab_yesterday, "date": today - timedelta(days=1)}
    }

    for label, info in target_dates.items():
        with info["tab"]:
            target_date = info["date"]
            st.subheader(f"{label}のデータ ({target_date.strftime('%Y/%m/%d')})")
            
            # JEPXデータの抽出
            df_target = data_jepx[data_jepx['date'] == pd.to_datetime(target_date)].copy()
            
            # 気象データの抽出（昨日は実績、明日は予報、本日は実績＋予報）
            df_w = pd.DataFrame()
            if label == "昨日" and not df_hist_w.empty:
                df_w = df_hist_w[df_hist_w['date'] == pd.to_datetime(target_date)]
            elif label == "明日" and not df_fcst_w.empty:
                df_w = df_fcst_w[df_fcst_w['date'] == pd.to_datetime(target_date)]
            elif label == "本日":
                w_hist = df_hist_w[df_hist_w['date'] == pd.to_datetime(target_date)] if not df_hist_w.empty else pd.DataFrame()
                w_fcst = df_fcst_w[df_fcst_w['date'] == pd.to_datetime(target_date)] if not df_fcst_w.empty else pd.DataFrame()
                df_w = pd.concat([w_hist, w_fcst]).drop_duplicates(subset=['hour'], keep='first').sort_values('hour')
            
            if df_target.empty:
                st.info("💡 電力価格データがまだ公開されていません（毎日10:00〜11:00頃更新）")
                # 価格がなくても天気予報だけはグラフに出す
                if not df_w.empty:
                    fig, ax2 = plt.subplots(figsize=(8, 3))
                    ax2.plot(df_w['hour'], df_w['temp'], marker='s', color='#2980B9', linestyle=':', label='Temperature')
                    ax2.set_ylabel("Temp (°C)", color='#2980B9')
                    ax2.set_xlabel("Time (Hour)")
                    ax2.grid(True, alpha=0.3)
                    ax2.set_xticks(range(0, 25, 2))
                    st.pyplot(fig)
                continue
                
            df_target['hour_val'] = (df_target['時刻コード'] - 1) * 0.5
            
            col1, col2 = st.columns([1, 2.5])
            with col1:
                avg_price = round(df_target[kansai_col].mean(), 2)
                st.metric(label="電力 平均単価", value=f"{avg_price} 円/kWh")
                if not df_w.empty:
                    max_temp = df_w['temp'].max()
                    st.metric(label="最高気温", value=f"{max_temp} °C")
            
            with col2:
                # 2軸グラフの作成
                fig, ax1 = plt.subplots(figsize=(8, 3))
                color = '#E67E22' if label == "本日" else '#7F8C8D' if label == "昨日" else '#8E44AD'
                
                # 電力価格（左軸）
                ax1.plot(df_target['hour_val'], df_target[kansai_col], marker='o', color=color, label='Power Price')
                ax1.set_ylabel("Price (Yen/kWh)", color=color)
                ax1.tick_params(axis='y', labelcolor=color)
                ax1.set_xlabel("Time (Hour)")
                ax1.grid(True, alpha=0.3)
                ax1.set_xticks(range(0, 25, 2))
                
                if label == "本日":
                    ax1.axvline(x=(current_slot-1)*0.5, color='red', linestyle='--', alpha=0.7)
                
                # 気温（右軸）
                if not df_w.empty:
                    ax2 = ax1.twinx()
                    ax2.plot(df_w['hour'], df_w['temp'], marker='s', color='#2980B9', linestyle=':', label='Temperature')
                    ax2.set_ylabel("Temp (°C)", color='#2980B9')
                    ax2.tick_params(axis='y', labelcolor='#2980B9')
                
                st.pyplot(fig)
                plt.close(fig)

else:
    st.error("データの読み込みに失敗しました。")