import tkinter as tk
from tkinter import messagebox
import urllib.request
import urllib.error
import json
import os
import subprocess
import time
import webbrowser
import random
import math
import threading


CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stars_cache.json")
CACHE_MAX_AGE = 3600  # 1時間でバックグラウンド更新


def get_gh_token():
    result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gh auth token failed")
    return result.stdout.strip()


def gh_api_get(token, path, accept="application/vnd.github+json"):
    url = f"https://api.github.com{path}"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Accept", accept)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode())


def fetch_all_starred(token):
    repos = []
    page = 1
    while True:
        data = gh_api_get(token, f"/user/starred?per_page=100&page={page}")
        if not data:
            break
        repos.extend(data)
        if len(data) < 100:
            break
        page += 1
    return repos


def load_cache():
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_cache(repos):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"repos": repos, "saved_at": time.time()}, f)
    except Exception:
        pass


def fetch_recent_stargazers(token, owner, repo, stargazers_count, self_login):
    if stargazers_count == 0:
        return []
    # GitHub paginates up to 400 pages max for stargazers
    last_page = min(400, max(1, math.ceil(stargazers_count / 100)))
    data = gh_api_get(
        token,
        f"/repos/{owner}/{repo}/stargazers?per_page=100&page={last_page}",
        accept="application/vnd.github.star+json",
    )
    # oldest-first → last entries are most recent
    others = [
        entry["user"]["login"]
        for entry in data
        if entry["user"]["login"].lower() != self_login.lower()
    ]
    return others


def has_public_stars(token, login):
    try:
        data = gh_api_get(token, f"/users/{login}/starred?per_page=1")
        return len(data) > 0
    except Exception:
        return True  # 確認失敗時は開く側に倒す


def _age_str(seconds):
    if seconds < 60:
        return f"{int(seconds)}秒前"
    if seconds < 3600:
        return f"{int(seconds / 60)}分前"
    return f"{int(seconds / 3600)}時間前"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("GitHub Star Explorer")
        self.resizable(False, False)
        self.geometry("440x210")

        self.token = None
        self.self_login = None
        self.repos = []
        self.index = 0

        self._build_ui()
        threading.Thread(target=self._load, daemon=True).start()

    def _build_ui(self):
        self.status_var = tk.StringVar(value="読み込み中...")
        self.status_lbl = tk.Label(
            self, textvariable=self.status_var, fg="gray", anchor="w"
        )
        self.status_lbl.pack(fill="x", padx=16, pady=(12, 2))

        self.repo_var = tk.StringVar(value="—")
        tk.Label(
            self, textvariable=self.repo_var, font=("", 13, "bold"), anchor="w"
        ).pack(fill="x", padx=16)

        self.progress_var = tk.StringVar(value="")
        tk.Label(
            self, textvariable=self.progress_var, fg="gray", anchor="w"
        ).pack(fill="x", padx=16)

        self.btn = tk.Button(
            self,
            text="3ページを開く  →",
            font=("", 12),
            state="disabled",
            command=self._on_open,
        )
        self.btn.pack(pady=18)

    def _set_status(self, msg, color="gray"):
        self.status_var.set(msg)
        self.status_lbl.config(fg=color)

    # ── background loading ──────────────────────────────────────────────────

    def _load(self):
        try:
            self.token = get_gh_token()
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("認証エラー", f"gh CLI 認証失敗:\n{e}"))
            return

        try:
            user = gh_api_get(self.token, "/user")
            self.self_login = user["login"]
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("エラー", f"ユーザー情報取得失敗:\n{e}"))
            return

        cache = load_cache()
        if cache:
            age = time.time() - cache["saved_at"]
            repos = list(cache["repos"])
            random.shuffle(repos)
            self.repos = repos
            self.index = 0
            label = f"準備完了 (キャッシュ {_age_str(age)}) — {self.self_login}"
            self.after(0, lambda: self._set_status(label, "green"))
            self.after(0, lambda: self.btn.config(state="normal"))
            if age > CACHE_MAX_AGE:
                threading.Thread(target=self._refresh_cache, daemon=True).start()
            return

        self.after(0, lambda: self._set_status("スター済みリポジトリを取得中..."))

        try:
            repos = fetch_all_starred(self.token)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("エラー", f"スター一覧取得失敗:\n{e}"))
            return

        save_cache(repos)
        random.shuffle(repos)
        self.repos = repos
        self.index = 0
        self.after(0, self._on_load_done)

    def _refresh_cache(self):
        try:
            repos = fetch_all_starred(self.token)
            save_cache(repos)
            random.shuffle(repos)
            self.repos = repos
            self.index = 0
            login = self.self_login
            self.after(0, lambda: self._set_status(f"準備完了 (更新済み) — {login}", "green"))
        except Exception:
            pass  # キャッシュが使えるので無視

    def _on_load_done(self):
        self._set_status(f"準備完了 — {self.self_login}", "green")
        self.btn.config(state="normal")

    # ── button handler ──────────────────────────────────────────────────────

    def _on_open(self):
        self._update_labels()
        self.btn.config(state="disabled")
        self._set_status("スター者を検索中...", "#0066cc")
        threading.Thread(target=self._open_pages, daemon=True).start()

    def _open_pages(self):
        repo = self.repos[self.index]
        owner = repo["owner"]["login"]
        name = repo["name"]
        count = repo["stargazers_count"]

        try:
            users = fetch_recent_stargazers(self.token, owner, name, count, self.self_login)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                msg = "レート制限。しばらく待ってください"
            elif e.code == 422:
                msg = "スター数が多すぎてページ取得不可 (422)"
            else:
                msg = f"APIエラー: {e.code}"
            self.after(0, lambda m=msg: self._set_status(m, "red"))
            self.after(0, lambda: self.btn.config(state="normal"))
            return
        except Exception as e:
            self.after(0, lambda m=str(e): self._set_status(f"エラー: {m}", "red"))
            self.after(0, lambda: self.btn.config(state="normal"))
            return

        filtered = []
        for u in reversed(users):
            if has_public_stars(self.token, u):
                filtered.append(u)
            if len(filtered) == 3:
                break
        users = filtered

        if not users:
            self.after(0, lambda: self._finish(skipped=True))
            return

        for login in users:
            webbrowser.open(f"https://github.com/{login}?tab=stars")

        self.after(0, lambda: self._finish(skipped=False))

    def _finish(self, skipped=False):
        total = len(self.repos)
        self.index = (self.index + 1) % total
        if skipped:
            self._set_status("スター者なし", "orange")
        else:
            self._set_status("開きました ✓", "green")
        self.btn.config(state="normal")

    def _update_labels(self):
        if not self.repos:
            return
        self.repo_var.set(self.repos[self.index]["full_name"])
        self.progress_var.set(f"{self.index + 1} / {len(self.repos)} リポジトリ")


if __name__ == "__main__":
    App().mainloop()
