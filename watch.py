"""
自動デプロイ用の見張り番 (Pythonだけ・標準ライブラリだけ)

VSCodeで build.py / channels.json / pages/ の中身を保存すると、
  1. python build.py を実行して index.html を作り直す
  2. git add → git commit
  3. git push  → GitHub Pages が自動で更新される
  4. 公開サイトに新しい版が出たのを確認したら「サイトが更新されました」と表示する
を自動でやる。

さらに、GitHub 側もずっと見張る:
  ・起動したとき、GitHub と手元を比べて、違いがあれば自動で合わせる
      - GitHub側に新しい変更 (別のPCや GitHub の画面での編集)  → 取り込む。必要なら index.html も作り直す
      - 手元だけにある変更 (まだ送っていない保存・記録)       → GitHub に送る
      - 違いがなければ「差はありません」と出して、何もしない
  ・動いている間も REMOTE_EVERY 秒ごとに GitHub 側を見に行き、変わっていたら同じように取り込む
  ・同じファイルの同じ場所を両方で変えて食い違ったときは、手元の内容を優先する
    (どうしても合わせられないときは、元の状態に戻して理由を表示する。手元のファイルは消えない)
  ・起動時に、公開サイトの版も手元と同じか確認する

使い方 (VSCodeのターミナルで):
  python watch.py          ... 見張りを始める。止めるときは Ctrl+C
  python watch.py --now    ... 起動直後に、変更がなくても1回 index.html を作り直して反映してから見張る

siryou は、GitHub (このサイトのリポジトリ) ではなく、別のリポジトリ「osaito-」に自動で置く:
  ・siryou フォルダ (エクスプローラーの構成はそのまま) に、画像・音楽・動画を入れる/差し替えると、
    このフォルダの中の .siryou_repo/ (osaito- の写し) にコピーして、osaito- に自動で push する
  ・osaito- の GitHub Pages で公開されたのを確認できたら、サイトのHTMLは siryou をそちらから読むようになる
    (その印が siryou_url.txt。自動で作られる)
  ・最初の1回は、いままで GitHub のサイト側に入っていた siryou を、サイト側の管理から外す (手元のファイルは消えない)
  ・osaito- は先に GitHub で作って、Settings → Pages で  Branch: main / (root)  にして Save しておく

事前準備 (最初の1回だけ):
  - このフォルダがGitリポジトリで、GitHubに push できる状態にしておく
    git init / git remote add origin ... / git push -u origin main
  - git が入っていること (git --version で確認)
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent

# build.py や git の出力を UTF-8 で受け取る (Windowsで日本語のエラーが文字化けしないように)
# GIT_TERMINAL_PROMPT=0: パスワード入力待ちで見張り番が止まらないようにする
CHILD_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "GIT_TERMINAL_PROMPT": "0"}

# 見張る対象 (index.html は build.py が作る側なので見張らない)
WATCH = ["build.py", "channels.json", "site_data.json", "home.txt", "fukyou.txt", "blog.txt", "dev_password.txt", "env.txt", "pages", "siryou"]

INTERVAL = 1.0  # 変更を調べる間隔 (秒)
QUIET = 2.0     # 最後の変更からこの秒数おとなしくなったら反映する

REMOTE_EVERY = 30  # GitHub側に新しい変更がないか見に行く間隔 (秒)

# ブログ (note など) に新しい記事が出ていないか見に行く間隔 (秒)。新着があれば index.html を作り直して自動で公開する。
# 0 にすると見に行きません (その場合、新しい記事は build.py / watch.py を手動で動かしたときにしか載りません)
BLOG_EVERY = 600
BLOG_FIRST = 20    # 起動してから最初のチェックまでの秒数 (見張りを止めている間に出た記事を、すぐ拾う)

# GitHub側から取り込んだファイルのうち、これらが変わったときは index.html を作り直して確かめる
SOURCE_NAMES = ("build.py", "channels.json", "site_data.json", "home.txt", "fukyou.txt", "blog.txt")
SOURCE_DIRS = ("pages/", "siryou/")

# 公開サイトのURL。空なら git の送り先 (origin) から自動で決める
# (例: https://github.com/xdnet311491/xdnet311491.github.io.git → https://xdnet311491.github.io/)
SITE_URL = ""
LIVE_EVERY = 5      # 公開サイトを見に行く間隔 (秒)
LIVE_TIMEOUT = 600  # この秒数まで待っても更新されなければあきらめる

# ---------- siryou を別リポジトリ (osaito-) に自動で送る設定 ----------
SIRYOU_SYNC = True                  # False にすると、この機能を使わない (siryou は今まで通りサイト側のリポジトリに入る)
SIRYOU_REPO_NAME = "osaito-"        # 送り先のリポジトリ名 (サイトと同じアカウントの中)
SIRYOU_REPO_URL = ""                # 空なら origin のアカウントから自動 (https://github.com/アカウント/osaito-.git)
SIRYOU_PAGES_URL = ""               # 空なら https://アカウント.github.io/osaito-/siryou
SIRYOU_SUBDIR = "siryou"            # osaito- の中の置き場所 (手元と同じ siryou フォルダ)
SIRYOU_CLONE = BASE / ".siryou_repo"  # osaito- の写しを置く場所 (自動で作られる。GitHub には上がらない)
SIRYOU_MIRROR_DELETE = True         # True: 手元の siryou から消したファイルを osaito- からも消す。False: 消さずに残す
                                    # (消しても osaito- の過去の記録には残るので、戻せる。記録からも消したいときは python purge_history.py osaito)
SIRYOU_MAX_BYTES = 95 * 1024 * 1024  # GitHub は 1ファイル100MBまで。これを超えるファイルは送れないので飛ばして知らせる
SIRYOU_SKIP_SUFFIX = (".tmp", ".part", ".crdownload", ".download")  # ダウンロード途中のファイルは送らない
SIRYOU_PAGES_LIMIT = 900 * 1024 * 1024  # GitHub Pages は全体で1GBまで。これに近づいたら知らせる

_latest_build = None  # いま反映を待っている版 (新しいpushが始まったら古い待ちは終わる)
_offline = False      # GitHubに接続できない状態か (メッセージを何度も出さないための印)
_siryou_pending = False  # osaito- への送信がまだ終わっていない印 (つながったらやり直す)
_siryou_warned = set()   # 同じ警告を何度も出さないための印
_pages_wait_failed = False  # osaito- の公開待ちで時間切れになった印 (次からは長く待たない)


def snapshot() -> dict:
    snap = {}
    for name in WATCH:
        p = BASE / name
        if p.is_file():
            files = [p]
        elif p.is_dir():
            files = [f for f in p.rglob("*") if f.is_file()]
        else:
            files = []
        for f in files:
            try:
                st = f.stat()
                snap[str(f)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return snap


def run(cmd, timeout=None):
    try:
        return subprocess.run(
            cmd, cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=CHILD_ENV, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "時間切れ (通信が遅い可能性)")


def out(r) -> str:
    return r.stderr.strip() or r.stdout.strip()


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def site_url():
    if SITE_URL:
        return SITE_URL.rstrip("/") + "/"
    url = run(["git", "remote", "get-url", "origin"]).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        return None
    user, repo = m.groups()
    if repo.lower() == f"{user}.github.io".lower():
        return f"https://{user}.github.io/"
    return f"https://{user}.github.io/{repo}/"


def local_build_id():
    try:
        return json.loads((BASE / "version.json").read_text(encoding="utf-8")).get("build")
    except (OSError, ValueError):
        return None


def live_build_id(base_url: str):
    """公開サイトの version.json の版を調べる。調べられなければ None"""
    try:
        req = urllib.request.Request(
            f"{base_url}version.json?t={int(time.time() * 1000)}",
            headers={"Cache-Control": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8")).get("build")
    except (urllib.error.URLError, ValueError, OSError):
        return None


def wait_until_live(build: str, base_url: str) -> None:
    """公開サイトの version.json が、いま送った版になるまで待つ (別スレッドで動く)"""
    deadline = time.time() + LIVE_TIMEOUT
    while time.time() < deadline:
        if _latest_build != build:
            return  # もっと新しい版を送ったので、この待ちは終わり
        if live_build_id(base_url) == build:
            log(f"✅ サイトが更新されました: {base_url}")
            return
        time.sleep(LIVE_EVERY)
    if _latest_build == build:
        log("公開サイトの更新をまだ確認できません (反映に時間がかかっているか、URLが違うかもしれません)。")


def watch_live() -> None:
    """いま手元にある版が公開サイトに出るまで、裏で待って知らせる"""
    global _latest_build
    build, base = local_build_id(), site_url()
    if build and base:
        _latest_build = build
        threading.Thread(target=wait_until_live, args=(build, base), daemon=True).start()


def startup_live_check(build: str, base: str) -> None:
    """起動時に1回、公開サイトの版が手元と同じか確かめる (別スレッドで動く)"""
    if live_build_id(base) == build:
        log("公開サイトも手元と同じ版です。")
        return
    log("公開サイトの版が手元と違います (GitHub Pages の反映待ちかもしれません)。反映を待ちます...")
    wait_until_live(build, base)


# ---------- git の小さな道具 ----------
def current_branch():
    b = run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    return None if (not b or b == "HEAD") else b


def head_rev(ref: str = "HEAD"):
    r = run(["git", "rev-parse", "--verify", "-q", ref])
    return r.stdout.strip() if r.returncode == 0 else None


def is_dirty() -> bool:
    return bool(run(["git", "status", "--porcelain"]).stdout.strip())


def ahead_behind(branch: str):
    """(手元だけにある記録の数, GitHub側だけにある記録の数)。GitHub側にまだ無いブランチなら None"""
    r = run(["git", "rev-list", "--left-right", "--count", f"HEAD...origin/{branch}"])
    if r.returncode != 0:
        return None
    try:
        a, b = r.stdout.split()
        return int(a), int(b)
    except ValueError:
        return None


def remote_changed(branch: str):
    """GitHub側のブランチが、手元が知っている状態から進んだか。通信できなければ None (中身は取り込まず、先頭の印だけ比べる)"""
    r = run(["git", "ls-remote", "origin", f"refs/heads/{branch}"], timeout=30)
    if r.returncode != 0:
        return None
    parts = r.stdout.split()
    if not parts:
        return False
    return parts[0] != head_rev(f"origin/{branch}")


def needs_rebuild(names) -> bool:
    return any(n in SOURCE_NAMES or n.startswith(SOURCE_DIRS) for n in names)


def push_branch(branch: str) -> bool:
    # -u: 初回でも送り先 (upstream) を自動で設定して push する
    r = run(["git", "push", "-u", "origin", branch])
    if r.returncode != 0:
        log("push に失敗。GitHub側の変更を取り込んでもう一度試します...")
        # index.html はbuild.pyが作るものなので、ぶつかったらこちらの内容を優先する
        pr = run(["git", "pull", "--rebase", "-X", "theirs", "origin", branch])
        if pr.returncode != 0:
            run(["git", "rebase", "--abort"])  # 中途半端な状態を残さず元に戻す
            log("自動では取り込めませんでした。元の状態に戻してあります:")
            print(out(pr))
            return False
        r = run(["git", "push", "-u", "origin", branch])
        if r.returncode != 0:
            log("push できませんでした:")
            print(out(r))
            return False
    return True


def pull_remote(branch: str):
    """手元に保存していない変更がない状態で、GitHub側の新しい変更を取り込む。
    成功なら「変わったファイル名のリスト」、失敗なら None (失敗したときは元の状態に戻す)"""
    old = head_rev()
    pr = run(["git", "pull", "--rebase", "-X", "theirs", "origin", branch], timeout=180)
    if pr.returncode != 0:
        run(["git", "rebase", "--abort"])
        log("GitHub側の変更を自動では取り込めませんでした。元の状態に戻してあります:")
        print(out(pr))
        return None
    new = head_rev()
    if not old or not new or old == new:
        return []
    d = run(["git", "diff", "--name-only", old, new])
    return [x for x in d.stdout.splitlines() if x]


# ---------- siryou → osaito- (別リポジトリ) ----------
def github_user():
    url = run(["git", "remote", "get-url", "origin"]).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+)/", url)
    return m.group(1) if m else None


def siryou_repo_url() -> str:
    if SIRYOU_REPO_URL:
        return SIRYOU_REPO_URL
    user = github_user()
    return f"https://github.com/{user}/{SIRYOU_REPO_NAME}.git" if user else ""


def siryou_pages_url() -> str:
    if SIRYOU_PAGES_URL:
        return SIRYOU_PAGES_URL.rstrip("/")
    user = github_user()
    return f"https://{user}.github.io/{SIRYOU_REPO_NAME}/{SIRYOU_SUBDIR}" if user else ""


def sg(args, timeout=None):
    """osaito- の写し (.siryou_repo) の中で git を動かす"""
    return run(["git", "-C", str(SIRYOU_CLONE)] + args, timeout=timeout)


def warn_once(key: str, msg: str) -> None:
    if key not in _siryou_warned:
        _siryou_warned.add(key)
        log(msg)


def ensure_gitignore(lines) -> bool:
    """.gitignore に無い行を足す。足したら True (CRLF/LFは今のファイルに合わせる)"""
    p = BASE / ".gitignore"
    try:
        raw = p.read_bytes().decode("utf-8-sig")
    except OSError:
        raw = ""
    eol = "\r\n" if "\r\n" in raw or not raw else "\n"
    have = {x.strip() for x in raw.splitlines()}
    add = [x for x in lines if x not in have]
    if not add:
        return False
    if raw and not raw.endswith(("\n", "\r")):
        raw += eol
    p.write_bytes((raw + eol.join(add) + eol).encode("utf-8"))
    return True


def ensure_siryou_clone() -> bool:
    """osaito- の写しを用意する (最初の1回だけ clone)。使える状態なら True"""
    ensure_gitignore([".siryou_repo/"])   # サイト側のGitが、写しの中身を拾ってしまわないように先に入れる
    if (SIRYOU_CLONE / ".git").exists():
        return True
    url = siryou_repo_url()
    if not url:
        warn_once("nourl", "osaito- の場所を決められません (git の送り先 origin が GitHub ではないようです)。watch.py の SIRYOU_REPO_URL に書いてください。")
        return False
    if SIRYOU_CLONE.exists() and any(SIRYOU_CLONE.iterdir()):
        warn_once("notempty", f"{SIRYOU_CLONE.name} フォルダが空ではないのに Git になっていません。中身を確認して、不要なら削除してください。")
        return False
    log(f"osaito- をこのフォルダの中 ({SIRYOU_CLONE.name}/) に取り込みます (最初の1回だけ)...")
    r = run(["git", "clone", url, str(SIRYOU_CLONE)], timeout=1800)
    if r.returncode != 0:
        log(f"osaito- を取り込めませんでした。GitHubに「{SIRYOU_REPO_NAME}」リポジトリがあるか、名前が合っているか確認してください:")
        print(out(r))
        return False
    sg(["config", "core.autocrlf", "false"])
    sg(["config", "core.quotepath", "false"])
    return True


def siryou_branch() -> str:
    """osaito- 側のブランチ名。まだ空のリポジトリなら main を作る"""
    b = sg(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if sg(["rev-parse", "--verify", "-q", "HEAD"]).returncode != 0:   # まだ1件も記録がない
        sg(["checkout", "-B", "main"])
        return "main"
    return b if b and b != "HEAD" else "main"


def mirror_siryou():
    """手元の siryou → 写し (.siryou_repo/siryou) にコピー。(新しく入れたファイル, 差し替えたファイル) を返す"""
    src_root = BASE / "siryou"
    dst_root = SIRYOU_CLONE / SIRYOU_SUBDIR
    added, updated, seen, total = [], [], set(), 0
    for f in sorted(src_root.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(src_root)
        if any(part.startswith(".") for part in rel.parts) or f.suffix.lower() in SIRYOU_SKIP_SUFFIX:
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        seen.add(rel.as_posix())
        if st.st_size > SIRYOU_MAX_BYTES:
            warn_once(f"big:{rel}", f"⚠ {rel} は {st.st_size / 1048576:.0f}MB あり、GitHub の1ファイル100MBの上限を超えるので送れません。python shrink.py で軽くしてください。")
            continue
        total += st.st_size
        d = dst_root / rel
        if d.is_file():
            ds = d.stat()
            if ds.st_size == st.st_size and abs(ds.st_mtime - st.st_mtime) < 2:
                continue   # 同じ (大きさも更新時刻も同じ) なら、コピーしない
            kind = updated
        else:
            kind = added
        try:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)
        except OSError as e:
            log(f"⚠ {rel} をコピーできませんでした (使用中かもしれません)。次の保存のときにやり直します: {e}")
            continue
        kind.append(rel.as_posix())
    if SIRYOU_MIRROR_DELETE and dst_root.is_dir():
        gone = [d for d in sorted(dst_root.rglob("*")) if d.is_file() and d.relative_to(dst_root).as_posix() not in seen]
        if gone and not seen:
            # 手元の siryou が空 (ドライブが外れている・フォルダを入れ替え中など) のときに、全部消してしまわないため
            warn_once("empty-local", "⚠ 手元の siryou にファイルが1つもないので、osaito- からは何も消しません (間違いで全部消えるのを防ぐため)。")
        else:
            for d in gone:
                try:
                    d.unlink()
                    log(f"手元から無くなったので osaito- からも消します: {d.relative_to(dst_root).as_posix()}")
                except OSError:
                    pass
            for d in sorted(dst_root.rglob("*"), reverse=True):   # 空になったフォルダも片付ける
                try:
                    if d.is_dir() and not any(d.iterdir()):
                        d.rmdir()
                except OSError:
                    pass
    if total > SIRYOU_PAGES_LIMIT:
        warn_once("pages-limit", f"⚠ siryou の合計が {total / 1048576:.0f}MB です。GitHub Pages は全体で1GBまでなので、そろそろ上限です (python shrink.py で軽くできます)。")
    return added, updated


def push_siryou_repo() -> bool:
    """写しの変更を commit して osaito- に push する。送れた (送るものが無かった) なら True"""
    sg(["add", "-A"])
    committed = False
    if sg(["status", "--porcelain"]).stdout.strip():
        r = sg(["commit", "-m", f"auto: update {datetime.now():%Y-%m-%d %H:%M:%S}"])
        if r.returncode != 0:
            log("osaito- 側の commit に失敗:")
            print(out(r))
            return False
        committed = True
    branch = siryou_branch()
    has_up = sg(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"]).returncode == 0
    ahead = sg(["rev-list", "--count", "@{u}..HEAD"]).stdout.strip() if has_up else "1"
    if not (committed or _siryou_pending or not has_up or ahead not in ("", "0")):
        return True   # 送るものが無い
    log("osaito- に送っています (ファイルが大きいと時間がかかります)...")
    r = sg(["push", "-u", "origin", branch])
    if r.returncode != 0:
        log("osaito- への push に失敗。向こうの変更を取り込んでもう一度試します...")
        pr = sg(["pull", "--rebase", "-X", "theirs", "origin", branch])
        if pr.returncode != 0:
            sg(["rebase", "--abort"])
            log("自動では取り込めませんでした (通信できていないか、osaito- の中身が食い違っています):")
            print(out(pr))
            return False
        r = sg(["push", "-u", "origin", branch])
        if r.returncode != 0:
            log("osaito- に送れませんでした:")
            print(out(r))
            return False
    return True


def siryou_file_live(base: str, name: str) -> bool:
    """osaito- の公開サイトに、そのファイルが出ているか (先頭1バイトだけ取りに行く)"""
    try:
        req = urllib.request.Request(
            f"{base}/{urllib.parse.quote(name)}?t={int(time.time() * 1000)}",
            headers={"Range": "bytes=0-0", "Cache-Control": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status in (200, 206)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_siryou_live(base: str, names, timeout: int) -> bool:
    """names (最大3個) が osaito- の公開サイトに出るまで待つ。出たら True"""
    names = list(names)[:3]
    deadline, last = time.time() + timeout, 0.0
    while time.time() < deadline:
        if all(siryou_file_live(base, n) for n in names):
            return True
        if time.time() - last >= 30:
            last = time.time()
            log("osaito- の公開 (GitHub Pages) を待っています...")
        time.sleep(5)
    return False


def sync_siryou():
    """手元の siryou を osaito- に合わせる。None=対象なし、True=送れた (送るものが無かった)、False=送れなかった"""
    global _siryou_pending
    if not (BASE / "siryou").is_dir():
        return None
    if not ensure_siryou_clone():
        return False
    siryou_branch()
    added, updated = mirror_siryou()
    if added or updated:
        log(f"siryou の変更を osaito- に反映します (新規 {len(added)} 件 / 差し替え {len(updated)} 件)")
    ok = push_siryou_repo()
    _siryou_pending = not ok
    base = siryou_pages_url()
    if ok and added and base and (BASE / "siryou_url.txt").is_file():
        # すでに osaito- から読んでいるサイトに、新しいファイルが「まだ公開されていない」状態で出ないよう、少しだけ待つ
        if not wait_siryou_live(base, added, 180):
            log("新しいファイルがまだ osaito- の公開サイトに出ていません (反映に少し時間がかかっているだけかもしれません)。")
    return ok


def siryou_page_refs():
    """pages/ の中に、siryou/ を直接指している書き方がないか探す。[(ファイル, 行番号)]"""
    found = []
    pages = BASE / "pages"
    if not pages.is_dir():
        return found
    for f in sorted(pages.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".html", ".htm", ".js", ".css", ".json", ".txt", ".md"):
            continue
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            # 「"siryou/」「../siryou/」「/siryou/」のような書き方だけ拾う (https://…/osaito-/siryou/ のような完全なURLは対象外)
            if re.search(r"""(?:["'(=\s,]|\.\./|\./)/?siryou/""", line, re.I):
                found.append((f.relative_to(BASE).as_posix(), i))
    return found


def activate_siryou_url() -> bool:
    """osaito- の公開を確かめて、siryou_url.txt (サイトが siryou を読む場所) を作る。使える状態なら True"""
    flag = BASE / "siryou_url.txt"
    base = siryou_pages_url()
    if not base:
        return False
    try:
        cur = flag.read_text(encoding="utf-8-sig").strip().rstrip("/")
    except OSError:
        cur = ""
    if cur == base:
        return True
    names = [f.relative_to(BASE / "siryou").as_posix() for f in sorted((BASE / "siryou").rglob("*"))
             if f.is_file() and not any(p.startswith(".") for p in f.relative_to(BASE / "siryou").parts)
             and (SIRYOU_CLONE / SIRYOU_SUBDIR / f.relative_to(BASE / "siryou")).is_file()]
    if not names:
        return False
    global _pages_wait_failed
    log("osaito- の公開 (GitHub Pages) を確認します。初回は数分かかることがあります..." if not _pages_wait_failed else "osaito- の公開を確認します...")
    if not wait_siryou_live(base, names, 10 if _pages_wait_failed else LIVE_TIMEOUT):
        _pages_wait_failed = True
        log(f"osaito- の公開サイトで siryou のファイルがまだ見えません ({base}/...)。")
        log(f"  → GitHub の {SIRYOU_REPO_NAME} リポジトリで Settings → Pages を開き、Branch を  main / (root)  にして Save してください。")
        log("  それまでは今まで通りの形 (サイト側の siryou) で公開を続けます。設定したあと、siryou に何か保存するか watch.py を起動し直すと続きをやります。")
        return False
    _pages_wait_failed = False
    flag.write_text(base + "\n", encoding="utf-8")
    log(f"siryou_url.txt を作りました。サイトは siryou を {base}/ から読みます。")
    return True


def untrack_siryou_in_main() -> None:
    """サイト側のリポジトリから siryou を外す (手元のファイルは残す)。osaito- に移ったあとにだけ呼ぶ"""
    ensure_gitignore(["siryou/", ".siryou_repo/"])
    if run(["git", "ls-files", "siryou"]).stdout.strip():
        r = run(["git", "rm", "-r", "--cached", "-q", "--ignore-unmatch", "siryou"])
        if r.returncode == 0:
            log("siryou を、サイト側のリポジトリの管理から外しました (手元のファイルは消えません。osaito- に移っています)。")
        else:
            log("siryou を管理から外せませんでした:")
            print(out(r))


def siryou_step() -> None:
    """siryou を osaito- に送り、準備ができていれば、サイト側から siryou を外す"""
    if not SIRYOU_SYNC:
        return
    ok = sync_siryou()
    if not ok:
        return
    if not activate_siryou_url():
        return
    refs = siryou_page_refs()
    if refs:
        shown = ", ".join(f"{f} の{n}行目" for f, n in refs[:6]) + (f" ほか{len(refs) - 6}か所" if len(refs) > 6 else "")
        warn_once("pagerefs", f"⚠ pages の中に siryou/ を直接指している書き方があります ({shown})。\n"
                  "  siryou をサイト側から外すと、そこが表示できなくなるので、まだ外していません (今まで通り公開は続きます)。\n"
                  f"  該当の書き方を、{siryou_pages_url()}/ファイル名 に書き換えるか、Claudeに相談してください。直ったら自動で続きをやります。")
        return
    untrack_siryou_in_main()


# ---------- ブログの新着チェック ----------
BLOG_IGNORE = ["blog_img/", "blog_feed_cache.json"]   # GitHub (容量) に上げないもの


def untrack_blog_files() -> None:
    """ブログ画像のコピーと記事の控えを、Gitの管理から外す (手元のファイルは消えない)。すでに履歴に入った分は消えない"""
    ensure_gitignore(BLOG_IGNORE)
    if run(["git", "ls-files", "blog_img", "blog_feed_cache.json"]).stdout.strip():
        r = run(["git", "rm", "-r", "--cached", "-q", "--ignore-unmatch", "blog_img", "blog_feed_cache.json"])
        if r.returncode == 0:
            log("blog_img と blog_feed_cache.json を、Gitの管理から外しました (手元のファイルは消えません)。")
        else:
            log("blog_img / blog_feed_cache.json を管理から外せませんでした:")
            print(out(r))


_blog_warned = False


def check_blog() -> bool:
    """build.py を動かして、ブログに新着があって index.html が変わったら公開する。公開したら True"""
    global _blog_warned
    r = run([sys.executable, "build.py"], timeout=600)
    if r is None or r.returncode != 0:
        if not _blog_warned:
            _blog_warned = True
            log("ブログの新着チェックで build.py がエラーになりました (次回また試します):")
            print((r.stderr.strip() or r.stdout.strip()) if r is not None else "時間切れ")
        return False
    _blog_warned = False
    untrack_blog_files()
    if not run(["git", "status", "--porcelain"]).stdout.strip():
        return False                       # 新着なし (index.html が前と同じ)
    log("ブログに新しい記事 (または変更) がありました。公開します...")
    return deploy()


# ---------- 自動デプロイ (手元の保存 → GitHub) ----------
def deploy() -> bool:
    log("変更を検知。index.html を作り直します...")
    siryou_step()   # 先に siryou を osaito- に送る (サイト側が読みに行く先を、先に用意しておく)
    r = run([sys.executable, "build.py"])
    if r.returncode != 0:
        log("build.py でエラー。GitHubには送りません:")
        print(r.stderr.strip() or r.stdout.strip())
        return False

    untrack_blog_files()   # ブログ画像・控えは、GitHubの容量を使わないよう上げない
    run(["git", "add", "-A"])
    if not run(["git", "status", "--porcelain"]).stdout.strip():
        log("GitHubに送る変更はありませんでした。")
        return True

    r = run(["git", "commit", "-m", f"auto: update {datetime.now():%Y-%m-%d %H:%M:%S}"])
    if r.returncode != 0:
        log("commit に失敗:")
        print(r.stderr.strip() or r.stdout.strip())
        return False

    branch = current_branch()
    if not branch:
        log("Gitが「ブランチに乗っていない状態」です (rebase の途中など)。")
        log("ターミナルで  git rebase --abort  を実行してから、もう一度保存してください。")
        return False

    if not push_branch(branch):
        return False

    log("GitHubに反映しました。公開サイトの更新を待っています...")
    watch_live()
    return True


# ---------- GitHub側との比べ合わせ (起動時 + 見張り中) ----------
def sync(branch: str, first: bool = False) -> None:
    """GitHub と手元を比べて、違いがあれば自動で合わせる。違いがなければ何もしない"""
    r = run(["git", "fetch", "origin", branch], timeout=120)
    if r.returncode != 0:
        log("GitHubに接続できないので、差の確認はあとでやり直します:")
        print(out(r))
        return
    ab = ahead_behind(branch)
    if ab is None:
        if first:
            log("GitHub側にこのブランチがまだありません (初回の送信が必要です)。")
        ab = (0, 0)
    ahead, behind = ab
    dirty = is_dirty()

    if not (ahead or behind or dirty):
        if first:
            log("GitHubと手元に差はありません。")
        return

    if dirty:
        log("手元に、まだGitHubへ送っていない変更があります。送ります" + (f" (GitHub側にも新しい変更が {behind} 件あります)" if behind else "") + "...")
        deploy()   # 保存 → commit → push。GitHub側が先に進んでいたら、取り込んでからやり直す
        if behind:
            log("GitHub側の変更を取り込んだので、念のため index.html を作り直して確かめます...")
            deploy()
        return

    if behind:
        log(f"GitHub側に新しい変更が {behind} 件あります。取り込みます...")
        names = pull_remote(branch)
        if names is None:
            return
        if names:
            log(f"取り込みました ({len(names)} ファイル):")
            for n in names[:8]:
                print(f"    {n}")
            if len(names) > 8:
                print(f"    ... ほか {len(names) - 8} ファイル")
        if needs_rebuild(names):
            log("取り込んだ内容で index.html を作り直して確かめます...")
            deploy()   # 同じ内容なら「送る変更はありません」で終わる

    ab = ahead_behind(branch)
    if ab and ab[0] > 0:
        log(f"手元だけにある記録が {ab[0]} 件あります。GitHubに送ります...")
        if push_branch(branch):
            log("GitHubに反映しました。公開サイトの更新を待っています...")
            watch_live()


def check_remote() -> bool:
    """見張り中の定期確認。GitHub側に新しい変更があれば取り込んで True を返す"""
    global _offline
    branch = current_branch()
    if not branch:
        return False
    changed = remote_changed(branch)
    if changed is None:
        if not _offline:
            _offline = True
            log("GitHubに接続できません。つながるまで、手元の保存だけ見張ります。")
        return False
    if _offline:
        _offline = False
        log("GitHubにつながりました。")
    if changed:
        sync(branch)
        return True
    return False


def main() -> None:
    global _latest_build
    if shutil.which("git") is None:
        sys.exit("git が見つかりません。Gitをインストールしてください。")
    if not (BASE / ".git").exists():
        sys.exit("このフォルダはGitリポジトリではありません。先に git init と最初のpushをしてください。")

    git_dir = BASE / ".git"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        sys.exit("Gitがrebaseの途中で止まっています。  git rebase --abort  を実行してからやり直してください。")

    branch = current_branch()
    if not branch:
        sys.exit("Gitが「ブランチに乗っていない状態」です。  git switch main  などでブランチに戻ってから、もう一度起動してください。")

    log("起動しました。GitHubと手元を比べています...")
    if SIRYOU_SYNC:
        log("siryou と osaito- を比べています...")
        siryou_step()
    sync(branch, first=True)

    if "--now" in sys.argv:
        deploy()

    build, base = local_build_id(), site_url()
    if build and base:
        _latest_build = build
        threading.Thread(target=startup_live_check, args=(build, base), daemon=True).start()

    prev = snapshot()
    changed_at = None
    last_remote = time.time()
    last_blog = time.time() - BLOG_EVERY + BLOG_FIRST if BLOG_EVERY else None
    log(f"見張り開始。保存すると自動でGitHubに反映します。GitHub側の変更も {REMOTE_EVERY} 秒ごとに確認します (Ctrl+Cで終了)")
    if BLOG_EVERY:
        log(f"ブログの新着も {BLOG_EVERY // 60} 分ごとに確認して、あれば自動で公開します。")

    try:
        while True:
            time.sleep(INTERVAL)
            cur = snapshot()
            if cur != prev:
                prev = cur
                changed_at = time.time()
                continue
            if changed_at is not None and time.time() - changed_at >= QUIET:
                changed_at = None
                deploy()
                prev = snapshot()
                continue
            # 手元に「保存したてで、まだ反映していない変更」がないときだけ、GitHub側を見に行く
            if changed_at is None and time.time() - last_remote >= REMOTE_EVERY:
                last_remote = time.time()
                if check_remote():
                    prev = snapshot()   # 取り込みで変わったファイルを、自分の保存と勘違いしない
                if SIRYOU_SYNC and _siryou_pending and not _offline:
                    deploy()            # osaito- に送れていなかった分を、つながったのでやり直す
                    prev = snapshot()
            # ブログの新着チェック (保存したてで反映待ちの変更がないときだけ)
            if changed_at is None and last_blog is not None and time.time() - last_blog >= BLOG_EVERY:
                last_blog = time.time()
                check_blog()
                prev = snapshot()
    except KeyboardInterrupt:
        log("終了します。")


if __name__ == "__main__":
    main()
