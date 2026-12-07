import json
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

def fetch_json(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    })
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read().decode('utf-8'))

def download_contest(c):
    cid = c["id"]
    for url in [
        f"https://atcoder.jp/contests/{cid}/results/json",
        f"https://atcoder.jp/contests/{cid}/standings/json"
    ]:
        try:
            data = fetch_json(url)
            rows = data if isinstance(data, list) else data.get("StandingsData", [])
            if rows:
                return cid, rows
        except Exception:
            pass
    return cid, []

def main():
    t0 = time.time()
    print("C++コンパイル中...", flush=True)
    subprocess.run(["g++", "-O3", "recalc.cpp", "-o", "recalc_bin"], check=True)

    print("コンテスト一覧を取得中...", flush=True)
    contests = fetch_json("https://kenkoooo.com/atcoder/resources/contests.json")
    abc430 = next((c for c in contests if c["id"] == "abc430"), None)
    start_epoch = abc430["start_epoch_second"] if abc430 else 1760000000

    target_contests = [
        c for c in contests
        if c["start_epoch_second"] >= start_epoch
        and c["rate_change"] != "-"
        and c["id"].startswith(("abc", "arc", "agc"))
    ]
    target_contests.sort(key=lambda x: x["start_epoch_second"])
    print(f"対象コンテスト数: {len(target_contests)}件（並列ダウンロード開始）", flush=True)

    # 8並列で高速ダウンロード
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(download_contest, target_contests))

    print(f"ダウンロード完了 [{time.time() - t0:.1f}s] -> C++へデータ転送中...", flush=True)

    user_to_idx = {}
    user_init_old = []
    contest_blocks = []

    for cid, rows in results:
        alive = [
            r for r in rows
            if r.get("IsRated") and r.get("UserScreenName") and not r.get("UserIsDeleted")
        ]
        if not alive:
            continue
        rank_key = "Place" if "Place" in alive[0] else "Rank"
        alive.sort(key=lambda x: x[rank_key])

        def_aperf = 1200.0 if cid.startswith("abc") else (1600.0 if cid.startswith("arc") else 2000.0)
        cap = 2400 if cid.startswith("abc") else (3200 if cid.startswith("arc") else 9999)

        lines = [f"{cid.upper()} {def_aperf} {cap} {len(alive)}"]
        for r in alive:
            uid = r["UserScreenName"]
            if uid not in user_to_idx:
                user_to_idx[uid] = len(user_to_idx)
                user_init_old.append(r.get("OldRating", 0))
            uidx = user_to_idx[uid]
            old_rank = r[rank_key]
            old_perf = r.get("Performance", 0)
            old_rate = r.get("NewRating", r.get("Rating", 0))
            lines.append(f"{uidx} {old_rank} {old_perf} {old_rate}")
        contest_blocks.append("\n".join(lines))

    # C++標準入力データ構築
    header = [f"{len(user_to_idx)} {len(contest_blocks)}"]
    users_part = [f"{uid} {user_init_old[idx]}" for uid, idx in user_to_idx.items()]
    cpp_input = "\n".join(header + users_part + contest_blocks) + "\n"

    print(f"C++計算実行中（ユーザー数: {len(user_to_idx)}人）...", flush=True)
    proc = subprocess.run(
        ["./recalc_bin"],
        input=cpp_input.encode("utf-8"),
        capture_output=True,
        check=True
    )

    cpp_json = json.loads(proc.stdout.decode("utf-8"))
    jst = timezone(timedelta(hours=9))
    cpp_json["updated_at"] = datetime.now(jst).strftime("%Y-%m-%d %H:%M JST")

    with open("recalc_data.json", "w", encoding="utf-8") as f:
        json.dump(cpp_json, f, ensure_ascii=False, separators=(",", ":"))

    print(f"全処理完了！ [{time.time() - t0:.1f}s]", flush=True)

if __name__ == "__main__":
    main()
