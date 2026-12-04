"""
自作サイトの書き出しスクリプト (GitHub Pages用・JavaScriptなし)

構成:
  build.py
  channels.json   ... チャンネルコーナーの内容
  blog.txt        ... ブログタブの設定 (Xのアカウント・note などの記事の取り込み)
  fukyou.txt      ... 布教部屋の中身 (部屋 → 項目 → 詳細ページ)。書き方は先頭の注釈を見る
  pages/          ... お遊びコーナーに並べるHTMLを置く場所。.html を置くと一覧に自動で入る
  siryou/         ... 壁紙 (wallpaper.mp4) と 入場画面のアニメ (op.mp4) などを置く場所
  (音楽) siryou/op1.mp3 などのオープニング曲と、siryou/sound.mp3 (メイン画面の曲) を置く。曲の一覧は OP_SONGS で編集
  make_op.py      ... siryou/logo.png から siryou/op.mp4 (入場アニメ) を作る。必要なときだけ実行
  index.html      ← build.py が自動で作る(手で編集しない)
  version.json    ← build.py が自動で作る。「サイトが更新されました」の判定に使う
  closed.json     ← 開発者機能の「サイトを閉鎖する」ボタンが GitHub 上に作る。中が {"closed": true} だと閉鎖扱い ({"closed": false} か無いと公開)
                    {"closed": true, "notice": true} は「閉鎖解除の予告中」(開発者機能の「サイトの閉鎖解除を予告する」ボタン)。閉鎖画面が
                    「まもなく入場できます / 閉鎖解除までもうしばらくお待ちください」に変わる (閉鎖はそのまま)。
                    予告を取り消すと ("notice" を外すと)、予告中の画面を見ていた人の閉鎖画面は
                    「申し訳ありません、引き続き閉鎖を続けます / 諸事情により閉鎖解除の予告を取り消しました。閉鎖解除までしばらくお待ちください。」に変わる
                    {"closed": true, "open_at": "2027-01-01T09:00:00+09:00"} は「ボタンで閉鎖して、再開の日時 (日本時間) も決めた」状態。その時刻になると自動で開放される
                    (解除の1分前から閉鎖画面が「まもなく入場できます」に変わり、延長 (日時を後ろにずらす / 未定に戻す) すると「申し訳ありません、引き続き閉鎖を続けます」と出る)
                    ※ ボタンはGitHubに直接書き込むので、次に push する前に git pull しておく (watch.py 任せなら、エラーが出たときだけ git pull)

  schedule.json   ← 開発者機能の「計画閉鎖の予約」ボタンが GitHub 上に作る。{"at": "2026-12-31T23:00:00+09:00", "open_at": "2027-01-01T09:00:00+09:00"} (日本時間)
                    "at" の時刻になると自動で閉鎖、"open_at" の時刻になると自動で開放 ("open_at": null は再開時期が未定)。
                    予約があるあいだは、サイトに入るたびに「xxxx年x月x日 x時x分(日本時間)にサイトを計画閉鎖いたします」のお知らせが出る (×印で消せる)。
                    閉鎖の前に予約が取り消されると、サイトに入っている人の右下に「計画閉鎖の予約を取り消しました」のお知らせが出る (×印で消せる)。
                    {"at": null} は「予約なし」(下の CLOSE_AT / OPEN_AT より優先される)。build.py の CLOSE_AT / OPEN_AT に書いても同じことができる (こちらは build.py を実行して push)

使い方:
  python build.py
  → index.html ができる。フォルダごとGitHubに上げれば公開される
  (標準ライブラリだけで動くので pip install は不要)
"""

import hashlib
import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
PAGES_DIR = BASE / "pages"
CHANNELS_FILE = BASE / "channels.json"
OUTPUT = BASE / "index.html"
VERSION_FILE = BASE / "version.json"

# True にして build.py を実行すると、入場前の画面に「現在閉鎖中です」と出て、はい/いいえが押せなくなる (サイト閉鎖)。
# ※ 閉鎖中でも、入場画面の左端の「管理者」から dev_password.txt のパスワードを入れると、その人だけ入れます (トークンは不要)。
# ※ 一般の方への開放は、False に戻して build.py を実行 → push します。
SITE_CLOSED = False

# サイトに入っている人に、閉鎖されるまでに右下の「お知らせ」で出すカウントダウンの長さ (秒)。60 = 約1分
# (「サイトを閉鎖する」ボタンで閉鎖したとき、入っている人がそれに気づいてから 0 までこの秒数かけて減る。まだ入っていない人はすぐ閉鎖画面)
CLOSE_COUNT_SEC = 60

# ★ 計画閉鎖 (予約閉鎖): 閉鎖する日時と、閉鎖を解除する日時を「日本時間 (JST)」でちょうどに決める。どちらも空 "" なら予約なし。
#   書き方:  "年-月-日 時:分"  または  "年-月-日 時:分:秒"     例: CLOSE_AT = "2026-12-31 23:00"
#   CLOSE_AT ... 閉鎖を始める日時
#   OPEN_AT  ... 閉鎖を解除する日時。空 "" なら「再開時期は未定」(自動では解除されない)。CLOSE_AT より後の日時にする
#   ・設定すると、サイトに入るたびに「xxxx年x月x日(曜) x時x分(日本時間)にサイトを計画閉鎖いたします」と右下のお知らせに出る (×印で消せる)
#   ・閉鎖の SCHED_CLOSE_COUNT_SEC 秒前から、入っている人にカウントダウンが出て、時刻ちょうどに 0 になって閉鎖される。入場前の人は入れなくなる
#   ・閉鎖中の画面は「現在計画閉鎖中です / ○時○分ごろに閉鎖解除をする予定です」(OPEN_AT が空なら「再開時期は未定です」)
#   ・解除の SCHED_OPEN_NOTICE_SEC 秒前から、閉鎖画面が「まもなく入場できます」に変わり、OPEN_AT の時刻ちょうどに自動で開放される
#   ・OPEN_AT を後ろにずらす / 空にする (= 閉鎖の延長) と、閉鎖画面を見ている人に「申し訳ありません、引き続き閉鎖を続けます」と出る
#   ・開発者機能の「計画閉鎖の予約」から GitHub に直接書き込む方法もある (build.py の実行も push も不要。そちらが設定されていればそちらが優先)
CLOSE_AT = ""
OPEN_AT = ""
# 計画閉鎖のカウントダウンを、閉鎖の何秒前から出すか (300 = 5分前)。CLOSE_COUNT_SEC (「サイトを閉鎖する」ボタンのとき) とは別
SCHED_CLOSE_COUNT_SEC = 300
# 閉鎖画面を「まもなく入場できます」に変える (解除の予告) のを、解除の何秒前からにするか (60 = 1分前)
SCHED_OPEN_NOTICE_SEC = 60
JST = timezone(timedelta(hours=9))


def _jst_iso(value: str, name: str) -> str:
    """CLOSE_AT / OPEN_AT を、日本時間つきの時刻の文字 (例 2026-12-31T23:00:00+09:00) にする。空や書き間違いのときは空を返す"""
    t = (value or "").strip()
    if not t:
        return ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=JST).isoformat()
        except ValueError:
            continue
    print(f'  ⚠ {name} = "{value}" を読めません。"2026-12-31 23:00" のように書いてください。なしとして書き出します。')
    return ""


def close_at_iso() -> str:
    return _jst_iso(CLOSE_AT, "CLOSE_AT")


def open_at_iso() -> str:
    c, o = close_at_iso(), _jst_iso(OPEN_AT, "OPEN_AT")
    if o and not c:
        print("  ⚠ OPEN_AT だけ入っています。CLOSE_AT も入れてください (OPEN_AT は使いません)。")
        return ""
    if o and datetime.fromisoformat(o) <= datetime.fromisoformat(c):
        print("  ⚠ OPEN_AT が CLOSE_AT より前です。OPEN_AT は使いません (再開時期は未定になります)。")
        return ""
    return o

SITE_TITLE = "xdnet311491/internet archive☆"
COLS, ROWS = 22, 40  # (JSなしモード用) エフェクト用マス目の数

# True : ブルアカ風のタップ/なぞりエフェクト。書き出すindex.htmlの中にJavaScriptが入る
#        (あなたが触るのは build.py だけ。JSファイルを別に用意する必要はない)
# False: JSなし。CSSだけのマス目エフェクト(タッチのなぞりは出にくい)
ENABLE_JS_EFFECT = True

# ---------- 壁紙 ----------
# index.html と同じ階層の siryou フォルダに壁紙を置く。
#   動画 (.mp4 / .webm) ... 動く壁紙。自動でループ再生・無音
#   画像 (.gif / .webp / .apng / .png / .jpg) ... gif・webpなら動く壁紙にもできる
# WALLPAPER にファイル名を入れるとそのファイルを使う (例: "haikei.mp4")。
# 空のままなら、siryou の中から「wallpaper」か「壁紙」という名前のファイルを自動で探す。
SIRYOU_DIR = BASE / "siryou"


# siryou の「ページから見えるURLの頭」。
#   siryou_url.txt が無い → 今まで通り "siryou" (相対パス。同じサイトの中から読む)
#   siryou_url.txt がある → そこに書かれたURL (例: https://ユーザー名.github.io/osaito-/siryou)
# siryou_url.txt は watch.py が「osaito- に送り終えて、公開されたのを確認できたあと」に自動で作ります。手で書かなくてOK。
# (osaito- を使うのをやめたいときは、watch.py の SIRYOU_SYNC を False にして、このファイルを消します)
def _read_siryou_base() -> str:
    try:
        t = (BASE / "siryou_url.txt").read_text(encoding="utf-8-sig").strip()
    except OSError:
        t = ""
    return t.rstrip("/") if t else SIRYOU_DIR.name


SIRYOU_BASE = _read_siryou_base()
WALLPAPER = ""
# ※ 下の WALLPAPERS / MAIN_SONGS / OP_SONGS / OP_MOTIONS は「初回用の初期値」。2回目以降は site_data.json が使われます
# ★ 壁紙の一覧。「画面設定」→「壁紙」に並んで、タップで切り替えられる。書き方は OP_SONGS と同じ:
#   ("画面に出る名前", "siryouの中のファイル名", "名前の下に出る小さい説明")  ※説明は省略OK
#   ・まだ選んでいないときは、ファイルがある壁紙の一番上が使われる (WALLPAPER に名前を書いた場合はそれが先)
#   ・動画は通信量が大きいので、各行に大きさ(MB)を出している
WALLPAPERS = [
    ("1. mimori", "wallpaper.mp4", "最初の壁紙"),
    ("2. serina", "wallpaper2.mp4", ""),
    ("3. kei1", "wallpaper3.mp4", ""),
    ("4. kei2", "wallpaper4.mp4", ""),
    ("5. mary", "wallpaper5.mp4", ""),
    ("6. jyunko", "wallpaper6.mp4", ""),
    ("7. chise", "wallpaper7.mp4", ""),
    ("8. shigure", "wallpaper8.mp4", ""),
    ("9. miyako", "wallpaper9.mp4", ""),
    ("10. azusa", "wallpaper10.mp4", ""),
]
VIDEO_EXT = {".mp4", ".webm", ".m4v", ".mov"}
IMAGE_EXT = {".gif", ".webp", ".apng", ".png", ".jpg", ".jpeg", ".avif", ".svg"}
WALL_SHADE = 0.35  # 壁紙の上にかぶせる暗さ (0〜1)。文字が読みにくいときは上げる

# ---------- 左端の影 (左端が黒く、右へ向かってだんだん透明になる) ----------
# EDGE_DARK  : 左端の黒の濃さ (0〜1)。0.5前後で控えめ。強すぎると感じたら下げる。0 で影なし
# EDGE_WIDTH : 影が届く幅 (画面の横幅に対する%)。大きいほど右の方まで薄く広がる
EDGE_DARK = 1
EDGE_WIDTH = 70

# ---------- 音楽 ----------
# True : 最初に暗い画面で「音楽の再生を許可しますか？」(はい/いいえ) を出す。
#        「はい」→ ロード画面で音楽が流れる → 入場するとその曲が小さくなって消え、メイン画面の曲に交代。
#        メイン画面に「サウンド設定」タブが増え、音楽のON/OFFと、オープニング曲の変更ができる。
#        (JavaScriptが入る。曲のファイルは siryou フォルダに置く)
# False: 今まで通り (許可画面もサウンド設定も出ない)
ENABLE_SOUND = True

# 最初の「音楽を流してよいか」画面の飾り (どちらも siryou の中のファイル名。無ければ飾りなしで、これまで通り動く)
#   PERM_BG     ... 背景の名前。haikei.png / haikei1.png / haikei2.png ... (png jpg webp) を siryou から自動で探して、
#                  PERM_BG_SEC 秒ごとに、左上から右下へ 0.5秒でペイントし直して切り替える (1枚だけなら切り替えなし)
#   PERM_CHARA  ... 立ち絵。背景が出たあと、倒れた状態から起き上がって、バウンドして右側に収まる
PERM_BG = "haikei"
PERM_BG_SEC = 5
PERM_CHARA = "tatie.png"

# メイン画面で流れる曲 (siryou の中のファイル名)。無いときは、メイン画面では曲を流さないだけ
# ★ メイン画面の曲の一覧。書き方は OP_SONGS と同じ。サウンド設定の「メイン画面」タブに並ぶ。
#   選ぶと、いま流れているメイン画面の曲がすぐ切り替わる。まだ選んでいないときは、ファイルがある曲の一番上が流れる。
MAIN_SONGS = [
    ("1. Unwelcome School(8bit remix)", "sound.mp3", "最初に流れる曲"),
    ("2. Step by Step", "sound2.mp3", ""),
    ("3. Romantic Smile", "sound3.mp3", ""),
    ("4. Midsummer Cat", "sound4.mp3", ""),
    ("5. Walktrought", "sound5.mp3", ""),
]

# ★ オープニング曲の一覧。ここを書き換えるだけで、サウンド設定の曲の並びが変わる。
#   1行が1曲:  ("画面に出る曲名", "siryouの中のファイル名", "曲名の下に出る小さい説明")
#   ・説明がいらなければ省略してOK:  ("曲名", "ファイル名")
#   ・曲を増やすときは、1行コピーして貼り付けるだけ
#   ・まだ選んでいないときは、ファイルがある曲の一番上が流れる
#   ・siryou にファイルが無い曲は「ファイルなし」と出て、選べない
#   ・ファイル名を変えると、その曲を選んでいた人は選び直しになる
OP_SONGS = [
    ("1. Aoharu Band Arrange", "op1.mp3", "最初に流れる曲"),
    ("2. けーはんまっど", "op2.mp3", ""),
    ("3. Rolling Beat", "op3.mp3", ""),
    ("4. ユメ先輩(身内ノリでは牛込柳町パーククリニック)のテーマ", "op4.mp3", ""),
    ("5. OperationD", "op5.mp3", ""),
    ("6. Dreaming Trip", "op6.mp3", ""),
    ("7. Welcome School", "op7.mp3",""),
    ("8. Our Oath", "op8.mp3", ""),
    ("9. Alkaline tears", "op9.mp3", ""),
    ("10. ﾕｳｶの絆ダイアローグ", "op10.mp3", ""),
    ("11. 彩りキャンバス", "op11.mp3", ""),
]

# 音量 (0〜1) と、切り替えの長さ (秒)
OP_VOLUME = 0.7      # ロード画面の曲の音量
MAIN_VOLUME = 0.6    # メイン画面の曲の音量
OP_FADE_IN = 0.8     # 「はい」を押してから、ロード画面の曲が大きくなるまで
OP_FADE_OUT = 2.0    # 入場してから、ロード画面の曲が消えるまで
MAIN_FADE_IN = 2.5   # 入場してから、メイン画面の曲が大きくなるまで (OP_FADE_OUT と重なって交代する)

# ---------- ボタン類 (画面設定「ボタン」/ サウンド設定「カーソル効果音」) ----------
# ボタン・カードなど「当たり判定のある部分」の背景の濃さ。0 = 透明 〜 100 = 完全不透明。
# 画面設定のスライダーで、見ている人が自分で変えられる (これは何も選んでいないときの初期値)
BTN_ALPHA_DEFAULT = 25
# カーソルをボタンに合わせたときに鳴らす音 (siryou の中のファイル名)。無ければ鳴らさないだけ
CURSOR_SOUND = "cursol.mp3"
CURSOR_VOLUME = 0.5   # その音量 (0〜1)

# ---------- 読み込み待ちの入場画面 ----------
# True : 壁紙などの読み込みが完全に終わるまで、入場画面に「ぐるぐる」を出してクリックできなくする。
#        終わったら「Click to enter」が出てクリックできるようになる。
#        壁紙の動画は、ファイルを全部ダウンロードしてから再生するので、再生中に止まりにくい。
#        (JavaScriptが入る。JSが動かない環境では、最初からクリックできる)
ENABLE_LOADING_GATE = True

# ---------- 「サイトが更新されました」のお知らせ ----------
# True : ページを開いたままの人に、新しい版が公開されたら「サイトが更新されました」を出す。
#        閉鎖・計画閉鎖などと同じ、右下の「お知らせ」ポップアップに [再読み込み] ボタンつきで出る (×印で消せる)。
#        (60秒ごとに version.json を見に行く。JavaScriptが入る)
#        ※ ENABLE_JS_EFFECT が False のときだけ、従来の下中央の丸いバーで出る
ENABLE_UPDATE_NOTICE = True

# ---------- 入場(OP)画面 ----------
# siryou の中の「op」という名前の動画 (op.mp4 など) を、入場画面で1回だけ再生する。
# 動画は make_op.py で作れる (siryou/logo.png → siryou/op.mp4)。
# OP_VIDEO にファイル名を入れるとそのファイルを使う。空なら op / オープニング を自動で探す。
# 動画が見つからないときは、これまで通りの文字だけの入場画面になる。
OP_VIDEO = ""
# 動画が再生できない環境 (省電力モードなど) や「動きを減らす」設定のときに出す静止画。
# 空なら「logo」「ロゴ」という名前の画像を自動で探す。
OP_STILL = ""

# ---------- 特殊モーション (OP画面の背景で動画を流す) ----------
# 「画面設定」タブ → 「オープニング画面」 の「特殊モーション」ON/OFFで切り替えられる。
# ここに「曲 → 背景動画」を書いた曲だけ、その曲が選ばれているときにOP画面の背景で動画が流れる。
# 書いていない曲は今まで通り白い背景のまま。
#   書き方:  "曲のファイル名 (OP_SONGSと同じ)": "siryouの中の動画ファイル名"
#   例:      "op1.mp3": "motion1.mp4",
#   ・動画は siryou に置く (.mp4 / .webm など)。音は出ない・ループ再生
#   ・動画が siryou に無いときは、その曲は特殊モーションなし (白背景) になる
#   ・スマホでも軽く動くよう、1280x720 くらいに小さくしておくのがおすすめ
OP_MOTIONS = {
     "op4.mp3": "motion4.mp4",
     "op10.mp3": "motion10.mp4",
     "op11.mp3": "motion11.mp4",
     "op2.mp3": "motion2.mp4",
}
OP_MOTION_BLUR = 6     # 背景動画のぼかし (px)。0 でぼかしなし。大きいほどぼける
OP_MOTION_VEIL = 0.25  # 動画の上にかぶせる白さ (0〜1)。ロゴや文字が見にくいときは上げる
# 動画と曲の「ずれ」の微調整 (秒)。動画と曲は同時に頭から始まり、再生中もずれたら自動で直します。
#   それでも「動画が少し遅い」と感じたらプラス (例 0.05)、「早い」と感じたらマイナス (例 -0.05) にします。
OP_MOTION_OFFSET = 0.0

# ======================================================================
# ★ 曲・壁紙・特殊モーションの一覧は「site_data.json」に分けてあります
# ----------------------------------------------------------------------
#  ・上の WALLPAPERS / MAIN_SONGS / OP_SONGS / OP_MOTIONS は「最初の1回だけ使う初期値」です。
#    初回のビルドで site_data.json が自動で作られ、2回目以降はそのファイルが使われます。
#  ・曲や壁紙を増やす・変えるときは site_data.json を編集してください。
#    → build.py を丸ごと差し替えても (AIが直した版に置き換えても)、一覧は消えません。
#  ・ホーム画面の文章は home.txt、開発者機能のパスワードは dev_password.txt に分けてあります。
# ======================================================================
SITE_DATA_FILE = BASE / "site_data.json"
HOME_FILE = BASE / "home.txt"
DEV_PASSWORD_FILE = BASE / "dev_password.txt"   # .gitignore に入る = GitHubには上がらない

HOME_DEFAULT = (
    "ここは全部自作のサイトです。画面をなぞる・タップすると光が出ます。\n\n"
    "上のタブから、お遊びコーナー(回線テスト・強震モニターなど)とチャンネルを見られます。\n"
)


def _guess_namespace() -> str:
    """閲覧者数カウンターの名前。git の送り先 (origin) から決める。分からなければ固定の名前"""
    try:
        cfg = (BASE / ".git" / "config").read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?\s*$", cfg, re.M)
        if m:
            return re.sub(r"[^A-Za-z0-9_-]", "-", f"{m.group(1)}-{m.group(2)}")[:60]
    except OSError:
        pass
    return "osaito-site"


# 合計閲覧者数 (ホーム画面)。GitHub Pages は自分のサーバーが無いので、無料の外部カウンターに数えてもらう。
#   {ns} {key} は自動で置き換わる。サービスが止まったときは、ここの URL を別のサービスに変えるだけでよい
#   (返事は {"value": 数字} か {"count": 数字} の形なら使える)
VISITOR_COUNTER_DEFAULT = {
    "enabled": True,
    "namespace": _guess_namespace(),
    "key": "visitors",
    "hit_url": "https://abacus.jasoncameron.dev/hit/{ns}/{key}",
    "get_url": "https://abacus.jasoncameron.dev/get/{ns}/{key}",
}


def _seed_site_data_text() -> str:
    def rows(items):
        return "[\n" + ",\n".join(
            "    " + json.dumps([str(x) for x in r], ensure_ascii=False) for r in items) + "\n  ]"

    mot = ",\n".join(
        f"    {json.dumps(str(k), ensure_ascii=False)}: {json.dumps(str(v), ensure_ascii=False)}"
        for k, v in OP_MOTIONS.items())
    vc = json.dumps(VISITOR_COUNTER_DEFAULT, ensure_ascii=False, indent=4).replace("\n", "\n  ")
    memo = ("曲・壁紙・特殊モーションの一覧です。build.py を丸ごと差し替えてもこのファイルは消えません。"
            "1行が1件で、[\"画面に出る名前\", \"siryouの中のファイル名\", \"小さい説明(空でもOK)\"] の形です。"
            "増やすときは1行コピーして書き換えます。行の最後のカンマ、引用符(\")、かっこを消さないでください。"
            "op_motions は \"曲のファイル名\": \"動画のファイル名\" の形です。")
    return (
        "{\n"
        f'  "_メモ": {json.dumps(memo, ensure_ascii=False)},\n'
        f'  "wallpapers": {rows(WALLPAPERS)},\n'
        f'  "main_songs": {rows(MAIN_SONGS)},\n'
        f'  "op_songs": {rows(OP_SONGS)},\n'
        f'  "op_motions": {{\n{mot}\n  }},\n'
        f'  "visitor_counter": {vc}\n'
        "}\n"
    )


def _site_rows(raw: dict, key: str):
    v = raw.get(key)
    if v is None:
        return None
    if not isinstance(v, list):
        sys.exit(f'site_data.json の "{key}" が一覧 [ ... ] になっていません。GitHubには送りません。')
    out = []
    for n, item in enumerate(v, 1):
        ok = (isinstance(item, (list, tuple)) and 2 <= len(item) <= 3
              and all(isinstance(x, (str, int, float)) for x in item))
        if not ok:
            sys.exit(f'site_data.json の "{key}" の {n} 件目が ["名前", "ファイル名", "説明"] の形ではありません: {item!r}')
        out.append(tuple(str(x) for x in item) + ("",) * (3 - len(item)))
    return out


