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
# デフォルトテンプレートの定義（4つの柱に基づく構成）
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
        ["世田谷区", "相模原市", "流山市", "渋谷区", "大田区", "北区", "豊島区", "その他（直接入力）"]
    )
    if target_city == "その他（直接入力）":
        target_city = st.text_input("自治体名を入力", value="〇〇市")

    st.markdown("---")
    if st.button("🔄 テンプレートを初期状態に戻す"):
        st.session_state.karte_content = DEFAULT_TEMPLATE.replace("〇〇区", target_city).replace("〇〇市", target_city)
        if "karte_editor" in st.session_state:
            st.session_state.karte_editor = st.session_state.karte_content
        st.success("テンプレートをリセットしました")
        st.rerun()

    st.markdown("---")
    st.markdown("### 💡 役割分担ガイド")
    st.caption("**デジ編**: AIで資料を解析し、要約と出典を原稿に自動反映")
    st.caption("**各支局**: 肌感覚とのズレ・事実関係の目利きと仕上げ")

# ---------------------------------------------------------
# メイン画面（左右2カラム）
# ---------------------------------------------------------
left_col, right_col = st.columns([1, 1])

# =========================================================
# 【左ペイン】データ収集・AIアシスタント
# =========================================================
with left_col:
    st.header("💡 AI抽出・要約アシスタント")
    
    if not api_key:
        st.warning("⚠️ `GEMINI_API_KEY` が設定されていません。")

    selected_pillar = st.selectbox(
        "反映先のセクションを選択",
        [
            "## 1. 街の現在地",
            "## 2. 暮らしと交通の困りごと",
            "## 3. 首長と行政の4年間",
            "## 4. 議会のリアル（保存版データ）"
        ]
    )

    source_url = st.text_input(
        "🔗 出典URL または 資料名・議事録名",
        placeholder="例: https://www.city.setagaya.lg.jp/... または 2026年第3回定例会議事録"
    )

    source_text = st.text_area(
        "📄 公開資料・議事録・パブコメ・選挙結果等のテキスト",
        height=220,
        placeholder="自治体HPや議事録、ニュース記事、選挙結果などのテキストを貼り付けてください..."
    )

    generate_btn = st.button("🤖 要約抽出して右側エディタに自動反映", type="primary", use_container_width=True)

    if generate_btn and source_text and client:
        with st.spinner("資料を解析してエディタに反映中..."):
            url_info = f"\n出典URL/資料名: {source_url}" if source_url else "\n出典URL/資料名: 未指定"
            
            prompt = f"""
あなたは新聞社の優秀なデジタル編集部記者です。
以下の公開資料・一次情報から、「{target_city}」の選挙区カルテ用の要点を抽出・整理してください。

【対象セクション】
{selected_pillar}

【重視すべき視点】
- 「誰に入れるか」の前に「街で今、何を決める選挙なのか」を読者が理解できる内容にする
- 数値データ（人口、財政、最下位当選票差など）は正確に抜粋する
- 住民目線での暮らしの課題（交通、再開発など）と行政・議会の動きを紐付ける
- 対立点がある場合は賛否双方の根拠を客観的に整理する

【出力フォーマット要求】
- 箇条書きで分かりやすく整理してください。
- 末尾に必ず `[出典: {source_url if source_url else '一次資料'}]` を付記してください。

【入力資料】
{source_text}
"""
            try:
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.2,
                    )
                )
                
                ai_output = response.text.strip()
                
                # エディタ本文の指定セクション末尾にAI抽出結果を挿入する処理
                current_text = st.session_state.karte_content
                target_heading = selected_pillar
                
                if target_heading in current_text:
                    # 対象セクションの見出しの下に挿入
                    parts = current_text.split(target_heading, 1)
                    updated_text = f"{parts[0]}{target_heading}\n{ai_output}\n\n{parts[1].lstrip()}"
                else:
                    # 見出しが見つからない場合は末尾に追記
                    updated_text = f"{current_text}\n\n{target_heading}\n{ai_output}"
                
                # セッション状態を更新
                st.session_state.karte_content = updated_text
                st.session_state.karte_editor = updated_text
                
                st.success("✨ エディタに要約と出典を反映しました！")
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