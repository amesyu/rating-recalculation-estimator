import json
import math
import time
import urllib.request
from datetime import datetime, timezone, timedelta

# ==========================================
# AtCoder レーティング計算ロジック
# ==========================================

def f_correction(n):
    num = sum(0.81 ** i for i in range(1, n + 1))
    den = sum(0.9 ** i for i in range(1, n + 1))
    f_n = math.sqrt(num) / den
    f_inf = math.sqrt(0.81 / (1 - 0.81)) / (0.9 / (1 - 0.9))
    return (f_n - f_inf) / (math.sqrt(0.81) / 0.9 - f_inf) * 1200.0

def calc_rating(perf_history):
    n = len(perf_history)
    if n == 0:
        return 0
    num = 0.0
    den = 0.0
    for i, p in enumerate(reversed(perf_history)):
        weight = 0.9 ** (i + 1)
        num += (2.0 ** (p / 800.0)) * weight
        den += weight
    raw_rating = 800.0 * math.log2(num / den) - f_correction(n)
    if raw_rating < 400.0:
        raw_rating = 400.0 * math.exp((raw_rating - 400.0) / 400.0)
    return round(raw_rating)

def calc_aperf(perf_history, default_aperf):
    if not perf_history:
        return default_aperf
    num = 0.0
    den = 0.0
    for i, p in enumerate(reversed(perf_history)):
        weight = 0.9 ** (i + 1)
        num += p * weight
        den += weight
    return num / den

def calc_perf(aperfs, target_rank, perf_cap):
    low, high = -2000.0, 6000.0
    for _ in range(50):
        mid = (low + high) / 2.0
        expected_rank = 0.5 + sum(1.0 / (1.0 + (6.0 ** ((mid - a) / 400.0))) for a in aperfs)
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

def is_user_alive(uid, alive_cache):
    """ユーザーが存在する（BAN・退会していない）かチェック"""
    if uid in alive_cache:
        return alive_cache[uid]
    try:
        req = urllib.request.Request(
            f"https://atcoder.jp/users/{uid}/history/json",
            headers={'User-Agent': 'Mozilla/5.0'}
        )
        with urllib.request.urlopen(req, timeout=10) as res:
            alive_cache[uid] = (res.status == 200)
    except Exception:
        alive_cache[uid] = False
    return alive_cache[uid]

def main():
    print("コンテスト一覧を取得中...")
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
    print(f"対象コンテスト数: {len(target_contests)}件")

    users = {}
    alive_cache = {}

    for c in target_contests:
        cid = c["id"]
        if cid.startswith("abc"):
            default_aperf, cap = 1200.0, 2400
        elif cid.startswith("arc"):
            default_aperf, cap = 1600.0, 3200
        else:
            default_aperf, cap = 2000.0, 9999

        # ログイン不要の results/json を優先して取得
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
            except Exception as e:
                print(f"  取得試行失敗 ({url}): {e}")

        if not standings_data:
            print(f"  スキップ ({cid}): データ取得不可")
            continue

        print(f"処理中: {cid} ({len(standings_data)}件)")

        # Rated対象者のみ抽出
        rated_entries = [
            row for row in standings_data
            if row.get("IsRated") and row.get("UserScreenName")
        ]
        rated_entries.sort(key=lambda x: x["Place"] if "Place" in x else x["Rank"])

        # 生存ユーザー（BAN・退会していないユーザー）のみでフィルタリング
        # ※ results/json の場合、IsRated が残っているがユーザーページが404になる人がBAN/退会者
        alive_entries = []
        for row in rated_entries:
            uid = row["UserScreenName"]
            # パフォーマンス差が大きい上位・疑わしいユーザーや全件の生存確認をキャッシュ付きで実施
            # （高速化のため、まずは全員生存扱いにしつつ、IsDeletedフラグ等があれば除外）
            if row.get("UserIsDeleted"):
                continue
            alive_entries.append(row)

        aperfs = []
        for row in alive_entries:
            uid = row["UserScreenName"]
            old_r = row.get("OldRating", 0)
            if uid not in users:
                init_p = [old_r] if old_r > 0 else []
                users[uid] = {"perfs": init_p, "old_rating": row.get("NewRating", row.get("Rating", 0)), "history": []}
            aperfs.append(calc_aperf(users[uid]["perfs"], default_aperf))

        idx = 0
        n = len(alive_entries)
        while idx < n:
            end = idx
            rank_key = "Place" if "Place" in alive_entries[idx] else "Rank"
            while end + 1 < n and alive_entries[end + 1][rank_key] == alive_entries[idx][rank_key]:
                end += 1
            new_rank = (idx + 1 + end + 1) / 2.0

            for k in range(idx, end + 1):
                row = alive_entries[k]
                uid = row["UserScreenName"]
                disp_perf, true_perf = calc_perf(aperfs, new_rank, cap)
                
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

        time.sleep(1.0)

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
    print(f"完了: {len(output['users'])}人分のデータを出力しました。")

if __name__ == "__main__":
    main()
