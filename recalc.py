import json
import math
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

def fetch_json_with_retry(url, retries=3):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
            with urllib.request.urlopen(req, timeout=20) as res:
                return json.loads(res.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            wait = 2.0 * (attempt + 1)
            print(f"  HTTP {e.code} ({url}) -> {wait}s後にリトライ", flush=True)
            time.sleep(wait)
        except Exception as e:
            wait = 2.0 * (attempt + 1)
            print(f"  通信エラー ({url}): {e} -> {wait}s後にリトライ", flush=True)
            time.sleep(wait)
    return None

def download_contest(cid):
    for url in [
        f"https://atcoder.jp/contests/{cid}/results/json",
        f"https://atcoder.jp/contests/{cid}/standings/json"
    ]:
        data = fetch_json_with_retry(url)
        if data:
            rows = data if isinstance(data, list) else data.get("StandingsData", [])
            if rows:
                return rows
    return []

def estimate_initial_state(old_rating, first_perf, new_rating_after_first):
    """
    ABC430以降に初登場した瞬間の (OldRating, Performance, NewRating) から、
    ABC430以前の参加回数 count と重み付き和を逆算して復元する
    """
    if old_rating <= 0:
        return 0, 0.0, 0.0, 0.0

    # 400未満の逆変換（内部レートへの復元）
    raw_old = old_rating
    if old_rating < 400:
        raw_old = 400.0 + 400.0 * math.log(max(old_rating, 1) / 400.0)

    # 参加回数 k (1〜30) を総当たりして、最初のコンテストの NewRating に最も一致する k を特定
    best_k = 15
    best_diff = 1e9
    best_state = (15, 0.0, 0.0, 0.0)

    for k in range(1, 35):
        num_f = (0.81 * (1.0 - (0.81 ** k))) / 0.19
        den_f = (0.9 * (1.0 - (0.9 ** k))) / 0.10
        f_k = (math.sqrt(num_f) / den_f - (math.sqrt(0.81 / 0.19) / 9.0)) / (math.sqrt(0.81) / 0.9 - (math.sqrt(0.81 / 0.19) / 9.0)) * 1200.0

        # k回参加時点で raw_old になるための定常パフォーマンス P_eq
        p_eq = raw_old + f_k
        r_den = 9.0 * (1.0 - (0.9 ** k))
        r_num = (2.0 ** (p_eq / 800.0)) * r_den
        a_num = p_eq * r_den

        # 1回進めた場合のレートをシミュレーション
        next_k = k + 1
        num_f2 = (0.81 * (1.0 - (0.81 ** next_k))) / 0.19
        den_f2 = (0.9 * (1.0 - (0.9 ** next_k))) / 0.10
        f_k2 = (math.sqrt(num_f2) / den_f2 - (math.sqrt(0.81 / 0.19) / 9.0)) / (math.sqrt(0.81) / 0.9 - (math.sqrt(0.81 / 0.19) / 9.0)) * 1200.0

        next_r_num = 0.9 * (r_num + (2.0 ** (first_perf / 800.0)))
        next_r_den = 0.9 * (r_den + 1.0)
        sim_raw = 800.0 * math.log2(next_r_num / next_r_den) - f_k2
        if sim_raw < 400.0:
            sim_raw = 400.0 * math.exp((sim_raw - 400.0) / 400.0)

        diff = abs(round(sim_raw) - new_rating_after_first)
        if diff < best_diff:
            best_diff = diff
            best_k = k
            best_state = (k, r_num, r_den, a_num)
            if diff == 0:
                break

    return best_state

def main():
    t0 = time.time()
    print("C++コンパイル中...", flush=True)
    subprocess.run(["g++", "-O3", "recalc.cpp", "-o", "recalc_bin"], check=True)

    print("コンテスト一覧を取得中...", flush=True)
    contests = fetch_json_with_retry("https://kenkoooo.com/atcoder/resources/contests.json")
    abc430 = next((c for c in contests if c["id"] == "abc430"), None)
    start_epoch = abc430["start_epoch_second"] if abc430 else 1760000000

    target_contests = [
        c for c in contests
        if c["start_epoch_second"] >= start_epoch
        and c["rate_change"] != "-"
        and c["id"].startswith(("abc", "arc", "agc"))
    ]
    target_contests.sort(key=lambda x: x["start_epoch_second"])
    print(f"対象コンテスト数: {len(target_contests)}件", flush=True)

    results = []
    skipped = []
    for i, c in enumerate(target_contests, 1):
        cid = c["id"]
        rows = download_contest(cid)
        if rows:
            results.append((cid, rows))
        else:
            skipped.append(cid)
        if i % 10 == 0 or i == len(target_contests):
            print(f"進捗: {i}/{len(target_contests)}件 (成功: {len(results)}件, スキップ: {len(skipped)}件) [{time.time() - t0:.1f}s]", flush=True)
        time.sleep(0.8)

    if skipped:
        print(f"スキップされたコンテスト: {', '.join(skipped)}", flush=True)

    user_to_idx = {}
    user_init_states = []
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
            old_r = r.get("OldRating", 0)
            old_perf = r.get("Performance", 0)
            old_rate = r.get("NewRating", r.get("Rating", 0))

            if uid not in user_to_idx:
                user_to_idx[uid] = len(user_to_idx)
                init_state = estimate_initial_state(old_r, old_perf, old_rate)
                user_init_states.append(init_state)

            uidx = user_to_idx[uid]
            old_rank = r[rank_key]
            lines.append(f"{uidx} {old_rank} {old_perf} {old_rate}")
        contest_blocks.append("\n".join(lines))

    header = [f"{len(user_to_idx)} {len(contest_blocks)}"]
    users_part = [
        f"{uid} {st[0]} {st[1]:.10f} {st[2]:.10f} {st[3]:.10f}"
        for uid, st in zip(user_to_idx.keys(), user_init_states)
    ]
    cpp_input = "\n".join(header + users_part + contest_blocks) + "\n"

    print(f"C++計算実行中（ユーザー数: {len(user_to_idx)}人 / コンテスト数: {len(contest_blocks)}件）...", flush=True)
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