def _load_site_data() -> None:
    """site_data.json があればそれを使う。無ければ、いまの初期値から作る (あとは触らない)"""
    global WALLPAPERS, MAIN_SONGS, OP_SONGS, OP_MOTIONS, VISITOR_COUNTER
    VISITOR_COUNTER = dict(VISITOR_COUNTER_DEFAULT)
    if not SITE_DATA_FILE.is_file():
        SITE_DATA_FILE.write_text(_seed_site_data_text(), encoding="utf-8")
        print("site_data.json を新しく作りました (曲・壁紙の一覧はこれからここで編集します)")
        return
    try:
        raw = json.loads(SITE_DATA_FILE.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        sys.exit(f"site_data.json の {e.lineno} 行目 {e.colno} 文字目あたりに書き間違いがあります: {e.msg}\n"
                 "  (カンマ・引用符・かっこの閉じ忘れを確認してください。GitHubには送りません)")
    if not isinstance(raw, dict):
        sys.exit("site_data.json の中身が { ... } になっていません。GitHubには送りません。")
    for key, name in (("wallpapers", "WALLPAPERS"), ("main_songs", "MAIN_SONGS"), ("op_songs", "OP_SONGS")):
        rows = _site_rows(raw, key)
        if rows is not None:
            globals()[name] = rows
    mot = raw.get("op_motions")
    if mot is not None:
        if not isinstance(mot, dict):
            sys.exit('site_data.json の "op_motions" が { "曲": "動画" } の形になっていません。')
        OP_MOTIONS = {str(k): str(v) for k, v in mot.items()}
    vc = raw.get("visitor_counter")
    if isinstance(vc, dict):
        VISITOR_COUNTER.update(vc)


_load_site_data()

CSS = """
:root{--bg:#0a0e2a;--bg2:#141a45;--ink:#eef0ff;--dim:#9aa3d6;--line:#2b3470;--glow:#7df3ff;--gold:#ffe27a;color-scheme:dark}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%;background:var(--bg)}
body{background:radial-gradient(120% 90% at 50% 0%,var(--bg2),var(--bg) 70%) fixed;color:var(--ink);
  font-family:"Hiragino Sans","Yu Gothic","Meiryo",sans-serif;line-height:1.7;
  -webkit-tap-highlight-color:transparent;-webkit-user-select:none;user-select:none}
.sr{position:fixed;opacity:0;pointer-events:none}

/* ---------- 入場画面 ---------- */
.gate{position:fixed;inset:0;z-index:50;display:flex;flex-direction:column;align-items:center;
  justify-content:center;gap:1rem;cursor:pointer;
  transition:opacity .7s ease,transform .7s ease,visibility 0s}
.gt{font-size:clamp(2.4rem,10vw,5.5rem);font-weight:900;letter-spacing:.04em;
  text-shadow:0 0 24px var(--glow),0 0 60px rgba(125,243,255,.35);animation:breathe 2.8s ease-in-out infinite}
.gs{color:var(--dim);font-size:.95rem}
.tap{display:none}
@media (pointer:coarse){.tap{display:inline}.click{display:none}}
@keyframes breathe{0%,100%{opacity:.75}50%{opacity:1}}
#enter:checked ~ .gate{opacity:0;transform:scale(1.08);visibility:hidden;pointer-events:none;
  transition:opacity .7s ease,transform .7s ease,visibility 0s .7s}
#enter:focus-visible ~ .gate{outline:2px solid var(--gold);outline-offset:-8px}

/* ---------- エフェクト用マス目 ---------- */
.grid{position:fixed;inset:0;z-index:1;display:grid;
  grid-template-columns:repeat(var(--cols),1fr);grid-template-rows:repeat(var(--rows),1fr)}
.grid i{display:block;--h:190;position:relative}
.grid i:nth-child(5n+1){--h:200}
.grid i:nth-child(5n+2){--h:212}
.grid i:nth-child(5n+3){--h:190}
.grid i:nth-child(5n+4){--h:222}
.grid i:nth-child(5n){--h:205}
.grid i::before{content:"";position:absolute;inset:18%;border-radius:50%;
  background:hsl(var(--h) 100% 72%);box-shadow:0 0 14px hsl(var(--h) 100% 70%);
  transform:scale(0);opacity:0;transition:transform .9s ease-out,opacity .9s ease-out}
/* 触れた瞬間はすぐ光り、離れるとゆっくり消える = 軌跡になる */
.grid i:hover::before{transform:scale(1.7);opacity:.95;transition-duration:0s}
.grid i:hover + i::before{transform:scale(1);opacity:.6;transition-duration:0s}
/* タップ/クリック中は大きく弾ける */
.grid i:active::before{transform:scale(6);opacity:1;transition-duration:0s}

/* ---------- 本体 ---------- */
main{position:relative;z-index:10;max-width:760px;margin:0;padding:1.2rem;padding-left:clamp(1.2rem,5vw,4rem);
  padding-top:max(1.2rem,env(safe-area-inset-top));opacity:0;transition:opacity .9s ease .2s;
  pointer-events:none}
#enter:checked ~ main{opacity:1}
main a,main label{pointer-events:auto}
h1{margin:0 0 .8rem;font-size:1.7rem;font-weight:900;letter-spacing:.03em}
.tabs{display:flex;gap:.4rem;border-bottom:1px solid var(--line)}
.tabs label{padding:.6rem 1rem;color:var(--dim);font-weight:700;cursor:pointer;
  border-bottom:3px solid transparent;margin-bottom:-1px}
#t-home:checked ~ main label[for=t-home],
#t-pages:checked ~ main label[for=t-pages],
#t-channels:checked ~ main label[for=t-channels]{color:var(--ink);border-bottom-color:var(--glow)}
.panel{display:none;padding:1.4rem .2rem 2rem}
#t-home:checked ~ main .p-home,
#t-pages:checked ~ main .p-pages,
#t-channels:checked ~ main .p-channels{display:block}
.lead{font-size:1.2rem;margin-top:0}
.list{list-style:none;margin:0;padding:0;display:grid;gap:.8rem}
.list a{display:block;padding:1rem 1.1rem;border:1px solid var(--line);border-radius:14px;
  background:rgba(20,26,69,.82);color:var(--ink);text-decoration:none;transition:border-color .2s,background .2s}
.list a:hover{border-color:var(--glow)}
.list a:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
.name{font-weight:700;font-size:1.05rem}
.desc{display:block;color:var(--dim);font-size:.9rem;margin-top:.15rem}
.empty{color:var(--dim)}
@media (prefers-reduced-motion:reduce){.gt{animation:none}.grid i::before{transition:none}
  .gate,main{transition:none}}
"""


# ---------- JSモード用: CSSの追加分 ----------
JS_CSS = """
html,body{height:100%;overflow:hidden;touch-action:none}
/* なぞり・タップのエフェクトは、閉鎖画面 (.cls 300 / .perm.relock 310) よりも上に出す */
#fx{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:400}
main{height:100vh;height:100dvh;display:flex;flex-direction:column;
  padding-bottom:max(1.2rem,env(safe-area-inset-bottom))}
.panel{flex:1;min-height:0;overflow-y:auto;touch-action:pan-y;pointer-events:auto}
"""

# ---------- JSモード用: タップ/なぞりエフェクト ----------
# タップ: 白い点 → 青い円 → 輪(欠けながら回る) + 周りの小さな三角 → 消える
# なぞり: 水色の細い尾(先が太く、後ろが細く消える) + 散らばる小さな三角
EFFECT_JS = r"""
(() => {
  const cv = document.getElementById('fx');
  const ctx = cv.getContext('2d');
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const TAU = Math.PI * 2;
  const TAP_MS = 900;     // タップ演出の長さ
  const TRAIL_MS = 380;   // 尾が消えるまでの時間
  let W = 0, H = 0;

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();
  window.addEventListener('resize', resize);

  const lerp = (a, b, t) => a + (b - a) * Math.min(1, Math.max(0, t));
  const taps = [], pts = [], tris = [];
  const held = new Set();
  let last = null, acc = 0, newStroke = true;

  function tri(x, y, s, rot) {
    ctx.beginPath();
    for (let i = 0; i < 3; i++) {
      const a = rot + (i * TAU) / 3;
      ctx.lineTo(x + Math.cos(a) * s, y + Math.sin(a) * s);
    }
    ctx.closePath();
    ctx.fill();
  }

  function spawnTri(x, y, now) {
    tris.push({
      x: x + (Math.random() - 0.5) * 22, y: y + (Math.random() - 0.5) * 22,
      vx: (Math.random() - 0.5) * 0.4, vy: (Math.random() - 0.5) * 0.4 - 0.1,
      t: now, life: 500 + Math.random() * 300,
      rot: Math.random() * TAU, s: 3 + Math.random() * 3,
      white: Math.random() < 0.5,
    });
  }

  window.addEventListener('pointerdown', (e) => {
    held.add(e.pointerId);
    last = { x: e.clientX, y: e.clientY };
    newStroke = true;
    taps.push({ x: e.clientX, y: e.clientY, t: performance.now(), rot: Math.random() * TAU });
  });

  window.addEventListener('pointermove', (e) => {
    // マウスは動かすだけで尾が出る。タッチ/ペンは触れている間だけ
    if (e.pointerType !== 'mouse' && !held.has(e.pointerId)) return;
    const now = performance.now();
    const x = e.clientX, y = e.clientY;
    if (last) {
      acc += Math.hypot(x - last.x, y - last.y);
      if (acc > 34) { acc = 0; spawnTri(x, y, now); }
    }
    pts.push({ x, y, t: now, b: newStroke });
    newStroke = false;
    last = { x, y };
  });

  const release = (e) => { held.delete(e.pointerId); last = null; newStroke = true; };
  window.addEventListener('pointerup', release);
  window.addEventListener('pointercancel', release);

  function drawTap(tp, now) {
    const p = (now - tp.t) / TAP_MS;
    if (p >= 1) return false;
    const { x, y } = tp;

    let r;
    if (p < 0.12) r = lerp(3, 9, p / 0.12);
    else if (p < 0.35) r = lerp(9, 22, (p - 0.12) / 0.23);
    else r = lerp(22, 31, (p - 0.35) / 0.65);

    const fillA = p < 0.35 ? 1 : 1 - Math.min(1, (p - 0.35) / 0.2);
    const fade = p < 0.55 ? 1 : 1 - (p - 0.55) / 0.45;

    ctx.shadowColor = 'rgba(70,140,255,.95)';
    ctx.shadowBlur = 18;

    if (fillA > 0) {
      ctx.globalAlpha = fillA;
      ctx.fillStyle = p < 0.12 ? '#cfe0ff' : '#5b9bff';
      ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill();
    }

    if (p >= 0.08) {
      ctx.globalAlpha = Math.max(0, fade);
      ctx.lineWidth = 2;
      ctx.strokeStyle = p < 0.5 ? '#ffffff' : '#8fdcff';
      if (p < 0.35) {
        ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.stroke();
      } else {
        // 輪が3つの弧に割れて、すきまが広がりながら回る
        const gap = lerp(0, 1.0, (p - 0.35) / 0.3);
        const seg = TAU / 3;
        for (let i = 0; i < 3; i++) {
          const a0 = tp.rot + p * 3 + i * seg + gap / 2;
          ctx.beginPath(); ctx.arc(x, y, r, a0, a0 + seg - gap); ctx.stroke();
        }
      }
    }

    if (p > 0.1) {
      ctx.globalAlpha = Math.max(0, 1 - (p - 0.15) / 0.75);
      ctx.fillStyle = '#ffffff';
      const d = r + 9 + p * 16, sz = lerp(4.5, 2.5, p);
      for (let k = 0; k < 4; k++) {
        const ang = tp.rot - p * 2.5 + (k * TAU) / 4;
        tri(x + Math.cos(ang) * d, y + Math.sin(ang) * d, sz, ang);
      }
    }

    ctx.globalAlpha = 1;
    ctx.shadowBlur = 0;
    return true;
  }

  function drawTrail(now) {
    while (pts.length && now - pts[0].t > TRAIL_MS) pts.shift();
    ctx.lineCap = 'round';
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i], b = pts[i - 1];
      if (a.b) continue;                       // 別のなぞりとはつなげない
      const k = 1 - (now - a.t) / TRAIL_MS;    // 新しいほど1、古いほど0
      if (k <= 0) continue;
      const w = 1 + k * 4.5;
      ctx.shadowColor = 'rgba(0,150,255,.9)';
      ctx.shadowBlur = 14;
      ctx.strokeStyle = 'rgba(20,170,255,' + k + ')';
      ctx.lineWidth = w;
      ctx.beginPath(); ctx.moveTo(b.x, b.y); ctx.lineTo(a.x, a.y); ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = 'rgba(210,242,255,' + k * 0.85 + ')';  // 中心の白っぽい芯
      ctx.lineWidth = w * 0.35;
      ctx.beginPath(); ctx.moveTo(b.x, b.y); ctx.lineTo(a.x, a.y); ctx.stroke();
    }
  }

  function drawTris(now) {
    for (let i = tris.length - 1; i >= 0; i--) {
      const t = tris[i];
      const k = 1 - (now - t.t) / t.life;
      if (k <= 0) { tris.splice(i, 1); continue; }
      t.x += t.vx; t.y += t.vy; t.rot += 0.04;
      ctx.globalAlpha = k;
      ctx.fillStyle = t.white ? '#ffffff' : '#7fd0ff';
      tri(t.x, t.y, t.s * (0.5 + k * 0.5), t.rot);
    }
    ctx.globalAlpha = 1;
  }

  function frame(now) {
    ctx.clearRect(0, 0, W, H);
    drawTrail(now);
    drawTris(now);
    for (let i = taps.length - 1; i >= 0; i--) {
      if (!drawTap(taps[i], now)) taps.splice(i, 1);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
"""


WALL_CSS = """
.wall{position:fixed;inset:0;width:100%;height:100%;object-fit:cover;z-index:0;pointer-events:none}
.wall-shade{position:fixed;inset:0;z-index:0;pointer-events:none;background:rgba(10,14,42,var(--shade,.35))}
@media (prefers-reduced-motion:reduce){video.wall{display:none}}
"""


def edge_css() -> str:
    """左端→右へ、黒がなめらかに薄くなるグラデーション (入場後に表示)"""
    if EDGE_DARK <= 0:
        return ""
    stops = []
    for t in (0, 0.15, 0.3, 0.5, 0.75, 1.0):
        a = EDGE_DARK * (1 - t) ** 2.2  # 端は濃く、離れるほど急に薄く (境目が見えにくい)
        stops.append(f"rgba(0,0,0,{a:.3f}) {EDGE_WIDTH * t:.1f}%")
    return (
        ".edge{position:fixed;inset:0;z-index:1;pointer-events:none;opacity:0;"
        f"background:linear-gradient(to right,{','.join(stops)});"
        "transition:opacity .9s ease .2s}"
        "#enter:checked ~ .edge{opacity:1}"
        "@media (prefers-reduced-motion:reduce){.edge{transition:none}}"
    )


UPDATE_CSS = """
.upd{position:fixed;left:50%;bottom:max(1.2rem,env(safe-area-inset-bottom));transform:translateX(-50%);
  z-index:200;display:flex;align-items:center;gap:.8rem;max-width:92vw;
  padding:.7rem .9rem .7rem 1.2rem;background:rgba(10,14,42,.94);color:var(--ink);
  border:1px solid var(--glow);border-radius:999px;box-shadow:0 0 24px rgba(125,243,255,.35);
  font-weight:700;pointer-events:auto;animation:upd-in .5s ease both}
.upd button{font:inherit;cursor:pointer;border:0;border-radius:999px;padding:.35rem .9rem;
  background:var(--glow);color:#0a0e2a;font-weight:900}
.upd .x{background:none;color:var(--dim);padding:.2rem .5rem;font-size:1.1rem}
.upd button:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
@keyframes upd-in{from{opacity:0;transform:translate(-50%,12px)}}
@media (prefers-reduced-motion:reduce){.upd{animation:none}}
"""

# 公開された version.json の build が、開いているページの build と違えば「更新された」と出す
UPDATE_JS = r"""
(() => {
  const m = document.querySelector('meta[name="build-id"]');
  if (!m) return;
  const mine = m.content;
  let timer = null, shown = false;

  async function check() {
    if (shown) return;
    try {
      const r = await fetch('version.json?t=' + Date.now(), { cache: 'no-store' });
      if (!r.ok) return;
      const j = await r.json();
      if (j.build && j.build !== mine) show(j.build);
    } catch (e) { /* ネットワークが無いときなどは何もしない */ }
  }

  function show(next) {
    shown = true;
    clearInterval(timer);
    // ?u= を付けるのは、古いキャッシュを読み直してしまわないようにするため
    const reload = () => location.replace(location.pathname + '?u=' + next);
    // 右下の「お知らせ」ポップアップ (CLOSE_JS の window.__osToast) に出す。ほかのお知らせと重ならず、上に積まれる
    if (window.__osToast) {
      window.__osToast('サイトが更新されました', '新しい版が公開されました。再読み込みすると反映されます。', 0, true,
        { id: 'update', action: { label: '再読み込み', onClick: reload } });
      return;
    }
    // お知らせの仕掛けが無いとき (ENABLE_JS_EFFECT = False) の予備: 従来の丸いバー
    const box = document.createElement('div');
    box.className = 'upd';
    box.setAttribute('role', 'status');
    const msg = document.createElement('span');
    msg.textContent = 'サイトが更新されました';
    const go = document.createElement('button');
    go.type = 'button';
    go.textContent = '再読み込み';
    go.onclick = reload;
    const x = document.createElement('button');
    x.type = 'button';
    x.className = 'x';
    x.setAttribute('aria-label', '閉じる');
    x.textContent = '×';
    x.onclick = () => box.remove();
    box.append(msg, go, x);
    document.body.append(box);
  }

  timer = setInterval(check, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
})();
"""

# 計画閉鎖の時刻 (日本時間) を調べて、ほかの仕掛け (入場前の確認・入場中のカウントダウン・開発者機能) に渡す共通部品。window.__osSched
# ・予約の置き場所: schedule.json の "at" (開発者機能のボタン) > version.json の "close_at" (build.py の CLOSE_AT)。どちらも日本時間つきの時刻 (+09:00)
# ・「いま」は、見ている人の端末の時計ではなく、サーバーの時計 (通信の Date) に合わせる (端末の時計がずれていても、時刻ちょうどに閉鎖される。誤差は1秒ほど)
# ・サイトに入るたびに (入場の画面を抜けるたびに)、予約があれば右下に「計画閉鎖いたします」のお知らせを出す
SCHED_JS = r"""
(() => {
  const COUNT_MS = __SCHED_COUNT__ * 1000;    // 計画閉鎖のカウントダウン (閉鎖の何秒前から)
  const NOTICE_MS = __OPEN_NOTICE__ * 1000;   // 閉鎖解除の予告 (解除の何秒前から)
  const S = { at: null, open: null, src: '', mClosed: false, mOpen: null, skew: 0, last: 0, inflight: null, hold: 0, cancelNote: false };
  let seen = false;   // いまの予約を、この人に見せたか (「計画閉鎖いたします」のお知らせ / カウントダウン)
  const parse = (v) => { if (typeof v !== 'string' || !v) return null; const t = Date.parse(v); return isNaN(t) ? null : t; };
  // 閉鎖の時刻になる前に、見せていた予約が取り消されたかを見張る (取り消されたら cancelNote が立ち、announce() が「取り消しました」のお知らせを出す)
  const trackCancel = (nextAt) => {
    const wasFuture = S.at != null && S.at > now();
    if (nextAt != null) S.cancelNote = false;
    else if (wasFuture && seen) S.cancelNote = true;
  };
  async function get(url) {
    const t0 = Date.now();
    const r = await fetch(url + '?t=' + t0, { cache: 'no-store' });
    const t1 = Date.now();
    const d = r.headers.get('Date');
    if (d) { const sv = Date.parse(d); if (!isNaN(sv)) S.skew = sv + 500 - (t0 + t1) / 2; }   // Date は秒までなので、真ん中 (+0.5秒) をとる
    if (r.status === 404) return {};
    if (!r.ok) throw new Error('http ' + r.status);
    return { json: await r.json() };
  }
  async function load() {
    if (location.protocol === 'file:' || Date.now() < S.hold) return;
    try {
      const [v, f, c] = await Promise.all([get('version.json'), get('schedule.json'), get('closed.json')]);
      let at = null, open = null, src = '';
      if (f.json && Object.prototype.hasOwnProperty.call(f.json, 'at')) {
        at = parse(f.json.at); if (at != null) { open = parse(f.json.open_at); src = 'file'; }
      } else if (v.json && v.json.close_at) {
        at = parse(v.json.close_at); if (at != null) { open = parse(v.json.open_at); src = 'build'; }
      }
      if (at != null && open != null && open <= at) open = null;   // 解除が閉鎖より前なら、未定として扱う
      trackCancel(at);
      S.at = at; S.open = open; S.src = src; S.last = Date.now();
      // ボタンでの閉鎖 (closed.json)。再開の日時 open_at が入っていれば、その時刻に自動で開放される
      S.mClosed = !!(c.json && c.json.closed); S.mOpen = S.mClosed ? parse(c.json.open_at) : null;
    } catch (e) { /* つながらないときは、前回の値のまま */ }
  }
  function refresh(maxAge) {
    if (S.inflight) return S.inflight;
    if (maxAge && Date.now() - S.last < maxAge) return Promise.resolve();
    S.inflight = load().then(() => { S.inflight = null; }, () => { S.inflight = null; });
    return S.inflight;
  }
  const now = () => Date.now() + S.skew;   // サーバーの時計の「いま」
  // 計画閉鎖のあいだ (閉鎖の時刻を過ぎていて、解除の時刻はまだ) = 閉鎖中
  const active = () => S.at != null && S.at <= now() && (S.open == null || now() < S.open);
  // カウントダウンの時間に入った、または閉鎖中
  const closing = () => S.at != null && S.at - now() <= COUNT_MS && (S.open == null || now() < S.open);
  // 解除の時刻を過ぎた
  // ボタンでの閉鎖が、再開の日時を過ぎて終わった (closed.json は閉鎖のままでも、閉鎖扱いにしない)
  const manualOpened = () => S.mClosed && S.mOpen != null && now() >= S.mOpen;
  const justOpened = () => (S.at != null && S.open != null && now() >= S.open) || manualOpened();
  const WD = '日月火水木金土';
  const p2 = (n) => String(n).padStart(2, '0');
  const jst = (t) => new Date(t + 9 * 3600000);
  function fmt(at) {   // 日本時間の文字 (どこから見ても日本時間)
    const d = jst(at);
    let s = d.getUTCFullYear() + '年' + (d.getUTCMonth() + 1) + '月' + d.getUTCDate() + '日(' + WD[d.getUTCDay()] + ') '
      + d.getUTCHours() + '時' + p2(d.getUTCMinutes()) + '分';
    if (d.getUTCSeconds()) s += p2(d.getUTCSeconds()) + '秒';
    return s;
  }
  // 「○時○分」。きょう (日本時間) でなければ、日付もつける
  function fmtShort(at) {
    const d = jst(at), n = jst(now());
    let s = d.getUTCHours() + '時' + p2(d.getUTCMinutes()) + '分';
    if (d.getUTCSeconds()) s += p2(d.getUTCSeconds()) + '秒';
    if (d.getUTCFullYear() === n.getUTCFullYear() && d.getUTCMonth() === n.getUTCMonth() && d.getUTCDate() === n.getUTCDate()) return s;
    return (d.getUTCFullYear() === n.getUTCFullYear() ? '' : d.getUTCFullYear() + '年') + (d.getUTCMonth() + 1) + '月' + d.getUTCDate() + '日 ' + s;
  }
  const openLine = (open) => (open == null ? '再開時期は未定です' : fmtShort(open) + 'ごろに閉鎖解除をする予定です');
  // 閉鎖中の画面の文言。memo は画面ごとに1つ持つ (前に見せた内容を覚えて、延長されたかを判断する)
  //   open: 解除の日時 (ミリ秒。未定なら null)  head: 閉鎖中の見出し  manual: ボタンでの閉鎖か
  //   kind: 'plan' (閉鎖中) / 'notice' (解除の予告) / 'extended' (延長のお詫び)。justExtended は延長に変わった瞬間だけ true
  //   ボタンで閉鎖して、再開の日時を一度も決めていないとき (manual かつ open が null かつ初回) は null (= 従来の文言)
  function screen(memo, open, head, manual) {
    const p = memo.prev;
    if (manual && open == null && !p) return null;
    const left = open == null ? null : open - now();
    // 予告に入ったら、解除の時刻が変わらないかぎり予告のまま (時計の細かいずれで行ったり来たりしない)
    const notice = left != null && (left <= NOTICE_MS || !!(p && p.notice && p.open === open));
    let just = false;
    if (notice) memo.extended = false;
    else if (p && (p.notice || p.open != null)) {
      if (open == null || p.notice || open > p.open) { if (!memo.extended) just = true; memo.extended = true; }   // 後ろにずれた / 未定になった
      else if (open < p.open) memo.extended = false;                                                       // 早まった
    }
    memo.prev = { open, notice };
    if (notice) return { kind: 'notice', h: 'まもなく入場できます', s: '閉鎖解除までもうしばらくお待ちください', justExtended: false };
    if (memo.extended) return { kind: 'extended', h: '申し訳ありません、引き続き閉鎖を続けます', s: '諸事情により閉鎖が延長されました。' + openLine(open) + '。', justExtended: just };
    return { kind: 'plan', h: head, s: openLine(open), justExtended: false };
  }
  const resetMemo = (memo) => { memo.prev = null; memo.extended = false; };
  // いまの閉鎖の文言 (計画閉鎖 / 再開の日時つきのボタン閉鎖)。文言を変えない閉鎖 (build.py の SITE_CLOSED など) では null
  //   buildClosed: version.json の closed  mRaw: closed.json の closed (どちらも、読んだままの値)
  function plan(memo, buildClosed, mRaw) {
    if (!buildClosed) {
      if (mRaw && !manualOpened()) return screen(memo, S.mOpen, '現在閉鎖中です', true);
      if (active()) return screen(memo, S.open, '現在計画閉鎖中です', false);
    }
    resetMemo(memo);
    return null;
  }
  const cs = Math.round(COUNT_MS / 1000);
  const lead = cs >= 60 ? Math.round(cs / 60) + '分' : cs + '秒';
  let lastShown = null, annEl = null;
  const dismissAnn = () => { if (annEl) { try { annEl.remove(); } catch (e) { /* 何もしない */ } annEl = null; } };
  // 「xxxx年…にサイトを計画閉鎖いたします」(×印で消せる)。force が true なら、前に出した予約と同じでも出す (入場するたび)
  function announce(force) {
    const at = S.at;
    if (at == null && S.cancelNote) {   // 閉鎖の前に予約が取り消された: 取り消した旨のお知らせを出す (×印で消せる)
      if (!entered()) return;           // まだ入場していない人には、入場したときに出す
      S.cancelNote = false; seen = false; lastShown = null; dismissAnn();
      if (window.__osToast) annEl = window.__osToast('計画閉鎖の予約を取り消しました',
        '予定されていた計画閉鎖は中止になりました。引き続きご利用いただけます。', 0, true, { id: 'plan' }) || null;
      return;
    }
    if (at == null || at <= now() || closing()) { dismissAnn(); return; }   // もうカウントダウンの時間に入っていれば、そちらのお知らせに任せる
    const key = at + '|' + S.open;
    if (!force && lastShown === key) return;
    lastShown = key;
    dismissAnn();
    if (!window.__osToast) return;
    const el = window.__osToast(fmt(at) + '(日本時間)にサイトを計画閉鎖いたします',
      (S.open == null ? '再開時期は未定です。' : fmtShort(S.open) + 'ごろに閉鎖解除をする予定です。') + '閉鎖の' + lead + '前から、右下にカウントダウンが出ます。', 0, true, { id: 'plan' });
    annEl = el || null;
    if (el) seen = true;
  }
  const root = document.documentElement;
  const enter = document.getElementById('enter');
  const entered = () => !!(enter && enter.checked) && !root.classList.contains('perm-on');
  if (enter) enter.addEventListener('change', () => { if (enter.checked) refresh(3000).then(() => announce(true)); });
  setInterval(() => {
    if (document.hidden) return;
    refresh().then(() => { if (entered()) announce(false); else if (S.at == null) dismissAnn(); });
  }, 10000);
  refresh();
  window.__osSched = {
    refresh, now, active, passed: active, closing, justOpened, manualOpened, fmt, fmtShort, screen, plan, resetMemo, announce,
    markSeen: () => { seen = true; },
    at: () => S.at, open: () => S.open, src: () => S.src, mopen: () => S.mOpen, countMs: () => COUNT_MS,
    endLocal: () => (S.at == null ? 0 : S.at - S.skew),   // 閉鎖の時刻を、この端末の時計で言うと
    // 開発者機能が書き込んだ直後の仮の値 (GitHub Pages に反映されるまでの約2分は、読み直しで古い値に戻さない)
    set: (at, open, src) => { trackCancel(at); S.at = at; S.open = open; S.src = src || ''; S.last = Date.now(); S.hold = Date.now() + 150000; if (S.cancelNote) announce(false); },
    setManual: (closed, open) => { S.mClosed = !!closed; S.mOpen = closed ? open : null; S.last = Date.now(); S.hold = Date.now() + 150000; },
  };
})();
"""

# サイトに入っている最中に閉鎖されたら、右下に「お知らせ: まもなく閉鎖されます (あと 1:00 から減っていく)」を出し、0秒で曲を止めて、入場前の閉鎖画面と同じ見た目の「現在閉鎖中です」を出す
# ・カウントダウンの途中で閉鎖が取り消されたら (開放されたら)、お知らせは何もせず右へ引っ込む
# ・カウントダウンの長さは CLOSE_COUNT_SEC (秒) で変える
# ・開放されたら「お待たせいたしました / 開放されました」に変わり、「戻る」ボタンが出る。押すとサイトに戻る (ページ移動も読み込み直しもしない。止めた曲もまた流れる)
# ・この閉鎖画面にも、左端の「管理者」タブがある (パスワードは入場前の画面と同じ dev_password.txt)。通ると、開放を待たずにサイトに戻れる
# ・見るもの: version.json の closed と closed.json の closed (入場前の確認と同じ)。10秒ごとに見る (閉鎖画面のあいだは5秒ごと)
# ・管理者 (開発者機能のパスワードを入れた人) は追い出さない。入場前の画面 (perm-on) のあいだは何もしない
CLOSE_CSS = """
.cls{position:fixed;inset:0;z-index:300;display:grid;place-content:center;justify-items:center;gap:.8rem;text-align:center;
  background:rgba(5,8,28,.88);color:var(--ink);padding:1.5rem;animation:cls-in .4s ease both}
@keyframes cls-in{from{opacity:0}}
.cls b{font-size:clamp(1.3rem,5vw,2rem);letter-spacing:.12em}
.cls small{color:var(--dim)}
.cls.lock{background:#050711}
.cls button{appearance:none;font:inherit;cursor:pointer;margin-top:.6rem;padding:.7rem 2.2rem;border:0;border-radius:999px;
  background:linear-gradient(135deg,#7df3ff,#1a8cff);color:#04101f;font-weight:900;letter-spacing:.2em}
.cls button:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
/* 右下に出る「お知らせ」(まもなく閉鎖されます + カウントダウン) */
.cls-stack{position:fixed;right:max(1rem,env(safe-area-inset-right));bottom:max(1rem,env(safe-area-inset-bottom));z-index:320;
  display:flex;flex-direction:column;gap:.6rem;width:min(31rem,calc(100vw - 2rem));pointer-events:none}
.cls-toast{position:relative;pointer-events:auto;
  display:flex;align-items:center;justify-content:space-between;gap:1.4rem;
  padding:.95rem 1.3rem 1.05rem;overflow:hidden;color:#eef3fa;
  border:1px solid rgba(255,255,255,.1);border-radius:10px;background:linear-gradient(100deg,rgba(6,7,11,.97),rgba(14,17,26,.95));
  box-shadow:0 10px 34px rgba(0,0,0,.65),inset 0 1px 0 rgba(255,255,255,.05);
  animation:cls-toast-in .5s cubic-bezier(.22,.8,.3,1) both}
.cls-toast.out{animation:cls-toast-out .4s cubic-bezier(.55,0,.95,.45) both}
@keyframes cls-toast-in{from{opacity:0;transform:translate(1.5rem,1.5rem)}to{opacity:1;transform:none}}
@keyframes cls-toast-out{from{opacity:1;transform:none}to{opacity:0;transform:translateX(120%)}}
.cls-toast .l{flex:1;min-width:0}
.cls-toast .k{display:block;color:#8fa3bd;font-size:.68rem;font-weight:700;letter-spacing:.42em}
.cls-toast b{display:block;margin:.3rem 0 0;font-size:1.02rem;letter-spacing:.06em}
.cls-toast .n{flex:none;font-size:1.9rem;font-weight:800;color:#f4f8ff;font-variant-numeric:tabular-nums;letter-spacing:.04em;
  text-shadow:0 0 16px rgba(160,200,255,.35)}
.cls-toast small{display:block;margin-top:.25rem;color:#7d8798;font-size:.76rem;line-height:1.5}
.cls-toast .x{flex:none;align-self:flex-start;appearance:none;border:0;background:none;color:#8fa3bd;font:inherit;font-size:1.4rem;line-height:1;
  padding:.1rem .45rem;margin:-.25rem -.5rem 0 0;cursor:pointer;border-radius:6px}
.cls-toast .act{flex:none;align-self:center;appearance:none;border:0;border-radius:999px;padding:.4rem .95rem;font:inherit;font-size:.82rem;
  font-weight:800;letter-spacing:.08em;cursor:pointer;background:linear-gradient(135deg,#7df3ff,#1a8cff);color:#04101f}
.cls-toast .act:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.cls-toast .x:hover{color:#f4f8ff;background:rgba(255,255,255,.08)}
.cls-toast .x:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.cls-toast .bar{position:absolute;left:0;bottom:0;width:100%;height:2px;background:linear-gradient(90deg,#5b6b85,#dfe9f7);transform-origin:left}
@media (prefers-reduced-motion:reduce){.cls-toast,.cls-toast.out{animation:none}}
/* 0秒で出る「現在閉鎖中です」の全画面: 入場前の閉鎖画面 (.perm) の複製 */
.perm.relock{display:flex;z-index:310}
"""

CLOSE_JS = r"""
(() => {
  if (location.protocol === 'file:') return;
  const root = document.documentElement;
  let timer = null, shown = false;
  // 計画閉鎖 (予約) の共通部品 (SCHED_JS)。無いときは「予約なし」として動く
  const SC = window.__osSched || { refresh: async () => {}, closing: () => false, active: () => false, justOpened: () => false, at: () => null, endLocal: () => 0,
    countMs: () => 0, fmt: () => '', screen: () => null, plan: () => null, manualOpened: () => false, mopen: () => null, resetMemo: () => {} };
  const COUNT_SEC = __CLOSE_COUNT__;   // 「まもなく閉鎖されます」のカウントダウン (秒)。build.py の CLOSE_COUNT_SEC
  // 閉鎖解除の予告中か (closed.json の "notice": true)。予告中は閉鎖画面の文言が「まもなく入場できます」に変わる
  let notice = false;
  const NOTE = { h: 'まもなく入場できます', s: '閉鎖解除までもうしばらくお待ちください' };
  // 予告が取り消されたあと (予告中の画面を見ていた人の画面): 「現在閉鎖中です」ではなく、お詫びの文言にする
  const CANCEL = { h: '申し訳ありません、引き続き閉鎖を続けます', s: '諸事情により閉鎖解除の予告を取り消しました。閉鎖解除までしばらくお待ちください。' };
  let cancelled = false;
  // 計画閉鎖 (予約) だけで閉鎖しているときは plan に文言が入る (閉鎖中 / 解除の予告 / 延長のお詫び)。ボタンでの閉鎖 (manualClosed) のときは従来どおり
  let plan = null, lastA = false, lastB = false;   // lastA: version.json の closed / lastB: closed.json の closed (読んだままの値)
  const planMemo = {};
  // 閉鎖が続いているか: build.py の SITE_CLOSED、または closed.json の閉鎖 (再開の日時が決まっていて、その時刻を過ぎていれば、閉鎖は終わり)
  const effClosed = () => lastA || (lastB && !SC.manualOpened());
  const headText = () => (plan ? plan.h : (notice ? NOTE.h : (cancelled ? CANCEL.h : '現在閉鎖中です')));
  const subText = (dflt) => (plan ? plan.s : (notice ? NOTE.s : (cancelled ? CANCEL.s : dflt)));
  function refreshPlan() {
    plan = SC.plan(planMemo, lastA, lastB);
    if (plan && plan.justExtended && window.__osToast) window.__osToast('閉鎖が延長されました', '申し訳ありません、引き続き閉鎖を続けます', 6);
  }
  // 文言を差し替えて、左から右へ流れるように出し直す (入場前の画面と同じ動き)
  function wipeText(el, text) {
    if (!el || el.textContent === text) return;
    el.textContent = text;
    try {
      if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      if (el.animate) {
        if (el.__chg) el.__chg.cancel();
        el.__chg = el.animate(
          [{ opacity: 0, clipPath: 'inset(-30px 100% -30px -30px)' }, { opacity: 1, clipPath: 'inset(-30px -30px -30px -30px)' }],
          { duration: 600, easing: 'cubic-bezier(.22,.8,.3,1)' });
      }
    } catch (e) { /* 動きが付けられない環境では、文言だけ変わる */ }
  }
  // 再生された音声を覚えておく (閉鎖の0秒で流れている曲を止めて、開放されたらまた流すため)
  const media = [];
  try {
    const rawPlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () { try { media.push(this); } catch (e) { /* 何もしない */ } return rawPlay.apply(this, arguments); };
  } catch (e) { /* 何もしない */ }
  // 右下のお知らせは、この入れ物の中に下から積まれる (重ならない)
  const stack = () => {
    let s = document.querySelector('.cls-stack');
    if (!s) { s = document.createElement('div'); s.className = 'cls-stack'; document.body.append(s); }
    return s;
  };
  // 短いお知らせを右下に出す (数秒で引っ込む)。ほかの場所 (入場前の閉鎖画面・開発者機能・サイト更新) からも window.__osToast(見出し, 説明) で呼べる
  //   sec: 自動で消えるまでの秒数 / closable: true なら×印で消すお知らせ (自動では消えない)
  //   opts: { id: 同じ id のお知らせだけ置き換える (省略は 'info')。 action: { label, onClick } で右にボタンをつける }
  window.__osToast = function (title, text, sec, closable, opts) {
    try {
      const id = (opts && opts.id) || 'info';
      document.querySelectorAll('.cls-toast.info').forEach((e) => { if (e.getAttribute('data-id') === id) e.remove(); });
      const el = document.createElement('div');
      el.className = 'cls-toast info';
      el.setAttribute('data-id', id);
      el.setAttribute('role', 'status');
      const l = document.createElement('div'); l.className = 'l';
      const k = document.createElement('span'); k.className = 'k'; k.textContent = 'お知らせ';
      const b = document.createElement('b'); b.textContent = title;
      l.append(k, b);
      if (text) { const sm = document.createElement('small'); sm.textContent = text; l.append(sm); }
      el.append(l);
      const close = () => { el.classList.add('out'); setTimeout(() => el.remove(), 450); };
      if (opts && opts.action) {
        const a = document.createElement('button');
        a.type = 'button'; a.className = 'act'; a.textContent = opts.action.label;
        a.onclick = () => { try { opts.action.onClick(); } catch (e) { /* 何もしない */ } };
        el.append(a);
      }
      if (closable) {   // ×印で消すお知らせ (自動では消えない)
        const x = document.createElement('button');
        x.type = 'button'; x.className = 'x'; x.setAttribute('aria-label', '閉じる'); x.textContent = '×';
        x.onclick = close;
        el.append(x);
      }
      stack().append(el);
      if (!closable) setTimeout(close, (sec || 5) * 1000);
      return el;
    } catch (e) { /* 出せない環境では何もしない */ }
  };
  const isAdmin = () => {
    try {
      const c = JSON.parse(document.getElementById('dev-cfg').textContent);
      return !!c && sessionStorage.getItem('osaito-dev-ok') === c.hash;
    } catch (e) { return false; }
  };
  async function closedNow(url, optional) {
    const r = await fetch(url + '?t=' + Date.now(), { cache: 'no-store' });
    if (optional && r.status === 404) { if (url === 'closed.json') notice = false; return false; }
    if (!r.ok) throw new Error('http ' + r.status);
    const j = await r.json();
    if (url === 'closed.json') notice = !!(j && j.notice);
    return !!(j && j.closed);
  }
  async function check() {
    if (shown || root.classList.contains('perm-on') || isAdmin()) return;
    try {
      const a = await closedNow('version.json', false);
      const b = await closedNow('closed.json', true);
      await SC.refresh();
      lastA = !!a; lastB = !!b;
      if (isAdmin()) return;
      if (effClosed()) show(null);
      else if (SC.closing()) show(SC.endLocal());   // 計画閉鎖: 閉鎖の時刻ちょうどに 0 になるようにカウントダウンする
    } catch (e) { /* つながらないときは何もしない (入場前の画面とは違い、入っている人は追い出さない) */ }
  }
  function show(endAt) {
    shown = true;
    const scheduled = endAt != null;   // true = 計画閉鎖のカウントダウン (終わりの時刻が決まっている)
    if (scheduled && SC.markSeen) SC.markSeen();   // カウントダウンまで見せた予約が取り消されたら、「取り消しました」のお知らせを出すため
    clearInterval(timer);
    document.querySelectorAll('.cls-toast.info').forEach((e) => { if (e.getAttribute('data-id') !== 'update') e.remove(); });   // 「計画閉鎖いたします」などのお知らせは、カウントダウンに交代 (サイト更新のお知らせは残す)
    // 右下の「お知らせ」。ここにカウントダウンを出す (入っている人はそのまま操作できる)
    const toast = document.createElement('div');
    toast.className = 'cls-toast';
    toast.setAttribute('role', 'alert');
    const k = document.createElement('span'); k.className = 'k'; k.textContent = 'お知らせ';
    const t = document.createElement('b'); t.textContent = scheduled ? '計画閉鎖の時刻が近づいています' : 'まもなく閉鎖されます';
    const n = document.createElement('span'); n.className = 'n'; n.setAttribute('aria-hidden', 'true');
    const sm = document.createElement('small'); sm.textContent = (scheduled ? SC.fmt(SC.at()) + '(日本時間)に閉鎖します。' : '') + '0 になると曲が止まり、閉鎖中の画面になります';
    const bar = document.createElement('i'); bar.className = 'bar';
    const lft = document.createElement('div'); lft.className = 'l';
    lft.append(k, t, sm);
    toast.append(lft, n, bar);
    stack().append(toast);
    const total = scheduled ? SC.countMs() : COUNT_SEC * 1000;   // 計画閉鎖は SCHED_CLOSE_COUNT_SEC (5分前から)
    let end = scheduled ? endAt : Date.now() + total;   // 端末の時計が止まっても (裏タブなど) 残り時間がずれないよう、終わりの時刻で数える
    const fmt = (sec) => Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
    let iv = null, over = false, lastPoll = Date.now();
    const dismiss = () => { toast.classList.add('out'); setTimeout(() => toast.remove(), 450); };
    const finish = () => {
      over = true;
      clearInterval(iv);
      document.removeEventListener('visibilitychange', tick);
    };
    // カウントダウンのあいだも 5 秒ごとに見て、閉鎖が取り消されていたら何もせず引っ込む
    const recheck = async () => {
      try {
        const a = await closedNow('version.json', false);
        const b = await closedNow('closed.json', true);
        await SC.refresh();
        lastA = !!a; lastB = !!b;
        if (over) return;
        if (!(effClosed() || SC.closing())) {   // 予約が取り消された / 遠い時刻に変えられたときも引っ込む
          finish(); dismiss();
          shown = false;
          timer = setInterval(check, 10000);
          if (SC.announce) SC.announce(false);   // 予約が取り消されていたら「予約を取り消しました」、遠い時刻に変えられていたら新しい予約のお知らせを出す
        }
      } catch (e) { /* つながらないときは、そのままカウントダウンを続ける */ }
    };
    function tick() {
      if (over) return;
      if (scheduled && SC.at() != null) end = SC.endLocal();   // 予約の時刻が変えられたら、新しい時刻に合わせる
      const ms = end - Date.now();
      const left = Math.max(0, Math.ceil(ms / 1000));
      n.textContent = 'あと ' + fmt(left);
      bar.style.transform = 'scaleX(' + Math.max(0, Math.min(1, ms / total)) + ')';
      if (ms <= 0) { finish(); dismiss(); lockDown(); return; }
      if (Date.now() - lastPoll >= 5000) { lastPoll = Date.now(); recheck(); }
    }
    tick();
    iv = setInterval(tick, 250);
    document.addEventListener('visibilitychange', tick);
  }
  // 0秒: 曲を止めて、入場前の閉鎖画面と同じ見た目 (背景・立ち絵・「現在閉鎖中です」・左端の「管理者」) を出す。ページ移動も読み込み直しもしない。
  // 開放されたら「お待たせいたしました」と「戻る」ボタンを出し、押すとサイトに戻る (止めた曲もまた流れる)
  function lockDown() {
    cancelled = false;   // あたらしい閉鎖なので、前の「予告取り消し」の表示は引き継がない
    SC.resetMemo(planMemo);
    refreshPlan();
    let box = null, t = null, sm = null;   // 入場前の閉鎖画面が無いときだけ使う、予備の全画面
    const playing = [];
    const collect = (m) => { if (m && !m.paused && playing.indexOf(m) < 0) playing.push(m); };
    try { media.forEach(collect); } catch (e) { /* 何もしない */ }
    document.querySelectorAll('audio,video').forEach(collect);
    playing.forEach((m) => { try { m.pause(); } catch (e) { /* 何もしない */ } });

    // 入場前の閉鎖画面を複製して使う (複製には動きの仕掛けが付かないので、押せない見た目だけが残る。管理者タブはこのあと動きを付け直す)
    let scr = null, adm = null;
    const src = document.querySelector('.perm');
    if (src) {
      scr = src.cloneNode(true);
      scr.querySelectorAll('[id]').forEach((e) => e.removeAttribute('id'));
      scr.removeAttribute('aria-labelledby');
      scr.setAttribute('aria-label', '現在閉鎖中です');
      scr.className = 'perm go relock';
      const bgs = scr.querySelectorAll('.perm-bg');
      for (let i = 0; i < bgs.length - 1; i++) bgs[i].remove();
      const oldScript = src.querySelector('script');   // 背景を5秒ごとに切り替える仕掛け (複製では動かないので、作り直して動かす)
      scr.querySelectorAll('script').forEach((e) => e.remove());
      scr.querySelectorAll('.pb').forEach((b) => { b.disabled = true; b.setAttribute('aria-disabled', 'true'); b.style.display = 'none'; });
      const h = scr.querySelector('.perm-t'), s = scr.querySelector('.perm-s'), st = scr.querySelector('.perm-st');
      if (h) h.textContent = headText();
      if (s) s.textContent = subText('閉鎖解除後、サイトに戻れます');
      if (st) st.hidden = true;
      adm = scr.querySelector('.perm-adm');
      if (adm) {
        adm.hidden = false;
        const k = adm.querySelector('.perm-adm-k'); if (k) k.removeAttribute('aria-controls');
        const bx = adm.querySelector('.perm-adm-box'); if (bx) bx.hidden = true;
      }
      document.body.append(scr);
      if (oldScript) {
        const ns = document.createElement('script');
        ns.textContent = oldScript.textContent;
        scr.append(ns);   // 入場前の画面と同じく、背景が次々に塗り替わる
      }
    } else {
      box = document.createElement('div');
      box.className = 'cls lock';
      box.setAttribute('role', 'alert');
      t = document.createElement('b'); sm = document.createElement('small');
      t.textContent = headText();
      sm.textContent = subText('開放されると、「戻る」ボタンが出ます');
      box.append(t, sm);
      document.body.append(box);
    }

    let done = false, opened = false;
    const resume = (m) => { try { const r = m.play(); if (r && r.catch) r.catch(() => {}); } catch (e) { /* 何もしない */ } };
    // サイトに戻る (「戻る」ボタン / 管理者パスワード)
    // flee が true (「戻る」ボタン) のときは、入場前の画面と同じく、文字・ボタンが上から順に右へ逃げてから画面が消える
    const enterSite = (flee) => {
      if (done) return;
      done = true;
      clearInterval(pv);
      document.removeEventListener('visibilitychange', onVis);
      playing.forEach(resume);
      const leave = () => {
        if (scr) { scr.classList.add('gone'); setTimeout(() => scr.remove(), 700); } else if (box) { box.remove(); }
        shown = false;   // また閉鎖されたら、もう一度出せるようにする
        timer = setInterval(check, 10000);
      };
      const calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (flee === true && scr && !calm) { scr.classList.add('leaving'); setTimeout(leave, 700); } else { leave(); }
    };
    // 開放されたとき: 文言を変えて「戻る」ボタンを出す
    const offerBack = () => {
      if (done || opened) return;
      opened = true;
      clearInterval(pv);
      document.removeEventListener('visibilitychange', onVis);
      const gb = document.createElement('button');
      gb.type = 'button';
      gb.addEventListener('click', () => enterSite(true), { once: true });
      if (scr) {
        // 入場前の画面と同じ動き: 閉鎖中の文言もボタンも管理者タブも右へそそくさと逃げて、
        // そのあと「お待たせいたしました」と「戻る」ボタンが、左から流れるように出てくる
        const swap = () => {
          const h = scr.querySelector('.perm-t'), s = scr.querySelector('.perm-s');
          if (h) h.textContent = 'お待たせいたしました';
          if (s) s.textContent = '開放されました';
          if (adm) adm.hidden = true;
          scr.querySelectorAll('.pb').forEach((b) => { b.style.display = 'none'; });
          gb.className = 'pb yes perm-go';
          gb.innerHTML = '<span>戻る</span><small>BACK</small>';
          (scr.querySelector('.perm-btns') || scr.querySelector('.perm-in') || scr).append(gb);
          scr.classList.remove('leaving');
          gb.focus({ preventScroll: true });
        };
        scr.querySelectorAll('.perm-t,.perm-s').forEach((e) => { if (e.__chg) { try { e.__chg.cancel(); } catch (x) { /* 何もしない */ } } });
        if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) swap();
        else { scr.classList.add('leaving'); setTimeout(swap, 700); }
      } else {
        t.textContent = 'お待たせいたしました';
        sm.textContent = '開放されました';
        gb.textContent = '戻る';
        box.append(gb);
        gb.focus({ preventScroll: true });
      }
    };
    // 予告中 (まもなく入場できます) ⇔ 通常 (現在閉鎖中です) の切り替え。変わったときだけ、文字が左から流れて出し直される
    let lastNotice = notice;
    const applyNotice = () => {
      if (done || opened) return;
      refreshPlan();
      if (!plan && lastNotice && !notice) {   // 予告が取り消された: お詫びの文言にする (また予告されたら、予告の文言に戻る)
        cancelled = true;
        if (window.__osToast) window.__osToast('閉鎖解除のお知らせを取り消しました', '引き続き閉鎖中です');
      }
      if (notice) cancelled = false;
      lastNotice = notice;
      const H = headText();
      const S = subText(scr ? '閉鎖解除後、サイトに戻れます' : '開放されると、「戻る」ボタンが出ます');
      if (scr) { wipeText(scr.querySelector('.perm-t'), H); wipeText(scr.querySelector('.perm-s'), S); }
      else { t.textContent = H; sm.textContent = S; }
    };
    const poll = async () => {
      if (done || opened) return;
      try {
        const a = await closedNow('version.json', false);
        const b = await closedNow('closed.json', true);
        await SC.refresh();
        lastA = !!a; lastB = !!b;
        if (!(effClosed() || SC.closing())) offerBack(); else applyNotice();   // 予約の時刻を過ぎているあいだは、閉鎖のまま
      } catch (e) { /* つながらないときは、次の確認を待つ */ }
    };
    const onVis = () => { if (!document.hidden) poll(); };
    const pv = setInterval(poll, 5000);
    document.addEventListener('visibilitychange', onVis);
    // 計画閉鎖の文言 (解除の1分前の「まもなく入場できます」・解除の時刻・延長) は、5秒ごとの確認を待たず、1秒ごとに時刻で見て切り替える
    let firedOpen = false;
    const ps = setInterval(() => {
      if (done || opened) { clearInterval(ps); return; }
      if (SC.at() == null) return;
      if (plan || SC.active() || SC.mopen() != null) applyNotice();
      if (!firedOpen && SC.justOpened()) { firedOpen = true; poll(); }   // 解除の時刻ちょうどに、「お待たせいたしました」を出す
    }, 1000);

    // ---- 左端の「管理者」: 入場前の画面と同じパスワード (開発者機能と同じ鍵)。通ったら、開放を待たずにサイトに戻る ----
    if (adm) {
      const key = adm.querySelector('.perm-adm-k'), bx = adm.querySelector('.perm-adm-box');
      const pw = adm.querySelector('input'), go = adm.querySelector('.perm-adm-box button'), msg = adm.querySelector('.perm-adm-msg');
      if (key && bx && pw && go && msg) {
        key.addEventListener('click', () => {
          bx.hidden = !bx.hidden;
          key.setAttribute('aria-expanded', String(!bx.hidden));
          if (!bx.hidden) pw.focus({ preventScroll: true });
        });
        const hex = (buf) => [...new Uint8Array(buf)].map((x) => x.toString(16).padStart(2, '0')).join('');
        let busy = false, fails = 0;
        const tryAdmin = async () => {
          if (busy) return;
          let c = null;
          try { c = JSON.parse(document.getElementById('dev-cfg').textContent); } catch (e) { c = null; }
          if (!c) { msg.textContent = '管理者用パスワードが設定されていません (dev_password.txt)。'; return; }
          if (!pw.value) { msg.textContent = 'パスワードを入力してください。'; return; }
          if (!(window.crypto && crypto.subtle)) { msg.textContent = 'この環境では使えません (https で開いてください)。'; return; }
          busy = true; go.disabled = true; msg.textContent = '確認しています…';
          try {
            const enc = new TextEncoder();
            const k = await crypto.subtle.importKey('raw', enc.encode(pw.value), 'PBKDF2', false, ['deriveBits']);
            const h = hex(await crypto.subtle.deriveBits(
              { name: 'PBKDF2', salt: enc.encode(c.salt), iterations: c.iter, hash: 'SHA-256' }, k, 256));
            if (h === c.hash) {
              pw.value = ''; msg.textContent = ''; fails = 0;
              try { sessionStorage.setItem('osaito-dev-ok', c.hash); } catch (e) { /* 保存できない環境 */ }
              enterSite();
            } else {
              fails++;
              await new Promise((r) => setTimeout(r, Math.min(3000, 500 * fails)));   // 連打して試せないように、少し待たせる
              msg.textContent = 'パスワードが違います。';
            }
          } catch (e) { msg.textContent = '確認できませんでした。'; }
          busy = false; go.disabled = false;
        };
        go.addEventListener('click', tryAdmin);
        pw.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); tryAdmin(); } });
      }
    }
  }
  timer = setInterval(check, 10000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  // 計画閉鎖: 10秒ごとの確認だと時刻がずれるので、1秒ごとに「カウントダウンを始める時刻か」を見る
  setInterval(() => {
    if (shown || root.classList.contains('perm-on') || document.hidden) return;
    if (SC.closing() && !isAdmin()) show(SC.endLocal());
  }, 1000);
})();
"""

OP_CSS = """
.gate.has-op{background:#fff;gap:1.6rem}
.op{display:block;width:min(92vw,1100px)}
.op-video,.op-still{display:block;width:100%;height:auto}
.op-still{display:none}
.has-op .gt{font-size:clamp(1.1rem,3.4vw,1.6rem);letter-spacing:.18em;color:#2a2a2e;
  text-shadow:0 0 18px rgba(26,140,255,.35)}
.has-op .gs{color:#6b7399}
#enter:focus-visible ~ .gate.has-op{outline-color:#1a8cff}
.op-fallback .op-video{display:none}
.op-fallback .op-still{display:block}
@media (prefers-reduced-motion:reduce){.op-video{display:none}.op-still{display:block}}
"""

# 入場画面の「読み込み中 (ぐるぐる)」と「Click to enter」の切り替え
# html に loading クラスが付いている間 = 読み込み中。クリックはできない。
LOAD_CSS = """
.hint{display:grid;justify-items:center;align-items:center}
.load,.ready{grid-area:1/1;display:flex;flex-direction:column;align-items:center;gap:.5rem}
.load{opacity:0;pointer-events:none;color:var(--dim);font-size:.95rem;letter-spacing:.12em;
  transition:opacity .3s ease}
.ready{transition:opacity .6s ease}
.spin{width:2.6rem;height:2.6rem;border-radius:50%;border:3px solid rgba(125,243,255,.25);
  border-top-color:var(--glow);animation:spin .9s linear infinite}
.has-op .load{color:#6b7399}
.has-op .spin{border-color:rgba(26,140,255,.18);border-top-color:#1a8cff}
html.loading .load{opacity:1}
html.loading .ready{opacity:0}
html.loading .gate{pointer-events:none;cursor:progress}
@keyframes spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.spin{animation:none}.load,.ready{transition:none}}
"""

# 読み込み完了の判定 (ページ全体 + 壁紙動画 + OPアニメが終わるくらいの最低待ち時間)
LOAD_JS = r"""
(() => {
  const root = document.documentElement;
  const enter = document.getElementById('enter');
  const pct = document.querySelector('.pct');
  const wall = document.querySelector('video.wall[data-src]');
  const MIN_MS = 1700;     // OPアニメが終わるまでは、最低でもこの時間は待つ
  const STALL_MS = 15000;  // この間まったくデータが届かなければ、あきらめて普通の読み込みに切り替える
  const MAX_MS = 120000;   // 何があってもこれ以上は待たせない
  let finished = false;
  const permP = window.__perm || Promise.resolve();  // 音楽の許可画面が終わるまで待つ
  if (enter) enter.disabled = true;  // キーボード(Tab+Space)でも入れないようにする

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const once = (el, ev) => new Promise((r) => el.addEventListener(ev, r, { once: true }));
  const play = () => {
    if (wall && wall.src) { const p = wall.play(); if (p && p.catch) p.catch(() => {}); }
  };

  // 壁紙は全部ダウンロードしてから再生する (再生中に通信待ちで止まらない)
  async function loadWall() {
    if (!wall || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const src = wall.dataset.src;
    try {
      const ctl = new AbortController();
      let timer = setTimeout(() => ctl.abort(), STALL_MS);
      const res = await fetch(src, { signal: ctl.signal });
      if (!res.ok || !res.body) throw new Error('bad response');
      const total = Number(res.headers.get('content-length')) || Number(wall.dataset.size) || 0;
      const reader = res.body.getReader();
      const parts = [];
      let got = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        parts.push(value);
        got += value.length;
        clearTimeout(timer);
        timer = setTimeout(() => ctl.abort(), STALL_MS);
        if (pct && total) pct.textContent = '読み込み中 ' + Math.min(99, Math.floor((got / total) * 100)) + '%';
      }
      clearTimeout(timer);
      const ready = Promise.race([once(wall, 'canplay'), once(wall, 'error'), sleep(8000)]);
      wall.src = URL.createObjectURL(new Blob(parts, { type: res.headers.get('content-type') || 'video/mp4' }));
      await ready;
      play();
    } catch (e) {
      wall.src = src;  // うまくいかなければ普通に読み込ませて、先へ進む
      play();
    }
  }

  function finish() {
    if (finished) return;
    finished = true;
    root.classList.remove('loading');
    if (enter) enter.disabled = false;
    play();
  }

  const pageLoaded = document.readyState === 'complete' ? Promise.resolve() : once(window, 'load');
  // 音楽の許可画面のあいだは、何も読み込まない (壁紙のダウンロードも、選んだあとに始める)
  // 特殊モーションの背景動画 (window.__motionReady) の準備も待つ。無ければ待たない
  const motionP = permP.then(() => window.__motionReady || null).catch(() => {});
  Promise.all([pageLoaded, permP.then(() => sleep(MIN_MS)), permP.then(loadWall), motionP]).then(finish, finish);
  permP.then(() => setTimeout(finish, MAX_MS));

  // 壁紙が止まってしまったとき(タブを切り替えた/省電力モード等)に再生し直す
  const resume = () => { if (wall && wall.src && wall.paused && !document.hidden) play(); };
  document.addEventListener('visibilitychange', resume);
  window.addEventListener('pageshow', resume);
  window.addEventListener('pointerdown', resume, { passive: true });
  if (wall) wall.addEventListener('pause', () => setTimeout(resume, 300));
})();
"""

# 動画が自動再生できない/読み込めないときは、静止画に切り替える
OP_JS = r"""
(() => {
  const v = document.querySelector('.op-video');
  if (!v) return;
  const fb = () => document.body.classList.add('op-fallback');
  v.addEventListener('error', fb);
  const start = () => { const p = v.play(); if (p && p.catch) p.catch(fb); };
  if (window.__perm) window.__perm.then(start); else start();

  // 「オープニング画面に戻る」で入場がやり直しになったら、OPアニメをもう一度流す
  const enter = document.getElementById('enter');
  if (enter) enter.addEventListener('change', () => {
    if (enter.checked) return;
    try { v.currentTime = 0; } catch (e) { /* まだ読み込み中 */ }
    start();
  });
})();
"""


SOUND_CSS = """
.sub[hidden]{display:none!important}
/* ---------- タブが4つになるので、はみ出したら横にスクロールできるようにする ---------- */
.tabs{overflow-x:auto;touch-action:pan-x;pointer-events:auto;scrollbar-width:none}
.tabs::-webkit-scrollbar{display:none}
.tabs label{white-space:nowrap;padding:.6rem .8rem}
main button{pointer-events:auto}
#t-sound:checked ~ main label[for=t-sound]{color:var(--ink);border-bottom-color:var(--glow)}
#t-sound:checked ~ main .p-sound{display:block}
#t-screen:checked ~ main label[for=t-screen]{color:var(--ink);border-bottom-color:var(--glow)}
#t-screen:checked ~ main .p-screen{display:block}

/* ---------- 最初の「音楽を流してよいか」画面 (左に文章とボタン / 背景は左上→右下にペイント / 右に立ち絵) ---------- */
.perm{display:none;position:fixed;inset:0;z-index:90;overflow:hidden;align-items:flex-start;
  opacity:1;transition:opacity .5s ease;background:radial-gradient(90% 70% at 50% 38%,#0c1233 0%,#050711 58%,#020308 100%)}
html.perm-on .perm{display:flex}
.perm.gone{opacity:0;pointer-events:none}
/* 背景: ふちをぼかした斜めのマスクを左上から右下へ動かして、絵の具で塗ったように見せる (0.5秒) */
.perm-bg{position:absolute;inset:0;z-index:0;background-size:cover;background-position:center;background-repeat:no-repeat;
  -webkit-mask-image:linear-gradient(135deg,#000 0,#000 46%,transparent 53%);
  mask-image:linear-gradient(135deg,#000 0,#000 46%,transparent 53%);
  -webkit-mask-size:300% 300%;mask-size:300% 300%;
  -webkit-mask-position:100% 100%;mask-position:100% 100%;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat}
/* 左の文字が読めるように、左端をうっすら暗くする (背景といっしょに塗られる) */
.perm-bg::after{content:"";position:absolute;inset:0;
  background:linear-gradient(90deg,rgba(3,5,14,.82) 0%,rgba(3,5,14,.55) 38%,rgba(3,5,14,0) 72%)}
.perm.go .perm-bg{animation:perm-paint .5s ease-out forwards,perm-pull 1.8s cubic-bezier(.2,.7,.3,1) forwards;will-change:transform}
/* 背景が変わったら (自動でもクリックでも)、新しい絵が少し寄った状態から、ゆっくり引いて元の大きさに収まる */
@keyframes perm-pull{from{transform:scale(1.07)}to{transform:scale(1)}}
@keyframes perm-paint{from{-webkit-mask-position:100% 100%;mask-position:100% 100%}to{-webkit-mask-position:0 0;mask-position:0 0}}
/* 立ち絵: 倒れた状態で画面の外から、回転しながら起き上がって、バウンドして定位置へ。背景のペイント(0.5秒)が終わってから始まる */
.perm-chara{position:absolute;right:0;bottom:0;height:min(88vh,960px);width:auto;max-width:58vw;
  object-fit:contain;object-position:bottom right;pointer-events:none;z-index:1;
  transform-origin:50% 100%;opacity:0;transform:translate(115%,18%) rotate(88deg)}
.perm.go .perm-chara{animation:perm-stand 1s cubic-bezier(.3,.7,.4,1) .5s both}
/* バウンドは1回だけ: 定位置を少し行きすぎたら、すぐに戻って止まる */
@keyframes perm-stand{
  0%{opacity:0;transform:translate(115%,18%) rotate(88deg)}
  6%{opacity:1}
  62%{opacity:1;transform:translate(0,0) rotate(-6deg)}
  100%{opacity:1;transform:none}}
.perm-in{position:relative;z-index:2;width:min(46rem,62%);margin-left:clamp(1.4rem,4vw,3.6rem);margin-top:clamp(1.5rem,8vh,5rem);text-align:left}
/* 文字は左から右へ流れるように現れる。INFORMATION → 見出し → 説明 → ボタン の順に、上から下へ少しずつ遅らせる */
.perm-in > *{opacity:0;clip-path:inset(-30px 100% -30px -30px)}
.perm.go .perm-in > *{animation:perm-wipe .5s cubic-bezier(.22,.8,.3,1) both}
.perm.go .perm-in > :nth-child(1){animation-delay:.15s}
.perm.go .perm-in > :nth-child(2){animation-delay:.4s}
.perm.go .perm-in > :nth-child(3){animation-delay:.65s}
.perm.go .perm-in > :nth-child(4){animation-delay:.9s}
@keyframes perm-wipe{0%{opacity:0;clip-path:inset(-30px 100% -30px -30px)}12%{opacity:1}100%{opacity:1;clip-path:inset(-30px -30px -30px -30px)}}
/* 閉鎖が解除されたとき: 「現在閉鎖中です」の文言もボタンも、上から順にそそくさと右へ逃げていく。逃げ終わったら通常の文言が、いつもの入場アニメで出てくる */
.perm.go.leaving .perm-in > :nth-child(n){animation:perm-flee .42s cubic-bezier(.55,0,.95,.45) both}
.perm.go.leaving .perm-in > :nth-child(1){animation-delay:0s}
.perm.go.leaving .perm-in > :nth-child(2){animation-delay:.05s}
.perm.go.leaving .perm-in > :nth-child(3){animation-delay:.1s}
.perm.go.leaving .perm-in > :nth-child(4){animation-delay:.15s}
.perm.go.leaving .perm-adm{animation:perm-flee-adm .42s cubic-bezier(.55,0,.95,.45) .2s both}
@keyframes perm-flee{
  0%{opacity:1;clip-path:inset(-30px -30px -30px -30px);transform:none}
  15%{opacity:1;clip-path:inset(-30px -30px -30px -30px);transform:translateX(-1.2rem)}
  100%{opacity:1;clip-path:inset(-30px -30px -30px -30px);transform:translateX(125vw)}}
@keyframes perm-flee-adm{from{transform:none}to{transform:translateX(125vw)}}
.perm-k{margin:0 0 .8rem;color:var(--glow);font-size:1.15rem;font-weight:700;letter-spacing:.5em}
.perm-t{margin:0;font-size:clamp(1.6rem,4.8vw,3.3rem);font-weight:900;letter-spacing:.04em;line-height:1.4;text-wrap:balance;
  text-shadow:0 0 22px rgba(125,243,255,.4),0 2px 10px rgba(0,0,0,.7)}
.perm-s{margin:.9rem 0 0;color:#e6ebff;font-size:clamp(1.05rem,1.8vw,1.35rem);letter-spacing:.08em;text-shadow:0 1px 8px rgba(0,0,0,.8)}
.perm-btns{display:flex;gap:1rem;justify-content:flex-start;flex-wrap:wrap;margin-top:clamp(3.5rem,12vh,7rem)}
/* サーバーに入れないとき・閉鎖中: ボタンは押せない (⛔ マーク付き) */
.perm-st{margin:1rem 0 0;color:#ffd0d0;font-size:.95rem;letter-spacing:.06em;text-shadow:0 1px 8px rgba(0,0,0,.85)}
.perm-st[hidden]{display:none}
/* 左端の「管理者」タブ (閉鎖中だけ出る)。押すとパスワード欄が右に開く。文章の左端 (.perm-in) と縦の線をそろえてある */
.perm-adm{position:absolute;left:0;bottom:clamp(1.2rem,7vh,3.5rem);z-index:3;display:flex;align-items:stretch}
.perm-adm[hidden],.perm-adm-box[hidden]{display:none}
.perm-adm-k{appearance:none;font:inherit;cursor:pointer;border:1px solid var(--line);border-left:0;border-radius:0 12px 12px 0;
  padding:.7rem .55rem;background:rgba(10,14,42,.82);color:var(--dim);font-weight:700;font-size:.8rem;letter-spacing:.3em;
  writing-mode:vertical-rl;text-shadow:0 1px 6px rgba(0,0,0,.8);transition:color .2s,border-color .2s}
.perm-adm-k:hover,.perm-adm-k[aria-expanded=true]{color:var(--ink);border-color:var(--glow)}
.perm-adm-k:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.perm-adm-box{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;max-width:min(20rem,70vw);margin-left:.6rem;padding:.6rem .7rem;
  border:1px solid var(--line);border-radius:12px;background:rgba(10,14,42,.88)}
.perm-adm-box input{flex:1;min-width:0;font:inherit;font-size:.95rem;padding:.45rem .7rem;color:var(--ink);
  border:1px solid var(--line);border-radius:10px;background:rgba(3,5,14,.7);-webkit-user-select:text;user-select:text}
.perm-adm-box input:focus{outline:2px solid var(--gold);outline-offset:1px}
.perm-adm-box button{font:inherit;cursor:pointer;border:1px solid var(--glow);border-radius:999px;padding:.3rem .9rem;
  background:transparent;color:var(--glow);font-weight:900;letter-spacing:.1em}
.perm-adm-box button:disabled{opacity:.5;cursor:wait}
.perm-adm-msg{flex-basis:100%;margin:0;min-height:1.2em;font-size:.8rem;color:#ffd0d0}
.pb{position:relative;appearance:none;border:0;font:inherit;cursor:pointer;min-width:9.5rem;padding:.8rem 1.8rem;
  display:flex;flex-direction:column;align-items:center;line-height:1.25;
  clip-path:polygon(14px 0,100% 0,calc(100% - 14px) 100%,0 100%);
  transition:filter .2s,transform .2s,background .2s,color .2s}
.pb span{font-weight:900;font-size:1.15rem;letter-spacing:.25em;padding-left:.25em}
.pb small{font-size:.62rem;letter-spacing:.35em;opacity:.75}
.pb.yes{background:linear-gradient(135deg,#7df3ff,#1a8cff);color:#04101f}
.pb.no{background:rgba(40,48,92,.82);color:#cfd6ff}
.pb:not(:disabled):hover{filter:brightness(1.18);transform:translateY(-2px)}
.pb:not(:disabled):active{transform:translateY(0) scale(.97)}
.perm.shut .perm-btns .pb:not(.perm-go){display:none}   /* 閉鎖中は「はい/いいえ」を出さない */
.pb:disabled{cursor:not-allowed;filter:grayscale(1) brightness(.6);opacity:.65}
.pb:disabled::after{content:"\\26D4";position:absolute;left:1.15rem;top:50%;transform:translateY(-50%);font-size:1rem;filter:none}
.pb:focus-visible{box-shadow:inset 0 0 0 2px #fff}
/* 縦長の画面 (スマホ): 文字を上に、立ち絵を右下に小さめに */
@media (max-width:700px){
  .perm-in{width:auto;margin:7vh 1.4rem 0}
  .perm-chara{height:50vh;max-width:74vw;right:-4vw}
  .perm-bg::after{background:linear-gradient(180deg,rgba(3,5,14,.8) 0%,rgba(3,5,14,.5) 45%,rgba(3,5,14,0) 80%)}
}
@media (prefers-reduced-motion:reduce){
  .perm-bg{-webkit-mask-image:none;mask-image:none}
  .perm.go .perm-bg,.perm.go .perm-chara{animation:none}
  .perm-chara{opacity:1;transform:none}
  .perm-in > *,.perm.go .perm-in > *,.perm.go.leaving .perm-in > :nth-child(n){animation:none;opacity:1;clip-path:none}
  .perm.go.leaving .perm-adm{animation:none}
  .perm{transition:none}
}

/* ---------- サウンド設定タブ ---------- */
.sw{display:flex;align-items:center;justify-content:space-between;padding:.8rem 1.1rem;margin-bottom:1rem;
  border:1px solid var(--line);border-radius:14px;background:rgba(20,26,69,.82)}
.sw-t{font-weight:700}
.tgl{font:inherit;cursor:pointer;border:1px solid var(--line);border-radius:999px;padding:.25rem 1.1rem;
  background:transparent;color:var(--dim);font-weight:900;letter-spacing:.1em}
.tgl[aria-pressed=true]{background:var(--glow);border-color:var(--glow);color:#0a0e2a}
.subtabs{display:flex;gap:.4rem;flex-wrap:wrap;margin-bottom:1rem}
.subtabs button{font:inherit;cursor:pointer;border:1px solid var(--line);border-radius:999px;
  padding:.35rem .95rem;background:rgba(20,26,69,.6);color:var(--dim);font-weight:700}
.subtabs button[aria-selected=true]{color:var(--ink);border-color:var(--glow)}
.sub[hidden]{display:none}
.sub h2{margin:.2rem 0 .3rem;font-size:1.05rem}
.s-hint{margin:0 0 .9rem;color:#c3caf0;font-size:.85rem;text-shadow:0 1px 6px rgba(10,14,42,.95)}
.songs{list-style:none;margin:0;padding:0;display:grid;gap:.6rem}
.songs li{display:flex;gap:.5rem}
.song{flex:1;min-width:0;display:flex;align-items:center;gap:.8rem;text-align:left;font:inherit;cursor:pointer;
  padding:.8rem 1rem;border:1px solid var(--line);border-radius:14px;background:rgba(20,26,69,.82);
  color:var(--ink);transition:border-color .2s,box-shadow .2s}
.song:hover{border-color:var(--glow)}
.song[aria-pressed=true]{border-color:var(--glow);box-shadow:0 0 16px rgba(125,243,255,.25)}
.song[disabled],.pv[disabled]{opacity:.45;cursor:not-allowed}
.song:focus-visible,.pv:focus-visible,.tgl:focus-visible,.subtabs button:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
.s-main{flex:1;min-width:0}
.s-title{display:block;font-weight:700}
.s-note{display:block;color:var(--dim);font-size:.85rem}
.s-badge{display:none;flex:none;padding:.1rem .6rem;border-radius:999px;font-size:.75rem;font-weight:700;
  background:var(--glow);color:#0a0e2a}
.s-badge.off{display:inline-block;background:transparent;border:1px solid var(--line);color:var(--dim)}
.song[aria-pressed=true] .s-badge:not(.off){display:inline-block}
.pv{flex:none;width:3.2rem;font:inherit;cursor:pointer;border:1px solid var(--line);border-radius:14px;
  background:rgba(20,26,69,.82);color:var(--ink)}
.pv:hover{border-color:var(--glow)}
.pv[aria-pressed=true]{background:var(--glow);border-color:var(--glow);color:#0a0e2a}
.s-msg{min-height:1.5em;margin:.8rem 0 0;color:var(--glow);font-size:.9rem;text-shadow:0 1px 6px rgba(10,14,42,.95)}
.vols{display:grid;gap:.5rem;margin-bottom:1rem;padding:.8rem 1.1rem;border:1px solid var(--line);border-radius:14px;background:rgba(20,26,69,.82)}
.vol{display:grid;grid-template-columns:minmax(6.5rem,9.5rem) 1fr 3rem;align-items:center;gap:.8rem}
.vol-t{font-weight:700;font-size:.9rem}
.vol output{text-align:right;color:var(--dim);font-size:.85rem;font-variant-numeric:tabular-nums}
.vol input[type=range]{width:100%;min-width:0;accent-color:var(--glow);cursor:pointer;pointer-events:auto;margin:0;height:1.6rem}
.vol input[type=range]:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
.s-tag{display:inline-block;margin-top:.3rem;padding:.05rem .55rem;border:1px solid var(--glow);border-radius:999px;
  color:var(--glow);font-size:.7rem;font-weight:700;letter-spacing:.05em}
"""

# OP画面の背景に動画を敷く部分。
# op.mp4 は背景が不透明な白で書き出されているので、ロゴ側を「乗算」で重ねて白を透かす
# (白 × 動画 = 動画のまま / 黒い文字 × 動画 = 黒いまま)。
# .gate に has-motion が付いている間だけ動画が見える。付いていなければ今まで通りの白背景。
MOTION_CSS = """
.gate{overflow:hidden}
.gate > .op,.gate > .hint{position:relative;z-index:1}
.op-motion{position:absolute;left:0;top:0;width:100%;height:100%;object-fit:cover;z-index:0;
  pointer-events:none;opacity:0;transition:opacity .8s ease;
  transform:scale(1.1);filter:blur(__BLUR__px)}
.op-veil{position:absolute;inset:0;z-index:0;pointer-events:none;opacity:0;
  background:rgba(255,255,255,__VEIL__);transition:opacity .8s ease}
.gate.has-motion .op-motion,.gate.has-motion .op-veil{opacity:1}
.gate.has-motion .op{mix-blend-mode:multiply}
@media (prefers-reduced-motion:reduce){.op-motion,.op-veil{display:none}.gate.has-motion .op{mix-blend-mode:normal}}
"""



# 壁紙の切り替え: 起動時に保存した壁紙へ差し替え (読み込み待ちより前) + 画面設定の「壁紙」の操作
WALL_JS = r"""
(() => {
  let cfg = null;
  try { cfg = JSON.parse(document.getElementById('wall-cfg').textContent); } catch (e) { return; }
  const list = cfg.list || [];
  if (!list.length) return;
  const KEY = 'osaito-wall';
  const find = (id) => list.find((w) => w.id === id) || null;
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) { /* 保存できない環境 */ }
  let cur = find(saved) || find(cfg.def) || list[0];
  const el = () => document.querySelector('.wall');

  function make(w, lazy) {
    if (w.kind === 'video') {
      const v = document.createElement('video');
      v.className = 'wall';
      v.muted = true; v.loop = true;
      v.setAttribute('playsinline', ''); v.setAttribute('disablepictureinpicture', ''); v.setAttribute('aria-hidden', 'true');
      if (lazy) { v.dataset.src = w.src; v.preload = 'none'; }   // 読み込み待ち画面が、全部ダウンロードしてから再生する
      else { v.preload = 'auto'; v.src = w.src; v.autoplay = true; }
      return v;
    }
    const i = document.createElement('img');
    i.className = 'wall'; i.alt = ''; i.setAttribute('aria-hidden', 'true'); i.src = w.src;
    return i;
  }
  function drop(old) {
    if (old && old.tagName === 'VIDEO') { old.removeAttribute('src'); old.load(); }   // 古い動画の再生と通信を止める
    if (old) old.remove();
  }

  // 起動時: 最初の壁紙と違う壁紙が選ばれていたら、読み込みが始まる前に差し替える
  if (cur.id !== cfg.def) {
    const old = el();
    if (old) { old.replaceWith(make(cur, !!cfg.gate)); }
  }

  // 切り替え (新しい壁紙が表示できるようになってから、ふわっと入れ替える)
  function apply(w, done) {
    const old = el();
    const n = make(w, false);
    n.style.opacity = '0';
    n.style.transition = 'opacity .6s ease';
    let fin = false;
    const show = (ok) => {
      if (fin) return; fin = true;
      if (!ok) { drop(n.tagName === 'VIDEO' ? n : null); done(false); return; }
      if (old) old.after(n); else document.body.prepend(n);
      requestAnimationFrame(() => requestAnimationFrame(() => { n.style.opacity = '1'; }));
      if (n.tagName === 'VIDEO') { const p = n.play(); if (p && p.catch) p.catch(() => {}); }
      setTimeout(() => drop(old), 700);
      done(true);
    };
    n.addEventListener(n.tagName === 'VIDEO' ? 'canplay' : 'load', () => show(true), { once: true });
    n.addEventListener('error', () => show(false), { once: true });
    setTimeout(() => show(true), 20000);   // 遅いときは、待たずに出す
  }

  // 止まった動画を再生し直す (タブの切り替え・省電力モード対策)
  const resume = () => {
    const v = el();
    if (v && v.tagName === 'VIDEO' && v.src && v.paused && !document.hidden) { const p = v.play(); if (p && p.catch) p.catch(() => {}); }
  };
  document.addEventListener('visibilitychange', resume);
  window.addEventListener('pageshow', resume);
  window.addEventListener('pointerdown', resume, { passive: true });

  function ui() {
    const btns = [...document.querySelectorAll('.song[data-kind="wall"]')];
    const msg = document.querySelector('.w-msg');
    const mark = () => btns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.id === cur.id)));
    mark();
    btns.forEach((b) => b.addEventListener('click', () => {
      if (b.disabled) return;
      const w = find(b.dataset.id);
      if (!w) return;
      const title = b.querySelector('.s-title').textContent;
      if (w.id === cur.id) { if (msg) msg.textContent = '「' + title + '」はいま使っている壁紙です。'; return; }
      if (msg) msg.textContent = '「' + title + '」を読み込んでいます…';
      apply(w, (ok) => {
        if (!msg) return;
        if (!ok) { msg.textContent = '「' + title + '」を読み込めませんでした。元の壁紙のままです。'; return; }
        cur = w;
        let kept = true;
        try { localStorage.setItem(KEY, w.id); } catch (e) { kept = false; }
        mark();
        msg.textContent = '「' + title + '」に切り替えました。' + (kept ? '次にサイトを開いたときも、この壁紙になります。' : '(この端末では保存できないため、ページを閉じると元に戻ります)');
      });
    }));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ui); else ui();
})();
"""


def motion_css() -> str:
    return (MOTION_CSS
            .replace("__BLUR__", f"{max(0.0, float(OP_MOTION_BLUR)):g}")
            .replace("__VEIL__", f"{min(1.0, max(0.0, float(OP_MOTION_VEIL))):g}"))

def perm_bg_files() -> list:
    """siryou から haikei.png / haikei1.png / haikei2.png ... を探す (無印が先、あとは数字の順)。1枚も見つからなければ haikei.png だけ"""
    if not PERM_BG:
        return []
    pat = re.compile(r"^" + re.escape(PERM_BG) + r"(\d*)\.(png|jpe?g|webp)$", re.I)
    found = []
    try:
        for f in SIRYOU_DIR.iterdir():
            m = pat.match(f.name)
            if m and f.is_file():
                found.append((int(m.group(1)) if m.group(1) else -1, f.name))
    except OSError:
        pass
    names = [n for _, n in sorted(found)]
    return names or [f"{PERM_BG}.png"]


def perm_html_build() -> str:
    """最初の画面。背景・立ち絵は siryou の画像 (無ければ飾りなし)。画像が読み込めてから動きを始める"""
    def url(name: str) -> str:
        return html.escape(f"{SIRYOU_BASE}/{quote(name)}", quote=True)
    bgs = perm_bg_files()
    bg = (f'<div class="perm-bg" style="background-image:url({url(bgs[0])})" aria-hidden="true"></div>'
          if bgs else "")
    chara = (f'<img class="perm-chara" src="{url(PERM_CHARA)}" alt="" decoding="async" '
             f'onerror="this.remove()">') if PERM_CHARA else ""
    first = [f"{SIRYOU_BASE}/{quote(bgs[0])}"] if bgs else []
    if PERM_CHARA:
        first.append(f"{SIRYOU_BASE}/{quote(PERM_CHARA)}")
    all_bg = [f"{SIRYOU_BASE}/{quote(n)}" for n in bgs]
    ms = max(1000, int(float(PERM_BG_SEC) * 1000))
    return f"""<div class="perm" role="dialog" aria-modal="true" aria-labelledby="perm-t">
  {bg}
  {chara}
  <div class="perm-in">
    <p class="perm-k">INFORMATION</p>
    <h2 class="perm-t" id="perm-t">ここにはBGMがあります</h2>
    <p class="perm-s">音を出して、再生してもいいですか？</p>
    <div class="perm-btns">
      <button type="button" class="pb yes" data-perm="yes"><span>はい</span><small>YES</small></button>
      <button type="button" class="pb no" data-perm="no"><span>いいえ</span><small>NO</small></button>
    </div>
    <p class="perm-st" id="perm-st" role="status" hidden></p>
  </div>
  <div class="perm-adm" hidden>
    <button type="button" class="perm-adm-k" aria-expanded="false" aria-controls="perm-adm-box">管理者</button>
    <div class="perm-adm-box" id="perm-adm-box" hidden>
      <input type="password" id="perm-adm-pw" autocomplete="off" autocapitalize="off" spellcheck="false" aria-label="管理者用パスワード" placeholder="管理者用パスワード">
      <button type="button" id="perm-adm-go">入る</button>
      <p class="perm-adm-msg" id="perm-adm-msg" role="status"></p>
    </div>
  </div>
  <script>(function(){{var p=document.currentScript.parentNode,done=false;
    function go(){{if(!done){{done=true;p.classList.add('go');cycle()}}}}
    var F={json.dumps(first)},A={json.dumps(all_bg)},MS={ms},n=F.length;
    var k=0,tm=0,busy=false;
    function alive(){{return p.isConnected&&!p.classList.contains('gone')}}
    // 次の背景へ。自動 (manual=false) でも、背景のクリック/タップ (manual=true) でも、同じペイント+引きの動きで切り替わる
    function step(manual){{
      if(busy||A.length<2||!alive())return;
      busy=true;clearTimeout(tm);
      var j=(k+1)%A.length,u=A[j],i=new Image();
      function show(){{
        if(!alive()){{busy=false;return}}
        k=j;
        var d=document.createElement('div');d.className='perm-bg';d.setAttribute('aria-hidden','true');
        d.style.backgroundImage='url("'+u+'")';
        var old=p.querySelectorAll('.perm-bg');p.appendChild(d);
        setTimeout(function(){{for(var q=0;q<old.length;q++)if(old[q].parentNode)old[q].remove()}},650);
        setTimeout(function(){{busy=false}},550);   // ペイント中の連打は受け付けない
        if(!matchMedia('(prefers-reduced-motion: reduce)').matches)tm=setTimeout(auto,MS);   // 次の自動切り替えは、切り替わった時点から数え直す
      }}
      i.onload=show;
      i.onerror=function(){{k=j;busy=false;tm=setTimeout(auto,500)}};   // 読めない画像は飛ばす
      i.src=u;
    }}
    function auto(){{
      if(!alive())return;
      if(document.hidden){{tm=setTimeout(auto,500);return}}
      step(false);
    }}
    function cycle(){{
      if(A.length<2||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
      tm=setTimeout(auto,MS);
    }}
    // 背景をクリック / タップすると、次の背景へ (ボタン・入力欄・リンク・管理者タブの上は除く)
    p.addEventListener('click',function(e){{
      if(!done||A.length<2)return;
      var t=e.target;
      if(t&&t.closest&&t.closest('button,input,a,label,.perm-adm'))return;
      step(true);
    }});
    if(!n){{go();return}}
    F.forEach(function(u){{var i=new Image();i.onload=i.onerror=function(){{if(--n<=0)go()}};i.src=u}});
    setTimeout(go,4000)}})()</script>
</div>"""

# 許可画面 → ロード画面の曲 → (入場) → メイン画面の曲 の流れと、サウンド設定の動き
SOUND_JS = r"""
(() => {
  const root = document.documentElement;
  const unlock = () => {
    root.classList.remove('perm-on');
    if (window.__permResolve) window.__permResolve();
  };
  try {
    const cfg = JSON.parse(document.getElementById('sound-cfg').textContent);
    const perm = document.querySelector('.perm');
    const enter = document.getElementById('enter');
    const toggle = document.getElementById('music-toggle');
    const songBtns = [...document.querySelectorAll('.song[data-kind="op"]')];
    const mainBtns = [...document.querySelectorAll('.song[data-kind="main"]')];
    const pvBtns = [...document.querySelectorAll('.pv')];
    const KEY = 'osaito-op-song', MKEY_SONG = 'osaito-main-song', UKEY = 'osaito-unify';
    // ---- 音量 (サウンド設定のスライダー。端末に覚えておく) ----
    const VKEY_OP = 'osaito-vol-op', VKEY_MAIN = 'osaito-vol-main';
    const clamp01 = (n) => Math.max(0, Math.min(1, n));
    const loadVol = (k, def) => {
      try { const v = parseFloat(localStorage.getItem(k)); if (isFinite(v)) return clamp01(v); } catch (e) { /* 保存できない環境 */ }
      return def;
    };
    let opVol = loadVol(VKEY_OP, cfg.opVolume);
    let mainVol = loadVol(VKEY_MAIN, cfg.mainVolume);

    // iPhone は audio.volume を無視するので、音量の変化は WebAudio で行う。
    // (index.html を file:// で直接開いたときは WebAudio が無音になるので、その場合だけ volume を使う)
    const AC = window.AudioContext || window.webkitAudioContext;
    const useWebAudio = !!AC && location.protocol !== 'file:';
    let ctx = null, musicOn = false, decided = false, serverOk = true;
    let opTrack = null, mainTrack = null, prev = null;
    const previews = new Map();

    function ensureCtx() {
      if (!useWebAudio) return;
      if (!ctx) { try { ctx = new AC(); } catch (e) { ctx = null; } }
      if (ctx && ctx.state === 'suspended') ctx.resume().catch(() => {});
    }

    function makeTrack(src, loop) {
      const el = new Audio();
      el.preload = 'auto';
      el.loop = loop;
      el.crossOrigin = 'anonymous';   // 別サイト(osaito-)の音でも WebAudio で音量を変えられるように
      el.src = src;
      const t = { el, gain: null, level: 0, timer: 0, doneTimer: 0 };
      if (ctx) {
        try {
          const node = ctx.createMediaElementSource(el);
          t.gain = ctx.createGain();
          t.gain.gain.value = 0;
          node.connect(t.gain);
          t.gain.connect(ctx.destination);
        } catch (e) { t.gain = null; }
      }
      if (!t.gain) el.volume = 0;
      return t;
    }

    // 音量を sec 秒かけて to (0〜1) にする。終わったら done を呼ぶ
    function fade(t, to, sec, done) {
      clearInterval(t.timer);
      clearTimeout(t.doneTimer);
      const from = t.level;
      t.level = to;
      if (t.gain) {
        const g = t.gain.gain, now = ctx.currentTime;
        g.cancelScheduledValues(now);
        g.setValueAtTime(g.value, now);
        g.linearRampToValueAtTime(to, now + Math.max(sec, 0.01));
      } else {
        const t0 = performance.now();
        t.timer = setInterval(() => {
          const k = sec <= 0 ? 1 : Math.min(1, (performance.now() - t0) / (sec * 1000));
          t.el.volume = Math.max(0, Math.min(1, from + (to - from) * k));
          if (k >= 1) clearInterval(t.timer);
        }, 40);
      }
      if (done) t.doneTimer = setTimeout(done, sec * 1000);
    }

    function start(t, vol, sec) {
      const p = t.el.play();
      if (p && p.catch) p.catch(() => {});
      fade(t, vol, sec);
    }
    function stop(t, sec) { fade(t, 0, sec, () => t.el.pause()); }

    // iPhone 対策: 「はい」を押した瞬間に一度だけ再生して止めておくと、あとで自動で鳴らせる
    function prime(t) {
      const p = t.el.play();
      if (p && p.then) p.then(() => { t.el.pause(); t.el.currentTime = 0; }).catch(() => {});
    }

    // prime と同じことをして、終わったら解決する Promise を返す版
    function primeP(t) {
      const p = t.el.play();
      if (!p || !p.then) return Promise.resolve();
      return p.then(() => { t.el.pause(); try { t.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ } }).catch(() => {});
    }

    // ---- オープニング曲の選択 (選んだ曲は端末に覚えておく) ----
    const songs = songBtns.filter((b) => !b.disabled).map((b) => ({ id: b.dataset.id, src: b.dataset.src }));
    let chosen = null;
    try { chosen = localStorage.getItem(KEY); } catch (e) { /* 保存できない環境 */ }
    const pick = () => songs.find((s) => s.id === chosen) || songs[0] || null;
    const markSelected = () => {
      const cur = pick();
      songBtns.forEach((b) => b.setAttribute('aria-pressed', String(!!cur && b.dataset.id === cur.id)));
    };
    const say = (btn, text) => {
      const sub = btn.closest('.sub');
      const m = sub ? sub.querySelector('.s-msg') : null;
      if (m) m.textContent = text;
    };

    // ---- メイン画面の曲の選択 / オープニングとの一体化 (どちらも端末に覚えておく) ----
    const mainSongs = mainBtns.filter((b) => !b.disabled).map((b) => ({ id: b.dataset.id, src: b.dataset.src }));
    let mainChosen = null;
    try { mainChosen = localStorage.getItem(MKEY_SONG); } catch (e) { /* 保存できない環境 */ }
    const pickMain = () => mainSongs.find((s) => s.id === mainChosen) || mainSongs[0] || null;
    const markMain = () => {
      const cur = pickMain();
      mainBtns.forEach((b) => b.setAttribute('aria-pressed', String(!!cur && b.dataset.id === cur.id)));
    };
    let unified = false;
    try { unified = localStorage.getItem(UKEY) === 'on'; } catch (e) { /* 保存できない環境 */ }
    const uToggle = document.getElementById('unify-toggle');
    const syncUnify = () => {
      if (!uToggle) return;
      uToggle.setAttribute('aria-pressed', String(unified));
      uToggle.textContent = unified ? 'ON' : 'OFF';
    };
    // 入場後のメイン画面で流れる曲。一体化のときは、オープニング曲がそのまま続く
    const bgm = () => (unified && opTrack) ? opTrack : mainTrack;

    // ---- 特殊モーション: 選ばれている曲に動画が設定されていたら、OP画面の背景で流す ----
    const gate = document.querySelector('.gate');
    const mVid = document.querySelector('.op-motion');
    const mToggle = document.getElementById('motion-toggle');
    const mMsg = document.querySelector('.m-msg');
    const MKEY = 'osaito-op-motion';
    const motions = cfg.motions || {};
    const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
    let motionOn = true;  // 初期はON
    try { if (localStorage.getItem(MKEY) === 'off') motionOn = false; } catch (e) { /* 保存できない環境 */ }

    function syncMotionToggle() {
      if (!mToggle) return;
      mToggle.setAttribute('aria-pressed', String(motionOn));
      mToggle.textContent = motionOn ? 'ON' : 'OFF';
    }

    // ---- 動画と曲を「同時に」頭から始める ----
    // 以前は曲が先に鳴り、動画は読み込みが終わってから始まっていたので、動画のサイズぶんだけ遅れていた。
    // いまは「動画も曲も再生できる状態」になるまで待ち、同じ瞬間に両方を頭から再生する。
    // さらに再生中も 0.4 秒ごとに見張って、曲を基準に動画のずれを直す (読み込みで一瞬止まったときなど)。
    const mOffset = Number(cfg.motionOffset) || 0;
    let syncTimer = 0;
    function stopSync() { clearInterval(syncTimer); syncTimer = 0; }
    function keepSync(t) {
      stopSync();
      if (!t || !mVid) return;
      const check = () => {
        if (mVid.paused || t.el.paused || !isFinite(mVid.duration) || mVid.duration <= 0) return;
        const want = (t.el.currentTime + mOffset) % mVid.duration;
        let diff = mVid.currentTime - want;
        if (diff > mVid.duration / 2) diff -= mVid.duration;   // ループの継ぎ目は近い方で比べる
        if (diff < -mVid.duration / 2) diff += mVid.duration;
        if (Math.abs(diff) > 0.12) { try { mVid.currentTime = want; } catch (e) { /* まだ読み込み中 */ } }
      };
      setTimeout(check, 200);
      syncTimer = setInterval(check, 400);
    }

    const motionSrc = () => {
      const cur = pick();
      return motionOn && !reduceMotion && cur ? (motions[cur.id] || '') : '';
    };

    // 背景動画の読み込みを始めて、「最後まで再生できる」状態 (または時間切れ) で解決する
    function prepareVideo(src) {
      return new Promise((resolve) => {
        if (mVid.dataset.cur === src && mVid.readyState >= 3) { resolve(); return; }
        if (mVid.dataset.cur !== src) { mVid.dataset.cur = src; mVid.preload = 'auto'; mVid.src = src; mVid.load(); }
        let fin = false;
        const done = () => { if (fin) return; fin = true; clearTimeout(soft); resolve(); };
        const soft = setTimeout(done, 9000);  // 重すぎるときは、待たずに先へ進む
        mVid.addEventListener('canplaythrough', done, { once: true });
        mVid.addEventListener('error', done, { once: true });
      });
    }

    // 音の準備ができるのを待つ (t.el が再生できる状態になる / 時間切れ)
    function prepareAudio(t) {
      return new Promise((resolve) => {
        if (!t || t.el.readyState >= 3) { resolve(); return; }
        const done = () => { clearTimeout(soft); resolve(); };
        const soft = setTimeout(done, 9000);
        t.el.addEventListener('canplay', done, { once: true });
        t.el.addEventListener('error', done, { once: true });
      });
    }

    // OP画面を始める。t = 一緒に鳴らす曲 (無ければ動画だけ)。fromStart=false のときは、曲の今の位置に動画を合わせる
    // 動画が設定されていない曲のときは、白背景にして、曲だけを今まで通り鳴らす。
    // 戻り値: 動画が再生できる状態になったら解決する Promise (LOAD_JS が待つ)
    function openOp(t, vol, fadeSec, fromStart, gatePrimed) {
      if (!gate || !mVid) { if (t) start(t, vol, fadeSec); return Promise.resolve(); }
      const src = motionSrc();
      if (!src) {
        stopSync();
        gate.classList.remove('has-motion');  // 白背景に戻る (消えきってから動画を止める)
        setTimeout(() => { if (!gate.classList.contains('has-motion')) mVid.pause(); }, 900);
        if (t) start(t, vol, fadeSec);
        return Promise.resolve();
      }
      return new Promise((resolve) => {
        let began = false;
        const begin = () => {
          if (began) return;
          began = true;
          clearTimeout(cap);
          if (enter && enter.checked) { resolve(); return; }  // もう入場してしまったなら、何もしない
          const keepPos = !fromStart && t && !t.el.paused;
          try { mVid.currentTime = keepPos ? ((t.el.currentTime + mOffset) % (mVid.duration || 1e9)) : 0; } catch (e) { /* まだ読み込み中 */ }
          if (t && fromStart) { try { t.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ } }
          // ↓ この2行を同じ瞬間に実行するのが肝心 (間に待ちを入れない)
          const pv = mVid.play();
          if (t && !keepPos) start(t, vol, fadeSec); else if (t) fade(t, vol, fadeSec);
          gate.classList.add('has-motion');
          keepSync(t);
          if (pv && pv.catch) pv.catch(() => {});
          resolve();
        };
        const cap = setTimeout(begin, 12000);  // 何があっても、これ以上は待たない
        Promise.all([prepareVideo(src), gatePrimed || prepareAudio(t)]).then(begin, begin);
      });
    }

    // 曲を使わず、動画だけ出す/消す (音楽OFFのとき)
    function applyMotion() { return openOp(null, 0, 0, true, null); }

    if (enter) {
      enter.addEventListener('change', () => {
        if (enter.checked) {
          // 入場したら、見えなくなってから動画を止める (電池と通信の節約)
          stopSync();
          setTimeout(() => { if (enter.checked && mVid) mVid.pause(); }, 900);
        } else if (!(musicOn && (opTrack || pick()))) {
          applyMotion();  // 音楽を使わないときは、動画だけ出し直す (曲を鳴らすときは、下の処理が曲と同時に始める)
        }
      });
    }
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && mVid && gate && gate.classList.contains('has-motion') && enter && !enter.checked && mVid.paused) {
        const p = mVid.play(); if (p && p.catch) p.catch(() => {});
      }
    });

    if (mToggle) {
      mToggle.addEventListener('click', () => {
        motionOn = !motionOn;
        let saved = true;
        try { localStorage.setItem(MKEY, motionOn ? 'on' : 'off'); } catch (e) { saved = false; }
        syncMotionToggle();
        if (mMsg) {
          mMsg.textContent = (motionOn
            ? '特殊モーションをONにしました。特殊モーション付きの曲を選んでいると、オープニング画面の背景で動画が流れます。'
            : '特殊モーションをOFFにしました。オープニング画面は白い背景になります。')
            + (saved ? '' : '(この端末では保存できないため、ページを閉じると元に戻ります)');
        }
      });
    }

    function initTracks(withPrime) {
      ensureCtx();
      if (!opTrack) {
        const s = pick();
        if (s) { opTrack = makeTrack(s.src, true); opTrack.id = s.id; }
      }
      const m = pickMain();
      if (!mainTrack && m) {
        mainTrack = makeTrack(m.src, true);
        mainTrack.id = m.id;
        if (withPrime) prime(mainTrack);
      }
    }

    function syncToggle() {
      if (!toggle) return;
      toggle.setAttribute('aria-pressed', String(musicOn));
      toggle.textContent = musicOn ? 'ON' : 'OFF';
    }

    // ---- 最初の許可画面 ----
    function decide(on) {
      if (decided || !serverOk) return;
      decided = true;
      musicOn = on;
      if (on) initTracks(true);
      // 動画付きの曲は、動画も曲も準備ができてから同時に始める (曲だけ先に鳴らさない)。
      // iPhone 対策: 「はい」を押した瞬間に曲を一度だけ再生して止めておく。その完了が「曲の準備OK」の合図にもなる
      const primed = (on && opTrack && motionSrc()) ? primeP(opTrack) : null;
      window.__motionReady = openOp(on ? opTrack : null, opVol, cfg.opFadeIn, true, primed);
      syncToggle();
      perm.classList.add('gone');
      setTimeout(unlock, 520);  // 暗い画面が消えてから、OPアニメと読み込み待ちが始まる
    }

    // ---- 入場: ロード画面の曲を減衰させて、メイン画面の曲に交代 ----
    // 「オープニング画面に戻る」を押したときは逆に、メイン画面の曲を消して、オープニング曲をもう一度流す
    function restartOp() {
      const s = pick();  // サウンド設定で選び直した曲があれば、それを流す
      if (opTrack && (!s || opTrack.id !== s.id)) { opTrack.el.pause(); opTrack = null; }
      if (!opTrack && s) { opTrack = makeTrack(s.src, true); opTrack.id = s.id; }
      if (!opTrack) return;
      try { opTrack.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ }
      openOp(opTrack, opVol, cfg.opFadeIn, true, null);  // 動画付きの曲なら、動画と同時に頭から
    }
    if (enter) {
      enter.addEventListener('change', () => {
        if (!musicOn) return;
        if (enter.checked) {
          // 一体化: 曲はそのまま、音量だけメイン画面用に変える
          if (unified && opTrack) { start(opTrack, mainVol, cfg.mainFadeIn); return; }
          if (opTrack) stop(opTrack, cfg.opFadeOut);
          if (mainTrack) start(mainTrack, mainVol, cfg.mainFadeIn);
        } else {
          stopPreview(false);
          if (unified && opTrack) { openOp(opTrack, opVol, cfg.opFadeIn, false, null); return; }  // 曲は続きのまま、動画を曲の位置に合わせる
          if (mainTrack) {
            fade(mainTrack, 0, cfg.opFadeOut, () => {
              mainTrack.el.pause();
              try { mainTrack.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ }
            });
          }
          restartOp();
        }
      });
    }

    // ---- サウンド設定: 音楽 ON/OFF ----
    if (toggle) {
      toggle.addEventListener('click', () => {
        if (musicOn) {
          musicOn = false;
          stopPreview(false);
          [opTrack, mainTrack].forEach((t) => { if (t) stop(t, 0.6); });
        } else {
          musicOn = true;
          initTracks(false);
          if (enter && enter.checked) { const b = bgm(); if (b) start(b, mainVol, 1.2); }
          else if (opTrack) openOp(opTrack, opVol, cfg.opFadeIn, true, null);
        }
        syncToggle();
      });
    }

    // ---- サウンド設定: 項目タブ (いまは「オープニング画面」だけ。増やしてもそのまま動く) ----
    const subBtns = [...document.querySelectorAll('.subtabs [data-sub]')];
    subBtns.forEach((b) => b.addEventListener('click', () => {
      const scope = b.closest('.panel') || document;  // サウンド設定と画面設定で、項目タブが混ざらないようにする
      scope.querySelectorAll('.subtabs [data-sub]').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
      scope.querySelectorAll('[data-sub-panel]').forEach((p) => { p.hidden = p.dataset.subPanel !== b.dataset.sub; });
    }));

    // ---- サウンド設定: 曲を選ぶ ----
    songBtns.forEach((b) => b.addEventListener('click', () => {
      if (b.disabled) return;
      chosen = b.dataset.id;
      let saved = true;
      try { localStorage.setItem(KEY, chosen); } catch (e) { saved = false; }
      markSelected();
      const title = b.querySelector('.s-title').textContent;
      const mo = motions[b.dataset.id] ? '(特殊モーション付き)' : '';
      say(b, saved
        ? '「' + title + '」を選びました' + mo + '。次にサイトを開いたとき、オープニングで流れます。'
        : '「' + title + '」を選びましたが、この端末では保存できないため、ページを閉じると元に戻ります。');
    }));

    // ---- サウンド設定: メイン画面の曲を選ぶ (いま流れている曲は、すぐ切り替わる) ----
    function swapMain() {
      const m = pickMain();
      if (mainTrack && (!m || mainTrack.id !== m.id)) {
        const old = mainTrack;
        mainTrack = null;
        fade(old, 0, 1.2, () => old.el.pause());
      }
      if (musicOn && !mainTrack && m) { ensureCtx(); mainTrack = makeTrack(m.src, true); mainTrack.id = m.id; }
    }
    mainBtns.forEach((b) => b.addEventListener('click', () => {
      if (b.disabled) return;
      mainChosen = b.dataset.id;
      let saved = true;
      try { localStorage.setItem(MKEY_SONG, mainChosen); } catch (e) { saved = false; }
      markMain();
      swapMain();
      const nowPlaying = musicOn && enter && enter.checked && !unified && !prev;
      if (nowPlaying && mainTrack) start(mainTrack, mainVol, 1.2);
      const title = b.querySelector('.s-title').textContent;
      say(b, '「' + title + '」を選びました。'
        + (unified ? '(いまはオープニングと一体化中なので、一体化をOFFにすると流れます)' : (nowPlaying ? 'メイン画面の曲を切り替えました。' : ''))
        + (saved ? '' : '(この端末では保存できないため、ページを閉じると元に戻ります)'));
    }));

    // ---- サウンド設定: オープニングとの一体化 ----
    if (uToggle) uToggle.addEventListener('click', () => {
      unified = !unified;
      let saved = true;
      try { localStorage.setItem(UKEY, unified ? 'on' : 'off'); } catch (e) { saved = false; }
      syncUnify();
      if (musicOn && enter && enter.checked && !prev) {  // メイン画面で曲が流れていたら、すぐ切り替える
        initTracks(false);
        const mt = mainTrack;
        if (unified && opTrack) {
          if (mt) fade(mt, 0, 1.2, () => mt.el.pause());
          start(opTrack, mainVol, 1.2);
        } else {
          if (opTrack) stop(opTrack, 1.2);
          swapMain();
          if (mainTrack) start(mainTrack, mainVol, 1.2);
        }
      }
      const um = document.querySelector('.u-msg');
      if (um) {
        um.textContent = (unified
          ? '一体化をONにしました。オープニングの曲が、メイン画面でもそのまま流れます。'
          : '一体化をOFFにしました。メイン画面では「メイン画面」で選んだ曲が流れます。')
          + (saved ? '' : '(この端末では保存できないため、ページを閉じると元に戻ります)');
      }
    });

    // ---- サウンド設定: 試し聴き (聴いている間はメイン画面の曲を止める) ----
    function stopPreview(restore) {
      if (!prev) return;
      const { t, btn } = prev;  // (prev.kind: 'op' | 'main')
      prev = null;
      btn.setAttribute('aria-pressed', 'false');
      btn.textContent = '▶';
      fade(t, 0, 0.3, () => { t.el.pause(); try { t.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ } });
      const b = bgm();
      if (restore && musicOn && b && enter && enter.checked) start(b, mainVol, 0.6);
    }
    pvBtns.forEach((btn) => btn.addEventListener('click', () => {
      if (btn.disabled) return;
      if (prev && prev.btn === btn) { stopPreview(true); return; }
      stopPreview(false);
      ensureCtx();
      let t = previews.get(btn.dataset.id);
      if (!t) {
        t = makeTrack(btn.dataset.src, false);
        previews.set(btn.dataset.id, t);
        t.el.addEventListener('ended', () => { if (prev && prev.t === t) stopPreview(true); });
      }
      try { t.el.currentTime = 0; } catch (e) { /* まだ読み込み中 */ }
      const kind = btn.dataset.kind === 'main' ? 'main' : 'op';
      prev = { t, btn, kind };
      btn.setAttribute('aria-pressed', 'true');
      btn.textContent = '■';
      const cur = bgm();
      if (cur) fade(cur, 0, 0.4, () => cur.el.pause());
      start(t, kind === 'main' ? mainVol : opVol, 0.4);
    }));

    // ---- サウンド設定: 音量スライダー (鳴っている曲には、動かしている間すぐ反映する) ----
    const volOp = document.getElementById('vol-op');
    const volMain = document.getElementById('vol-main');
    function bindVol(el, get, set, key, live) {
      if (!el) return;
      const out = el.parentElement.querySelector('output');
      const show = () => { if (out) out.textContent = Math.round(get() * 100) + '%'; };
      el.value = String(Math.round(get() * 100));
      show();
      el.addEventListener('input', () => {
        set(clamp01(Number(el.value) / 100));
        show();
        live();
      });
      el.addEventListener('change', () => {
        try { localStorage.setItem(key, String(get())); } catch (e) { /* 保存できない環境 */ }
      });
    }
    bindVol(volOp, () => opVol, (v) => { opVol = v; }, VKEY_OP, () => {
      // 鳴っているのは、オープニング曲か、試し聴き (入場後のオープニング曲は消えているので触らない)
      if (prev) { if (prev.kind !== 'main') fade(prev.t, opVol, 0.05); }
      else if (opTrack && !opTrack.el.paused && musicOn && !(enter && enter.checked)) fade(opTrack, opVol, 0.05);
    });
    bindVol(volMain, () => mainVol, (v) => { mainVol = v; }, VKEY_MAIN, () => {
      const b = bgm();
      if (prev) { if (prev.kind === 'main') fade(prev.t, mainVol, 0.05); }
      else if (b && !b.el.paused && musicOn && enter && enter.checked) fade(b, mainVol, 0.05);
    });

    // ---- サーバー確認: 読めるか / 閉鎖中か を見て、はい・いいえを押せるか決める ----
    // ・確認中 / 読めない / 閉鎖中 → ボタンは押せない (⛔)。読めるようになったら自動で押せる (5秒ごとに見直す)
    // ・閉鎖中の判定: version.json の "closed": true (build.py の SITE_CLOSED) か、closed.json の "closed": true (開発者機能のボタン)
    // ・入れないあいだは、左端の「管理者」から管理者用パスワード (開発者機能と同じ dev_password.txt) を入れると、音楽なしでそのまま入場できる
    // ・index.html を file:// で直接開いたときは、確認せず押せる
    function gateServer(permEl, yes, no) {
      const h2 = permEl.querySelector('.perm-t'), sub = permEl.querySelector('.perm-s'), st = permEl.querySelector('.perm-st');
      const adm = permEl.querySelector('.perm-adm');
      const orig = { h: h2 ? h2.textContent : '', s: sub ? sub.textContent : '' };
      const SKEY = 'osaito-dev-ok';
      const SC = window.__osSched || { refresh: async () => {}, passed: () => false, active: () => false, justOpened: () => false, screen: () => null, plan: () => null, manualOpened: () => false, resetMemo: () => {} };   // 計画閉鎖の時刻 (SCHED_JS)
      let isAdmin = false;
      let waiting = false;   // 閉鎖中 (または未接続) の表示を、実際に見せたまま待っている間 true
      // 閉鎖解除の予告中か (closed.json の "notice": true)。予告中は「まもなく入場できます」に変わる
      // cancelled: 予告中の画面を見ていた人に、予告の取り消しを伝える状態 (お詫びの文言を出す)
      let notice = false, shownNotice = false, cancelled = false;
      // 計画閉鎖 (予約) だけで閉鎖しているときの文言 (閉鎖中 / 解除の予告 / 延長のお詫び)。ボタンでの閉鎖のときは null で、従来どおり
      let plan = null, firedOpen = false;
      let ra = false, rb = false;   // version.json の closed / closed.json の closed (読んだままの値)
      const memo = {};
      // 文言を差し替える。anim が true のときは、左から右へ流れるように出し直す (入場アニメと同じ動き)
      const put = (el, text, anim) => {
        if (!el || el.textContent === text) return;
        el.textContent = text;
        if (!anim) return;
        try {
          if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
          if (el.animate) {
            if (el.__chg) el.__chg.cancel();
            el.__chg = el.animate(
              [{ opacity: 0, clipPath: 'inset(-30px 100% -30px -30px)' }, { opacity: 1, clipPath: 'inset(-30px -30px -30px -30px)' }],
              { duration: 600, easing: 'cubic-bezier(.22,.8,.3,1)' });
          }
        } catch (e) { /* 動きが付けられない環境では、文言だけ変わる */ }
      };
      const set = (ok, head, subText, note, anim) => {
        serverOk = ok;
        [yes, no].forEach((b) => { if (b) { b.disabled = !ok; b.setAttribute('aria-disabled', String(!ok)); } });
        // 閉鎖中 (head が通常の見出しでない) は「はい/いいえ」を画面から消す。入れるようになったら戻す
        if (ok) permEl.classList.remove('shut');
        else if (head !== orig.h) permEl.classList.add('shut');
        // 入れないとき (確認中・つながらない・閉鎖中) は、同じ文言にそろえる。下の小さな注意書きは出さない
        put(h2, ok ? orig.h : (plan ? plan.h : (notice ? 'まもなく入場できます' : (cancelled ? '申し訳ありません、引き続き閉鎖を続けます' : '現在閉鎖中です'))), anim);
        put(sub, ok ? orig.s : (plan ? plan.s : (notice ? '閉鎖解除までもうしばらくお待ちください'
          : (cancelled ? '諸事情により閉鎖解除の予告を取り消しました。閉鎖解除までしばらくお待ちください。' : '閉鎖解除後、サイトに入れます'))), anim);
        if (st) { st.hidden = true; st.textContent = ''; }
        if (adm && !isAdmin) adm.hidden = ok;   // 左端の「管理者」は、入れないあいだだけ出る
      };
      const devCfg = () => { try { return JSON.parse(document.getElementById('dev-cfg').textContent); } catch (e) { return null; } };
      const sessionAdmin = () => { const c = devCfg(); try { return !!c && sessionStorage.getItem(SKEY) === c.hash; } catch (e) { return false; } };
      // 閉鎖が解除されたとき: 表示ぜんぶを右へ逃がしてから、通常の文言に戻す
      const reopen = () => {
        const calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
        const finish = () => {
          permEl.classList.remove('leaving');
          const gb = permEl.querySelector('.perm-go');
          if (gb) gb.remove();
          [yes, no].forEach((b) => { if (b) b.style.display = ''; });
          if (adm) adm.hidden = true;
          set(true, orig.h, orig.s, '');   // このあと通常の入場アニメが、文言を左から出し直す
          if (yes) yes.focus({ preventScroll: true });
        };
        if (calm || !permEl.classList.contains('go')) { finish(); return; }
        permEl.classList.add('leaving');
        setTimeout(finish, 700);
      };
      // 閉鎖解除を待っていた人: 「開放されました」と「音声選択へ」ボタンを出す。押したら、文言が右へ逃げて、通常の文言 (音声選択) になる
      const offerOpen = () => {
        clearTimeout(timer);
        if (adm) adm.hidden = true;
        if (h2) h2.textContent = 'お待たせいたしました';
        if (sub) sub.textContent = '開放されました';
        const wrap = permEl.querySelector('.perm-btns');
        if (!wrap) { reopen(); return; }
        [yes, no].forEach((b) => { if (b) b.style.display = 'none'; });
        const gb = document.createElement('button');
        gb.type = 'button';
        gb.className = 'pb yes perm-go';
        gb.innerHTML = '<span>音声選択へ</span><small>NEXT</small>';
        gb.addEventListener('click', reopen, { once: true });
        wrap.append(gb);
        gb.focus({ preventScroll: true });
      };
      const admitted = () => {
        isAdmin = true;
        clearTimeout(timer);
        if (adm) adm.hidden = true;
        set(true, orig.h, orig.s, '');
        decide(false);   // 管理者は、音楽なしでそのまま入場する
      };
      // 404 (ファイルなし) は「閉鎖していない」。それ以外で読めないときはエラー扱い
      const readClosed = async (url, ctl, optional) => {
        const r = await fetch(url + '?t=' + Date.now(), { cache: 'no-store', signal: ctl.signal });
        if (optional && r.status === 404) { if (url === 'closed.json') notice = false; return false; }
        if (!r.ok) throw new Error('http ' + r.status);
        const j = await r.json();
        if (url === 'closed.json') notice = !!(j && j.notice);
        return !!(j && j.closed);
      };
      if (location.protocol === 'file:') { if (yes) yes.focus({ preventScroll: true }); return; }
      set(false, orig.h, orig.s, '⛔ サーバーに接続しています…');
      let timer = null;
      const check = async () => {
        clearTimeout(timer);
        if (decided || isAdmin) return;
        try {
          const ctl = new AbortController();
          const to = setTimeout(() => ctl.abort(), 6000);
          let closed, manual = false;
          try {
            const a = await readClosed('version.json', ctl, false);
            const b = await readClosed('closed.json', ctl, true);
            await SC.refresh();   // 計画閉鎖の時刻を過ぎていたら、閉鎖中と同じ扱い
            ra = !!a; rb = !!b;
            manual = ra || (rb && !SC.manualOpened());   // ボタンでの閉鎖は、再開の日時を過ぎていれば終わり
            closed = manual || SC.active();
          } finally { clearTimeout(to); }
          if (closed) {
            if (sessionAdmin()) { admitted(); return; }
            // すでに閉鎖画面を見せているあいだに予告が出た / 取り消されたときだけ、文字を流して差し替える
            let swapAnim;
            plan = SC.plan(memo, ra, rb);
            if (plan) {   // 計画閉鎖 / 再開の日時が決まっている閉鎖: 文言は SCHED_JS が決める
              if (plan.justExtended && window.__osToast) window.__osToast('閉鎖が延長されました', '申し訳ありません、引き続き閉鎖を続けます');
              cancelled = false; shownNotice = false;
              if (!SC.justOpened()) firedOpen = false;
              swapAnim = waiting;
            } else {
              plan = null; SC.resetMemo(memo);
              if (notice) cancelled = false;
              else if (waiting && shownNotice) cancelled = true;   // 予告中だった画面で、予告が取り消された
              swapAnim = waiting && notice !== shownNotice;
              if (swapAnim && shownNotice && !notice && window.__osToast) window.__osToast('閉鎖解除のお知らせを取り消しました', '引き続き閉鎖中です');
              shownNotice = notice;
            }
            set(false, '現在閉鎖中です', '開放後にお越しください', '', swapAnim);
            if (adm) adm.hidden = false;
            waiting = true;
          } else {
            plan = null; SC.resetMemo(memo);
            if (waiting) { waiting = false; offerOpen(); return; }   // 閉鎖解除を待っていた人: ボタンを出す
            if (adm) adm.hidden = true;
            set(true, orig.h, orig.s, '');
            if (yes) yes.focus({ preventScroll: true });
            return;  // 入れるとわかったら、見直しは終わり
          }
        } catch (e) {
          waiting = true;
          set(false, orig.h, orig.s, '⛔ サーバーに接続できないため、いまは選べません。つながり次第、自動で選べるようになります。');
        }
        timer = setTimeout(check, 5000);
      };

      // ---- 左端の「管理者」: パスワード確認 (開発者機能と同じ鍵) ----
      if (adm) {
        const key = adm.querySelector('.perm-adm-k'), box = adm.querySelector('.perm-adm-box');
        const pw = adm.querySelector('#perm-adm-pw'), go = adm.querySelector('#perm-adm-go'), msg = adm.querySelector('#perm-adm-msg');
        key.addEventListener('click', () => {
          box.hidden = !box.hidden;
          key.setAttribute('aria-expanded', String(!box.hidden));
          if (!box.hidden) pw.focus({ preventScroll: true });
        });
        const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
        let busy = false, fails = 0;
        const tryAdmin = async () => {
          if (busy) return;
          const c = devCfg();
          if (!c) { msg.textContent = '管理者用パスワードが設定されていません (dev_password.txt)。'; return; }
          if (!pw.value) { msg.textContent = 'パスワードを入力してください。'; return; }
          if (!(window.crypto && crypto.subtle)) { msg.textContent = 'この環境では使えません (https で開いてください)。'; return; }
          busy = true; go.disabled = true; msg.textContent = '確認しています…';
          try {
            const enc = new TextEncoder();
            const k = await crypto.subtle.importKey('raw', enc.encode(pw.value), 'PBKDF2', false, ['deriveBits']);
            const h = hex(await crypto.subtle.deriveBits(
              { name: 'PBKDF2', salt: enc.encode(c.salt), iterations: c.iter, hash: 'SHA-256' }, k, 256));
            if (h === c.hash) {
              pw.value = ''; msg.textContent = ''; fails = 0;
              try { sessionStorage.setItem(SKEY, c.hash); } catch (e) { /* 保存できない環境 */ }
              admitted();
            } else {
              fails++;
              await new Promise((r) => setTimeout(r, Math.min(3000, 500 * fails)));   // 連打して試せないように、少し待たせる
              msg.textContent = 'パスワードが違います。';
            }
          } catch (e) { msg.textContent = '確認できませんでした。'; }
          busy = false; go.disabled = false;
        };
        go.addEventListener('click', tryAdmin);
        pw.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); tryAdmin(); } });
      }
      // 計画閉鎖の文言は、5秒ごとの確認を待たず、1秒ごとに時刻で切り替える (解除の1分前の「まもなく入場できます」・解除の時刻ちょうど)。ネットワークは使わない
      setInterval(() => {
        if (decided || isAdmin || !waiting || !plan) return;
        if (SC.justOpened() && !firedOpen) { firedOpen = true; check(); }   // 解除の時刻を過ぎた: 閉鎖が終わったか、ほかの理由で続いているかを確かめる
        const np = SC.plan(memo, ra, rb);
        if (!np) return;
        plan = np;
        if (plan.justExtended && window.__osToast) window.__osToast('閉鎖が延長されました', '申し訳ありません、引き続き閉鎖を続けます');
        set(false, '', '', '', true);
      }, 1000);
      window.addEventListener('online', check);
      check();
    }

    // ---- 起動 ----
    syncToggle();
    syncMotionToggle();
    markSelected();
    markMain();
    syncUnify();
    if (!perm) { window.__motionReady = applyMotion(); unlock(); return; }
    const yes = perm.querySelector('[data-perm="yes"]');
    const no = perm.querySelector('[data-perm="no"]');
    if (yes) yes.addEventListener('click', () => decide(true));
    if (no) no.addEventListener('click', () => decide(false));
    gateServer(perm, yes, no);
  } catch (e) {
    unlock();  // 何かあっても、サイトが見られなくなることはないようにする
  }
})();
"""


# ---------- ボタンの透明度 + ホバー演出 (右端から暗くなる・少し大きくなる) + カーソル効果音 ----------
def btn_css() -> str:
    a = min(100, max(0, int(BTN_ALPHA_DEFAULT))) / 100
    alpha_sel = ".list a,.song,.pv,.back,.vback,.subtabs button,.tabs label"   # 透明度スライダーの対象
    fx_sel = ".list a,.song,.pv,.back,.vback"   # 暗くなる・大きくなる演出は「画面の中のボタン」だけ (上のタブなどは対象外)
    return (
        f":root{{--btn-a:{a:g}}}"
        f"{alpha_sel}{{background-color:rgba(20,26,69,var(--btn-a))}}"
        f"{fx_sel}{{"
        # 右端から暗くなる影 (ホーム画面の左端の影と逆向き)。ふだんは幅0で見えない
        "background-image:linear-gradient(to left,rgba(0,0,0,.8),rgba(0,0,0,.4) 55%,rgba(0,0,0,0));"
        "background-repeat:no-repeat;background-position:right center;background-size:0% 100%;"
        "transition:background-size .45s ease,transform .25s ease,border-color .2s,box-shadow .2s}"
        ".sw,.vols{background-color:rgba(20,26,69,var(--btn-a))}"
        # 透明にしても文字が読めるように、うっすら影をつける
        ".list a,.song,.pv,.back,.vback,.subtabs button,.tabs label,.sw,.vols{text-shadow:0 1px 6px rgba(10,14,42,.9)}"
        ".tabs label{border-radius:10px 10px 0 0}"
        "@media (hover:hover){"
        ".list a:hover,.song:not(:disabled):hover,.pv:not(:disabled):hover,.back:hover,.vback:hover{"
        "background-size:100% 100%;transform:scale(1.03);border-color:var(--glow);position:relative;z-index:2}"
        ".tgl:not(:disabled):hover{transform:scale(1.06)}"
        ".tabs label:hover{color:var(--ink)}"
        ".subtabs button:hover{color:var(--ink);border-color:var(--glow)}}"
        ".list a:focus-visible,.song:focus-visible,.pv:focus-visible,.back:focus-visible,.vback:focus-visible{background-size:100% 100%}"
        ".tgl{transition:transform .25s ease,background .2s,border-color .2s}"
        # scale で大きくなっても左右が欠けないように、パネルの左右に余白を足す
        ".panel{padding-left:.7rem;padding-right:.7rem}"
        "@media (prefers-reduced-motion:reduce){"
        f"{fx_sel},.tgl{{transition:none}}"
        ".list a:hover,.song:hover,.pv:hover,.back:hover,.vback:hover,.tgl:hover{transform:none}}"
    )


# 画面設定「ボタン」のスライダー。--btn-a を書き換えて、端末(localStorage)に覚えておく
BTN_ALPHA_JS = r"""
(() => {
  const KEY = 'osaito-btn-alpha', DEF = __DEF__;
  const root = document.documentElement;
  const clamp = (n) => Math.min(100, Math.max(0, Math.round(n)));
  let v = DEF;
  try {
    const s = localStorage.getItem(KEY);
    if (s !== null) { const n = parseFloat(s); if (isFinite(n)) v = clamp(n); }
  } catch (e) { /* 保存できない環境 */ }
  const apply = (n) => root.style.setProperty('--btn-a', String(n / 100));
  apply(v);
  function ui() {
    const r = document.getElementById('btn-alpha');
    if (!r) return;
    const out = document.querySelector('output[for="btn-alpha"]');
    const rst = document.getElementById('btn-alpha-reset');
    const show = () => { r.value = String(v); if (out) out.textContent = v + '%'; };
    show();
    r.addEventListener('input', () => {
      v = clamp(parseFloat(r.value));
      apply(v);
      if (out) out.textContent = v + '%';
      try { localStorage.setItem(KEY, String(v)); } catch (e) { /* 保存できない環境 */ }
    });
    if (rst) rst.addEventListener('click', () => {
      v = DEF; apply(v); show();
      try { localStorage.removeItem(KEY); } catch (e) { /* 保存できない環境 */ }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ui); else ui();
})();
"""

# カーソルがボタンに乗ったときの効果音 (サウンド設定でON/OFF)。マウスのときだけ鳴らす
CURSOR_JS = r"""
(() => {
  let cfg = null;
  try { cfg = JSON.parse(document.getElementById('sound-cfg').textContent); } catch (e) { return; }
  const src = cfg.cursorSrc || '';
  const vol = typeof cfg.cursorVolume === 'number' ? Math.min(1, Math.max(0, cfg.cursorVolume)) : 0.5;
  const KEY = 'osaito-cursor-snd';
  let on = true;
  try { if (localStorage.getItem(KEY) === 'off') on = false; } catch (e) { /* 保存できない環境 */ }
  const tg = document.getElementById('cursor-toggle');
  const sync = () => {
    if (!tg) return;
    tg.setAttribute('aria-pressed', String(on && !!src));
    tg.textContent = (on && src) ? 'ON' : 'OFF';
  };
  sync();
  if (!src) { if (tg) tg.disabled = true; return; }   // cursol.mp3 が無いときは何もしない

  const POOL = 4, pool = [];
  let idx = 0, last = 0;
  for (let i = 0; i < POOL; i++) { const a = new Audio(src); a.preload = 'auto'; a.volume = vol; pool.push(a); }
  function ping() {
    const a = pool[idx++ % POOL];   // 素早く動かしても重なって鳴るように、何個か交代で使う
    try { a.currentTime = 0; const p = a.play(); if (p && p.catch) p.catch(() => {}); } catch (e) { /* 再生できない */ }
  }
  if (tg) tg.addEventListener('click', () => {
    on = !on; sync();
    try { localStorage.setItem(KEY, on ? 'on' : 'off'); } catch (e) { /* 保存できない環境 */ }
    if (on) ping();
  });

  const SEL = '.list a,.song,.pv,.back,.vback,.subtabs button,.tabs label,.tgl';
  const enter = document.getElementById('enter');
  document.addEventListener('pointerover', (e) => {
    if (!on || e.pointerType !== 'mouse') return;
    if (enter && !enter.checked) return;   // 入場前は鳴らさない
    const t = e.target && e.target.closest ? e.target.closest(SEL) : null;
    if (!t || t.disabled) return;
    if (e.relatedTarget && t.contains(e.relatedTarget)) return;   // ボタンの中で動いただけなら鳴らさない
    const now = performance.now();
    if (now - last < 50) return;
    last = now;
    ping();
  }, { passive: true });
})();
"""


def cursor_src() -> str:
    f = SIRYOU_DIR / CURSOR_SOUND
    return f"{SIRYOU_BASE}/{quote(CURSOR_SOUND)}" if CURSOR_SOUND and f.is_file() else ""


def cursor_row_html() -> str:
    miss = ""
    if not cursor_src():
        miss = (f'<p class="s-hint">siryou に {html.escape(CURSOR_SOUND)} を置くと使えるようになります。</p>')
    return (
        '<div class="sw"><span class="sw-t">カーソル効果音</span>'
        '<button type="button" class="tgl" id="cursor-toggle" aria-pressed="false">OFF</button></div>'
        '<p class="s-hint">ボタンにカーソルを合わせたときの音です(マウスのときだけ鳴ります)。</p>' + miss
    )


# ---------- ホームの文章 (home.txt) : Discord と同じ書き方が使える ----------
# home.txt に Discord のメッセージと同じ書き方で書くと、そのまま見た目になる。
#   # 大見出し / ## 中見出し / ### 小見出し / -# 小さい文字
#   **太字** *斜体* _斜体_ __下線__ ~~取り消し線~~ ||ネタバレ|| (組み合わせもOK: ***太字+斜体*** __**下線+太字**__)
#   `コード` / ```コードブロック``` (``` のあとに言語名を書いてもOK。色分けはしない)
#   > 引用 / >>> ここから最後まで全部引用
#   - 箇条書き / * 箇条書き / 1. 番号つき (先頭に半角スペース2つで1段ずつ深くなる)
#   [文字](https://...) / <https://...> / そのまま書いたURLもリンクになる
#   <t:UNIX秒:R> のような時刻表示 (:t :T :d :D :f :F :R。見ている人の時刻で出る)
#   <:名前:数字> / <a:名前:数字> のDiscordカスタム絵文字
#   \ を前につけると記号をそのまま表示 (例: \# あ  \*あ\*)
# ※ @メンション・#チャンネルの自動リンク・コードの色分けは、Discord側の仕組みなので再現できません
# 先頭の段落だけ大きく表示する今までの見た目を保つなら True、Discordと同じ大きさにするなら False
HOME_LEAD_FIRST = True

DMD_CSS = """
.dm{overflow-wrap:anywhere}
.dm p,.dm-t{margin:0}
.dm-gap{height:1em}
.dm-h1,.dm-h2,.dm-h3{font-weight:800;line-height:1.3;margin:.5em 0 .15em}
.dm-h1{font-size:1.75em}.dm-h2{font-size:1.4em}.dm-h3{font-size:1.15em}
.dm-sub{font-size:.8em;color:var(--dim);margin:.1em 0}
.dm-q{margin:.25em 0;padding:.05em 0 .05em .9em;border-left:4px solid rgba(154,163,214,.55)}
.dm-l{margin:.2em 0;padding-left:1.6em}
.dm-l .dm-l{margin:0}
.dm-l li{margin:.05em 0}
.dm-cb{margin:.35em 0;padding:.7em .9em;background:rgba(0,0,0,.5);border:1px solid var(--line);border-radius:8px;
  overflow-x:auto;white-space:pre;font:.9em/1.5 ui-monospace,Consolas,'Courier New',monospace;
  -webkit-user-select:text;user-select:text;pointer-events:auto}
.dm-cb code{font:inherit}
.dm-ic{padding:.1em .35em;background:rgba(0,0,0,.5);border:1px solid var(--line);border-radius:5px;
  font:.9em ui-monospace,Consolas,'Courier New',monospace;-webkit-user-select:text;user-select:text}
.dm a{color:var(--glow);text-decoration:none;pointer-events:auto}
.dm a:hover{text-decoration:underline}
.dm-sp{background:#1b2150;border-radius:4px;cursor:pointer;pointer-events:auto}
.dm-sp:not(.on),.dm-sp:not(.on) *{color:transparent!important;text-shadow:none!important;text-decoration-color:transparent!important}
.dm-sp:not(.on) img{opacity:0}
.dm-sp:not(.on) a{pointer-events:none}
.dm-sp.on{background:rgba(255,255,255,.12)}
.dm-ts{padding:0 .3em;background:rgba(255,255,255,.1);border-radius:4px}
.dm-emoji{width:1.4em;height:1.4em;vertical-align:-.3em;object-fit:contain}
"""

# ネタバレ (||...||) のクリックで表示 / 時刻 (<t:...>) を見ている人の時刻で表示
DMD_JS = r"""
(() => {
  const reveal = (e) => {
    const s = e.target.closest && e.target.closest('.dm-sp');
    if (s && !s.classList.contains('on')) { e.preventDefault(); e.stopPropagation(); s.classList.add('on'); return true; }
    return false;
  };
  document.addEventListener('click', reveal, true);
  document.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && reveal(e)) return;
  }, true);

  const L = 'ja-JP';
  const FMT = {
    t: { hour: '2-digit', minute: '2-digit' },
    T: { hour: '2-digit', minute: '2-digit', second: '2-digit' },
    d: { year: 'numeric', month: '2-digit', day: '2-digit' },
    D: { year: 'numeric', month: 'long', day: 'numeric' },
    f: { year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' },
    F: { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long', hour: '2-digit', minute: '2-digit' },
  };
  const rel = (d) => {
    const sec = Math.round((d.getTime() - Date.now()) / 1000), a = Math.abs(sec);
    const r = new Intl.RelativeTimeFormat(L, { numeric: 'auto' });
    if (a < 60) return r.format(sec, 'second');
    if (a < 3600) return r.format(Math.round(sec / 60), 'minute');
    if (a < 86400) return r.format(Math.round(sec / 3600), 'hour');
    if (a < 2592000) return r.format(Math.round(sec / 86400), 'day');
    if (a < 31536000) return r.format(Math.round(sec / 2592000), 'month');
    return r.format(Math.round(sec / 31536000), 'year');
  };
  const els = [...document.querySelectorAll('.dm-ts')];
  const paint = () => {
    els.forEach((el) => {
      try {
        const d = new Date(parseInt(el.dataset.ts, 10) * 1000), st = el.dataset.st || 'f';
        if (isNaN(d.getTime())) return;
        el.title = d.toLocaleString(L, FMT.F);
        el.textContent = st === 'R' ? rel(d) : d.toLocaleString(L, FMT[st] || FMT.f);
      } catch (e) { /* 表示できない環境 */ }
    });
  };
  if (els.length) { paint(); if (els.some((e) => e.dataset.st === 'R')) setInterval(paint, 30000); }
})();
"""

# --- Discord記法 → HTML (書いた文字は必ずエスケープする。リンクは http(s) だけ) ---
_DM_ESC = re.compile(r"\\([^0-9A-Za-z\s])")
_DM_CODE = re.compile(r"(`+)([\s\S]*?[^`])\1(?!`)")
_DM_SPOILER = re.compile(r"\|\|([\s\S]+?)\|\|")
_DM_BOLD = re.compile(r"\*\*((?:\\[\s\S]|[^\\])+?)\*\*(?!\*)")
_DM_UNDER = re.compile(r"__((?:\\[\s\S]|[^\\])+?)__(?!_)")
_DM_STRIKE = re.compile(r"~~((?:\\[\s\S]|[^\\])+?)~~")
_DM_EM_AST = re.compile(r"\*(?=\S)((?:\*\*|\\[\s\S]|\s+(?:\\[\s\S]|[^\s\*\\]|\*\*)|[^\s\*\\])+?)\*(?!\*)")
_DM_EM_UND = re.compile(r"_((?:__|\\[\s\S]|[^\\_])+?)_\b", re.ASCII)   # Discordと同じく英数字の中の _ は斜体にしない
_DM_LINK = re.compile(r"\[((?:\[[^\]]*\]|[^\[\]])+)\]\(\s*<?(https?://[^\s<>)]+)>?(?:\s+\"([^\"]*)\")?\s*\)")
_DM_AUTO = re.compile(r"<(https?://[^\s<>]+)>")
_DM_URL = re.compile(r"https?://[^\s<>]*[^\s<>.,:;\"'!?)\]}、。」』）]")
_DM_TS = re.compile(r"<t:(-?\d{1,13})(?::([tTdDfFR]))?>")
_DM_EMOJI = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{15,25})>")
_DM_FENCE = re.compile(r"```(?:([A-Za-z0-9_+\-.#]+)\n)?\n*([\s\S]+?)\n*```")
_DM_HEAD = re.compile(r"(#{1,3}) (\S.*)$")
_DM_SUB = re.compile(r"-# (\S.*)$")
_DM_LIST = re.compile(r"( *)([-*]|\d{1,9}\.) +(\S.*)$")


