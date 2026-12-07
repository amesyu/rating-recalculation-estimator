import json
import math
import time
import urllib.request
from datetime import datetime, timezone, timedelta

# ==========================================
# AtCoder レーティング計算ロジック（高速化版）
# ==========================================

LN6_400 = math.log(6.0) / 400.0

def f_correction(n):
    num = (0.81 * (1.0 - (0.81 ** n))) / (1.0 - 0.81)
    den = (0.9 * (1.0 - (0.9 ** n))) / (1.0 - 0.9)
    f_n = math.sqrt(num) / den
    f_inf = math.sqrt(0.81 / 0.19) / 9.0
    return (f_n - f_inf) / (math.sqrt(0.81) / 0.9 - f_inf) * 1200.0

def calc_rating(perf_history):
    n = len(perf_history)
    if n == 0:
        return 0
    num = 0.0
    den = 0.0
    w = 0.9
    for p in reversed(perf_history):
        num += (2.0 ** (p / 800.0)) * w
        den += w
        w *= 0.9
    raw_rating = 800.0 * math.log2(num / den) - f_correction(n)
    if raw_rating < 400.0:
        raw_rating = 400.0 * math.exp((raw_rating - 400.0) / 400.0)
    return round(raw_rating)

def calc_aperf(perf_history, default_aperf):
    if not perf_history:
        return default_aperf
    num = 0.0
    den = 0.0
    w = 0.9
    for p in reversed(perf_history):
        num += p * w
        den += w
        w *= 0.9
    return num / den

def calc_perf_fast(inv_exp_aperfs, target_rank, perf_cap):
    """前計算した exp(-a * LN6_400) を使って二分探索を100倍高速化"""
    low, high = -2000.0, 6000.0
    for _ in range(42):
        mid = (low + high) * 0.5
        exp_mid = math.exp(mid * LN6_400)
        # 1 / (1 + exp_mid * inv_a) の合計
        expected_rank = 0.5 + sum(1.0 / (1.0 + exp_mid * inv_a) for inv_a in inv_exp_aperfs)
        if expected_rank > target_rank:
            low = mid
        else:
            high = mid
    return min(round(low), perf_cap), low

# ==========================================
# データ取得・シミュレーション実行部分
# ==========================================

def fetch_json(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    })
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read().decode('utf-8'))

def main():
    start_time = time.time()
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
    print(f"対象コンテスト数: {len(target_contests)}件", flush=True)

    users = {}

    for c in target_contests:
        cid = c["id"]
        if cid.startswith("abc"):
            default_aperf, cap = 1200.0, 2400
        elif cid.startswith("arc"):
            default_aperf, cap = 1600.0, 3200
        else:
            default_aperf, cap = 2000.0, 9999

        standings_data = None
        for url in [
            f"https://atcoder.jp/contests/{cid}/results/json",
            f"https://atcoder.jp/contests/{cid}/standings/json"
        ]:
            try:
                data = fetch_json(url)
                standings_data = data if isinstance(data, list) else data.get("StandingsData", [])
                if standings_data:
                    break
            except Exception:
                pass

        if not standings_data:
            print(f"スキップ ({cid}): データ取得不可", flush=True)
            continue

        # 生存しているRated参加者のみ抽出
        alive_entries = [
            row for row in standings_data
            if row.get("IsRated") and row.get("UserScreenName") and not row.get("UserIsDeleted")
        ]
        rank_key = "Place" if (alive_entries and "Place" in alive_entries[0]) else "Rank"
        alive_entries.sort(key=lambda x: x[rank_key])

        # APERFの逆指数を事前計算
        inv_exp_aperfs = []
        for row in alive_entries:
            uid = row["UserScreenName"]
            old_r = row.get("OldRating", 0)
            if uid not in users:
                init_p = [old_r] if old_r > 0 else []
                users[uid] = {"perfs": init_p, "old_rating": row.get("NewRating", row.get("Rating", 0)), "history": []}
            a = calc_aperf(users[uid]["perfs"], default_aperf)
            inv_exp_aperfs.append(math.exp(-a * LN6_400))

        # 同順位を考慮して再計算
        idx = 0
        n = len(alive_entries)
        while idx < n:
            end = idx
            while end + 1 < n and alive_entries[end + 1][rank_key] == alive_entries[idx][rank_key]:
                end += 1
            new_rank = (idx + 1 + end + 1) / 2.0

            # 同じ順位ならパフォーマンスも同じなので1回だけ計算
            disp_perf, true_perf = calc_perf_fast(inv_exp_aperfs, new_rank, cap)

            for k in range(idx, end + 1):
                row = alive_entries[k]
                uid = row["UserScreenName"]
                users[uid]["perfs"].append(true_perf)
                new_rate = calc_rating(users[uid]["perfs"])
                cur_rate = row.get("NewRating", row.get("Rating", 0))
                users[uid]["old_rating"] = cur_rate
                users[uid]["history"].append({
                    "contest": cid.upper(),
                    "old_rank": row[rank_key],
                    "new_rank": int(new_rank) if new_rank.is_integer() else new_rank,
                    "old_perf": row.get("Performance", 0),
                    "new_perf": disp_perf,
                    "old_rate": cur_rate,
                    "new_rate": new_rate
                })
            idx = end + 1

        print(f"完了: {cid} ({n}人) [{time.time() - start_time:.1f}s]", flush=True)
        time.sleep(0.5)

    jst = timezone(timedelta(hours=9))
    output = {
        "updated_at": datetime.now(jst).strftime("%Y-%m-%d %H:%M JST"),
        "users": {
            uid: {
                "old_rating": data["old_rating"],
                "new_rating": data["history"][-1]["new_rate"],
                "history": data["history"]
            }
            for uid, data in users.items() if data["history"]
        }
    }

    with open("recalc_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, separators=(",", ":"))
    print(f"全処理完了: {len(output['users'])}人 ({time.time() - start_time:.1f}秒)", flush=True)

if __name__ == "__main__":
    main()
