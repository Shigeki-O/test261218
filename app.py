import os
import streamlit as st
from google import genai
from google.genai import types

# ---------------------------------------------------------
# 画面設定
# ---------------------------------------------------------
st.set_page_config(
    page_title="選挙区カルテ作成アシスタント",
    page_icon="🗳️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ---------------------------------------------------------
# Gemini API クライアント初期化
# ---------------------------------------------------------
api_key = os.environ.get("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

# ---------------------------------------------------------
# 自治体・議会 URL マスタ
# ---------------------------------------------------------
CITY_URL_MASTER = {
    "世田谷区": {
        "official": "https://www.city.setagaya.lg.jp/",
        "assembly": "https://www.city.setagaya.lg.jp/gikai/"
    },
    "相模原市": {
        "official": "https://www.city.sagamihara.kanagawa.jp/",
        "assembly": "http://www.sagamihara-citygikai.jp/"
    },
    "流山市": {
        "official": "https://www.city.nagareyama.chiba.jp/",
        "assembly": "https://www.city.nagareyama.chiba.jp/gikai/"
    },
    "渋谷区": {
        "official": "https://www.city.shibuya.tokyo.jp/",
        "assembly": "https://smart.g2k.jp/shibuya_gikai/"
    },
    "大田区": {
        "official": "https://www.city.ota.tokyo.jp/",
        "assembly": "https://www.city.ota.tokyo.jp/gikai/"
    },
    "北区": {
        "official": "https://www.city.kita.tokyo.jp/",
        "assembly": "https://www.city.kita.tokyo.jp/gikai/"
    },
    "豊島区": {
        "official": "https://www.city.toshima.lg.jp/",
        "assembly": "https://www.city.toshima.lg.jp/gikai/"
    }
}

# ---------------------------------------------------------
# デフォルトテンプレートの定義
# ---------------------------------------------------------
DEFAULT_TEMPLATE = """# 【〇〇区・選挙区カルテ】
**見出し案：** 路線バス減便にふるさと納税流出…「17会派」の議会はどう動いたか
**冒頭案：** 東京23区で最大の人口を抱える世田谷区では、多額のふるさと納税流出が続く中、駅周辺の再開発や生活の足となるバスの維持など暮らしの課題が山積している。4月の区長・区議ダブル選で何を選ぶのか。公開資料から区政と議会の4年間を読み解く。

---

## 1. 街の現在地
- **人口・財政状況**: 人口動態、税収、ふるさと納税流出額など
- **1票の重み（前回の選挙結果）**:
  - 最下位当選ライン: 〇〇票
  - 次点との票差: 〇〇票

## 2. 暮らしと交通の困りごと
- **駅前再開発・まちづくり**: 
- **地域交通・路線バスの状況**: 
- **子育て・介護・生活課題**: 

## 3. 首長と行政の4年間
- **4年前の公約達成度**: 
- **隣接自治体とのサービス比較**: 
- **3つの火種（大型事業・パブコメ・監査請求等）**:
  1. 【火種1】
  2. 【火種2】
  3. 【火種3】

## 4. 議会のリアル（保存版データ）
- **会派の動き（分裂・合流の4年間）**: 
- **重要議案の賛否対立構造**: 
- **住民請願・陳情の扱い**: 
- **情報公開度評価**: 議事録・賛否一覧の公開状況（非公開・遅延項目があれば明記）
"""

# ---------------------------------------------------------
# セッション状態の初期化
# ---------------------------------------------------------
if "karte_content" not in st.session_state:
    st.session_state.karte_content = DEFAULT_TEMPLATE

# ---------------------------------------------------------
# サイドバー設定
# ---------------------------------------------------------
with st.sidebar:
    st.title("⚙️ 設定・操作")
    target_city = st.selectbox(
        "対象自治体を選択",
        list(CITY_URL_MASTER.keys()) + ["その他（手動入力）"]
    )
    
    custom_official_url = ""
    custom_assembly_url = ""
    
    if target_city == "その他（手動入力）":
        target_city = st.text_input("自治体名を入力", value="〇〇市")
        custom_official_url = st.text_input("自治体公式HP URL", value="https://")
        custom_assembly_url = st.text_input("自治体議会HP URL", value="https://")

    st.markdown("---")
    if st.button("🔄 テンプレートを初期状態に戻す"):
        st.session_state.karte_content = DEFAULT_TEMPLATE.replace("〇〇区", target_city).replace("〇〇市", target_city)
        if "karte_editor" in st.session_state:
            st.session_state.karte_editor = st.session_state.karte_content
        st.success("テンプレートをリセットしました")
        st.rerun()

    st.markdown("---")
    st.markdown("### 💡 役割分担ガイド")
    st.caption("**デジ編**: 提示URL・資料を基にAIで要約と出典を自動作成")
    st.caption("**各支局**: 肌感覚とのズレ・事実関係の目利きと仕上げ")

# ---------------------------------------------------------
# メイン画面（左右2カラム）
# ---------------------------------------------------------
left_col, right_col = st.columns([1, 1])

# =========================================================
# 【左ペイン】データ収集・URL候補提示・AIアシスタント
# =========================================================
with left_col:
    st.header("💡 AI抽出・要約アシスタント")
    
    if not api_key:
        st.warning("⚠️ `GEMINI_API_KEY` が設定されていません。")

    # 選択された自治体の候補URLを取得
    if target_city in CITY_URL_MASTER:
        official_url = CITY_URL_MASTER[target_city]["official"]
        assembly_url = CITY_URL_MASTER[target_city]["assembly"]
    else:
        official_url = custom_official_url
        assembly_url = custom_assembly_url

    st.markdown(f"### 📍 **{target_city}** の推奨参照URL")
    
    # ユーザーがどの公式URLを参照元にするか選択するラジオボタン
    url_option = st.radio(
        "出典URLとして選択（クリックして該当サイトを開けます）",
        [
            f"🏛️ 自治体公式Webサイト: {official_url}",
            f"🏛️ 議会公式Webサイト: {assembly_url}",
            "🔗 その他の個別ページURL（下で入力）"
        ]
    )

    # 選択されたURL文字列の抽出処理
    selected_source_url = ""
    if "自治体公式Webサイト" in url_option:
        selected_source_url = official_url
    elif "議会公式Webサイト" in url_option:
        selected_source_url = assembly_url
    
    # 手動入力が選択された場合
    if "その他の個別ページURL" in url_option:
        selected_source_url = st.text_input(
            "個別ページ/議事録PDFのURLを入力",
            placeholder="https://..."
        )

    st.caption(f"現在の選択出典URL: [{selected_source_url}]({selected_source_url})")

    st.markdown("---")

    selected_pillar = st.selectbox(
        "反映先のセクションを選択",
        [
            "## 1. 街の現在地",
            "## 2. 暮らしと交通の困りごと",
            "## 3. 首長と行政の4年間",
            "## 4. 議会のリアル（保存版データ）"
        ]
    )

    source_text = st.text_area(
        "📄 上記Webサイト（配下ページ含む）から取得したテキスト",
        height=200,
        placeholder="指定URLまたはその配下ページから取得したテキストをコピー＆ペーストしてください..."
    )

    generate_btn = st.button("🤖 要約抽出して右側エディタに自動反映", type="primary", use_container_width=True)

    if generate_btn and source_text and client:
        with st.spinner("資料を解析してエディタに反映中..."):
            
            # 厳格な情報ソース限定指示（Strict Grounding）を含めたプロンプト
            prompt = f"""
あなたは新聞社の厳格な事実確認を行うデジタル編集部記者です。
以下の「提示資料テキスト」のみを唯一の根拠として、「{target_city}」の選挙区カルテ用の要点を抽出・整理してください。

【最重要ルール（厳守）】
1. **情報源の完全限定**:
   抽出内容は、以下に提示する【入力資料】のテキスト内に直接書かれている事実・数値のみを使用してください。
   あなたの一般的な知識、外部Web検索結果、予測、推測による補完は絶対に禁止します。
2. **未記載事項の扱い**:
   【対象セクション】に関する情報が【入力資料】に含まれていない場合は、決して捏造や推測をせず、「※提示資料内に該当記述なし」と明確に記載してください。
3. **正確な数値と客観性**:
   人口、財政、票差などの数値はテキスト内の表記を厳密に引用してください。

【対象セクション】
{selected_pillar}

【指定出典URL】
{selected_source_url if selected_source_url else '未指定'}

【出力フォーマット】
- 箇条書きで分かりやすく整理してください。
- 各項目の末尾または全体の末尾に必ず `[出典: {selected_source_url if selected_source_url else '提示資料'}]` を付記してください。

【入力資料】
{source_text}
"""
            try:
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.0,  # 厳密性を高めるためランダム性を排除
                    )
                )
                
                ai_output = response.text.strip()
                
                # エディタ本文の指定セクション末尾にAI抽出結果を挿入する処理
                current_text = st.session_state.karte_content
                target_heading = selected_pillar
                
                if target_heading in current_text:
                    parts = current_text.split(target_heading, 1)
                    updated_text = f"{parts[0]}{target_heading}\n{ai_output}\n\n{parts[1].lstrip()}"
                else:
                    updated_text = f"{current_text}\n\n{target_heading}\n{ai_output}"
                
                # セッション状態を更新
                st.session_state.karte_content = updated_text
                st.session_state.karte_editor = updated_text
                
                st.success("✨ 厳格な根拠に基づきエディタへ反映しました！")
                st.rerun()

            except Exception as e:
                st.error(f"APIエラーが発生しました: {e}")

# =========================================================
# 【右ペイン】選挙区カルテ リアルタイムエディタ
# =========================================================
with right_col:
    st.header("📝 原稿リアルタイムエディタ")

    # リアルタイムテキストエリア
    edited_text = st.text_area(
        "カルテ本文（Markdown形式）",
        value=st.session_state.karte_content,
        height=650,
        key="karte_editor"
    )
    st.session_state.karte_content = edited_text

    st.markdown("---")
    
    # 出力・保存アクション
    c1, c2 = st.columns([1, 1])
    with c1:
        st.download_button(
            label="📥 Markdown形式で保存",
            data=st.session_state.karte_content,
            file_name=f"{target_city}_選挙区カルテ.md",
            mime="text/markdown",
            use_container_width=True
        )
    with c2:
        word_count = len(st.session_state.karte_content.replace("\n", "").replace(" ", ""))
        st.metric(label="現在の文字数", value=f"{word_count} 字 / 目安3,000字")