def _dm_link(url: str, inner: str, title: str = "") -> str:
    t = f' title="{html.escape(title, quote=True)}"' if title else ""
    return f'<a href="{html.escape(url, quote=True)}"{t} target="_blank" rel="noopener noreferrer">{inner}</a>'


def _dm_inline(s: str, in_link: bool = False) -> str:
    out, buf, i, n = [], [], 0, len(s)

    def flush():
        if buf:
            out.append(html.escape("".join(buf)))
            buf.clear()

    while i < n:
        c, m, h = s[i], None, None
        if c == "\\":
            m = _DM_ESC.match(s, i)
            if m:
                buf.append(m.group(1))
                i = m.end()
                continue
        elif c == "`":
            m = _DM_CODE.match(s, i)
            if m:
                h = f'<code class="dm-ic">{html.escape(m.group(2))}</code>'
        elif c == "|":
            m = _DM_SPOILER.match(s, i)
            if m:
                h = f'<span class="dm-sp" tabindex="0" role="button" aria-label="ネタバレ (押すと表示)">{_dm_inline(m.group(1), in_link)}</span>'
        elif c == "*":
            m = _DM_BOLD.match(s, i)
            if m:
                h = f"<strong>{_dm_inline(m.group(1), in_link)}</strong>"
            else:
                m = _DM_EM_AST.match(s, i)
                if m:
                    h = f"<em>{_dm_inline(m.group(1), in_link)}</em>"
        elif c == "_":
            m = _DM_UNDER.match(s, i)
            if m:
                h = f"<u>{_dm_inline(m.group(1), in_link)}</u>"
            else:
                m = _DM_EM_UND.match(s, i)
                if m:
                    h = f"<em>{_dm_inline(m.group(1), in_link)}</em>"
        elif c == "~":
            m = _DM_STRIKE.match(s, i)
            if m:
                h = f"<s>{_dm_inline(m.group(1), in_link)}</s>"
        elif c == "[" and not in_link:
            m = _DM_LINK.match(s, i)
            if m:
                h = _dm_link(m.group(2), _dm_inline(m.group(1), True), m.group(3) or "")
        elif c == "<":
            m = _DM_AUTO.match(s, i)
            if m and not in_link:
                h = _dm_link(m.group(1), html.escape(m.group(1)))
            elif not m:
                m = _DM_TS.match(s, i)
                if m:
                    h = (f'<time class="dm-ts" data-ts="{m.group(1)}" data-st="{m.group(2) or "f"}">'
                         f'{html.escape(m.group(0))}</time>')
                else:
                    m = _DM_EMOJI.match(s, i)
                    if m:
                        ext = "gif" if m.group(1) else "png"
                        h = (f'<img class="dm-emoji" alt=":{html.escape(m.group(2))}:" loading="lazy" '
                             f'src="https://cdn.discordapp.com/emojis/{m.group(3)}.{ext}?size=64">')
        elif c == "h" and not in_link:
            m = _DM_URL.match(s, i)
            if m:
                h = _dm_link(m.group(0), html.escape(m.group(0)))
        elif c == "\n":
            flush()
            out.append("<br>")
            i += 1
            continue
        if h is not None:
            flush()
            out.append(h)
            i = m.end()
        else:
            buf.append(c)
            i += 1
    flush()
    return "".join(out)


