import json
import math
import re
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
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

def is_black_or_banned(uid):
    try:
        req = urllib.request.Request(
            f"https://atcoder.jp/users/{uid}/history/json",
            headers={'User-Agent': 'Mozilla/5.0'}
        )
        with urllib.request.urlopen(req, timeout=10) as res:
            if res.status != 200:
                return False
            history = json.loads(res.read().decode('utf-8'))
            if not history:
                return True
            rated_hist = [h for h in history if h.get("IsRated")]
            if not rated_hist:
                return True
            return rated_hist[-1].get("NewRating", 0) <= 0
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return True
        return False
    except Exception:
        return False

def estimate_initial_state(old_rating, first_perf, new_rating_after_first):
    if old_rating <= 0:
        return 0, 0.0, 0.0, 0.0

    raw_old = old_rating
    if old_rating < 400:
        raw_old = 400.0 + 400.0 * math.log(max(old_rating, 1) / 400.0)

    best_diff = 1e9
    best_state = (15, 0.0, 0.0, 0.0)

    for k in range(1, 35):
        num_f = (0.81 * (1.0 - (0.81 ** k))) / 0.19
        den_f = (0.9 * (1.0 - (0.9 ** k))) / 0.10
        f_k = (math.sqrt(num_f) / den_f - (math.sqrt(0.81 / 0.19) / 9.0)) / (math.sqrt(0.81) / 0.9 - (math.sqrt(0.81 / 0.19) / 9.0)) * 1200.0

        p_eq = raw_old + f_k
        r_den = 9.0 * (1.0 - (0.9 ** k))
        r_num = (2.0 ** (p_eq / 800.0)) * r_den
        a_num = p_eq * r_den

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
            best_state = (k, r_num, r_den, a_num)
            if diff == 0:
                break

    return best_state

def get_contest_params(cid, rate_change, rows):
    """
    コンテスト種別・rate_change・実データから
    (default_aperf, perf_cap, rated_min, rated_max) を厳密に決定する
    """
    cid_low = cid.lower()
    rc = str(rate_change or "").strip()

    # ABC: Rated ~ 1999, カンストパフォ 2400
    if cid_low.startswith("abc"):
        return 1200.0, 2400, 0, 1999

    # AGC: Rated All (または 2000 ~), カンストなし
    if cid_low.startswith("agc"):
        return 2000.0, 9999, 0, 9999

    # rate_change から下限・上限をパース (例: "1600 ~ 3199", "1600 ~ 3200", "~ 2799")
    nums = [int(x) for x in re.findall(r"\d+", rc)]
    if cid_low.startswith("arc"):
        if rc.startswith("1600") or (len(nums) == 2 and nums[0] >= 1600):
            # ARC++ (Div.1): 1600 ~ 3200 が Rated
            r_max = nums[1] if len(nums) >= 2 else 3200
            cap = 3600 if r_max >= 3199 else r_max + 400
            return 2000.0, cap, 1600, r_max
        elif len(nums) == 2:
            r_min, r_max = nums[0], nums[1]
            cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
            return (1600.0 if r_max >= 2400 else 1200.0), cap, r_min, r_max
        elif len(nums) == 1:
            r_max = nums[0]
            cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
            return 1600.0, cap, 0, r_max
        else:
            # 実データの最大パフォーマンスからカンストを推定
            max_p = max((r.get("Performance", 0) for r in rows), default=3200)
            cap = 3600 if max_p > 3200 else (3200 if max_p > 2800 else 2800)
            return 1600.0, cap, 0, cap - 400

    # その他企業コン等
    if rc == "All":
        return 2000.0, 9999, 0, 9999
    if len(nums) >= 1:
        r_max = nums[-1]
        r_min = nums[0] if len(nums) >= 2 else 0
        cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
        return 1200.0, cap, r_min, r_max
    return 1200.0, 2400, 0, 1999

def main():
    t0 = time.time()
    print("C++コンパイル中...", flush=True)
    subprocess.run(["g++", "-O3", "recalc.cpp", "-o", "recalc_bin"], check=True)

    print("コンテスト一覧を取得中...", flush=True)
    contests = fetch_json_with_retry("https://kenkoooo.com/atcoder/resources/contests.json")
    abc430 = next((c for c in contests if c["id"] == "abc430"), None)
    start_epoch = abc430["start_epoch_second"] if abc430 else 1760000000
    now_epoch = int(time.time())

    candidate_contests = [
        c for c in contests
        if start_epoch <= c["start_epoch_second"] <= now_epoch
        and not c["id"].startswith(("ahc", "future", "hokudai", "marathon"))
        and "Heuristic" not in c.get("title", "")
    ]
    candidate_contests.sort(key=lambda x: x["start_epoch_second"])
    print(f"候補コンテスト数: {len(candidate_contests)}件", flush=True)

    results = []
    for c in candidate_contests:
        cid = c["id"]
        rows = download_contest(cid)
        rated_rows = [r for r in rows if r.get("IsRated") and r.get("UserScreenName")]
        if rated_rows:
            results.append((c, rated_rows))
            print(f"  取得成功 [{len(results)}]: {cid.upper()} (Rated: {len(rated_rows)}人, range: {c.get('rate_change')})", flush=True)
        time.sleep(0.6)

    print(f"Ratedコンテスト確定数: {len(results)}件 [{time.time() - t0:.1f}s]", flush=True)

    excluded_uids = set()
    latest_rate_map = {}
    for _, rows in results:
        for r in rows:
            uid = r["UserScreenName"]
            if r.get("UserIsDeleted"):
                excluded_uids.add(uid)
            latest_rate_map[uid] = r.get("NewRating", r.get("Rating", 0))

    for uid, rate in latest_rate_map.items():
        if rate <= 0:
            excluded_uids.add(uid)

    recent_alive_uids = set()
    for _, rows in results[-3:]:
        for r in rows:
            uid = r["UserScreenName"]
            if r.get("NewRating", r.get("Rating", 0)) > 0 and not r.get("UserIsDeleted"):
                recent_alive_uids.add(uid)

    suspect_uids = set()
    for _, rows in results:
        for r in rows:
            uid = r["UserScreenName"]
            if uid not in recent_alive_uids and uid not in excluded_uids:
                perf = r.get("Performance", 0)
                old_r = r.get("OldRating", 0)
                if (perf - old_r >= 500) or (old_r == 0 and perf >= 1200):
                    suspect_uids.add(uid)

    print(f"黒コーダー・BAN判定チェック対象: {len(suspect_uids)}件...", flush=True)
    with ThreadPoolExecutor(max_workers=4) as ex:
        check_results = list(ex.map(is_black_or_banned, list(suspect_uids)))
    for uid, is_excluded in zip(suspect_uids, check_results):
        if is_excluded:
            excluded_uids.add(uid)

    print(f"除外確定（黒コーダー・BAN）ユーザー数: {len(excluded_uids)}人", flush=True)

    user_to_idx = {}
    user_init_states = []
    contest_blocks = []

    for c, rows in results:
        cid = c["id"]
        def_aperf, cap, r_min, r_max = get_contest_params(cid, c.get("rate_change", ""), rows)

        # 黒コーダー・BANを除外し、Rated Range内の参加者のみ抽出
        alive = [
            r for r in rows
            if r["UserScreenName"] not in excluded_uids
            and r_min <= r.get("OldRating", 0) <= r_max
        ]
        if not alive:
            continue
        rank_key = "Place" if "Place" in alive[0] else "Rank"
        alive.sort(key=lambda x: x[rank_key])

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
