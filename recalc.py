import json
import math
import time
import urllib.request
from datetime import datetime, timezone, timedelta

# ==========================================
# AtCoder レーティング計算ロジック
# ==========================================

def f_correction(n):
    """参加回数 n に応じた初期値補正 f(n)"""
    num = sum(0.81 ** i for i in range(1, n + 1))
    den = sum(0.9 ** i for i in range(1, n + 1))
    f_n = math.sqrt(num) / den
    f_inf = math.sqrt(0.81 / (1 - 0.81)) / (0.9 / (1 - 0.9)) # ≈ 0.2294
    return (f_n - f_inf) / (math.sqrt(0.81) / 0.9 - f_inf) * 1200.0

def calc_rating(perf_history):
    """過去の真のパフォーマンスリスト(古い順)から現在の表示レートを算出"""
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
    """次回コンテストのパフォーマンス計算に使う内部レート(APERF)を算出"""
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
    """生存Rated参加者全体のAPERFリストと新しい順位からパフォーマンスを二分探索"""
    low, high = -2000.0, 6000.0
    for _ in range(60):
        mid = (low + high) / 2.0
        expected_rank = 0.5 + sum(1.0 / (1.0 + (6.0 ** ((mid - a) / 400.0))) for a in aperfs)
        if expected_rank > target_rank:
            low = mid
        else:
            high = mid
    # キャップ適用後のパフォーマンスと真のパフォーマンスを返す
    return min(round(low), perf_cap), low

# ==========================================
# データ取得・シミュレーション実行部分
# ==========================================

def fetch_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'AtCoderRecalcSimulator/1.0'})
    with urllib.request.urlopen(req) as res:
        return json.loads(res.read().decode('utf-8'))

def main():
    # 1. ABC430以降のコンテスト一覧を取得（AtCoder ProblemsのAPIを利用）
    print("コンテスト一覧を取得中...")
    contests = fetch_json("https://kenkoooo.com/atcoder/resources/contests.json")
    
    # ABC430開始時刻(2025年後半想定)以降のAlgorithmコンテストを抽出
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

    # ユーザー状態管理: user_id -> {"perfs": [...], "old_rating": int, "history": [...]}
    users = {}

    for c in target_contests:
        cid = c["id"]
        # コンテスト種別ごとのデフォルトAPERFとキャップ設定
        if cid.startswith("abc"):
            default_aperf, cap = 1200.0, 2400
        elif cid.startswith("arc"):
            default_aperf, cap = 1600.0, 3200
        else: # agc
            default_aperf, cap = 2000.0, 9999

        print(f"処理中: {cid} ...")
        try:
            standings = fetch_json(f"https://atcoder.jp/contests/{cid}/standings/json")
        except Exception as e:
            print(f"  スキップ ({cid}): {e}")
            continue

        # 生存しているRated参加者のみ抽出（退会・BAN済みは IsRated が False になるか除外される）
        rated_entries = [
            row for row in standings.get("StandingsData", [])
            if row.get("IsRated") and row.get("UserScreenName")
        ]
        # 当時のスコア・ペナルティ順（元のRank順）にソート
        rated_entries.sort(key=lambda x: x["Rank"])

        # 各参加者の直前APERFを準備
        aperfs = []
        for row in rated_entries:
            uid = row["UserScreenName"]
            if uid not in users:
                # ABC430以降に初登場したユーザーの場合、直前レート(OldRating)から初期履歴を簡易復元
                init_p = [row["OldRating"]] if row["OldRating"] > 0 else []
                users[uid] = {"perfs": init_p, "old_rating": row["Rating"], "history": []}
            aperfs.append(calc_aperf(users[uid]["perfs"], default_aperf))

        # 同順位（タイ）を考慮して新しい順位(平均順位)を振り直し、PerfとRateを更新
        idx = 0
        n = len(rated_entries)
        while idx < n:
            end = idx
            while end + 1 < n and rated_entries[end + 1]["Rank"] == rated_entries[idx]["Rank"]:
                end += 1
            # 1-indexed の平均順位
            new_rank = (idx + 1 + end + 1) / 2.0

            for k in range(idx, end + 1):
                row = rated_entries[k]
                uid = row["UserScreenName"]
                disp_perf, true_perf = calc_perf(aperfs, new_rank, cap)
                
                users[uid]["perfs"].append(true_perf)
                new_rate = calc_rating(users[uid]["perfs"])
                users[uid]["old_rating"] = row["Rating"]
                users[uid]["history"].append({
                    "contest": cid.upper(),
                    "old_rank": row["Rank"],
                    "new_rank": int(new_rank) if new_rank.is_integer() else new_rank,
                    "old_perf": row.get("Performance", 0),
                    "new_perf": disp_perf,
                    "old_rate": row["Rating"],
                    "new_rate": new_rate
                })
            idx = end + 1

        time.sleep(1.5) # サーバー負荷軽減のためのウェイト

    # JSON出力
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
    print("完了: recalc_data.json を出力しました。")

if __name__ == "__main__":
    main()