def _dm_list(items) -> str:
    out, stack = [], []
    for indent, tag, num, text in items:
        while stack and indent < stack[-1][0]:
            out.append(f"</li></{stack.pop()[1]}>")
        if stack and indent == stack[-1][0]:
            out.append("</li>")
        else:
            start = f' start="{num}"' if tag == "ol" and num != 1 else ""
            out.append(f'<{tag} class="dm-l"{start}>')
            stack.append((indent, tag))
        out.append("<li>" + _dm_inline(text))
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return "".join(out)


def _dm_text(src: str, lead: bool = False):
    """コードブロックを含まない文章を HTML にする。 >>> があれば (html, 引用に入る残りの文章) を返す"""
    lines = src.split("\n")
    out, para, i = [], [], 0

    def flush():
        nonlocal lead
        if para:
            tag = '<p class="lead dm-t">' if (lead and not out) else '<div class="dm-t">'
            out.append(tag + _dm_inline("\n".join(para)) + ("</p>" if tag.startswith("<p") else "</div>"))
            para.clear()

    while i < len(lines):
        ln = lines[i]
        m = None
        if ln.strip() == "":
            flush()
            out.append('<div class="dm-gap"></div>')
        elif ln.startswith(">>> "):
            flush()
            return "".join(out), "\n".join([ln[4:]] + lines[i + 1:])
        elif ln.startswith("> "):
            flush()
            inner = []
            while i < len(lines) and lines[i].startswith("> "):
                inner.append(lines[i][2:])
                i += 1
            out.append('<blockquote class="dm-q">' + _dm_text("\n".join(inner))[0] + "</blockquote>")
            continue
        elif (m := _DM_HEAD.match(ln)):
            flush()
            k = len(m.group(1))
            out.append(f'<div class="dm-h{k}" role="heading" aria-level="{k + 1}">{_dm_inline(m.group(2))}</div>')
        elif (m := _DM_SUB.match(ln)):
            flush()
            out.append(f'<div class="dm-sub">{_dm_inline(m.group(1))}</div>')
        elif _DM_LIST.match(ln):
            flush()
            items = []
            while i < len(lines) and (m := _DM_LIST.match(lines[i])):
                mark = m.group(2)
                ordered = mark[0].isdigit()
                items.append((len(m.group(1)), "ol" if ordered else "ul", int(mark[:-1]) if ordered else 1, m.group(3)))
                i += 1
            out.append(_dm_list(items))
            continue
        else:
            para.append(ln.rstrip())
        i += 1
    flush()
    return "".join(out), None


