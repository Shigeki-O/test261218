import os
import io
import re
import time
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
import streamlit as st
from google import genai
from google.genai import types

# PDF解析ライブラリ（pypdf）の読み込み
try:
    import pypdf
except ImportError:
    pypdf = None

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
# 深い階層・PDF対応型 Webスクレイピング関数
# ---------------------------------------------------------
def extract_text_from_pdf(pdf_bytes):
    """PDFのバイナリからテキストを抽出します"""
    if not pypdf:
        return "[PDF解析ライブラリ(pypdf)が未インストールのためテキスト抽出スキップ]"
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        text = ""
        for page in reader.pages[:15]:  # 先頭15ページまでを取得
            extracted = page.extract_text()
            if extracted:
                text += extracted + "\n"
        return text.strip()
    except Exception as e:
        return f"[PDFテキスト抽出エラー: {e}]"

def scrape_url_deep_hierarchy(base_url, max_depth=2, max_pages=20):
    """
    指定されたURLとその配下ページ・PDFなどの深層リンクを自動探索してテキストを抽出します。
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    
    parsed_base = urlparse(base_url)
    visited_urls = set()
    to_visit = [(base_url, 0)]  # (URL, 現在の階層)
    scraped_texts = []

    while to_visit and len(visited_urls) < max_pages:
        current_url, depth = to_visit.pop(0)
        
        if current_url in visited_urls:
            continue
        
        visited_urls.add(current_url)
        
        try:
            res = requests.get(current_url, headers=headers, timeout=10)
            
            # PDFファイルの場合
            if current_url.lower().endswith(".pdf") or "application/pdf" in res.headers.get("Content-Type", ""):
                pdf_text = extract_text_from_pdf(res.content)
                scraped_texts.append(f"--- [PDFファイル] 取得ページ: {current_url} ---\n{pdf_text[:4000]}")
                continue

            res.encoding = res.apparent_encoding
            if res.status_code != 200:
                continue
                
            soup = BeautifulSoup(res.text, "html.parser")
            
            # 不要タグ除去
            for tag in soup(["script", "style", "nav", "footer", "header", "iframe", "noscript"]):
                tag.decompose()
                
            text = soup.get_text(separator="\n")
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            cleaned_text = "\n".join(lines)
            
            scraped_texts.append(f"--- 取得ページ (階層 {depth}): {current_url} ---\n{cleaned_text[:3500]}")
            
            # 深い階層のリンク探索
            if depth < max_depth:
                for a_tag in soup.find_all("a", href=True):
                    href = a_tag["href"]
                    full_url = urljoin(current_url, href)
                    parsed_full = urlparse(full_url)
                    
                    if parsed_full.netloc == parsed_base.netloc:
                        if parsed_full.path.startswith(parsed_base.path) or full_url.lower().endswith(".pdf"):
                            if full_url not in visited_urls:
                                to_visit.append((full_url, depth + 1))
                            
        except Exception as e:
            scraped_texts.append(f"※ 取得エラー ({current_url}): {e}")

    return scraped_texts, list(visited_urls)

# ---------------------------------------------------------
# 大容量テキストの自動分割＆リトライ処理関数
# ---------------------------------------------------------
def process_text_in_chunks_with_retry(client, target_city, selected_pillar, selected_source_url, scraped_texts_list):
    """
    大容量のテキストリストを安全なサイズ（約150,000文字/チャンク）に分割し、
    429エラーが発生した場合は自動待機して全完走させます。
    """
    CHUNK_SIZE_LIMIT = 150000  # 1回のAPI呼出で送信する最大文字数
    
    # テキストブロックを結合してチャンクを作成
    chunks = []
    current_chunk = ""
    
    for text_block in scraped_texts_list:
        if len(current_chunk) + len(text_block) > CHUNK_SIZE_LIMIT:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = text_block
        else:
            current_chunk += "\n\n" + text_block
            
    if current_chunk:
        chunks.append(current_chunk)
        
    extracted_outputs = []
    progress_bar = st.progress(0)
    status_text = st.empty()

    for idx, chunk_text in enumerate(chunks):
        status_text.text(f"⏳ 処理中: チャンク {idx + 1} / {len(chunks)} を解析中...")
        progress_bar.progress((idx) / len(chunks))
        
        prompt = f"""
あなたは新聞社の厳格な事実確認を行うデジタル編集部記者です。
以下に提供された【Web・PDF取得テキスト（パート {idx + 1}/{len(chunks)}）】のみを唯一の根拠として、「{target_city}」の選挙区カルテ用の要点を抽出・整理してください。

【最重要ルール（厳守）】
1. **情報源の完全限定**:
   抽出内容は、以下に提示する【Web・PDF取得テキスト】内に直接書かれている事実・数値のみを使用してください。
   あなたの一般的な知識、外部Web検索結果、予測、推測による補完は絶対に禁止します。
2. **未記載事項の扱い**:
   【対象セクション】に関する有用な情報が取得テキストに含まれていない場合は、無理に抽出せず「該当記述なし」としてください。
3. **正確な数値と客観性**:
   人口、財政、票差などの数値はテキスト内の表記を厳密に引用してください。

【対象セクション】
{selected_pillar}

【指定出典URL】
{selected_source_url}

【出力フォーマット】
- 箇条書きで分かりやすく整理してください。