def discord_md(text: str, lead: bool = False) -> str:
    """Discord のメッセージと同じ書き方の文章を HTML にする"""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    parts, pos = [], 0
    for m in _DM_FENCE.finditer(text):
        parts.append(("t", text[pos:m.start()], None))
        parts.append(("c", m.group(0), m))
        pos = m.end()
    parts.append(("t", text[pos:], None))
    out = []
    for idx, (kind, src, m) in enumerate(parts):
        if kind == "c":
            lang = html.escape(m.group(1) or "", quote=True)
            out.append(f'<pre class="dm-cb" data-lang="{lang}"><code>{html.escape(m.group(2))}</code></pre>')
            continue
        # コードブロックの前後の「行末の改行」は空行ではないので取り除く
        if idx > 0 and src.startswith("\n"):
            src = src[1:]
        if idx < len(parts) - 1 and src.endswith("\n"):
            src = src[:-1]
        if src == "":
            continue
        h, rest = _dm_text(src, lead and not out)
        out.append(h)
        if rest is not None:   # >>> : ここから最後まで全部が引用になる
            full = rest + "".join(p[1] for p in parts[idx + 1:])
            out.append('<blockquote class="dm-q">' + discord_md(full) + "</blockquote>")
            break
    return "".join(out)


def home_html() -> str:
    """home.txt を読んで、Discord と同じ書き方で表示する。ファイルが無いときは、いまの文章で作る"""
    if not HOME_FILE.is_file():
        HOME_FILE.write_text(HOME_DEFAULT, encoding="utf-8")
        print("home.txt を新しく作りました (ホーム画面の文章はこのファイルを編集します)")
    text = HOME_FILE.read_text(encoding="utf-8-sig")
    return '<div class="dm">' + discord_md(text, HOME_LEAD_FIRST) + "</div>"


# ---------- 布教部屋 (fukyou.txt) ----------
# 「布教部屋」タブ → 1段目の一覧 (部屋) → 2段目の一覧 (項目) → 詳細ページ (左に画像・下に文字)。
# 内容は全部 fukyou.txt に書く (build.py は触らなくてよい)。書き方は fukyou.txt の先頭の注釈を見る。
# カードにカーソルを合わせると、siryou に置いた画像がじわっと出てくる。
FUKYOU_FILE = BASE / "fukyou.txt"

FUKYOU_DEFAULT = """// ===== 布教部屋の中身はこのファイルだけで編集します (保存すると自動で公開サイトに反映) =====
// ・// で始まる行は画面に出ません (メモ用)。最初の「@部屋」より上の行も出ません
// ・画像は siryou フォルダに置いて、ファイル名だけ書きます (.png .jpg .gif .webp など)
// ・画像と小さい説明は省略OK。説明だけ書きたいときは「名前 | | 説明」のように、画像のところを空けておく
// ・並べ替え・削除は、「@」で始まる行から次の「@」の手前までを、まるごと動かす / 消すだけ
//
// 1段目のタブ  : @部屋 名前 | 画像ファイル名 | 小さい説明
//                その下に書いた文章 = その部屋の紹介文 (省略OK)
// 2段目のタブ  : @項目 名前 | 画像ファイル名 | 小さい説明 | 詳細ページ用の画像 (省略OK。省略すると左の画像を使う)
//                その下に書いた文章 = 詳細ページの文章 (Discordと同じ書き方が使えます)
// 区切りの | は、全角の ｜ でもOK

@部屋 サンプル部屋1 | logo.png | ここに説明を書く
この部屋の紹介文です。**Discordの書き方**が使えます。

@項目 サンプル作品A | logo.png | 小さい説明
# 見出し
詳細ページの文章です。画像は左に、文字はその下に出ます。

- おすすめポイント1
- おすすめポイント2

@項目 サンプル作品B | logo.png |
説明なしの項目です。

@部屋 サンプル部屋2 | logo.png | 2つ目の部屋

@項目 サンプル作品C | logo.png | 小さい説明
ここに文章を書く。
"""

_FK_CACHE = None


def _fk_img(name: str, missing: list):
    """siryou の中の画像ファイル名 → ページから見えるURL。無ければ None (missing に覚えておく)"""
    name = name.strip().replace("\\", "/")
    if not name:
        return None
    p = SIRYOU_DIR / name
    if ".." in name or not p.is_file() or p.suffix.lower() not in IMAGE_EXT:
        if name not in missing:
            missing.append(name)
        return None
    return SIRYOU_BASE + "/" + quote(name)


_FK_POS = re.compile(r"^(\d+(?:\.\d+)?)\s*[%％]\s*[,、]?\s*(\d+(?:\.\d+)?)\s*[%％]$")


def _fk_rooms():
    """fukyou.txt を読んで [{name, desc, img, lines, items:[{name, desc, img, img2, lines}]}] にする"""
    global _FK_CACHE
    if _FK_CACHE is not None:
        return _FK_CACHE
    if not FUKYOU_FILE.is_file():
        FUKYOU_FILE.write_text(FUKYOU_DEFAULT, encoding="utf-8")
        print("fukyou.txt を新しく作りました (布教部屋の中身はこのファイルを編集します)")
    text = FUKYOU_FILE.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    missing, rooms, room, target = [], [], None, None
    head = re.compile(r"^[\s\ufeff\u200b]*[@＠][ \t　]*(部屋|項目)[ \t　]*[:：]?[ \t　]*(.*)$")
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.rstrip()
        if line.lstrip().startswith("//"):
            continue
        m = head.match(line)
        if not m:
            if target is not None:
                target.append(line)
            continue
        f = [x.strip() for x in re.split(r"[|｜]", m.group(2))]
        pos = ""   # 画像の切り抜き位置 「50％ 65％」(左=x軸 右=y軸)。4番目以降のどこに書いてもOK
        for k in range(3, len(f)):
            pm = _FK_POS.match(f[k])
            if pm:
                pos = f"{pm.group(1)}% {pm.group(2)}%"
                del f[k]
                break
        f += ["", "", "", ""]
        name = f[0] or "(名前なし)"
        if m.group(1) == "部屋":
            room = {"name": name, "img": _fk_img(f[1], missing), "desc": f[2], "pos": pos, "lines": [], "items": []}
            rooms.append(room)
            target = room["lines"]
        else:
            if room is None:
                sys.exit(f"fukyou.txt の {n} 行目: 「@項目」の前に「@部屋」がありません。\n"
                         f"  その行: {line.strip()[:60]}\n"
                         "  (「@項目」より上に「@部屋 名前 | 画像 | 説明」の行が必要です。部屋の行を消したり、"
                         "// を付けたりしていないか確認してください。GitHubには送りません)")
            img = _fk_img(f[1], missing)
            item = {"name": name, "img": img, "desc": f[2], "pos": pos, "lines": [],
                    "img2": _fk_img(f[3], missing) or img}
            room["items"].append(item)
            target = item["lines"]
    _FK_CACHE = (rooms, missing)
    return _FK_CACHE


TABS_CSS = """
.tabs{overflow-x:auto;overflow-y:hidden;pointer-events:auto;touch-action:pan-x;-webkit-overflow-scrolling:touch;
  scrollbar-width:thin;scrollbar-color:rgba(125,243,255,.45) transparent}
.tabs::-webkit-scrollbar{display:block;height:6px}
.tabs::-webkit-scrollbar-track{background:transparent}
.tabs::-webkit-scrollbar-thumb{background:rgba(125,243,255,.4);border-radius:3px}
.tabs label{flex:none;white-space:nowrap}
.tabs.dragging{cursor:grabbing;-webkit-user-select:none;user-select:none}
.tabs.dragging label{cursor:grabbing}
"""

# 上段のタブが画面からはみ出したとき: ホイールで横に動く / マウスでつかんで動かす / 選んだタブが見える位置へ
TABS_JS = r"""
(() => {
  const bar = document.querySelector('.tabs');
  if (!bar) return;
  bar.addEventListener('wheel', (e) => {
    if (bar.scrollWidth <= bar.clientWidth) return;
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    if (!d) return;
    e.preventDefault();
    bar.scrollLeft += d;
  }, { passive: false });
  let down = false, moved = false, sx = 0, sl = 0;
  bar.addEventListener('pointerdown', (e) => {
    if (e.pointerType !== 'mouse' || e.button !== 0) return;
    down = true; moved = false; sx = e.clientX; sl = bar.scrollLeft;
  });
  window.addEventListener('pointermove', (e) => {
    if (!down) return;
    const dx = e.clientX - sx;
    if (!moved && Math.abs(dx) > 5) { moved = true; bar.classList.add('dragging'); }
    if (moved) bar.scrollLeft = sl - dx;
  });
  window.addEventListener('pointerup', () => { down = false; bar.classList.remove('dragging'); });
  bar.addEventListener('click', (e) => {   // ドラッグしたあとのクリックで、タブが切り替わらないように
    if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; }
  }, true);
  document.addEventListener('change', (e) => {
    if (!e.target || e.target.name !== 'tab') return;
    const l = bar.querySelector('label[for="' + e.target.id + '"]');
    if (l) l.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior: 'smooth' });
  });
})();
"""

# ---------- ブログタブ (blog.txt) ----------
# 「ブログ」タブには、次を出せる。設定は全部 blog.txt に書く (build.py は触らなくてよい)。
#  ① 他のブログ (note・はてなブログ・WordPress・Zenn など) の記事を、RSS から取り込んで、このサイトの中にコピーして表示する
#     ・build.py を実行したときに取り込む → 公開されるのは「コピーした文字と画像」だけ。見る人のブラウザは、元のブログに一切つながない
#     ・noteのRSSは「記事の冒頭の一部分」しか配信されないので、noteの記事は記事ごとに全文を取り直してコピーする (無料の部分だけ。取れなければ冒頭のみ)
#     ・表示は「年月の部屋 → 記事 → 全文」のツリー。他のブログはRSSに全文が入っていればそのまま全文
#     ・必ず「出典」と元記事へのリンクを付ける。取り込めなかったときは、前回のコピー (blog_feed_cache.json) を使う
#  (以前あった「Xの自分の投稿」の表示はやめました。blog.txt に残っている アカウント: などの行は、無視されます)
BLOG_FILE = BASE / "blog.txt"
BLOG_CACHE_FILE = BASE / "blog_feed_cache.json"   # コピーした記事の控え (自動で作られる。消してもOK)
BLOG_IMG_DIR = BASE / "blog_img"                  # コピーした画像の置き場 (「保存する」を許可したときだけ使う)
# 画像をこのリポジトリにコピーすると、commit のたびにGitHubの容量を使う (あとで消しても履歴には残る)。
# そのため、blog.txt が「画像: 保存する」でも、ここが False の間は「リンク」(元のURLのまま表示) として扱う。
# どうしても保存したいときだけ True にする (その場合は .gitignore の blog_img/ も外す必要がある)。
BLOG_ALLOW_IMAGE_SAVE = False

BLOG_DEFAULT = """// ===== ブログタブの設定はこのファイルだけで編集します (保存すると自動で公開サイトに反映) =====
// ・// で始まる行は無視されます (メモ用)
// ・「項目: 値」の形で書きます。: は全角の ： でもOK

// ---------- ① 他のブログの記事を取り込む (省略OK) ----------
// noteのユーザー名 (https://note.com/ユーザー名 の部分)。複数書いてもOK
// note: ユーザー名
// note以外のブログは、RSS/Atom のURLを書きます (はてなブログ・WordPress・Zenn・Qiita など)
// フィード: https://example.com/feed
// 全体で最新の何件まで載せるか (1〜50)
記事数: 10
// 画像の扱い: リンク (元のURLのまま表示。Gitの容量ゼロ) / なし  ※「保存する」は、GitHubの容量を使うので今は使えません (リンクとして扱います)
画像: リンク

"""

import ipaddress
import urllib.request as _urlreq
import xml.etree.ElementTree as _ET
import datetime as _dt
import time as _time
import email.utils as _eutils
from html.parser import HTMLParser as _HTMLParser
from urllib.parse import urlparse as _urlparse, urljoin as _urljoin

_BLOG_CACHE = None
_BLOG_YES = {"する", "はい", "on", "yes", "true", "1", "オン", "有効", "ON"}
_BLOG_NO = {"しない", "いいえ", "off", "no", "false", "0", "オフ", "無効", "OFF"}
_BLOG_UA = "Mozilla/5.0 (compatible; osaito-site-build/1.0)"


def _blog_cfg() -> dict:
    """blog.txt を読んで設定にする (ファイルが無ければ作る)"""
    global _BLOG_CACHE
    if _BLOG_CACHE is not None:
        return _BLOG_CACHE
    if not BLOG_FILE.is_file():
        BLOG_FILE.write_text(BLOG_DEFAULT, encoding="utf-8")
        print("blog.txt を新しく作りました (ブログタブの設定はこのファイルを編集します)")
    text = BLOG_FILE.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    cfg = {"name": "", "limit": 5, "preload": True, "timeout": 15, "manual": [],
           "feeds": [], "max_posts": 10, "images": "link", "warn": []}
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("#"):
            continue
        if re.search(r"status(?:es)?/\d+", line) or re.fullmatch(r"\d{8,}", line):
            continue   # 昔のXの設定の名残 (無視)
        kv = re.match(r"^([^:：]+?)\s*[:：]\s*(.*)$", line)
        if not kv:
            cfg["warn"].append(f"{n}行目「{line[:20]}」は読めないので無視しました")
            continue
        key, val = kv.group(1).strip(), kv.group(2).strip()
        if key in ("アカウント", "account", "件数", "limit", "先読み", "preload", "待ち時間", "timeout"):
            continue   # 昔のXの設定の名残 (無視)
        elif key in ("note", "ノート", "note.com"):
            u = re.search(r"note\.com/@?([A-Za-z0-9_\-]+)", val)
            h = (u.group(1) if u else val).lstrip("@＠").strip()
            if re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", h):
                cfg["feeds"].append({"url": f"https://note.com/{h}/rss", "label": "note", "handle": h})
            else:
                cfg["warn"].append(f"{n}行目: noteのユーザー名「{val}」が正しくないので無視しました")
        elif key in ("フィード", "feed", "rss", "RSS"):
            if re.match(r"^https?://", val):
                cfg["feeds"].append({"url": val, "label": "", "handle": ""})
            else:
                cfg["warn"].append(f"{n}行目: フィードは https:// から始まるURLで書いてください")
        elif key in ("記事数", "posts"):
            d = re.search(r"\d+", val)
            if d:
                cfg["max_posts"] = max(1, min(50, int(d.group())))
            else:
                cfg["warn"].append(f"{n}行目: 記事数「{val}」は数字ではないので、{cfg['max_posts']}件にしました")
        elif key in ("画像", "images"):
            if val in ("保存する", "保存", "する", "save") or val in _BLOG_YES:
                if BLOG_ALLOW_IMAGE_SAVE:
                    cfg["images"] = "save"
                else:
                    cfg["images"] = "link"
                    cfg["warn"].append(f"{n}行目: 画像「保存する」はGitHubの容量を使うので、「リンク」(元のURLのまま表示) にしました。"
                                       "blog.txt を「画像: リンク」に書き換えると、この表示は出なくなります")
            elif val in ("リンク", "link", "元のまま"):
                cfg["images"] = "link"
            elif val in ("なし", "しない", "none") or val in _BLOG_NO:
                cfg["images"] = "none"
            else:
                cfg["warn"].append(f"{n}行目: 画像「{val}」は「保存する」「リンク」「なし」のどれかで書いてください (「保存する」にしました)")
        else:
            cfg["warn"].append(f"{n}行目: 「{key}」という項目は無いので無視しました")
    _BLOG_CACHE = cfg
    return cfg


# ---------- 取り込み: ネットから取る道具 ----------
def _blog_public_url(u: str) -> bool:
    """http/https で、パソコン内や家庭内のアドレスではないときだけ True (変なURLを取りに行かない)"""
    try:
        p = _urlparse(u)
        h = (p.hostname or "").lower()
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or not h:
        return False
    if h == "localhost" or h.endswith((".local", ".internal", ".lan")):
        return False
    try:
        return ipaddress.ip_address(h).is_global
    except ValueError:
        return True


def _blog_http_get(url: str, limit: int, timeout: int = 15):
    if not _blog_public_url(url):
        raise ValueError("公開されたURLではありません")
    req = _urlreq.Request(url, headers={"User-Agent": _BLOG_UA, "Accept": "*/*"})
    with _urlreq.urlopen(req, timeout=timeout) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"大きすぎます (上限 {limit // 1024}KB)")
    return data, ctype


# ---------- 取り込み: 本文のHTMLを安全な形に直す (許可した タグ だけ残す) ----------
_BP_ALLOWED = {"p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote", "strong", "b",
               "em", "i", "a", "img", "figure", "figcaption", "hr", "pre", "code"}
_BP_SKIP = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "form", "button",
            "video", "audio", "textarea", "select", "head", "title", "canvas", "math"}
_BP_VOID = {"br", "hr", "img"}
_BP_HEAD = {"h1": "h3", "h2": "h3", "h3": "h4", "h4": "h4", "h5": "h4", "h6": "h4"}


class _BpSan(_HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.out, self.stack, self.skip, self.imgs = base, [], [], 0, 0

    def _url(self, v):
        if not v:
            return None
        u = _urljoin(self.base, v.strip())
        return u if _blog_public_url(u) else None

    def handle_starttag(self, tag, attrs):
        if tag in _BP_SKIP:
            self.skip += 1
            return
        if self.skip or tag not in _BP_ALLOWED:
            return
        a = dict(attrs)
        if tag == "img":
            u = self._url(a.get("src") or a.get("data-src"))
            if u and self.imgs < 30:
                self.imgs += 1
                self.out.append(f'<img src="{html.escape(u, quote=True)}" alt="{html.escape(a.get("alt") or "", quote=True)}" '
                                'loading="lazy" referrerpolicy="no-referrer">')
            return
        if tag in _BP_VOID:
            self.out.append(f"<{tag}>")
            return
        t = _BP_HEAD.get(tag, tag)
        if tag == "a":
            u = self._url(a.get("href"))
            if not u:
                return
            self.out.append(f'<a href="{html.escape(u, quote=True)}" target="_blank" rel="noopener noreferrer nofollow">')
        else:
            self.out.append(f"<{t}>")
        self.stack.append(t)

    def handle_endtag(self, tag):
        if tag in _BP_SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in _BP_ALLOWED or tag in _BP_VOID:
            return
        t = _BP_HEAD.get(tag, tag)
        if t in self.stack:
            while self.stack:
                x = self.stack.pop()
                self.out.append(f"</{x}>")
                if x == t:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data))

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def _bp_clean(raw: str, base: str, cap: int = 60000) -> str:
    raw = (raw or "").strip()[:max(200000, cap * 4)]
    if not raw:
        return ""
    if "<" not in raw:                                    # ただの文章 → 段落にする
        paras = [p.strip() for p in re.split(r"\n{2,}", raw) if p.strip()]
        return "".join("<p>" + html.escape(p).replace("\n", "<br>") + "</p>" for p in paras)[:cap]
    p = _BpSan(base)
    try:
        p.feed(raw)
        p.close()
    except Exception:
        return ""
    return p.result()[:cap]


# ---------- 取り込み: RSS / Atom を読む ----------
def _bp_ln(tag) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _bp_date(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    d = None
    try:
        d = _eutils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        pass
    if d is None:
        try:
            d = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=_dt.timezone.utc)
    return d.astimezone(_dt.timezone(_dt.timedelta(hours=9))).isoformat()


def _blog_parse_feed(data: bytes, feed_url: str):
    """RSS 2.0 / RSS 1.0 / Atom → (フィードの名前, [{title, link, date, html, image}])"""
    root = _ET.fromstring(data)
    src = ""
    for ch in root.iter():
        if _bp_ln(ch.tag) in ("channel", "feed"):
            for c in ch:
                if _bp_ln(c.tag) == "title":
                    src = "".join(c.itertext()).strip()
                    break
            break
    items = []
    for e in root.iter():
        if _bp_ln(e.tag) not in ("item", "entry"):
            continue
        kids: dict = {}
        for c in e:
            kids.setdefault(_bp_ln(c.tag), []).append(c)
        text = lambda k: "".join(kids[k][0].itertext()).strip() if kids.get(k) else ""
        title = text("title")
        link = ""
        for c in kids.get("link", []):
            if c.get("href"):                              # Atom
                if c.get("rel", "alternate") == "alternate" or not link:
                    link = c.get("href").strip()
            elif (c.text or "").strip():                   # RSS
                link = c.text.strip()
        link = _urljoin(feed_url, link) if link else ""
        if not link or not _blog_public_url(link):
            continue
        date = _bp_date(text("pubdate") or text("date") or text("published") or text("updated"))
        body = ""
        for k in ("encoded", "content", "description", "summary"):
            for c in kids.get(k, []):
                if len(c) and c.get("type") == "xhtml":    # Atom の xhtml は中の要素を文字にして使う
                    raw = "".join(_ET.tostring(x, encoding="unicode") for x in c)
                else:
                    raw = c.text or ""
                if raw.strip():
                    body = raw
                    break
            if body:
                break
        image = ""
        for c in e:
            ln, tagname = _bp_ln(c.tag), str(c.tag)
            u = ""
            if "mrss" in tagname and ln in ("thumbnail", "content"):
                if ln == "content" and (c.get("medium") not in (None, "image") and not (c.get("type") or "").startswith("image/")):
                    continue
                u = c.get("url") or (c.text or "").strip()
            elif ln == "enclosure" and (c.get("type") or "").startswith("image/"):
                u = c.get("url") or ""
            if u:
                image = _urljoin(link, u.strip())
                break
        body_html = _bp_clean(body, link)
        if not image:
            m = re.search(r'<img src="([^"]+)"', body_html)
            if m:
                image = html.unescape(m.group(1))
        if image and not _blog_public_url(image):
            image = ""
        items.append({"title": title or link, "link": link, "date": date, "html": body_html, "image": image})
    return src, items


# ---------- 取り込み: 画像をこのサイトにコピーする ----------
_BP_EXTS = (".jpg", ".png", ".gif", ".webp", ".avif")
_BP_IMG_MAX = 3 * 1024 * 1024        # 1枚の上限 (大きすぎる画像は載せない)