【Web・PDF取得テキスト】
{chunk_text}
"""
        max_retries = 5
        retry_delay = 50  # 429発生時の標準待機時間（秒）

        for attempt in range(max_retries):
            try:
                # モデルは gemini-3.5-flash-lite に固定
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                    )
                )
                
                output = response.text.strip()
                if "該当記述なし" not in output:
                    extracted_outputs.append(output)
                break  # 成功したらループ脱出
                
            except Exception as e:
                err_msg = str(e)
                if ("429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg) and attempt < max_retries - 1:
                    status_text.warning(f"⚠️ API利用制限に達したため、{retry_delay}秒間スリープして自動再試行します... (試行 {attempt + 1}/{max_retries})")
                    time.sleep(retry_delay)
                else:
                    st.error(f"チャンク {idx + 1} の処理中にエラーが発生しました: {e}")
                    break

    progress_bar.progress(1.0)
    status_text.empty()
    
    if not extracted_outputs:
        return "※指定された全ページのデータ内に該当セクションに関する記述は見つかりませんでした。"
        
    combined_result = "\n\n".join(extracted_outputs)
    combined_result += f"\n\n[出典: {selected_source_url}]"
    return combined_result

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
# デフォルトテンプレート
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
    
    if target_city == "その他（手動入力）":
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
    st.caption("**デジ編**: 深層Web巡回・PDF解析とAI要約の自動作成")
    st.caption("**各支局**: 肌感覚とのズレ・事実関係の目利きと仕上げ")

# ---------------------------------------------------------
# メイン画面（左右2カラム）
# ---------------------------------------------------------
left_col, right_col = st.columns([1, 1])

# =========================================================
# 【左ペイン】自動スクレイピング・AIアシスタント
# =========================================================
with left_col:
    st.header("💡 深層参照URL自動スクレイピング & 要約")
    
    if not api_key:
        st.warning("⚠️ `GEMINI_API_KEY` が設定されていません。")

    default_official = CITY_URL_MASTER.get(target_city, {}).get("official", "https://")
    default_assembly = CITY_URL_MASTER.get(target_city, {}).get("assembly", "https://")

    st.markdown(f"### 📍 **{target_city}** の参照URL設定・修正")
    
    official_url_input = st.text_input(
        "🏛️ 自治体公式Webサイト URL（編集可）",
        value=default_official,
        key=f"official_url_{target_city}"
    )
    
    assembly_url_input = st.text_input(
        "🏛️ 議会公式Webサイト URL（編集可）",
        value=default_assembly,
        key=f"assembly_url_{target_city}"
    )

    url_option = st.radio(
        "対象となるWebサイトを選択",
        [
            f"自治体公式: {official_url_input}",
            f"議会公式: {assembly_url_input}",
            "🔗 その他の個別URL（下に入力）"
        ]
    )

    selected_source_url = ""
    if "自治体公式" in url_option:
        selected_source_url = official_url_input
    elif "議会公式" in url_option:
        selected_source_url = assembly_url_input
    else:
        selected_source_url = st.text_input(
            "個別ページ/深層PDFのURLを入力",
            placeholder="https://..."
        )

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

    col_depth1, col_depth2 = st.columns(2)
    with col_depth1:
        max_depth = st.slider("探索するリンク階層の深さ (Depth)", min_value=1, max_value=10, value=2)
    with col_depth2:
        max_pages = st.slider("最大取得ページ・ファイル数", min_value=1, max_value=1000, value=20)

    generate_btn = st.button("🌐 深層Web・PDFを自動走査して要約反映", type="primary", use_container_width=True)

    if generate_btn and selected_source_url and client:
        with st.spinner(f"[{selected_source_url}] および階層深さ{max_depth}までの関連ページ/PDFを取得中..."):
            
            scraped_texts_list, visited_urls = scrape_url_deep_hierarchy(
                base_url=selected_source_url,
                max_depth=max_depth,
                max_pages=max_pages
            )
            
            st.info(f"合計 {len(visited_urls)} 件のWebページ・PDFファイルからテキストを取得しました。処理を開始します。")

        # 自動チャンク分割＆429エラー自動スリープ待機付きの要約処理
        ai_output = process_text_in_chunks_with_retry(
            client=client,
            target_city=target_city,
            selected_pillar=selected_pillar,
            selected_source_url=selected_source_url,
            scraped_texts_list=scraped_texts_list
        )
        
        current_text = st.session_state.karte_content
        target_heading = selected_pillar
        
        if target_heading in current_text:
            parts = current_text.split(target_heading, 1)
            updated_text = f"{parts[0]}{target_heading}\n{ai_output}\n\n{parts[1].lstrip()}"
        else:
            updated_text = f"{current_text}\n\n{target_heading}\n{ai_output}"
        
        st.session_state.karte_content = updated_text
        st.session_state.karte_editor = updated_text
        
        st.success("✨ 分割・完走処理が完了し、要約内容をエディタへ反映しました！")
        st.rerun()

# =========================================================
# 【右ペイン】選挙区カルテ リアルタイムエディタ
# =========================================================
with right_col:
    st.header("📝 原稿リアルタイムエディタ")

    edited_text = st.text_area(
        "カルテ本文（Markdown形式）",
        value=st.session_state.karte_content,
        height=650,
        key="karte_editor"
    )
    st.session_state.karte_content = edited_text

    st.markdown("---")
    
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