def _bp_sniff(d: bytes):
    """ファイルの先頭の署名で、本当に画像かを確かめる (サーバーの申告は信じない)。画像でなければ None"""
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if d[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if d[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP":
        return ".webp"
    if d[4:8] == b"ftyp" and d[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


def _blog_img_save(url: str, stats: dict):
    """画像を blog_img に保存して、サイトから見えるパスを返す。取れなければ None"""
    stem = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    for ext in _BP_EXTS:
        if (BLOG_IMG_DIR / (stem + ext)).is_file():
            return "blog_img/" + stem + ext
    try:
        data, _ = _blog_http_get(url, _BP_IMG_MAX)
        ext = _bp_sniff(data)
        if not ext:
            raise ValueError("画像ではない、または対応していない形式です")
        BLOG_IMG_DIR.mkdir(exist_ok=True)
        (BLOG_IMG_DIR / (stem + ext)).write_bytes(data)
        stats["saved"] += 1
        return "blog_img/" + stem + ext
    except Exception as e:
        stats["failed"].append(f"{url[:70]} ({e})")
        return None


_BLOG_POSTS = None
_NOTE_URL = re.compile(r"^https?://note\.com/[^/]+/n/([A-Za-z0-9]+)")
_FULL_CAP = 400000                    # 全文の上限 (これを超える分は切る)


def _blog_note_full(link: str):
    """noteの記事の全文 (HTML) と見出し画像を、noteの記事ページ用のデータから取る。note以外・取れないときは None。
    無料の部分だけが取れる (有料の続きは取れない)。noteの仕様が変わると取れなくなるので、その場合はRSSの冒頭だけで表示する"""
    m = _NOTE_URL.match(link or "")
    if not m:
        return None
    data, _ = _blog_http_get(f"https://note.com/api/v3/notes/{m.group(1)}", 5 * 1024 * 1024, 20)
    d = (json.loads(data.decode("utf-8")) or {}).get("data") or {}
    body = _bp_clean(d.get("body") or "", link, _FULL_CAP)
    if not body:
        return None
    eye = d.get("eyecatch") or ""
    return body, (eye if isinstance(eye, str) and _blog_public_url(eye) else "")


def _blog_posts() -> dict:
    """設定したフィードから記事を取り込む → {posts:[...], notes:[...]}。取れないフィードは前回のコピーで補う"""
    global _BLOG_POSTS
    if _BLOG_POSTS is not None:
        return _BLOG_POSTS
    cfg = _blog_cfg()
    res = {"posts": [], "notes": [], "stats": {"saved": 0, "failed": []}}
    _BLOG_POSTS = res
    if not cfg["feeds"]:
        return res
    urls = {f["url"] for f in cfg["feeds"]}
    old = []
    try:
        old = json.loads(BLOG_CACHE_FILE.read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError, AttributeError):
        pass
    by = {i["link"]: i for i in old if isinstance(i, dict) and i.get("link")}   # 控えには、前に取り込んだ全部を残す
    for f in cfg["feeds"]:
        try:
            data, _ = _blog_http_get(f["url"], 3 * 1024 * 1024)
            src, items = _blog_parse_feed(data, f["url"])
        except Exception as e:
            res["notes"].append(f"{f['url']} を取り込めませんでした ({e}) → 前回のコピーを使います")
            continue
        name = src or (_urlparse(f["url"]).hostname or "")
        if f["label"] == "note":
            name = f"{name} (note)" if name else f"{f.get('handle', '')} (note)"
        got = miss = fails = 0
        for it in items:
            it["feed"], it["source"] = f["url"], name
            prev = by.get(it["link"])
            if prev and prev.get("full"):                      # 全文は前に取ってあるので、取り直さない
                it["html"], it["full"] = prev.get("html", it["html"]), True
                it["image"] = it["image"] or prev.get("image", "")
            elif _NOTE_URL.match(it["link"]) and fails < 3:    # noteの記事は、全文を取り直す (3回続けて失敗したら、この回はあきらめる)
                try:
                    full = _blog_note_full(it["link"])
                    if full:
                        it["html"], it["full"] = full[0], True
                        it["image"] = it["image"] or full[1]
                        got += 1
                    else:
                        miss += 1
                    fails = 0
                except Exception as e:
                    fails += 1
                    miss += 1
                    if fails == 1:
                        res["notes"].append(f"  noteの全文を取れませんでした ({e})")
                _time.sleep(0.6)                               # 相手に負担をかけないよう、少し間をあける
            by[it["link"]] = it
        res["notes"].append(f"{name or f['url']}: {len(items)}件取り込みました"
                            + (f" (全文 {got}件" + (f" / 冒頭のみ {miss}件" if miss else "") + ")" if got or miss else ""))
    key = lambda i: i.get("date") or ""
    allp = sorted((i for i in by.values() if i.get("feed") in urls), key=key, reverse=True)   # 表示するのは、いま設定しているフィードの分だけ
    try:                                                  # 控えを更新 (中身が変わったときだけ書く)。URLの打ち間違いで控えが消えないよう、全部残す
        keep = sorted(by.values(), key=key, reverse=True)[:300]
        txt = json.dumps({"items": keep}, ensure_ascii=False, indent=1, sort_keys=True)
        if not BLOG_CACHE_FILE.is_file() or BLOG_CACHE_FILE.read_text(encoding="utf-8") != txt:
            BLOG_CACHE_FILE.write_text(txt, encoding="utf-8")
    except OSError:
        pass
    res["posts"] = allp[:cfg["max_posts"]]
    return res


def _bp_render(post: dict, mode: str, used: set, stats: dict) -> str:
    def local(u: str):
        if mode == "none":
            return None
        if mode == "link":
            return u
        p = _blog_img_save(u, stats)
        if p:
            used.add(p.split("/", 1)[1])
        return p

    eye = post.get("image") or ""
    skip_first = [eye]

    def img(m):
        u = html.unescape(m.group(1))
        if skip_first[0] and u == skip_first[0]:          # 見出し画像と同じ画像は、本文では出さない
            skip_first[0] = ""
            return ""
        p = local(u)
        return (f'<img src="{html.escape(p, quote=True)}" alt="{m.group(2)}" loading="lazy" '
                'decoding="async" referrerpolicy="no-referrer">') if p else ""

    body = re.sub(r'<img src="([^"]*)" alt="([^"]*)"[^>]*>', img, post.get("html") or "")
    th = local(eye) if eye else None
    d = (post.get("date") or "")[:10].replace("-", "/")
    source = html.escape(post.get("source") or "")
    title = html.escape(post.get("title") or "")
    link = html.escape(post.get("link") or "", quote=True)
    thumb = (f'<img class="bp-th" src="{html.escape(th, quote=True)}" alt="" loading="lazy" '
             'decoding="async" referrerpolicy="no-referrer">') if th else ""
    meta = " ・ ".join(x for x in (d, source) if x)
    return (f'<details class="bp"><summary>{thumb}<span class="bp-main"><span class="bp-title">{title}</span>'
            f'<span class="bp-meta">{meta}</span></span></summary><div class="bp-body">{body}'
            f'<p class="bp-src">出典: {source or "元のブログ"}「{title}」 '
            f'<a href="{link}" target="_blank" rel="noopener noreferrer nofollow">元の記事を読む →</a></p></div></details>')


def blog_posts_html() -> str:
    cfg = _blog_cfg()
    if not cfg["feeds"]:
        return ""
    res = _blog_posts()
    used: set = set()
    rooms: dict = {}                                    # 年月 → 記事 (新しい順のまま)
    for p in res["posts"]:
        d = (p.get("date") or "")[:7]
        rooms.setdefault(d if re.fullmatch(r"\d{4}-\d{2}", d) else "", []).append(p)
    cards = ""
    for ri, (ym, ps) in enumerate(rooms.items()):
        label = f"{ym[:4]}年{int(ym[5:])}月" if ym else "日付なし"
        inner = "".join(_bp_render(p, cfg["images"], used, res["stats"]) for p in ps)
        cards += (f'<details class="bp-room"{" open" if ri == 0 else ""}><summary class="bp-room-h">'
                  f'<span class="bp-room-t">{label}</span><span class="bp-room-n">{len(ps)}件</span></summary>'
                  f'<div class="bp-room-b">{inner}</div></details>')
    if cfg["images"] == "save" and BLOG_IMG_DIR.is_dir():  # 使わなくなった画像を片づける (容量を増やさない)
        for f in BLOG_IMG_DIR.iterdir():
            if f.is_file() and f.name not in used:
                try:
                    f.unlink()
                except OSError:
                    pass
    if not cards:
        cards = ('<p class="blog-note">記事をまだ取り込めていません。blog.txt の note / フィード の書き方を確認して、'
                 'もう一度 python build.py を実行してください。</p>')
    return f'<div class="bp-list" id="blog-posts">{cards}</div>'


def report_blog() -> None:
    c = _blog_cfg()
    if not c["feeds"]:
        print("ブログ: まだ記事の取り込み先がありません。blog.txt に「note: ユーザー名」か「フィード: URL」を書くと出ます (今は「準備中」の表示)")
    if c["feeds"]:
        res = _blog_posts()                                # build_page() で取り込み済み (ここでは結果を表示するだけ)
        s = res["stats"]
        print(f"ブログ(記事): {len(c['feeds'])}か所のフィードから {len(res['posts'])}件を表示 / 画像: {c['images']}"
              + (f" (保存 {s['saved']}枚)" if c["images"] == "save" else ""))
        for n in res["notes"]:
            print(f"  ・{n}")
        for f in s["failed"][:5]:
            print(f"  ⚠ 画像を取れませんでした: {f}")
    for w in c["warn"]:
        print(f"  ⚠ blog.txt の{w}")


BLOG_CSS = """
.panel.p-blog{display:block;position:fixed;left:-9999px;top:0;width:var(--blog-w,520px);flex:none;overflow:visible;visibility:hidden;pointer-events:none}
#t-blog:checked ~ main .p-blog{position:static;left:auto;top:auto;width:auto;flex:1;overflow-y:auto;visibility:visible;pointer-events:auto}
#t-blog:checked ~ main label[for=t-blog]{color:var(--ink);border-bottom-color:var(--glow)}
.blog-note{color:var(--dim);font-size:.85rem;text-align:center;margin:.2rem 0 1rem}
.bp-list{max-width:720px;margin:0 auto}
details.bp-room{margin:0 0 1rem}
details.bp-room>summary{display:flex;justify-content:space-between;align-items:baseline;gap:.8rem;padding:.55rem .9rem;cursor:pointer;list-style:none;
  border-left:3px solid var(--glow);background:var(--bg2);border-radius:0 10px 10px 0}
details.bp-room>summary::-webkit-details-marker{display:none}
.bp-room-t{font-weight:700;font-size:1.05rem}
.bp-room-n{color:var(--dim);font-size:.8rem}
.bp-room-b{margin:.7rem 0 0 .6rem;padding-left:.8rem;border-left:1px dashed var(--line)}
details.bp{border:1px solid var(--line);border-radius:14px;background:var(--bg2);margin:0 0 .8rem;overflow:hidden}
details.bp>summary{display:flex;gap:.8rem;align-items:center;padding:.7rem .8rem;cursor:pointer;list-style:none}
details.bp>summary::-webkit-details-marker{display:none}
details.bp[open]>summary{border-bottom:1px solid var(--line)}
.bp-th{width:96px;height:64px;object-fit:cover;border-radius:8px;flex:none;background:#1b2358}
.bp-main{min-width:0;display:flex;flex-direction:column;gap:.15rem}
.bp-title{font-weight:700;line-height:1.4;overflow-wrap:anywhere}
.bp-meta{color:var(--dim);font-size:.8rem}
.bp-body{padding:.4rem 1rem 1rem;overflow-wrap:anywhere;-webkit-user-select:auto;user-select:auto}
.bp-body img{max-width:100%;height:auto;border-radius:8px;display:block;margin:.6rem 0}
.bp-body a{color:var(--glow)}
.bp-body blockquote{margin:.8rem 0;padding:.1rem .9rem;border-left:3px solid var(--line);color:var(--dim)}
.bp-body pre{overflow-x:auto}
.bp-src{color:var(--dim);font-size:.85rem;margin-top:1rem}
"""

def blog_html() -> str:
    c = _blog_cfg()
    if c["feeds"]:
        return blog_posts_html()
    return '<p class="blog-note">ブログは準備中です</p>'


FUKYOU_CSS = """
#t-fukyou:checked ~ main label[for=t-fukyou]{color:var(--ink);border-bottom-color:var(--glow)}
#t-fukyou:checked ~ main .p-fukyou{display:block}
.fk-view[hidden]{display:none!important}
.fk-view:not([hidden]){animation:fk-in .35s ease}
@keyframes fk-in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.fk-view .vbar{margin-bottom:1rem}
.fk-intro{margin:0 0 1rem;color:var(--dim)}
.fk-card{position:relative;overflow:hidden;isolation:isolate;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
.fk-card .name,.fk-card .desc{position:relative;z-index:1}
.fk-card.has-img::before{content:'';position:absolute;inset:0;z-index:0;opacity:0;transition:opacity 1.1s ease;
  background:linear-gradient(to right,rgba(10,14,42,.9) 0%,rgba(10,14,42,.4) 55%,rgba(10,14,42,.05) 100%),
    var(--img) var(--pos,center)/cover no-repeat}
.fk-card.has-img:focus-visible::before,.fk-card.has-img:active::before{opacity:1}
@media (hover:hover){.fk-card.has-img:hover::before{opacity:1}}
.fk-detail{display:flex;flex-direction:column;align-items:flex-start;justify-content:center;gap:1.1rem;
  min-height:calc(100vh - 14rem);min-height:calc(100dvh - 14rem)}
.fk-img{display:block;width:auto;height:auto;max-width:min(100%,420px);max-height:50vh;border-radius:14px;
  border:1px solid var(--line);box-shadow:0 8px 28px rgba(0,0,0,.45)}
.fk-body{width:100%;max-width:100%}
@media (prefers-reduced-motion:reduce){.fk-view:not([hidden]){animation:none}.fk-card.has-img::before{transition:none}}
"""

FUKYOU_JS = r"""
(() => {
  const sec = document.querySelector('.p-fukyou');
  if (!sec) return;
  const show = (id) => {
    const v = document.getElementById(id);
    if (!v) return;
    sec.querySelectorAll('.fk-view').forEach((x) => { x.hidden = (x !== v); });
    sec.scrollTop = 0;
  };
  // スマホで長押ししたときの「新しいタブで開く…」のメニューを出さない (布教部屋の中だけ)
  sec.addEventListener('contextmenu', (e) => {
    if (e.target && e.target.closest && e.target.closest('a, button, .fk-card')) e.preventDefault();
  });
  // カード・戻るボタンの data-go に書いた id の画面へ切り替える
  document.addEventListener('click', (e) => {
    const t = e.target.closest ? e.target : e.target.parentElement;
    const b = t && t.closest('.p-fukyou [data-go]');
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();   // 「戻る」を、お遊びコーナーの戻る処理に渡さない
    show(b.dataset.go);
  }, true);
})();
"""


def _fk_card(go: str, name: str, desc: str, img, pos: str = "") -> str:
    p = f";--pos:{html.escape(pos, quote=True)}" if (img and pos) else ""
    st = f' style="--img:url({html.escape(img, quote=True)}){p}"' if img else ""
    cls = "fk-card has-img" if img else "fk-card"
    d = f'<span class="desc">{html.escape(desc)}</span>' if desc else ""
    return (f'<li><a href="#" class="{cls}" data-go="{go}" draggable="false"{st}>'
            f'<span class="name">{html.escape(name)}</span>{d}</a></li>')


def _fk_bar(go: str, title: str) -> str:
    return (f'<div class="vbar"><button type="button" class="vback fk-back" data-go="{go}">← 戻る</button>'
            f'<span class="vtitle">{html.escape(title)}</span></div>')


# 布教部屋の一番上(部屋の一覧)に出す一言。変えたいときは、この1行の " " の中を書き換える
FK_HINT = "ボタンを長押ししてみてください(しょぼい機能が見れます（笑）)"


def fukyou_html() -> str:
    rooms, _ = _fk_rooms()
    if not rooms:
        return ('<div class="fk-view" id="fk-root"><ul class="list"><li class="empty">'
                'fukyou.txt に「@部屋 名前 | 画像 | 説明」を書くと、ここに表示されます。</li></ul></div>')
    views = ['<div class="fk-view" id="fk-root">'
             + (f'<p class="fk-intro">{html.escape(FK_HINT)}</p>' if FK_HINT else "") + '<ul class="list">'
             + "".join(_fk_card(f"fk-r{ri}", r["name"], r["desc"], r["img"], r["pos"]) for ri, r in enumerate(rooms))
             + "</ul></div>"]
    for ri, r in enumerate(rooms):
        intro = "\n".join(r["lines"]).strip()
        body = f'<div class="dm fk-intro">{discord_md(intro)}</div>' if intro else ""
        if r["items"]:
            lst = ('<ul class="list">' + "".join(
                _fk_card(f"fk-i{ri}-{ii}", it["name"], it["desc"], it["img"], it["pos"])
                for ii, it in enumerate(r["items"])) + "</ul>")
        else:
            lst = '<ul class="list"><li class="empty">まだ項目がありません。</li></ul>'
        views.append(f'<div class="fk-view" id="fk-r{ri}" hidden>{_fk_bar("fk-root", r["name"])}{body}{lst}</div>')
        for ii, it in enumerate(r["items"]):
            fig = (f'<img class="fk-img" src="{html.escape(it["img2"], quote=True)}" '
                   f'alt="{html.escape(it["name"], quote=True)}" loading="lazy">') if it["img2"] else ""
            text = "\n".join(it["lines"]).strip()
            views.append(
                f'<div class="fk-view" id="fk-i{ri}-{ii}" hidden>{_fk_bar(f"fk-r{ri}", r["name"] + " › " + it["name"])}'
                f'<div class="fk-detail">{fig}<div class="dm fk-body">'
                f'<div class="dm-h2" role="heading" aria-level="2">{html.escape(it["name"])}</div>'
                f'{discord_md(text) if text else ""}</div></div></div>')
    return "\n    ".join(views)


def report_fukyou() -> None:
    rooms, missing = _fk_rooms()
    n = sum(len(r["items"]) for r in rooms)
    print(f"布教部屋: {len(rooms)}部屋 / {n}項目 ({FUKYOU_FILE.name} から読み込みました)")
    for r in rooms:
        if not r["items"]:
            print(f"  ⚠ 「{r['name']}」に @項目 がありません")
    for name in missing:
        print(f"  ⚠ 画像 {name} が siryou に無い (または画像ではない) ので、その画像は出ません")


# ---------- 合計閲覧者数 (ホーム画面) ----------
VISITS_CSS = """
.visits{margin:1.1rem 0 0;color:var(--dim);font-size:.95rem;text-shadow:0 1px 6px rgba(10,14,42,.95)}
.visits[hidden]{display:none}
.visits b{color:var(--ink);font-size:1.15rem;font-variant-numeric:tabular-nums;margin:0 .15rem}
"""

# 1つのブラウザにつき1回だけ数える (開くたびには増えない)。数えたあとは、数字を見るだけ
VISITS_JS = r"""
(() => {
  let cfg = null;
  try { cfg = JSON.parse(document.getElementById('visits-cfg').textContent); } catch (e) { return; }
  const box = document.getElementById('visits'), num = document.getElementById('visits-n');
  if (!cfg || !cfg.enabled || !box || !num) return;
  const KEY = 'osaito-counted';
  let counted = false;
  try { counted = localStorage.getItem(KEY) === '1'; } catch (e) { /* 保存できない環境 */ }
  const fill = (u) => String(u).replace('{ns}', encodeURIComponent(cfg.namespace)).replace('{key}', encodeURIComponent(cfg.key));
  fetch(fill(counted ? cfg.get_url : cfg.hit_url), { cache: 'no-store' })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((j) => {
      const v = typeof j.value === 'number' ? j.value : j.count;
      if (typeof v !== 'number') throw new Error('bad');
      num.textContent = v.toLocaleString('ja-JP');
      box.hidden = false;
      if (!counted) { try { localStorage.setItem(KEY, '1'); } catch (e) { /* 保存できない環境 */ } }
    })
    .catch(() => { num.textContent = '—'; box.hidden = false; });   // 数えられなかったときも、サイトは普通に使える
})();
"""


def visits_html() -> str:
    if not VISITOR_COUNTER.get("enabled"):
        return ""
    return '<p class="visits" id="visits" hidden>合計閲覧者数 <b id="visits-n">…</b> 人</p>'


def visits_tag() -> str:
    if not VISITOR_COUNTER.get("enabled"):
        return ""
    cfg = {k: VISITOR_COUNTER.get(k) for k in ("enabled", "namespace", "key", "hit_url", "get_url")}
    j = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/json" id="visits-cfg">{j}</script>\n<script>{VISITS_JS}</script>'


# ---------- 開発者機能 (パスワード付き・タブはいちばん右に固定) ----------
# パスワードは dev_password.txt の1行目に書く (GitHubには上げない)。ページには「鍵」の情報 (PBKDF2のハッシュ) だけが入る。
# ※ これは「入口の鍵」です。画面の中身はHTMLに入っているので、ページのソースを見られたら見えてしまいます。
#    本当に秘密にしたい情報 (APIキー・個人情報など) は、このサイトには置かないでください。
DEV_ITER = 200000
DEV_SALT = "osaito-dev-v1"


def dev_cfg():
    try:
        pw = DEV_PASSWORD_FILE.read_text(encoding="utf-8-sig").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    if not pw:
        return None
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), DEV_SALT.encode("utf-8"), DEV_ITER, dklen=32).hex()
    return {"salt": DEV_SALT, "iter": DEV_ITER, "hash": h}


DEV_CSS = """
input{-webkit-user-select:text;user-select:text}
main input[type=password],main input[type=number]{pointer-events:auto}
.sc-row{flex-wrap:wrap;gap:.3rem .4rem;max-width:34rem}
.sc-in{flex:none;width:3.6rem;padding:.5rem .3rem;text-align:center}
.sc-in.sc-y{width:4.8rem}
.sc-u{color:var(--dim);font-size:.9rem}
.sc-cap{margin:.7rem 0 0}
.sc-pv{margin:.1rem 0 .2rem;min-height:1.2em;color:var(--glow)}
.sc-row .dev-pw{max-width:28rem}
#t-dev:checked ~ main label[for=t-dev]{color:var(--ink);border-bottom-color:var(--glow)}
#t-dev:checked ~ main .p-dev{display:block}
.tabs .t-dev{margin-left:auto;flex:none}
.dev-lock[hidden],.dev-body[hidden]{display:none!important}
.dev-row{display:flex;gap:.6rem;align-items:center;max-width:28rem;margin:.4rem 0}
.dev-pw{flex:1;min-width:0;font:inherit;font-size:1rem;padding:.6rem .9rem;color:var(--ink);
  border:1px solid var(--line);border-radius:12px;background:rgba(10,14,42,.85)}
.dev-pw:focus{outline:2px solid var(--gold);outline-offset:2px}
.dev-code{font-family:ui-monospace,Consolas,monospace;color:var(--glow);font-size:.9rem}
.dev-body h2{margin:.2rem 0 .8rem;font-size:1.05rem}
.rp{border:1px solid var(--line);border-radius:14px;background:rgba(20,26,69,.82);padding:.8rem 1rem;margin:.8rem 0;
  -webkit-user-select:text;user-select:text;overflow-wrap:anywhere}
.rp h3{margin:0 0 .4rem;font-size:1rem}
.rp h3 a{color:var(--glow)}
.rp h4{margin:.8rem 0 .2rem;font-size:.9rem;color:var(--dim)}
.rp p{margin:.15rem 0}
.rp ul{margin:.2rem 0 .4rem;padding-left:1.2rem}
.rp li{font-size:.9rem}
.rp-bar{height:8px;border-radius:99px;background:var(--line);overflow:hidden;margin:.4rem 0}
.rp-bar i{display:block;height:100%;background:var(--glow)}
.rp-bar.warn i{background:var(--gold)}
.rp-bar.bad i{background:#ff7a7a}
.rp-is{margin:.5rem 0;padding:.5rem .7rem;border-radius:10px;border-left:4px solid var(--gold);background:rgba(255,226,122,.07)}
.rp-is.bad{border-left-color:#ff7a7a;background:rgba(255,122,122,.09)}
.rp-is.ok{border-left-color:var(--glow);background:rgba(125,243,255,.06)}
.rp-is b{display:block}
.rp-is span{display:block;color:var(--dim);font-size:.85rem;margin-top:.15rem}
.rp-note{color:var(--dim);font-size:.8rem}
.rp-ta{display:block;width:100%;min-height:15rem;box-sizing:border-box;font:inherit;font-size:.85rem;line-height:1.6;padding:.6rem .8rem;
  color:var(--ink);border:1px solid var(--line);border-radius:12px;background:rgba(10,14,42,.85);resize:vertical;
  -webkit-user-select:text;user-select:text}
.rp-ta:focus{outline:2px solid var(--gold);outline-offset:2px}
"""

DEV_JS = r"""
(() => {
  const lock = document.getElementById('dev-lock'), body = document.getElementById('dev-body');
  if (!lock || !body) return;
  const meta = document.querySelector('meta[name="build-id"]');
  const bid = document.getElementById('dev-build');
  if (bid && meta) bid.textContent = meta.content;

  const cfgEl = document.getElementById('dev-cfg');
  let cfg = null;
  try { cfg = JSON.parse(cfgEl.textContent); } catch (e) { /* パスワード未設定 */ }
  const pw = document.getElementById('dev-pw'), go = document.getElementById('dev-go');
  const msg = document.getElementById('dev-msg'), msg2 = document.getElementById('dev-msg2');
  if (!cfg || !pw || !go) return;   // 未設定のときは、ずっとロックのまま
  const SKEY = 'osaito-dev-ok';
  const open = (on) => { lock.hidden = on; body.hidden = !on; if (on && window.__devOpened) window.__devOpened(); };

  // このタブを開いている間だけ、開いたままにする (パスワードを変えたら、またロックされる)
  try { if (sessionStorage.getItem(SKEY) === cfg.hash) open(true); } catch (e) { /* 保存できない環境 */ }

  const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
  async function derive(p) {
    const enc = new TextEncoder();
    const k = await crypto.subtle.importKey('raw', enc.encode(p), 'PBKDF2', false, ['deriveBits']);
    return hex(await crypto.subtle.deriveBits(
      { name: 'PBKDF2', salt: enc.encode(cfg.salt), iterations: cfg.iter, hash: 'SHA-256' }, k, 256));
  }
  let busy = false, fails = 0;
  async function tryIn() {
    if (busy) return;
    if (!pw.value) { msg.textContent = 'パスワードを入力してください。'; return; }
    if (!(window.crypto && crypto.subtle)) { msg.textContent = 'この環境では使えません (https で開いてください)。'; return; }
    busy = true; msg.textContent = '確認しています…';
    try {
      const h = await derive(pw.value);
      if (h === cfg.hash) {
        pw.value = ''; msg.textContent = ''; fails = 0;
        try { sessionStorage.setItem(SKEY, cfg.hash); } catch (e) { /* 保存できない環境 */ }
        open(true);
      } else {
        fails++;
        await new Promise((r) => setTimeout(r, Math.min(3000, 500 * fails)));   // 連打して試せないように、少し待たせる
        msg.textContent = 'パスワードが違います。';
      }
    } catch (e) { msg.textContent = '確認できませんでした。'; }
    busy = false;
  }
  go.addEventListener('click', tryIn);
  pw.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); tryIn(); } });

  const on = (id, fn) => { const el = document.getElementById(id); if (el) el.addEventListener('click', fn); };
  on('dev-relock', () => { try { sessionStorage.removeItem(SKEY); } catch (e) { /* ok */ } if (msg2) msg2.textContent = ''; open(false); });
  on('dev-recount', () => {
    try { localStorage.removeItem('osaito-counted'); } catch (e) { /* ok */ }
    if (msg2) msg2.textContent = '「カウント済み」を解除しました。ページを読み込み直すと、もう一度数えられます。';
  });

  // ---------- リポジトリの容量と中身 (GitHub の公開情報を読むだけ。何も書き換えません) ----------
  const infoEl = document.getElementById('dev-info');
  let info = null;
  try { info = JSON.parse(infoEl.textContent); } catch (e) { /* なし */ }
  const repoOut = document.getElementById('dev-repo-out');
  const MB = 1048576, GB = 1073741824;
  // ↓ 「軽くし忘れかも」の目安 (shrink.py の基準に合わせた、サイズだけでの判定)
  const T = { video: 10 * MB, audio: 6 * MB, image: 2 * MB, anim: 1.5 * MB, other: 300 * 1024, warnFile: 50 * MB, maxFile: 95 * MB,
              history: 20 * MB, historyRatio: 1.3, limit: GB, limitWarn: 0.8 };
  const fmt = (n) => n >= GB ? (n / GB).toFixed(2) + ' GB' : n >= MB ? (n / MB).toFixed(1) + ' MB' : n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' B';
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  async function ghGet(path) {
    const r = await fetch('https://api.github.com' + path, { headers: { Accept: 'application/vnd.github+json' }, cache: 'no-store' });
    if (r.status === 403 || r.status === 429) {
      const t = r.headers.get('x-ratelimit-reset');
      throw new Error('GitHubの問い合わせ回数の上限です (' + (t ? new Date(+t * 1000).toLocaleTimeString() + ' ごろ' : 'しばらくして') + 'もう一度)');
    }
    if (r.status === 404) throw new Error('リポジトリが見つかりません (非公開かもしれません)');
    if (!r.ok) throw new Error('GitHubから取れませんでした (' + r.status + ')');
    return r.json();
  }

  // ページの中で「siryou のどのファイルを使っているか」を読み取る (index.html に書かれたURLから)
  function usedNames() {
    const used = new Set((info && info.pages_used) || []);
    const hay = document.documentElement.innerHTML, pre = info.base + '/';
    let i = 0;
    while ((i = hay.indexOf(pre, i)) !== -1) {
      let j = i + pre.length;
      while (j < hay.length && !/["'\\\s<>)?#&]/.test(hay[j])) j++;
      let name = hay.slice(i + pre.length, j);
      try { name = decodeURIComponent(name); } catch (e) { /* そのまま */ }
      if (name) used.add(name);
      i = j;
    }
    return used;
  }

  const SECRET = /(^|\/)(dev_password\.txt|env\.txt|\.env)$/i;
  const JUNK = /(^|\/)(__pycache__|\.shrink_tmp|siryou_original|\.siryou_repo|blog_img)(\/|$)|(^|\/)(\.shrink_done\.json|blog_feed_cache\.json|\.DS_Store|Thumbs\.db|desktop\.ini)$|\.pyc$/i;
  const VIDEO = /\.(mp4|webm|m4v|mov)$/i, AUDIO = /\.(mp3|m4a|ogg|opus)$/i, IMAGE = /\.(jpe?g|png)$/i;
  const ANIM = /\.(gif|webp|apng)$/i, NOSHRINK = /\.(wav|flac|aiff?|bmp|tiff?|mkv|avi|wmv)$/i;

  function analyze(role, meta, tree, truncated, used) {
    const files = tree.filter((x) => x.type === 'blob').map((x) => ({ p: x.path, s: x.size || 0, sha: x.sha }));
    const total = files.reduce((a, f) => a + f.s, 0);
    const issues = [];
    const add = (lv, t, d, dp) => issues.push({ lv, t, d: d || '', dp: dp == null ? (d || '') : dp });
    const names = (arr, n) => arr.slice(0, n || 6).map((f) => f.p + ' (' + fmt(f.s) + ')').join('、') + (arr.length > (n || 6) ? ' ほか' + (arr.length - (n || 6)) + '件' : '');
    const desc = (a) => a.slice().sort((x, y) => y.s - x.s);
    const sum = (a) => a.reduce((x, f) => x + f.s, 0);

    const secret = files.filter((f) => SECRET.test(f.p));
    if (secret.length) add('bad', '秘密のファイルが公開されています', names(secret) + ' … 消しても履歴に残るので、中のパスワードなどは変更してください。');

    const junk = files.filter((f) => JUNK.test(f.p));
    if (junk.length) add('warn', 'GitHubに要らないファイルが入っています (' + fmt(sum(junk)) + ')', names(desc(junk)) + ' … 手元用・自動生成のものです。watch.py を起動すると自動で管理から外します。');

    const big = files.filter((f) => f.s >= T.warnFile);
    if (big.length) add(big.some((f) => f.s >= T.maxFile) ? 'bad' : 'warn', '1ファイルが大きすぎます', names(desc(big)) + ' … 100MBを超えると push できず、50MBを超えるとGitHubが警告します。python shrink.py で軽くしてください。');

    const siryouHere = role === 'siryou' || (role === 'main' && !info.external);
    const sf = siryouHere ? files.filter((f) => f.p.indexOf('siryou/') === 0) : [];

    if (role === 'main' && info.external) {
      const left = files.filter((f) => f.p.indexOf('siryou/') === 0);
      if (left.length) add('warn', 'siryou が本体にも残っています (' + left.length + '件 / ' + fmt(sum(left)) + ')',
        'サイトは siryou を osaito- から読んでいるので、本体の siryou/ は不要です。watch.py を起動すると、自動で管理から外します (履歴には残ります)。');
    }
    if (role === 'siryou') {
      const out = files.filter((f) => f.p.indexOf('siryou/') !== 0 && !/^(README\.md|\.gitignore|LICENSE)$/i.test(f.p));
      if (out.length) add('warn', 'siryou/ の外にファイルがあります (' + fmt(sum(out)) + ')',
        names(desc(out)) + ' … サイトから読まれず、shrink.py の対象外です。使わないなら消してください。');
    }

    // 軽くし忘れかも (サイズだけの目安)
    const skip = (f) => /^siryou\/(op\.[a-z0-9]+|logo\.png)$/i.test(f.p);
    const heavy = sf.filter((f) => !skip(f) && ((VIDEO.test(f.p) && f.s > T.video) || (AUDIO.test(f.p) && f.s > T.audio) || (IMAGE.test(f.p) && f.s > T.image)));
    if (heavy.length) add('warn', '軽くし忘れているかもしれないファイル (' + fmt(sum(heavy)) + ')',
      names(desc(heavy)) + ' … サイズだけの目安です。python shrink.py --dry で、実際に軽くなるか確認できます。');
    const noShrink = sf.filter((f) => !skip(f) && ((NOSHRINK.test(f.p) && f.s > T.other) || (ANIM.test(f.p) && f.s > T.anim)));
    if (noShrink.length) add('warn', 'shrink.py では軽くできない形式で、大きいファイル (' + fmt(sum(noShrink)) + ')',
      names(desc(noShrink)) + ' … mp3 / mp4 / jpg などに自分で変換すると軽くなります。');

    // 中身が全く同じファイル (sha が同じ)
    const by = {};
    files.filter((f) => f.s > 50 * 1024).forEach((f) => { (by[f.sha] = by[f.sha] || []).push(f); });
    const dups = Object.values(by).filter((g) => g.length > 1);
    if (dups.length) {
      const waste = dups.reduce((a, g) => a + g[0].s * (g.length - 1), 0);
      add('warn', '同じ中身のファイルが複数あります (無駄 ' + fmt(waste) + ')', dups.slice(0, 4).map((g) => g.map((f) => f.p).join(' = ')).join(' / ') + (dups.length > 4 ? ' ほか' + (dups.length - 4) + '組' : ''));
    }

    // 使っていない / 見つからない
    if (siryouHere && used) {
      const rel = (f) => f.p.slice('siryou/'.length);
      const unused = sf.filter((f) => !used.has(rel(f)) && !skip(f));
      if (unused.length) add('warn', 'サイトから使われていないファイルがあります (' + unused.length + '件 / ' + fmt(sum(unused)) + ')',
        names(desc(unused)) + ' … 一覧 (site_data.json) や pages に載っていません。要らなければ消すと軽くなります。');
      const have = new Set(sf.map(rel));
      const lost = [...used].filter((n) => !have.has(n));
      if (lost.length) add('warn', 'サイトが使っているのに、GitHubに無いファイルがあります (' + lost.length + '件)',
        lost.slice(0, 6).join('、') + (lost.length > 6 ? ' ほか' + (lost.length - 6) + '件' : '') + ' … まだ push できていないか、ファイル名が違うかもしれません。');
    }

    // 履歴・上限
    const repoB = (meta.size || 0) * 1024, extra = repoB - total;
    if (extra > T.history && repoB > total * T.historyRatio)
      add('warn', '履歴の分が、いまのファイルより ' + fmt(extra) + ' 多いです',
        '過去に保存して消したファイルや、何度も差し替えた動画・画像が、履歴に残っていると考えられます。消すには履歴の書き換えが必要なので、必要ならClaudeに相談してください (GitHubの集計は数分遅れることがあります)。',
        '過去に保存して消したファイルや、何度も差し替えた動画・画像が、履歴に残っている可能性があります (GitHubの集計は数分遅れることがあります)。減らすには履歴の書き換えが必要です。');
    const ratio = repoB / T.limit;
    if (ratio >= 1) add('bad', 'リポジトリが GitHub の目安 (1GB) を超えています', fmt(repoB));
    else if (ratio >= T.limitWarn) add('warn', 'リポジトリが GitHub の目安 (1GB) に近づいています', fmt(repoB) + ' / 1GB');
    if (role === 'siryou' && total >= 0.9 * T.limit)
      add(total >= T.limit ? 'bad' : 'warn', '公開サイトの合計が GitHub Pages の上限 (1GB) に近いです', fmt(total));
    if (truncated) add('warn', 'ファイル一覧が多すぎて、途中までしか読めていません', '上の判定は一部のファイルだけが対象です。');

    // 中身の簡易表示
    const dirs = {};
    files.forEach((f) => {
      const k = f.p.indexOf('/') === -1 ? f.p : f.p.slice(0, f.p.indexOf('/')) + '/';
      const d = dirs[k] = dirs[k] || { n: 0, s: 0 };
      d.n++; d.s += f.s;
    });
    const top = Object.entries(dirs).sort((a, b) => b[1].s - a[1].s).slice(0, 8);
    return { files, total, repoB, issues, top, biggest: desc(files).slice(0, 5), ratio };
  }

  function renderRepo(label, full, meta, res, err) {
    const card = h('div', 'rp');
    const title = h('h3', null, label + ' ');
    if (/^[\w.-]+\/[\w.-]+$/.test(full)) {
      const a = h('a', null, full);
      a.href = 'https://github.com/' + full; a.target = '_blank'; a.rel = 'noopener noreferrer';
      title.appendChild(a);
    }
    card.appendChild(title);
    if (err) { card.appendChild(h('p', null, '⚠ ' + err)); return card; }
    card.appendChild(h('p', null, 'リポジトリの容量 (履歴こみ): ' + fmt(res.repoB) + ' / 目安 1GB'));
    const bar = h('div', 'rp-bar' + (res.ratio >= 1 ? ' bad' : res.ratio >= T.limitWarn ? ' warn' : ''));
    const fill = h('i'); fill.style.width = Math.min(100, Math.max(1, res.ratio * 100)) + '%';
    bar.appendChild(fill); card.appendChild(bar);
    card.appendChild(h('p', null, 'いまのファイル: ' + res.files.length + '件 / ' + fmt(res.total) + (meta.pushed_at ? ' ・ 最終更新 ' + new Date(meta.pushed_at).toLocaleString() : '')));

    card.appendChild(h('h4', null, '中身 (大きい順)'));
    const ul = h('ul');
    res.top.forEach(([k, v]) => ul.appendChild(h('li', null, k + ' … ' + fmt(v.s) + (k.slice(-1) === '/' ? ' (' + v.n + '件)' : ''))));
    card.appendChild(ul);
    card.appendChild(h('h4', null, '大きいファイル'));
    const ul2 = h('ul');
    res.biggest.forEach((f) => ul2.appendChild(h('li', null, f.p + ' … ' + fmt(f.s))));
    card.appendChild(ul2);

    card.appendChild(h('h4', null, '気になるところ'));
    if (!res.issues.length) {
      const ok = h('div', 'rp-is ok'); ok.appendChild(h('b', null, '✅ 余計なものは見つかりませんでした')); card.appendChild(ok);
    }
    res.issues.sort((a, b) => (a.lv === 'bad' ? 0 : 1) - (b.lv === 'bad' ? 0 : 1)).forEach((i) => {
      const box = h('div', 'rp-is' + (i.lv === 'bad' ? ' bad' : ''));
      box.appendChild(h('b', null, (i.lv === 'bad' ? '🔴 ' : '🟡 ') + i.t));
      if (i.d) box.appendChild(h('span', null, i.d));
      card.appendChild(box);
    });
    return card;
  }

  // ---------- 診断結果から、Claude への相談文 (参考) を作る ----------
  // 他のClaudeに貼っても通じるよう、このサイトだけの呼び名には説明を付けています。パスワードなどの秘密は入れません。
  function buildPrompt(items) {
    const L = [];
    L.push('あなたは、GitHub Pages で個人サイトを運用している人の「リポジトリの整理・軽量化」を手伝うアシスタントです。');
    L.push('下の「診断結果」は、サイト自身がGitHubの公開情報から自動で作った目安です。内容を読んで、やることを提案してください。');
    L.push('');
    L.push('【サイトの構成 (用語の説明)】');
    L.push('- 本体リポジトリ: 公開サイトそのもの (GitHub Pages)。build.py が index.html を自動で生成し、watch.py が手元の保存を見張って自動で commit / push します。');
    if (info.external) L.push('- osaito- (siryou): 動画・音楽・画像だけを置く別リポジトリ。"siryou" フォルダの中身を GitHub Pages で配信し、本体のサイトはそのURLから素材を読み込みます。');
    else L.push('- siryou: 動画・音楽・画像を置くフォルダ (本体リポジトリの中)。');
    L.push('- shrink.py: ffmpeg で siryou の動画・音楽・画像を軽くする手元のスクリプト。python shrink.py --dry で、実際には変えずに確認できます。');
    L.push('- ブログ: note のRSSを build.py が取り込んで index.html に埋め込みます。画像は元のURLへのリンク表示で、リポジトリには保存しません。');
    L.push('');
    L.push('【診断結果 (' + new Date().toLocaleString() + ' 時点)】');
    items.forEach((it) => {
      L.push('■ ' + it.label + ' (' + it.full + ')');
      if (it.err) { L.push('- 取得できませんでした: ' + it.err); L.push(''); return; }
      const r = it.res;
      L.push('- リポジトリの容量 (履歴こみ): ' + fmt(r.repoB) + ' / GitHubの目安 1GB');
      L.push('- いまのファイル: ' + r.files.length + '件 / ' + fmt(r.total));
      L.push('- 中身 (大きい順): ' + r.top.map(([k, v]) => k + ' ' + fmt(v.s)).join('、'));
      if (!r.issues.length) L.push('- 気になる点: 見つかりませんでした');
      else {
        L.push('- 気になる点:');
        r.issues.forEach((i, n) => L.push('  ' + (n + 1) + '. [' + (i.lv === 'bad' ? '要対応' : '確認') + '] ' + i.t + (i.dp ? ' … ' + i.dp : '')));
      }
      L.push('');
    });
    L.push('【お願い】');
    L.push('1. 安全で効果の大きい順に、やることの一覧を作ってください (各項目に、軽くなる量の目安も)。');
    L.push('2. 各項目の具体的な手順を、プログラムに詳しくない人にも分かる形で書いてください (コマンドは Windows / macOS のどちらでも通じる形に。OSが必要なら先に聞いてください)。');
    L.push('3. 履歴の書き換え・force push・ファイルの削除など、元に戻せない操作は、必要性とリスクを先に説明し、私の確認を取ってから進めてください。');
    L.push('4. 削除する場合は、消す候補を一覧にして見せてください。サイトで使っているファイルは、消す候補に入れないでください。');
    L.push('5. 診断は「サイズだけの目安」「GitHubの集計は数分遅れることがある」ので、誤判定の可能性があるものは、確かめる方法も添えてください。');
    L.push('');
    L.push('【前提】パスワードなどの秘密情報は、この文章には入れていません。ファイルの中身が必要なら、聞いてください。');
    return L.join('\n');
  }

  function renderPrompt(items) {
    const box = h('div', 'rp');
    box.appendChild(h('h3', null, 'Claudeに相談するときの文章 (参考)'));
    box.appendChild(h('p', 'rp-note', 'この診断をもとに作りました。コピーして、Claudeに貼ってください (他のClaudeにも通じるよう、このサイトの用語には説明を付けています)。'));
    const ta = h('textarea', 'rp-ta'); ta.readOnly = true; ta.value = buildPrompt(items);
    box.appendChild(ta);
    const row = h('div', 'dev-row');
    const btn = h('button', 'tgl', 'コピー'); btn.type = 'button';
    const msg = h('span', 's-msg', '');
    btn.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(ta.value); msg.textContent = 'コピーしました。'; }
      catch (e) { ta.focus(); ta.select(); msg.textContent = '選択しました。コピー (Ctrl+C / 長押し) してください。'; }
    });
    row.appendChild(btn); row.appendChild(msg); box.appendChild(row);
    return box;
  }

  let repoBusy = false;
  async function runRepos() {
    if (repoBusy || !info || !repoOut) return;
    repoBusy = true;
    const btn = document.getElementById('dev-repos');
    if (btn) btn.disabled = true;
    repoOut.textContent = '調べています…';
    const used = usedNames();
    const cards = [], items = [];
    for (const r of info.repos) {
      try {
        const meta = await ghGet('/repos/' + r.full);
        const tr = await ghGet('/repos/' + r.full + '/git/trees/' + encodeURIComponent(meta.default_branch || 'main') + '?recursive=1');
        const res = analyze(r.role, meta, tr.tree || [], !!tr.truncated, used);
        cards.push(renderRepo(r.label, r.full, meta, res));
        items.push({ label: r.label, full: r.full, res });
      } catch (e) {
        const err = e.message || String(e);
        cards.push(renderRepo(r.label, r.full, {}, null, err));
        items.push({ label: r.label, full: r.full, err });
      }
    }
    repoOut.textContent = '';
    cards.forEach((c) => repoOut.appendChild(c));
    repoOut.appendChild(renderPrompt(items));
    repoOut.appendChild(h('p', 'rp-note', '※ GitHubの公開情報を読んだ目安です (何も書き換えません)。軽くし忘れは python shrink.py --dry で正確に確認できます。'));
    if (btn) btn.disabled = false;
    repoBusy = false;
  }
  on('dev-repos', runRepos);

  // ---------- サイトの閉鎖 / 開放 (GitHub上の closed.json を書き換える) ----------
  // GitHub の「個人用アクセストークン」(このリポジトリだけ・Contents の書き込みだけ) をこの端末に保存して使う。
  // 書き込み先は closed.json だけ。入場画面は、この closed.json か version.json の closed を見て「現在閉鎖中です」を出す。
  const GHK = 'osaito-dev-ghtoken';
  const clState = document.getElementById('dev-close-state'), clBtn = document.getElementById('dev-close-toggle');
  const clMsg = document.getElementById('dev-close-msg'), clTok = document.getElementById('dev-gh-token');
  const clTokOk = document.getElementById('dev-gh-state');
  const getTok = () => { try { return localStorage.getItem(GHK) || ''; } catch (e) { return ''; } };
  let clBusy = false, clNow = null, clBuild = false, clNotice = false;
  // 計画閉鎖 (予約) の共通部品 (SCHED_JS)。無いときは「予約なし」として動く
  const SC = window.__osSched || { refresh: async () => {}, passed: () => false, justOpened: () => false, manualOpened: () => false, at: () => null, open: () => null, mopen: () => null,
    src: () => '', fmt: () => '', now: Date.now, set: () => {}, setManual: () => {} };
  const mClosed = () => !!clNow && !SC.manualOpened();   // ボタンでの閉鎖が続いている (再開の日時を過ぎて終わったものは含めない)
  const nState = document.getElementById('dev-notice-state'), nBtn = document.getElementById('dev-notice-toggle');

  function mainRepo() {
    const m = location.hostname.match(/^([^.]+)\.github\.io$/);
    if (m) {
      const seg = location.pathname.split('/').filter(Boolean)[0];
      return seg && seg.indexOf('.') === -1 ? m[1] + '/' + seg : m[1] + '/' + m[1] + '.github.io';
    }
    const r = ((info && info.repos) || []).find((x) => x.role === 'main');
    return r ? r.full : '';
  }
  async function readJson(url) {
    const r = await fetch(url + '?t=' + Date.now(), { cache: 'no-store' });
    if (r.status === 404) return null;
    if (!r.ok) throw new Error('http ' + r.status);
    return r.json();
  }
  // 「閉鎖解除の予告」ボタンの表示。閉鎖中 (ボタン閉鎖でも build.py の SITE_CLOSED でも) のときだけ押せる
  function paintNotice() {
    if (!nBtn || !nState) return;
    if (clNow === null) { nState.textContent = '確認できません'; nBtn.disabled = true; return; }
    if (!(mClosed() || clBuild)) {
      if (SC.passed()) {
        nState.textContent = '計画閉鎖中は自動です (再開予定の1分前に出ます)';
        nBtn.textContent = 'サイトの閉鎖解除を予告する'; nBtn.disabled = true; return;
      }
      nState.textContent = '公開中のため使えません';
      nBtn.textContent = 'サイトの閉鎖解除を予告する'; nBtn.disabled = true; return;
    }
    if (mClosed() && SC.mopen() != null) {
      nState.textContent = '再開の日時が決まっているため自動です (1分前に出ます)';
      nBtn.textContent = 'サイトの閉鎖解除を予告する'; nBtn.disabled = true; return;
    }
    nState.textContent = clNotice ? '予告中 (閉鎖画面に「まもなく入場できます」と表示)' : 'していません';
    nBtn.textContent = clNotice ? '予告を取り消す' : 'サイトの閉鎖解除を予告する';
    nBtn.disabled = false;
  }
  function paintClose() {
    if (clTokOk) clTokOk.textContent = getTok() ? '保存済み' : '未設定';
    paintNotice();
    paintSched();
    if (!clState || !clBtn) return;
    if (clNow === null) { clState.textContent = '状態を確認できませんでした'; clBtn.textContent = '再確認'; return; }
    if (clBuild) {
      clState.textContent = '閉鎖中 (build.py の SITE_CLOSED が True です。ボタンでは開放できません)';
      clBtn.textContent = '再確認'; return;
    }
    const mc = mClosed();
    const eff = mc || SC.passed();   // 予約の時刻を過ぎていれば、ボタンで閉鎖していなくても閉鎖中
    const mo = SC.mopen();
    clState.textContent = mc ? '閉鎖中 (' + (mo == null ? '再開時期は未定' : SC.fmt(mo) + 'ごろに閉鎖解除予定') + ')'
      : (clNow ? '公開中 (再開の日時を過ぎたため、自動で開放されました)' : (eff ? '閉鎖中 (計画閉鎖の時刻を過ぎています)' : '公開中'));
    clBtn.textContent = eff ? 'サイトを開放する' : 'サイトを閉鎖する';
  }
  async function refreshClose() {
    try {
      const a = await readJson('version.json'), b = await readJson('closed.json');
      clBuild = !!(a && a.closed);
      clNow = !!(b && b.closed);
      clNotice = !!(b && b.notice);
    } catch (e) { clNow = null; }
    await SC.refresh();
    paintClose();
  }
  window.__devOpened = refreshClose;
  if (!body.hidden) refreshClose();

  // closed.json を書き換える。notice が true なら「閉鎖解除の予告中」の印 ("notice": true) も一緒に書く。
  // 閉鎖する / 開放するときは notice を付けない (= 予告は自動で消える)
  async function putClosed(want, notice, note, openAt) {
    const data = { closed: want };
    if (notice) data.notice = true;
    if (want && openAt) data.open_at = openAt;   // 再開の日時 (日本時間つき)。この時刻になると自動で開放される
    await putJson('closed.json', data, note || (want ? 'site: close' : 'site: open'));
  }
  async function putJson(path, data, note) {
    const tok = getTok();
    if (!tok) throw new Error('先に下の「GitHubトークン」を保存してください。');
    const repo = mainRepo();
    if (!repo) throw new Error('書き込み先のリポジトリがわかりません (build.py の DEV_REPO_MAIN に \"ユーザー名/リポジトリ名\" を書いてください)。');
    const url = 'https://api.github.com/repos/' + repo + '/contents/' + path;
    const hd = { Accept: 'application/vnd.github+json', Authorization: 'Bearer ' + tok, 'X-GitHub-Api-Version': '2022-11-28' };
    let sha;
    const g = await fetch(url, { headers: hd, cache: 'no-store' });
    if (g.status === 200) sha = (await g.json()).sha;
    else if (g.status === 401) throw new Error('トークンが正しくないか、期限切れです。');
    else if (g.status !== 404) throw new Error('GitHubから取れませんでした (' + g.status + ')');
    const body = { message: note, content: btoa(JSON.stringify(data) + '\n') };
    if (sha) body.sha = sha;
    const r = await fetch(url, { method: 'PUT', headers: Object.assign({ 'Content-Type': 'application/json' }, hd), body: JSON.stringify(body) });
    if (r.status === 401) throw new Error('トークンが正しくないか、期限切れです。');
    if (r.status === 403 || r.status === 404) throw new Error('書き込めませんでした。トークンが ' + repo + ' の「Contents: Read and write」になっているか確認してください。');
    if (r.status === 409 || r.status === 422) throw new Error('ほかの更新とぶつかりました。もう一度押してください。');
    if (!r.ok) throw new Error('書き込めませんでした (' + r.status + ')');
  }
  on('dev-close-toggle', async () => {
    if (clBusy) return;
    if (clNow === null || clBuild) { if (clMsg) clMsg.textContent = ''; await refreshClose(); return; }
    const schedClosed = SC.passed();   // 計画閉鎖の時刻を過ぎている (予約が残っているかぎり、閉鎖が続く)
    const mc = mClosed();
    const want = !(mc || schedClosed);
    let ot = null;   // 閉鎖するときの再開の日時 (空なら未定)
    if (want) {
      try { ot = parseDT(moIn ? moIn.value : '', '再開の日時'); } catch (e) { scSay(e.message); return; }
      if (ot != null && ot <= SC.now()) { scSay('再開の日時は、いま (日本時間) より後にしてください。'); return; }
    }
    if (!window.confirm(want ? 'サイトを閉鎖します。入場前の方には「現在閉鎖中です」と出て入れなくなり、いま入っている方には右下に「まもなく閉鎖されます」のお知らせ (約1分のカウントダウン) が出ます。\n'
                               + (ot == null ? '再開時期は未定にします。' : SC.fmt(ot) + 'ごろに自動で開放します。') + 'よろしいですか?'
                             : 'サイトを開放します。一般の方が入れるようになります。' + (schedClosed ? '計画閉鎖の予約も取り消します。' : '') + 'よろしいですか?')) return;
    clBusy = true; clBtn.disabled = true; if (clMsg) clMsg.textContent = 'GitHubに書き込んでいます…';
    try {
      if (want) { await putClosed(true, false, undefined, ot == null ? '' : isoOf(ot)); SC.setManual(true, ot); }
      else {
        if (schedClosed) { await putJson('schedule.json', { at: null, open_at: null }, 'site: schedule off'); SC.set(null, null, ''); }   // 時刻を過ぎた予約を残すと、また閉鎖されてしまう
        if (mc) { await putClosed(false); SC.setManual(false, null); }
      }
      clNow = want; clNotice = false; paintClose();
      if (clMsg) clMsg.textContent = '書き込みました。GitHub Pages に反映されるまで1〜2分かかります。';
    } catch (e) { if (clMsg) clMsg.textContent = e.message || '失敗しました。'; }
    clBusy = false; clBtn.disabled = false;
  });
  // 「サイトの閉鎖解除を予告する」: 閉鎖はそのまま、閉鎖画面の文言だけ「まもなく入場できます」に変える (もう一度押すと取り消し)
  on('dev-notice-toggle', async () => {
    if (clBusy) return;
    if (clNow === null || !(mClosed() || clBuild) || (mClosed() && SC.mopen() != null)) return;
    const want = !clNotice;
    if (!window.confirm(want ? '閉鎖画面の文言を「まもなく入場できます / 閉鎖解除までもうしばらくお待ちください」に変えます (閉鎖はそのままです)。よろしいですか?'
                             : '予告を取り消します。予告を見ていた方の閉鎖画面には「申し訳ありません、引き続き閉鎖を続けます」と表示されます (閉鎖はそのままです)。よろしいですか?')) return;
    clBusy = true; nBtn.disabled = true; if (clBtn) clBtn.disabled = true;
    if (clMsg) clMsg.textContent = 'GitHubに書き込んでいます…';
    try {
      await putClosed(clNow, want, want ? 'site: notice on' : 'site: notice off');
      clNotice = want; paintClose();
      if (!want && window.__osToast) window.__osToast('閉鎖解除のお知らせを取り消しました', '閉鎖画面には「申し訳ありません、引き続き閉鎖を続けます」と表示されます');
      if (clMsg) clMsg.textContent = '書き込みました。GitHub Pages に反映されるまで1〜2分かかります。';
    } catch (e) { if (clMsg) clMsg.textContent = e.message || '失敗しました。'; }
    clBusy = false; if (clBtn) clBtn.disabled = false; paintNotice();
  });
  on('dev-gh-save', () => {
    const v = clTok ? clTok.value.trim() : '';
    if (!v) { if (clMsg) clMsg.textContent = 'トークンを貼り付けてください。'; return; }
    try { localStorage.setItem(GHK, v); } catch (e) { if (clMsg) clMsg.textContent = 'この環境では保存できません。'; return; }
    clTok.value = ''; if (clMsg) clMsg.textContent = 'トークンを保存しました。'; paintClose();
  });
  on('dev-gh-clear', () => {
    try { localStorage.removeItem(GHK); } catch (e) { /* ok */ }
    if (clMsg) clMsg.textContent = 'トークンを消しました。'; paintClose();
  });

  // ---------- 日時の入力 (数字をそのまま打ち込む。日本時間) ----------
  // 「2026/12/31 23:00」「2026-12-31 23:00:30」「2026年12月31日 23時00分」「202612312300」「20261231 2300」のどれでも読める (全角の数字もOK。分・秒は省略できる)
  const FW = (t) => String(t).replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0));
  function parseDT(text, label) {
    const raw = FW(text || '').trim();
    if (!raw) return null;
    const g = raw.split(/\D+/).filter(Boolean);
    let q;
    if (g.length === 1 && (g[0].length === 12 || g[0].length === 14)) q = [g[0].slice(0, 4), g[0].slice(4, 6), g[0].slice(6, 8), g[0].slice(8, 10), g[0].slice(10, 12), g[0].slice(12, 14)];
    else if (g.length === 2 && g[0].length === 8 && (g[1].length === 4 || g[1].length === 6)) q = [g[0].slice(0, 4), g[0].slice(4, 6), g[0].slice(6, 8), g[1].slice(0, 2), g[1].slice(2, 4), g[1].slice(4, 6)];
    else q = g;
    if (q.length < 4 || q.length > 6 || q[0].length !== 4) throw new Error(label + 'は「2026/12/31 23:00」のように、年・月・日・時 (・分・秒) を数字で入れてください。');
    const y = Number(q[0]), mo = Number(q[1]), d = Number(q[2]), h = Number(q[3]), mi = Number(q[4] || 0), s = Number(q[5] || 0);
    const t = Date.UTC(y, mo - 1, d, h - 9, mi, s);   // 入れた数字は日本時間 (UTC+9)
    const c = new Date(t + 9 * 3600000);
    if (y < 2000 || y > 2100 || c.getUTCFullYear() !== y || c.getUTCMonth() !== mo - 1 || c.getUTCDate() !== d
        || c.getUTCHours() !== h || c.getUTCMinutes() !== mi || c.getUTCSeconds() !== s) throw new Error(label + 'が存在しない日時です。');
    return t;
  }
  const isoOf = (t) => {
    const d = new Date(t + 9 * 3600000), p2 = (v) => String(v).padStart(2, '0');
    return String(d.getUTCFullYear()).padStart(4, '0') + '-' + p2(d.getUTCMonth() + 1) + '-' + p2(d.getUTCDate())
      + 'T' + p2(d.getUTCHours()) + ':' + p2(d.getUTCMinutes()) + ':' + p2(d.getUTCSeconds()) + '+09:00';
  };
  const inputText = (t) => {   // 入力欄に戻すときの書き方
    const d = new Date(t + 9 * 3600000), p2 = (v) => String(v).padStart(2, '0');
    return d.getUTCFullYear() + '/' + p2(d.getUTCMonth() + 1) + '/' + p2(d.getUTCDate()) + ' ' + p2(d.getUTCHours()) + ':' + p2(d.getUTCMinutes())
      + (d.getUTCSeconds() ? ':' + p2(d.getUTCSeconds()) : '');
  };
  // 入力欄の下に、読み取った日時 (日本時間) を出す。読めないときは、書き方を出す
  const pvOf = (inp, pv, label) => {
    if (!inp || !pv) return;
    const upd = () => {
      try { const t = parseDT(inp.value, label); pv.textContent = t == null ? '' : '→ ' + SC.fmt(t) + ' (日本時間)'; }
      catch (e) { pv.textContent = e.message; }
    };
    inp.addEventListener('input', upd);
    inp.__pv = upd;
  };
  const setField = (inp, t) => { if (!inp) return; inp.value = t == null ? '' : inputText(t); if (inp.__pv) inp.__pv(); };

  // ---------- 再開の日時 (ボタンでの閉鎖 / 閉鎖中の日時の直し・延長) ----------
  const moIn = document.getElementById('dev-mo-in');
  pvOf(moIn, document.getElementById('dev-mo-pv'), '再開の日時');
  const scSay = (t) => { if (clMsg) clMsg.textContent = t; };
  const WAIT = 'GitHub Pages に反映されるまで1〜2分かかります。';
  // いまの閉鎖 (ボタンでの閉鎖 / 計画閉鎖) の再開の日時を、書き換える。ot が null なら「未定」(= 延長)
  async function saveReopen(ot, note, okMsg) {
    if (clBusy) return;
    const mc = mClosed();
    if (!mc && !SC.passed()) { scSay('いま閉鎖していません。「サイトを閉鎖する」を押すときに、この欄の日時が再開の日時として使われます。'); return; }
    if (ot != null && ot <= SC.now()) { scSay('再開の日時は、いま (日本時間) より後にしてください。'); return; }
    if (!window.confirm(ot == null
        ? '再開時期を「未定」にします。閉鎖画面には「申し訳ありません、引き続き閉鎖を続けます」と出て、自動では開放されなくなります。よろしいですか?'
        : SC.fmt(ot) + 'ごろに閉鎖を解除する予定にします。いまの予定より後ろにずらす場合は、閉鎖画面に「申し訳ありません、引き続き閉鎖を続けます」と出ます。よろしいですか?')) return;
    clBusy = true; scSay('GitHubに書き込んでいます…');
    try {
      if (mc) { await putClosed(true, false, note, ot == null ? '' : isoOf(ot)); SC.setManual(true, ot); }
      else { await writeSched(SC.at(), ot, note); }
      paintClose(); scSay(okMsg + WAIT);
    } catch (e) { scSay(e.message || '失敗しました。'); }
    clBusy = false;
  }
  on('dev-mopen-save', () => {
    let ot;
    try { ot = parseDT(moIn ? moIn.value : '', '再開の日時'); } catch (e) { scSay(e.message); return; }
    if (ot == null) { scSay('再開の日時を入れてください (未定にするときは「再開を未定にする」を押してください)。'); return; }
    saveReopen(ot, 'site: reopen at ' + isoOf(ot), '再開の日時を保存しました。');
  });
  on('dev-mopen-undecided', () => { setField(moIn, null); saveReopen(null, 'site: reopen undecided', '再開時期を未定にしました。'); });

  // ---------- 計画閉鎖の予約 (GitHub上の schedule.json を書き換える。日本時間) ----------
  const scState = document.getElementById('dev-sched-state');
  const scIn = document.getElementById('dev-sc-in'), soIn = document.getElementById('dev-so-in');   // 閉鎖の日時 / 再開 (閉鎖解除) の日時
  pvOf(scIn, document.getElementById('dev-sc-pv'), '閉鎖の日時');
  pvOf(soIn, document.getElementById('dev-so-pv'), '再開の日時');
  let scFilled = false;
  function paintSched() {
    if (!scState) return;
    const at = SC.at(), op = SC.open();
    if (at == null) { scState.textContent = '予約なし'; return; }
    const openTxt = op == null ? '再開時期は未定' : SC.fmt(op) + 'ごろに閉鎖解除予定';
    let st;
    if (SC.justOpened() && op != null && SC.now() >= op) st = '閉鎖は解除されました (' + SC.fmt(at) + ' から ' + SC.fmt(op) + ' まで閉鎖していました)';
    else if (SC.passed()) st = '計画閉鎖中 (' + openTxt + ')';
    else st = SC.fmt(at) + '(日本時間)に閉鎖予定 (' + openTxt + ')';
    scState.textContent = st + (SC.src() === 'build' ? ' [build.py]' : '');
    if (!scFilled && scIn) {   // 予約が入っていれば、入力欄に出して、直しやすくする
      scFilled = true;
      setField(scIn, at);
      if (op != null) setField(soIn, op);
    }
  }
  async function writeSched(ct, ot, note) {
    await putJson('schedule.json', { at: ct == null ? null : isoOf(ct), open_at: ot == null ? null : isoOf(ot) }, note);
    SC.set(ct, ot, ct == null ? '' : 'file');
  }
  on('dev-sched-set', async () => {
    if (clBusy) return;
    let ct, ot;
    try { ct = parseDT(scIn ? scIn.value : '', '閉鎖の日時'); ot = parseDT(soIn ? soIn.value : '', '再開の日時'); } catch (e) { scSay(e.message); return; }
    if (ct == null) { scSay('閉鎖する日時を入れてください。'); return; }
    if (SC.at() !== ct && ct <= SC.now()) { scSay('閉鎖の日時は、いま (日本時間) より後にしてください。(すぐ閉鎖したいときは「サイトを閉鎖する」を使ってください)'); return; }
    if (ot != null && ot <= ct) { scSay('再開の日時は、閉鎖の日時より後にしてください。'); return; }
    if (ot != null && ot <= SC.now()) { scSay('再開の日時は、いま (日本時間) より後にしてください。'); return; }
    const was = SC.at() != null;
    if (!window.confirm(SC.fmt(ct) + '(日本時間)にサイトを計画閉鎖し、'
        + (ot == null ? '再開時期は未定にします。' : SC.fmt(ot) + 'ごろに閉鎖を解除します。')
        + '\nサイトに入るたびに「計画閉鎖いたします」のお知らせが出て、閉鎖の5分前からカウントダウンが出ます。'
        + (was ? '(いまの予約を書き換えます。閉鎖中に再開の日時を後ろにずらす / 未定にすると、閉鎖画面に「申し訳ありません、引き続き閉鎖を続けます」と出ます)' : '') + '\nよろしいですか?')) return;
    clBusy = true; scSay('GitHubに書き込んでいます…');
    try {
      await writeSched(ct, ot, 'site: schedule ' + isoOf(ct) + ' -> ' + (ot == null ? 'undecided' : isoOf(ot)));
      paintClose(); scSay('予約を保存しました。' + WAIT);
    } catch (e) { scSay(e.message || '失敗しました。'); }
    clBusy = false;
  });
  // 再開の日時だけ「未定」にする (閉鎖の延長)
  on('dev-sched-undecided', async () => {
    if (clBusy) return;
    const at = SC.at();
    if (at == null) { scSay('予約は入っていません。'); return; }
    if (SC.open() == null) { scSay('すでに再開時期は未定です。'); return; }
    if (!window.confirm('再開時期を「未定」にします。閉鎖画面には「申し訳ありません、引き続き閉鎖を続けます」と出て、自動では開放されなくなります。よろしいですか?')) return;
    clBusy = true; scSay('GitHubに書き込んでいます…');
    try {
      await writeSched(at, null, 'site: schedule open undecided');
      setField(soIn, null); paintClose(); scSay('再開時期を未定にしました。' + WAIT);
    } catch (e) { scSay(e.message || '失敗しました。'); }
    clBusy = false;
  });
  on('dev-sched-clear', async () => {
    if (clBusy) return;
    if (SC.at() == null) { scSay('予約は入っていません。'); return; }
    if (!window.confirm('計画閉鎖の予約をぜんぶ取り消します (閉鎖中なら、開放されます)。\nサイトに入っている方には「計画閉鎖の予約を取り消しました」のお知らせが出ます。よろしいですか?')) return;
    clBusy = true; scSay('GitHubに書き込んでいます…');
    try {
      await writeSched(null, null, 'site: schedule off');
      scFilled = false; setField(scIn, null); setField(soIn, null); paintClose(); scSay('予約を取り消しました。' + WAIT);
    } catch (e) { scSay(e.message || '失敗しました。'); }
    clBusy = false;
  });

  on('dev-reset', () => {
    if (!window.confirm('この端末に保存した設定 (曲・壁紙・透明度・音量など) をすべて消します。よろしいですか?')) return;
    try {
      Object.keys(localStorage).filter((k) => k.indexOf('osaito-') === 0).forEach((k) => localStorage.removeItem(k));
    } catch (e) { /* ok */ }
    if (msg2) msg2.textContent = '消しました。ページを読み込み直してください。';
  });
})();
"""


def dev_panel_html() -> str:
    if dev_cfg():
        lock_inner = (
            '<p class="s-hint">パスワードを入力してください。</p>'
            '<div class="dev-row"><input type="password" id="dev-pw" class="dev-pw" autocomplete="off" '
            'autocapitalize="off" spellcheck="false" aria-label="パスワード">'
            '<button type="button" class="tgl" id="dev-go">入る</button></div>'
            '<p class="s-msg" id="dev-msg" role="status"></p>'
        )
    else:
        lock_inner = '<p class="s-hint">いまは入れません。</p>'
    return (
        '<section class="panel p-dev">'
        f'<div class="dev-lock" id="dev-lock">{lock_inner}</div>'
        '<div class="dev-body" id="dev-body" hidden><h2>開発者機能</h2>'
        '<div class="sw"><span class="sw-t">この版のID</span><code class="dev-code" id="dev-build">-</code></div>'
        '<div class="sw"><span class="sw-t">リポジトリの容量と中身を調べる</span>'
        '<button type="button" class="tgl" id="dev-repos">調べる</button></div>'
        '<div id="dev-repo-out"></div>'
        '<div class="sw"><span class="sw-t">サイトの状態: <b id="dev-close-state">確認中…</b></span>'
        '<button type="button" class="tgl" id="dev-close-toggle">サイトを閉鎖する</button></div>'
        '<div class="sw"><span class="sw-t">閉鎖解除の予告: <b id="dev-notice-state">確認中…</b></span>'
        '<button type="button" class="tgl" id="dev-notice-toggle" disabled>サイトの閉鎖解除を予告する</button></div>'
        '<p class="rp-note sc-cap">再開の日時 (日本時間。「サイトを閉鎖する」を押すときと、閉鎖中の直し・延長に使う。空なら「再開時期は未定」)</p>'
        '<div class="dev-row sc-row"><input type="text" id="dev-mo-in" class="dev-pw" inputmode="numeric" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="例: 2027/1/1 9:00 (数字だけ 202701010900 でもOK)" aria-label="再開の日時"></div>'
        '<p class="rp-note sc-pv" id="dev-mo-pv"></p>'
        '<div class="dev-row sc-row">'
        '<button type="button" class="tgl" id="dev-mopen-save">再開日時を保存</button>'
        '<button type="button" class="tgl" id="dev-mopen-undecided">再開を未定にする</button></div>'
        '<div class="sw"><span class="sw-t">計画閉鎖の予約 (日本時間): <b id="dev-sched-state">確認中…</b></span></div>'
        '<p class="rp-note sc-cap">閉鎖する日時</p>'
        '<div class="dev-row sc-row"><input type="text" id="dev-sc-in" class="dev-pw" inputmode="numeric" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="例: 2026/12/31 23:00" aria-label="閉鎖する日時"></div>'
        '<p class="rp-note sc-pv" id="dev-sc-pv"></p>'
        '<p class="rp-note sc-cap">閉鎖を解除する日時 (空のままなら「再開時期は未定」)</p>'
        '<div class="dev-row sc-row"><input type="text" id="dev-so-in" class="dev-pw" inputmode="numeric" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="例: 2027/1/1 9:00" aria-label="閉鎖を解除する日時"></div>'
        '<p class="rp-note sc-pv" id="dev-so-pv"></p>'
        '<div class="dev-row sc-row">'
        '<button type="button" class="tgl" id="dev-sched-set">予約を保存</button>'
        '<button type="button" class="tgl" id="dev-sched-undecided">再開を未定にする</button>'
        '<button type="button" class="tgl" id="dev-sched-clear">予約を取り消す</button></div>'
        '<details class="rp-note"><summary>GitHubトークンの設定 (<span id="dev-gh-state">未設定</span>)</summary>'
        '<p class="rp-note">GitHub → Settings → Developer settings → Fine-grained tokens で作成。'
        'Repository access は このサイトのリポジトリだけ、Permissions は Contents: Read and write だけにしてください。'
        '貼り付けたトークンは、この端末のブラウザにだけ保存されます (サイトのファイルには入りません)。</p>'
        '<div class="dev-row"><input type="password" id="dev-gh-token" class="dev-pw" autocomplete="off" '
        'autocapitalize="off" spellcheck="false" aria-label="GitHubトークン" placeholder="github_pat_...">'
        '<button type="button" class="tgl" id="dev-gh-save">保存</button>'
        '<button type="button" class="tgl" id="dev-gh-clear">消す</button></div></details>'
        '<p class="s-msg" id="dev-close-msg" role="status"></p>'
        '<div class="sw"><span class="sw-t">閲覧者数の「カウント済み」を解除</span>'
        '<button type="button" class="tgl" id="dev-recount">解除</button></div>'
        '<div class="sw"><span class="sw-t">保存した設定をすべて消す</span>'
        '<button type="button" class="tgl" id="dev-reset">消す</button></div>'
        '<div class="sw"><span class="sw-t">ロックする</span>'
        '<button type="button" class="tgl" id="dev-relock">ロック</button></div>'
        '<p class="s-msg" id="dev-msg2" role="status"></p></div>'
        '</section>'
    )


# 開発者機能の「リポジトリの容量と中身」で調べる先。空なら siryou_url.txt (osaito- の場所) から自動で決める
DEV_REPO_MAIN = ""       # 例: "ユーザー名/ユーザー名.github.io"
DEV_REPO_SIRYOU = ""     # 例: "ユーザー名/osaito-"


def _dev_pages_used() -> list:
    """pages フォルダの .html が使っている siryou のファイル名 (サイト本体のHTMLには出てこないので、ここで拾う)"""
    from urllib.parse import unquote
    names = set()
    if PAGES_DIR.is_dir():
        for f in PAGES_DIR.rglob("*.htm*"):
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for m in re.finditer(r"siryou/([^\"'\s<>)?#&\\]+)", txt):
                names.add(unquote(m.group(1)))
    return sorted(names)


def dev_info() -> dict:
    external = SIRYOU_BASE.startswith(("http://", "https://"))
    main, sub = DEV_REPO_MAIN, DEV_REPO_SIRYOU
    m = re.match(r"https?://([^./]+)\.github\.io/([^/]+)/", SIRYOU_BASE + "/")
    if external and m:
        sub = sub or f"{m.group(1)}/{m.group(2)}"
        main = main or f"{m.group(1)}/{m.group(1)}.github.io"
    repos = []
    if main:
        repos.append({"label": "本体", "full": main, "role": "main"})
    if sub and external:
        repos.append({"label": "osaito- (siryou)", "full": sub, "role": "siryou"})
    return {"repos": repos, "external": external, "base": SIRYOU_BASE, "pages_used": _dev_pages_used()}


def dev_tag() -> str:
    c = dev_cfg()
    j = json.dumps(c, ensure_ascii=False) if c else "null"
    i = json.dumps(dev_info(), ensure_ascii=False).replace("</", "<\\/")
    return (f'<script type="application/json" id="dev-cfg">{j}</script>\n'
            f'<script type="application/json" id="dev-info">{i}</script>\n<script>{DEV_JS}</script>')


def ensure_gitignore() -> None:
    """GitHub に上げたくないものを .gitignore に入れておく (改行のしかたは元のファイルに合わせる)
    ・dev_password.txt ... パスワード
    ・blog_img/ ........... ブログ画像のコピー (容量を使うので上げない)
    ・blog_feed_cache.json  ブログ記事の控え (手元用。公開される文章は index.html に入っている)"""
    p = BASE / ".gitignore"
    try:
        raw = p.read_bytes() if p.is_file() else b""
        have = {x.strip() for x in raw.decode("utf-8-sig", errors="replace").splitlines()}
        add = [x for x in ("dev_password.txt", "blog_img/", "blog_feed_cache.json") if x not in have]
        if not add:
            return
        nl = b"\r\n" if b"\r\n" in raw else b"\n"
        lead = b"" if (not raw or raw.endswith(b"\n")) else nl
        p.write_bytes(raw + lead + nl.join(a.encode("utf-8") for a in add) + nl)
    except OSError:
        pass


def report_site() -> None:
    print(f"一覧: {SITE_DATA_FILE.name} から読み込みました / ホームの文章: {HOME_FILE.name}")
    if VISITOR_COUNTER.get("enabled"):
        print(f"合計閲覧者数: 有効 (名前: {VISITOR_COUNTER.get('namespace')})")
    else:
        print("合計閲覧者数: 無効 (site_data.json の visitor_counter の enabled で切り替え)")
    if dev_cfg():
        print("開発者機能: パスワードあり (dev_password.txt)")
    else:
        print("開発者機能: パスワード未設定のため入れません。dev_password.txt を作って1行目にパスワードを書くと使えます")


def _rows(items) -> list:
    rows = []
    for item in items:
        title, fname, note = (tuple(item) + ("", ""))[:3]
        rows.append((str(title), str(fname), str(note)))
    return rows


def song_rows() -> list:
    """OP_SONGS を (曲名, ファイル名, 説明) にそろえる。説明は省略してもよい"""
    return _rows(OP_SONGS)


def main_rows() -> list:
    """MAIN_SONGS を (曲名, ファイル名, 説明) にそろえる"""
    return _rows(MAIN_SONGS)


def songs_html(kind: str = "op") -> str:
    out = []
    for title, fname, note in (song_rows() if kind == "op" else main_rows()):
        ok = (SIRYOU_DIR / fname).is_file()
        src = f"{SIRYOU_BASE}/{quote(fname)}"
        sid = html.escape(fname, quote=True)
        dis = "" if ok else " disabled"
        n = f'<span class="s-note">{html.escape(note)}</span>' if note else ""
        badge = '<span class="s-badge">選択中</span>' if ok else '<span class="s-badge off">ファイルなし</span>'
        if kind == "op" and fname in motion_map():
            n += '<span class="s-tag">特殊モーション</span>'
        out.append(
            f'<li><button type="button" class="song" data-kind="{kind}" data-id="{sid}" data-src="{html.escape(src, quote=True)}" '
            f'aria-pressed="false"{dis}><span class="s-main"><span class="s-title">{html.escape(title)}</span>{n}</span>'
            f'{badge}</button>'
            f'<button type="button" class="pv" data-kind="{kind}" data-id="{sid}" data-src="{html.escape(src, quote=True)}" '
            f'aria-pressed="false" aria-label="{html.escape(title, quote=True)}を試し聴き"{dis}>▶</button></li>'
        )
    return "".join(out)


def volume_html() -> str:
    """サウンド設定の音量スライダー (初期値は OP_VOLUME / MAIN_VOLUME。JSが端末に保存した値で上書きする)"""
    def row(sid, title, v):
        pct = round(min(1.0, max(0.0, float(v))) * 100)
        return (
            f'<div class="vol"><label class="vol-t" for="{sid}">{title}</label>'
            f'<input type="range" id="{sid}" min="0" max="100" step="1" value="{pct}">'
            f'<output for="{sid}">{pct}%</output></div>'
        )
    return (
        '<div class="vols" role="group" aria-label="音量">'
        + row("vol-op", "オープニング曲", OP_VOLUME)
        + row("vol-main", "メイン画面の曲", MAIN_VOLUME)
        + '</div>'
    )


def sound_panel_html() -> str:
    return (
        '<section class="panel p-sound">'
        '<div class="sw"><span class="sw-t">音楽</span>'
        '<button type="button" class="tgl" id="music-toggle" aria-pressed="false">OFF</button></div>'
        '<div class="sw"><span class="sw-t">オープニングと一体化</span>'
        '<button type="button" class="tgl" id="unify-toggle" aria-pressed="false">OFF</button></div>'
        '<p class="s-hint">ONにすると、オープニングの曲が入場しても切り替わらず、そのままメイン画面でも流れ続けます'
        '(音量だけメイン画面用になります)。このあいだ「メイン画面」の曲は使われません。</p>'
        '<p class="s-msg u-msg" role="status"></p>'
        + cursor_row_html()
        + volume_html() +
        '<nav class="subtabs" aria-label="サウンド設定の項目">'
        '<button type="button" data-sub="op" aria-selected="true">オープニング画面</button>'
        '<button type="button" data-sub="main" aria-selected="false">メイン画面</button></nav>'
        '<div class="sub" data-sub-panel="op"><h2>オープニング曲の変更</h2>'
        '<p class="s-hint">選んだ曲は、次にサイトを開いたときのオープニング画面で流れます。▶ で試し聴きできます。</p>'
        f'<ul class="songs">{songs_html("op")}</ul><p class="s-msg" role="status"></p></div>'
        '<div class="sub" data-sub-panel="main" hidden><h2>メイン画面の曲の変更</h2>'
        '<p class="s-hint">選ぶと、いま流れているメイン画面の曲がすぐ切り替わります。▶ で試し聴きできます。</p>'
        f'<ul class="songs">{songs_html("main")}</ul><p class="s-msg" role="status"></p></div>'
        '</section>'
    )


def motion_map() -> dict:
    """OP_MOTIONS のうち、動画ファイルが siryou に実在するものだけを {曲のファイル名: 動画のパス} にする"""
    out = {}
    for song, vid in OP_MOTIONS.items():
        f = SIRYOU_DIR / str(vid)
        if f.is_file() and f.suffix.lower() in VIDEO_EXT:
            out[str(song)] = f"{SIRYOU_BASE}/{quote(f.name)}"
    return out


def motion_html() -> str:
    """OP画面の背景に敷く動画 (src はJSが、曲に合わせて入れる)。特殊モーションが1つも無ければ何も出さない"""
    if not (ENABLE_SOUND and motion_map()):
        return ""
    return (
        '<video class="op-motion" muted loop playsinline disablepictureinpicture aria-hidden="true"></video>'
        '<span class="op-veil" aria-hidden="true"></span>'
    )


def walls_html() -> str:
    out = []
    for title, fname, note in _rows(WALLPAPERS):
        f = SIRYOU_DIR / fname
        ok = f.is_file() and f.suffix.lower() in VIDEO_EXT | IMAGE_EXT
        sid = html.escape(fname, quote=True)
        dis = "" if ok else " disabled"
        n = f'<span class="s-note">{html.escape(note)}</span>' if note else ""
        if ok:
            kind = "動画" if f.suffix.lower() in VIDEO_EXT else "画像"
            n += f'<span class="s-tag">{kind} {f.stat().st_size / 1048576:.1f}MB</span>'
        badge = '<span class="s-badge">選択中</span>' if ok else '<span class="s-badge off">ファイルなし</span>'
        src = f"{SIRYOU_BASE}/{quote(fname)}"
        out.append(
            f'<li><button type="button" class="song" data-kind="wall" data-id="{sid}" '
            f'data-src="{html.escape(src, quote=True)}" aria-pressed="false"{dis}>'
            f'<span class="s-main"><span class="s-title">{html.escape(title)}</span>{n}</span>{badge}</button></li>'
        )
    return "".join(out)


def wall_cfg_json() -> str:
    items = {}
    for _t, fname, _n, f in wallpaper_items():
        items[fname] = f
    d = find_wallpaper()
    if d is not None:
        items.setdefault(d.name, d)
    lst = [{"id": name, "src": f"{SIRYOU_BASE}/{quote(f.name)}",
            "kind": "video" if f.suffix.lower() in VIDEO_EXT else "image"} for name, f in items.items()]
    cfg = {"def": d.name if d is not None else "", "gate": bool(ENABLE_LOADING_GATE), "list": lst}
    return json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")


def screen_panel_html() -> str:
    mm = motion_map()
    titles = [t for t, f, _ in song_rows() if f in mm]
    if titles:
        hint = "特殊モーションが付いている曲: " + "、".join(titles) + "。これらの曲を選んでいるときだけ、背景で動画が流れます。"
    else:
        hint = "いま特殊モーションが設定されている曲はありません。(build.py の OP_MOTIONS に曲と動画を書くと使えます)"
    return (
        '<section class="panel p-screen">'
        '<nav class="subtabs" aria-label="画面設定の項目">'
        '<button type="button" data-sub="op" aria-selected="true">オープニング画面</button>'
        '<button type="button" data-sub="wall" aria-selected="false">壁紙</button>'
        '<button type="button" data-sub="btn" aria-selected="false">ボタン</button></nav>'
        '<div class="sub" data-sub-panel="op">'
        '<div class="sw"><span class="sw-t">特殊モーション</span>'
        '<button type="button" class="tgl" id="motion-toggle" aria-pressed="true">ON</button></div>'
        f'<p class="s-hint">{html.escape(hint)}</p>'
        '<p class="s-hint">設定のない曲は、これまで通り白い背景のオープニング画面になります。</p>'
        '<p class="s-msg m-msg" role="status"></p></div>'
        '<div class="sub" data-sub-panel="wall" hidden><h2>壁紙の変更</h2>'
        '<p class="s-hint">選ぶと、その場で壁紙が切り替わります。動画はデータ通信量が大きいので、モバイル回線のときは大きさ(MB)に注意してください。</p>'
        f'<ul class="songs">{walls_html()}</ul><p class="s-msg w-msg" role="status"></p></div>'
        '<div class="sub" data-sub-panel="btn" hidden><h2>ボタンの透明度</h2>'
        '<p class="s-hint">ボタンやカードなど、押せる部分の背景の濃さを変えます。左いっぱい = 透明、右いっぱい = 完全不透明です。'
        f'初めは {int(BTN_ALPHA_DEFAULT)}% です。選んだ値は、次にサイトを開いたときも使われます。</p>'
        '<div class="vols" role="group" aria-label="ボタンの透明度"><div class="vol">'
        '<label class="vol-t" for="btn-alpha">ボタンの濃さ</label>'
        f'<input type="range" id="btn-alpha" min="0" max="100" step="1" value="{int(BTN_ALPHA_DEFAULT)}">'
        f'<output for="btn-alpha">{int(BTN_ALPHA_DEFAULT)}%</output></div></div>'
        '<div class="sw"><span class="sw-t">初期値に戻す</span>'
        '<button type="button" class="tgl" id="btn-alpha-reset">リセット</button></div>'
        '<p class="s-hint">ボタンにカーソルを合わせると、右端から暗くなって、少し大きくなります。</p></div>'
        '</section>'
    )


def sound_cfg_json() -> str:
    cfg = {
        "opVolume": OP_VOLUME,
        "mainVolume": MAIN_VOLUME,
        "opFadeIn": OP_FADE_IN,
        "opFadeOut": OP_FADE_OUT,
        "mainFadeIn": MAIN_FADE_IN,
        "cursorSrc": cursor_src(),
        "cursorVolume": CURSOR_VOLUME,
        "motions": motion_map(),
        "motionOffset": float(OP_MOTION_OFFSET),
    }
    return json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")


def report_sound() -> None:
    """音楽ファイルが見つかったか、ターミナルに表示する"""
    if not ENABLE_SOUND:
        return
    print("音楽: 有効 (許可画面 → ロード画面の曲 → メイン画面の曲)")
    if cursor_src():
        print(f"カーソル効果音: {CURSOR_SOUND} を使います")
    else:
        print(f"カーソル効果音: siryou に {CURSOR_SOUND} が無いので鳴りません (置くと自動で使われます)")
    for title, fname, _ in song_rows():
        mark = "あり" if (SIRYOU_DIR / fname).is_file() else "なし ⚠ siryou に置くと選べるようになります"
        print(f"  オープニング曲「{title}」 {fname}: {mark}")
    for title, fname, _ in main_rows():
        mark = "あり" if (SIRYOU_DIR / fname).is_file() else "なし ⚠ siryou に置くと選べるようになります"
        print(f"  メイン画面の曲「{title}」 {fname}: {mark}")
    for title, fname, _ in _rows(WALLPAPERS):
        mark = "あり" if (SIRYOU_DIR / fname).is_file() else "なし ⚠ siryou に置くと選べるようになります"
        print(f"  壁紙「{title}」 {fname}: {mark}")


def report_motion() -> None:
    """特殊モーションの設定が効いているか、ターミナルに表示する"""
    if not ENABLE_SOUND:
        return
    mm = motion_map()
    if not OP_MOTIONS:
        print("特殊モーション: 設定なし (OP_MOTIONS が空なので、OP画面は全部白背景です)")
        return
    print(f"特殊モーション: {len(mm)}曲に設定 (ぼかし {OP_MOTION_BLUR}px)")
    for song, vid in OP_MOTIONS.items():
        if str(song) in mm:
            print(f"  {song} → {vid}: あり")
        else:
            print(f"  {song} → {vid}: ⚠ siryou に動画が無い (.mp4/.webm) ので、この曲は白背景のままです")
    known = {f for _, f, _ in song_rows()}
    for song in OP_MOTIONS:
        if str(song) not in known:
            print(f"  ⚠ {song} は OP_SONGS にありません。曲のファイル名を確認してください")


BACK_CSS = """
.back{display:block;margin-top:1.4rem;padding:1rem 1.1rem;border:1px solid var(--line);border-radius:14px;
  background:rgba(20,26,69,.82);color:var(--ink);font-weight:700;cursor:pointer;
  transition:border-color .2s,background .2s}
.back::before{content:"\\21A9";margin-right:.6rem;color:var(--glow)}
.back:hover{border-color:var(--glow)}
.back:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
"""

# 「オープニング画面に戻る」をキーボード (Enter / Space) でも押せるようにする
BACK_JS = r"""
(() => {
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const b = e.target.closest && e.target.closest('.back');
    if (!b) return;
    e.preventDefault();
    b.click();
  });
})();
"""


# ---------- お遊びコーナー: 一覧からタップしたページを、この画面の中にそのまま表示する ----------
VIEW_CSS = """
.viewer{display:none}
.p-pages.open .list{display:none}
.p-pages.open{overflow:hidden;padding-bottom:.4rem}
.p-pages.open .viewer{display:flex;flex-direction:column;gap:.6rem;height:100%;min-height:70vh}
.vbar{display:flex;align-items:center;gap:.8rem}
.vback{font:inherit;font-weight:700;padding:.5rem 1rem;border:1px solid var(--line);border-radius:999px;
  background:rgba(20,26,69,.82);color:var(--ink);cursor:pointer;pointer-events:auto}
.vback:hover{border-color:var(--glow)}
.vback:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
.vtitle{color:var(--dim);font-size:.9rem}
.viewer iframe{flex:1;min-height:0;width:100%;border:1px solid var(--line);border-radius:14px;background:#0a0e2a;pointer-events:auto}
"""

VIEW_JS = r"""
(() => {
  const sec = () => document.querySelector('.p-pages');
  function openPage(a) {
    const s = sec(); if (!s) return;
    const n = a.querySelector('.name');
    s.querySelector('.vtitle').textContent = n ? n.textContent : '';
    s.querySelector('.viewer iframe').src = a.getAttribute('href');
    s.classList.add('open');
    s.scrollTop = 0;
  }
  function closePage() {
    const s = sec(); if (!s) return;
    s.classList.remove('open');
    s.querySelector('.viewer iframe').src = 'about:blank';   // 閉じたら通信も止める
  }
  document.addEventListener('click', (e) => {
    const t = e.target.closest ? e.target : e.target.parentElement;
    if (!t) return;
    const a = t.closest('.p-pages .list a');
    if (a) { e.preventDefault(); openPage(a); return; }
    if (t.closest('.vback')) closePage();
  });
  // 別のタブに移ったら閉じる
  document.addEventListener('change', (e) => {
    if (e.target && e.target.name === 'tab' && e.target.id !== 't-pages') closePage();
  });
})();
"""


# ---------- スマホ・小さい画面向け (PCの見た目はそのまま、狭いときだけ調整する) ----------
MOBILE_CSS = """
h1{overflow-wrap:anywhere}
main{padding-left:max(clamp(1.2rem,5vw,4rem),env(safe-area-inset-left))}
.op-video,.op-still{max-height:calc(100vh - 8rem);max-height:calc(100dvh - 8rem);object-fit:contain}
@media (max-width:820px){
  main{padding-right:max(.9rem,env(safe-area-inset-right))}
  h1{font-size:clamp(1.15rem,5.4vw,1.7rem)}
  .tabs label{font-size:.92rem}
  .panel{padding-top:1rem}
}
@media (max-width:480px){
  .lead{font-size:1.05rem}
  .list a{padding:.8rem .9rem}
  .vol{grid-template-columns:1fr 3rem}
  .vol-t{grid-column:1/-1}
}
@media (orientation:portrait){.wall{object-position:72% 50%}}
@media (max-height:520px){
  main{padding-top:max(.5rem,env(safe-area-inset-top));padding-bottom:.4rem}
  h1{font-size:1.1rem;margin-bottom:.3rem}
  .tabs label{padding:.35rem .7rem}
  .panel{padding:.7rem .2rem 1rem}
  .lead{font-size:1rem}
  .gt{font-size:clamp(1.6rem,8vh,2.4rem)}
}
.rot{display:none;margin-top:.5rem;color:var(--dim);font-size:.8rem;letter-spacing:.05em}
.has-op .rot{color:#6b7399}
@media (orientation:portrait) and (max-width:820px){.rot{display:block}}
html:not(.loading) .rot{animation:rotfade 9s ease forwards}
@keyframes rotfade{0%,75%{opacity:1}100%{opacity:0}}
@media (prefers-reduced-motion:reduce){html:not(.loading) .rot{animation:none}}
"""


def wallpaper_items() -> list:
    """WALLPAPERS のうち、ファイルが実在するものを (名前, ファイル名, 説明, Path) にする"""
    out = []
    for title, fname, note in _rows(WALLPAPERS):
        f = SIRYOU_DIR / fname
        if f.is_file() and f.suffix.lower() in VIDEO_EXT | IMAGE_EXT:
            out.append((title, fname, note, f))
    return out


def find_wallpaper():
    """siryou の中から、最初に使う壁紙ファイルを探す。なければ None。"""
    if not SIRYOU_DIR.is_dir():
        return None
    if WALLPAPER:
        p = SIRYOU_DIR / WALLPAPER
        return p if p.is_file() else None
    items = wallpaper_items()
    if items:
        return items[0][3]
    for f in sorted(SIRYOU_DIR.iterdir()):
        if f.is_file() and f.stem.lower() in ("wallpaper", "壁紙") \
                and f.suffix.lower() in VIDEO_EXT | IMAGE_EXT:
            return f
    return None


def wallpaper_html() -> str:
    f = find_wallpaper()
    if f is None:
        return ""
    # 相対パス + URLエンコード (日本語のファイル名でも動く)
    src = f"{SIRYOU_BASE}/{quote(f.name)}"
    if f.suffix.lower() in VIDEO_EXT:
        # スマホで自動再生するには muted + playsinline が必須
        plain = (
            f'<video class="wall" src="{src}" autoplay muted loop playsinline '
            f'preload="auto" disablepictureinpicture aria-hidden="true"></video>'
        )
        if ENABLE_LOADING_GATE:
            # JSが全部ダウンロードしてから src に入れる (二重に読み込まないよう、ここでは src を書かない)。
            # JSが使えない環境では noscript の方が使われる
            tag = (
                f'<video class="wall" data-src="{src}" data-size="{f.stat().st_size}" muted loop playsinline '
                f'preload="none" disablepictureinpicture aria-hidden="true"></video>'
                f"<noscript>{plain}</noscript>"
            )
        else:
            tag = plain
    else:
        tag = f'<img class="wall" src="{src}" alt="" aria-hidden="true">'
    return tag + f'<div class="wall-shade" style="--shade:{WALL_SHADE}"></div>'


def find_op():
    """入場画面の動画と静止画を探す。(動画, 静止画) どちらも無ければ None。"""
    if not SIRYOU_DIR.is_dir():
        return None, None

    def pick(name, stems, exts):
        if name:
            p = SIRYOU_DIR / name
            return p if p.is_file() else None
        for f in sorted(SIRYOU_DIR.iterdir()):
            if f.is_file() and f.stem.lower() in stems and f.suffix.lower() in exts:
                return f
        return None

    video = pick(OP_VIDEO, ("op", "オープニング"), VIDEO_EXT)
    still = pick(OP_STILL, ("logo", "ロゴ"), IMAGE_EXT)
    return video, still


def op_html() -> str:
    video, still = find_op()
    if video is None:
        return ""
    src = f"{SIRYOU_BASE}/{quote(video.name)}"
    # 音楽が有効なときは、許可画面が終わってから JS が再生する (許可画面の裏で先に再生が進まないように)
    autoplay = "" if ENABLE_SOUND else " autoplay"
    preload = "none" if ENABLE_SOUND else "auto"  # 許可画面のあいだは読み込まない
    tags = (
        f'<video class="op-video" src="{src}"{autoplay} muted playsinline '
        f'preload="{preload}" disablepictureinpicture aria-hidden="true"></video>'
    )
    if still is not None:
        tags += f'<img class="op-still" src="{SIRYOU_BASE}/{quote(still.name)}" alt="" aria-hidden="true" loading="lazy">'
    return f'<span class="op">{tags}</span>'


def page_title(path: Path) -> str:
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:4000]
        m = re.search(r"<title>(.*?)</title>", head, re.I | re.S)
        if m and m.group(1).strip():
            return m.group(1).strip()
    except OSError:
        pass
    return path.stem


def page_desc(path: Path) -> str:
    """<meta name="description"> があればその文、なければファイル名"""
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:4000]
        m = re.search(r'<meta\s+name="description"\s+content="(.*?)"', head, re.I | re.S)
        if m and m.group(1).strip():
            return m.group(1).strip()
    except OSError:
        pass
    return path.name


def link_item(href: str, name: str, desc: str, external: bool) -> str:
    attrs = ' target="_blank" rel="noopener noreferrer"' if external else ""
    d = f'<span class="desc">{html.escape(desc)}</span>' if desc else ""
    return (
        f'<li><a href="{html.escape(href, quote=True)}"{attrs}>'
        f'<span class="name">{html.escape(name)}</span>{d}</a></li>'
    )


def pages_html() -> str:
    PAGES_DIR.mkdir(exist_ok=True)
    items = [
        # 相対パスにしておくと、ユーザーサイトでもプロジェクトサイトでも動く
        link_item(f"pages/{p.name}", page_title(p), page_desc(p), False)
        for p in sorted(PAGES_DIR.glob("*.html"))
    ]
    if not items:
        return '<li class="empty">pages フォルダに .html を置いて build.py を実行すると、お遊びコーナーに並びます。</li>'
    return "".join(items)


def channels_html() -> str:
    try:
        data = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = []
    items = []
    for c in data:
        url = str(c.get("url", ""))
        if not url.startswith(("http://", "https://")):
            continue  # javascript: などを弾く
        items.append(link_item(url, str(c.get("name", url)), str(c.get("description", "")), True))
    if not items:
        return '<li class="empty">channels.json にチャンネルを追加して build.py を実行すると、ここに表示されます。</li>'
    return "".join(items)


# 入場画面の下に出る部分: 読み込み中 (ぐるぐる) と、読み込み完了後の「Click to enter」
HINT_HTML = (
    '<span class="hint">'
    '<span class="load" role="status"><span class="spin" aria-hidden="true"></span>'
    '<span class="pct">読み込み中…</span></span>'
    '<span class="ready">'
    '<span class="gt"><span class="click">Click to enter</span><span class="tap">Tap to enter</span></span>'
    '<span class="gs">画面をクリック / タップ</span>'
    '<span class="rot">横画面にすることをお勧めします</span>'
    '</span></span>'
)


def build_page() -> str:
    t = html.escape(SITE_TITLE)
    op = op_html()
    if ENABLE_JS_EFFECT:
        extra_css = JS_CSS + WALL_CSS
        fx_html = f'<canvas id="fx" aria-hidden="true"></canvas>\n<script>{EFFECT_JS}</script>'
    else:
        extra_css = WALL_CSS + '.viewer iframe{min-height:70vh}'
        fx_html = '<div class="grid" aria-hidden="true">' + "<i></i>" * (COLS * ROWS) + "</div>"
    fx_html += "\n<script>" + SCHED_JS.replace("__SCHED_COUNT__", str(max(1, int(SCHED_CLOSE_COUNT_SEC)))).replace("__OPEN_NOTICE__", str(max(1, int(SCHED_OPEN_NOTICE_SEC)))) + "</script>"
    if op and (ENABLE_JS_EFFECT or ENABLE_SOUND):
        fx_html += f"\n<script>{OP_JS}</script>"
    if ENABLE_JS_EFFECT or ENABLE_SOUND:
        fx_html += f"\n<script>{BACK_JS}</script>"
    extra_css += LOAD_CSS + edge_css() + BACK_CSS + VIEW_CSS
    fx_html += f"\n<script>{VIEW_JS}</script>"
    fx_html += "\n<script>" + BTN_ALPHA_JS.replace("__DEF__", str(min(100, max(0, int(BTN_ALPHA_DEFAULT))))) + "</script>"
    if ENABLE_SOUND:
        extra_css += SOUND_CSS
        if motion_map():
            extra_css += motion_css()
    if wallpaper_items() or find_wallpaper() is not None:
        # 壁紙の切り替え。読み込み待ち (LOAD_JS) より前に動いて、選んだ壁紙に差し替える
        fx_html += f'\n<script type="application/json" id="wall-cfg">{wall_cfg_json()}</script>\n<script>{WALL_JS}</script>'
    if ENABLE_LOADING_GATE:
        fx_html += f"\n<script>{LOAD_JS}</script>"
    if ENABLE_UPDATE_NOTICE:
        extra_css += UPDATE_CSS
        fx_html += f"\n<script>{UPDATE_JS}</script>"
    if ENABLE_JS_EFFECT:
        extra_css += CLOSE_CSS
        fx_html += "\n<script>" + CLOSE_JS.replace("__CLOSE_COUNT__", str(max(1, int(CLOSE_COUNT_SEC)))) + "</script>"
    if op:
        extra_css += OP_CSS
        gate = f'<label class="gate has-op" for="enter">\n  {motion_html()}\n  {op}\n  {HINT_HTML}\n</label>'
    else:
        gate = f'<label class="gate" for="enter">\n  {motion_html()}\n  {HINT_HTML}\n</label>'
    loading_boot = (
        "<script>document.documentElement.classList.add('loading');"
        "(window.__perm||Promise.resolve()).then(function(){setTimeout(function(){"
        "document.documentElement.classList.remove('loading')},120000)})</script>\n"
        if ENABLE_LOADING_GATE else ""
    )
    if ENABLE_SOUND:
        sound_boot = (
            "<script>document.documentElement.classList.add('perm-on');"
            "window.__perm=new Promise(function(r){window.__permResolve=r})</script>\n"
        )
        perm_html = perm_html_build()
        sound_radio = (
            '<input type="radio" name="tab" id="t-screen" class="sr">'
            '<input type="radio" name="tab" id="t-sound" class="sr">'
        )
        sound_label = '<label for="t-screen">画面設定</label><label for="t-sound">サウンド設定</label>'
        sound_panel = screen_panel_html() + sound_panel_html()
        sound_js_tag = (
            f'<script type="application/json" id="sound-cfg">{sound_cfg_json()}</script>\n'
            f"<script>{SOUND_JS}</script>\n"
            f"<script>{CURSOR_JS}</script>"
        )
    else:
        sound_boot = perm_html = sound_radio = sound_label = sound_panel = sound_js_tag = ""
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{t}</title>
<meta name="build-id" content="__BUILD_ID__">
<style>{CSS}{extra_css}{MOBILE_CSS}{btn_css()}{VISITS_CSS}{DMD_CSS}{FUKYOU_CSS}{BLOG_CSS}{TABS_CSS}{DEV_CSS}</style>
{sound_boot}{loading_boot}</head>
<body style="--cols:{COLS};--rows:{ROWS}">
<input type="checkbox" id="enter" class="sr" aria-label="サイトに入る">
<input type="radio" name="tab" id="t-home" class="sr" checked>
<input type="radio" name="tab" id="t-pages" class="sr">
<input type="radio" name="tab" id="t-channels" class="sr">
<input type="radio" name="tab" id="t-fukyou" class="sr">
<input type="radio" name="tab" id="t-blog" class="sr">
{sound_radio}
<input type="radio" name="tab" id="t-dev" class="sr">

{gate}

{perm_html}

{wallpaper_html()}
{'<div class="edge" aria-hidden="true"></div>' if EDGE_DARK > 0 else ''}
{fx_html}

<main>
  <h1>{t}</h1>
  <nav class="tabs">
    <label for="t-home">ホーム</label>
    <label for="t-pages">お遊びコーナー</label>
    <label for="t-channels">チャンネル</label>
    <label for="t-fukyou">布教部屋</label>
    <label for="t-blog">ブログ</label>
    {sound_label}
    <!-- 新しいタブを増やすときは、この「開発者機能」より上に足す (開発者機能はいつもいちばん右) -->
    <label for="t-dev" class="t-dev">開発者機能</label>
  </nav>
  <section class="panel p-home">
    {home_html()}
    {visits_html()}
    <label class="back" for="enter" role="button" tabindex="0">オープニング画面に戻る</label>
  </section>
  <section class="panel p-pages"><ul class="list">{pages_html()}</ul>
    <div class="viewer"><div class="vbar"><button type="button" class="vback">← 一覧に戻る</button><span class="vtitle"></span></div>
    <iframe title="お遊びコーナー"></iframe></div></section>
  <section class="panel p-channels"><ul class="list">{channels_html()}</ul></section>
  <section class="panel p-fukyou">{fukyou_html()}</section>
  <section class="panel p-blog">{blog_html()}</section>
  {sound_panel}
  {dev_panel_html()}
</main>
{sound_js_tag}
{visits_tag()}
{dev_tag()}
<script>{DMD_JS}</script>
<script>{FUKYOU_JS}</script>
<script>{TABS_JS}</script>
</body>
</html>
"""


def report_wallpaper() -> None:
    """壁紙が見つかったか、ターミナルに表示する (見つからない原因の手がかり)"""
    f = find_wallpaper()
    if f is not None:
        mb = f.stat().st_size / 1_000_000
        print(f"壁紙: {f.name} を使います ({mb:.1f}MB)")
        if mb > 90:
            print("  ⚠ 90MBを超えています。GitHubは1ファイル100MBまでなので、圧縮してください。")
        return
    print("壁紙: 見つかりませんでした。")
    if not SIRYOU_DIR.is_dir():
        print(f"  ⚠ フォルダがありません: {SIRYOU_DIR}")
        return
    names = [x.name for x in sorted(SIRYOU_DIR.iterdir()) if x.is_file()]
    print(f"  siryou の中身: {names if names else '(空)'}")
    if WALLPAPER:
        print(f'  WALLPAPER = "{WALLPAPER}" と同じ名前のファイルがありません (大文字小文字も区別します)')
    else:
        print('  WALLPAPER が空です。ファイル名を wallpaper.mp4 にするか、WALLPAPER に名前を書いてください')


def compute_build_id(page_html: str) -> str:
    """ページの中身・pages・siryou の全ファイルから、この版の識別子を作る。
    中身が同じなら何度ビルドしても同じ値になる (無駄なコミットが増えない)。"""
    h = hashlib.sha256(page_html.encode("utf-8"))
    for d in (PAGES_DIR, SIRYOU_DIR):
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if f.is_file():
                h.update(f.relative_to(BASE).as_posix().encode("utf-8"))
                with f.open("rb") as fp:
                    for chunk in iter(lambda: fp.read(1 << 20), b""):
                        h.update(chunk)
    return h.hexdigest()[:12]


def report_op() -> None:
    """入場アニメが見つかったか、ターミナルに表示する"""
    video, still = find_op()
    if video is None:
        print("入場アニメ: siryou に op.mp4 が無いので、文字だけの入場画面にします。")
        print("  (作るには  python make_op.py  を実行)")
        return
    print(f"入場アニメ: {video.name} を使います ({video.stat().st_size / 1000:.0f}KB)")
    if still is None:
        print("  ⚠ 静止画 (siryou/logo.png) が無いので、動画が再生できない環境では空白になります。")


if __name__ == "__main__":
    ensure_gitignore()
    # Windowsのコンソール(cp932)で出せない文字 (⚠ など) があっても、落ちずに ? に置き換えて表示する
    for _st in (sys.stdout, sys.stderr):
        try:
            _st.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    page = build_page()
    build_id = compute_build_id(page)
    OUTPUT.write_text(page.replace("__BUILD_ID__", build_id), encoding="utf-8")
    _ver = {"build": build_id, "closed": bool(SITE_CLOSED)}
    _close_at = close_at_iso()
    if _close_at:
        _ver["close_at"] = _close_at
        _open_at = open_at_iso()
        if _open_at:
            _ver["open_at"] = _open_at
    VERSION_FILE.write_text(json.dumps(_ver) + "\n", encoding="utf-8")
    print(f"書き出しました: {OUTPUT} (版: {build_id})")
    if _close_at:
        print(f"計画閉鎖: {_close_at} (日本時間) に閉鎖する予約が入っています (CLOSE_AT)")
        print(f"  閉鎖解除: {_ver.get('open_at') or '未定'}")
    report_wallpaper()
    report_op()
    report_sound()
    report_motion()
    report_site()
    report_fukyou()
    report_blog()
